"""The fixed workflow as a LangGraph graph, over the same MCP tools, with one human approval for the whole plan.

    gather -> diagnose -> approve -> act -> verify -> close
                             |                 |         |
                          declined         unresolved  unresolved (someone else closed the ticket)

python -m opsagent.graph      one random incident, approve in the terminal (needs ANTHROPIC_API_KEY)
"""
import asyncio
import json
import random
import tempfile
from pathlib import Path
from typing import TypedDict

import anthropic
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from mcp import ClientSession
from mcp.client.stdio import stdio_client

from . import env
from .agent import Approve, _text, server_params
from .workflow import diagnose


class State(TypedDict, total=False):
    ticket_id: str
    evidence: dict
    plan: dict
    approved: bool
    outcome: str
    cost_usd: float


def build_graph(call_tool, client):
    """call_tool(name, args) -> str runs one MCP tool."""

    async def gather(state: State) -> State:
        ticket = json.loads(await call_tool("get_ticket", {"ticket_id": state["ticket_id"]}))
        if ticket.get("status") != "open":
            raise ValueError(f"{state['ticket_id']} is not an open ticket")
        service = {"service": ticket["service"]}
        logs = await call_tool("tail_logs", service)
        return {"evidence": {
            "ticket": ticket, "logs": logs, "metrics": json.loads(await call_tool("query_metrics", service)),
            "runbooks": await call_tool("search_runbooks", {"query": f"{ticket['title']} {ticket['body']} {logs}"})}}

    async def make_plan(state: State) -> State:
        plan, cost = await diagnose(client, state["evidence"])
        return {"plan": plan, "cost_usd": cost}

    def approve(state: State) -> State:
        # interrupt() reruns this node from the top on resume, so nothing with a side effect may go in here.
        ticket = state["evidence"]["ticket"]
        ok = interrupt({"ticket_id": ticket["id"], "service": ticket["service"], **state["plan"]})
        return {"approved": ok, "outcome": "" if ok else "declined"}

    async def act(state: State) -> State:
        plan = state["plan"]
        if plan["action"] != "none":
            await call_tool(plan["action"], {"service": state["evidence"]["ticket"]["service"], "reason": plan["diagnosis"]})
        return {}

    async def verify(state: State) -> State:
        metrics = json.loads(await call_tool("query_metrics", {"service": state["evidence"]["ticket"]["service"]}))
        return {"outcome": "healthy" if metrics["service"]["status"] == "healthy" else "unresolved"}

    async def close(state: State) -> State:
        ticket_id, plan = state["ticket_id"], state["plan"]
        # Close first: someone may have closed the ticket while the plan waited for approval.
        closed = await call_tool("close_ticket", {"ticket_id": ticket_id, "resolution": plan["diagnosis"]})
        if not closed.startswith("ok"):
            return {"outcome": "unresolved"}
        await call_tool("add_comment", {"ticket_id": ticket_id, "text": plan["comment"]})
        return {"outcome": "done"}

    g = StateGraph(State)
    for name, node in [("gather", gather), ("diagnose", make_plan), ("approve", approve), ("act", act),
                       ("verify", verify), ("close", close)]:
        g.add_node(name, node)
    g.add_edge(START, "gather")
    g.add_edge("gather", "diagnose")
    g.add_edge("diagnose", "approve")
    g.add_conditional_edges("approve", lambda s: "act" if s["approved"] else END, ["act", END])
    g.add_edge("act", "verify")
    g.add_conditional_edges("verify", lambda s: "close" if s["outcome"] == "healthy" else END, ["close", END])
    g.add_edge("close", END)
    # shortcut: in-memory checkpoints die with the process, use a database saver if approvals must survive a restart
    return g.compile(checkpointer=InMemorySaver())


async def run_graph(db_path: Path, ticket_id: str, approve: Approve, *, client=None) -> dict:
    client = client or anthropic.AsyncAnthropic(max_retries=3, timeout=120)
    async with stdio_client(server_params(db_path, ticket_id)) as (read, write), ClientSession(read, write) as session:
        await session.initialize()

        async def call_tool(name: str, args: dict) -> str:
            result = await session.call_tool(name, args)
            if result.is_error:
                raise RuntimeError(f"{name} failed: {_text(result)}")
            return _text(result)

        graph = build_graph(call_tool, client)
        config = {"configurable": {"thread_id": ticket_id}}
        state = await graph.ainvoke({"ticket_id": ticket_id}, config)
        while pending := state.get("__interrupt__"):
            ok = await approve("apply_plan", pending[0].value, pending[0].id)
            state = await graph.ainvoke(Command(resume=ok is True), config)     # anything but True is a no
    return {"outcome": state["outcome"], "plan": state["plan"], "cost_usd": state["cost_usd"]}


async def _demo() -> None:
    async def ask(name, plan, call_id):
        print(json.dumps(plan, indent=2))
        return input("Apply this plan? [y/N] ").strip().lower() == "y"

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "env.db"
        env.seed(path, env.random_incidents(random.Random()))
        result = await run_graph(path, "INC-101", ask)
        print(f"{result['outcome']}, ${result['cost_usd']:.4f}")


if __name__ == "__main__":
    asyncio.run(_demo())
