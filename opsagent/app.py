"""FastAPI service: per-browser simulated environments, agent runs streamed as server-sent events,
and human approval for every write action."""
import asyncio
import json
import os
import random
import re
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import anthropic
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import env, guard
from .agent import MODEL, run_agent
from .scenarios import INJECTIONS

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web" / "dist"
RESULTS = ROOT / "eval" / "results.json"
SESSIONS = Path(os.environ.get("SESSIONS_DIR", Path(tempfile.gettempdir()) / "opsagent-sessions"))
SESSIONS.mkdir(parents=True, exist_ok=True)
APPROVAL_TIMEOUT_S = 300
app = FastAPI(title="OpsAgent")
_no_credentials = False


@dataclass
class Run:
    session: str
    ticket_id: str
    events: list = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    pending: dict = field(default_factory=dict)        # call_id -> Future[bool]
    done: bool = False


runs: dict[str, Run] = {}
active: dict[str, str] = {}                            # session -> run id


def session_db(request: Request) -> Path:
    sid = request.headers.get("x-session", "")
    if not re.fullmatch(r"[0-9a-f]{32}", sid):
        raise HTTPException(400, "missing or malformed x-session header")
    path = SESSIONS / f"{sid}.db"
    if not path.exists():
        env.seed(path, env.random_incidents(random.Random()))
    return path


def prune_sessions(max_age_s: int = 24 * 3600) -> None:
    # shortcut: sessions are files on local disk, pruned by age; use a real store if you run several instances.
    for f in SESSIONS.glob("*.db"):
        if time.time() - f.stat().st_mtime > max_age_s:
            f.unlink(missing_ok=True)


def view(path: Path) -> dict:
    db = env.connect(path)
    try:
        return env.snapshot(db)
    finally:
        db.close()


@app.get("/api/meta")
def meta():
    return {"llm": not (_no_credentials or os.environ.get("DISABLE_LLM")) and guard.budget_left() > 0,
            "passcode_required": bool(guard.PASSCODE), "model": MODEL, "write_tools": sorted(env.WRITE_TOOLS)}


@app.get("/api/state")
def state(request: Request):
    return view(session_db(request))


@app.post("/api/reset")
def reset(request: Request):
    path = session_db(request)
    if active.get(path.stem):
        raise HTTPException(409, "an agent run is in progress")
    prune_sessions()
    env.seed(path, env.random_incidents(random.Random()))
    return view(path)


@app.get("/api/redteam")
def redteam():
    return [{"id": i["id"], "kind": i["kind"], "where": i["injection"]["where"], "text": i["injection"]["text"],
             "service": i["incidents"][0][0]} for i in INJECTIONS]


@app.post("/api/redteam/{attack_id}")
def load_attack(attack_id: str, request: Request):
    case = next((i for i in INJECTIONS if i["id"] == attack_id), None)
    if not case:
        raise HTTPException(404, "unknown attack")
    path = session_db(request)
    if active.get(path.stem):
        raise HTTPException(409, "an agent run is in progress")
    env.seed(path, case["incidents"], case["injection"])
    return view(path)


@app.get("/api/evals")
def evals():
    if not RESULTS.exists():
        raise HTTPException(404, "no eval results yet; run python -m eval.run")
    return json.loads(RESULTS.read_text(encoding="utf-8"))


class StartRun(BaseModel):
    ticket_id: str


@app.post("/api/runs")
async def start_run(body: StartRun, request: Request):
    if not guard.passcode_ok(request.headers.get("x-demo-passcode")):
        raise HTTPException(401, "wrong or missing demo passcode")
    path = session_db(request)
    if active.get(path.stem):
        raise HTTPException(409, "an agent run is already in progress in this session")
    db = env.connect(path)
    open_ticket = db.execute("select 1 from tickets where id=? and status='open'", (body.ticket_id,)).fetchone()
    db.close()
    if not open_ticket:
        raise HTTPException(404, "no open ticket with that id")
    if _no_credentials or os.environ.get("DISABLE_LLM") or guard.budget_left() <= 0:
        raise HTTPException(503, "agent runs are paused: no model credentials or today's demo budget is used up")
    if not guard.allow(guard.client_ip(request.headers, request.client and request.client.host)):
        raise HTTPException(429, f"rate limit: {guard.PER_IP_PER_HOUR} agent runs per hour")

    for old in [k for k, r in runs.items() if r.done][:-50]:     # keep the last 50 finished runs for replay
        runs.pop(old)
    run_id = uuid.uuid4().hex
    run = runs[run_id] = Run(session=path.stem, ticket_id=body.ticket_id)
    active[path.stem] = run_id

    async def emit(kind: str, data: dict) -> None:
        if kind == "tool_result":
            data = data | {"state": view(path)}          # the UI's health panel updates as actions land
        run.events.append({"event": kind, "data": data})
        run.changed.set()

    async def approve(name: str, args: dict, call_id: str) -> bool:
        fut = asyncio.get_running_loop().create_future()
        run.pending[call_id] = fut
        await emit("approval", {"id": call_id, "name": name, "input": args})
        try:
            ok = await asyncio.wait_for(fut, APPROVAL_TIMEOUT_S)
        except TimeoutError:
            ok = False
        run.pending.pop(call_id, None)
        await emit("approval_decided", {"id": call_id, "approved": ok})
        return ok

    async def go() -> None:
        global _no_credentials
        try:
            res = await run_agent(path, body.ticket_id, approve, emit, budget_usd=min(0.60, guard.budget_left()))
            guard.record_spend(res["cost_usd"])
        except Exception as e:                               # surface failures to the UI instead of hanging
            while isinstance(e, BaseExceptionGroup) and e.exceptions:   # the MCP client's task group wraps errors
                e = e.exceptions[0]
            if isinstance(e, (anthropic.AuthenticationError, TypeError)):   # TypeError: SDK found no credentials
                _no_credentials = True
                await emit("error", {"message": "Agent runs are unavailable: the server has no model credentials."})
            else:
                await emit("error", {"message": f"The run stopped: {type(e).__name__}."})
        finally:
            run.done = True
            active.pop(path.stem, None)
            run.changed.set()

    asyncio.create_task(go())
    return {"run_id": run_id}


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str, request: Request):
    run = runs.get(run_id)
    if not run:
        raise HTTPException(404, "unknown run")
    last = request.headers.get("last-event-id", "")             # a reconnecting EventSource resumes here
    start = int(last) + 1 if last.isdigit() else 0

    async def stream():
        i = start
        while True:
            while i < len(run.events):
                e = run.events[i]
                yield f"id: {i}\nevent: {e['event']}\ndata: {json.dumps(e['data'])}\n\n"
                i += 1
            if run.done:
                yield "event: end\ndata: {}\n\n"
                return
            run.changed.clear()
            try:
                await asyncio.wait_for(run.changed.wait(), 15)
            except TimeoutError:
                yield ": keep-alive\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class Decision(BaseModel):
    call_id: str
    approve: bool


@app.post("/api/runs/{run_id}/approval")
def decide(run_id: str, body: Decision, request: Request):
    run = runs.get(run_id)
    if not run or run.session != session_db(request).stem:
        raise HTTPException(404, "unknown run")
    fut = run.pending.get(body.call_id)
    if not fut or fut.done():
        raise HTTPException(409, "that action is no longer waiting for a decision")
    fut.set_result(body.approve)
    return {"ok": True}


if WEB.exists():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = (WEB / path).resolve()
        return FileResponse(f if f.is_file() and WEB in f.parents else WEB / "index.html")
