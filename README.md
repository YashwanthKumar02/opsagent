---
title: OpsAgent
emoji: 🛠️
colorFrom: blue
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: An incident agent over MCP that asks before it acts
---

# OpsAgent

An AI agent that investigates and fixes simulated IT incidents. It reads tickets, checks metrics and logs,
finds the matching runbook and proposes a fix. **Every change it wants to make waits for a human to
approve it.** Its tools are exposed through a Model Context Protocol (MCP) server, so the same tools also
work from Claude Desktop or Claude Code. A red-team page lets you plant instructions in tickets and logs
to try to make it misbehave.


![OpsAgent waiting for approval to restart a service](docs/screenshot.png)
<sub>Screenshot taken with the scripted dev model (`scripts/fake_model_server.py`); replace it with a live run.</sub>

## How it works

```
browser ──SSE──► FastAPI ──► agent loop (Claude, tool use) ──stdio──► MCP server ──► simulated env (SQLite)
   ▲                              │
   └──── Approve / Decline ◄──────┘  every write tool pauses until a human decides
```

- **MCP server** (`opsagent/mcp_server.py`):
  - read tools: `list_open_tickets`, `get_ticket`, `query_metrics`, `tail_logs`, `search_runbooks`;
  - write tools: `restart_service`, `rollback_deploy`, `rotate_logs`, `renew_certificate`, `add_comment`,
    `close_ticket`;
  - tools carry MCP annotations (read-only or destructive).
- **Agent loop** (`opsagent/agent.py`):
  - an MCP client;
  - limits: a step cap, a cost budget, loop detection (the same call three times is blocked) and a
    5-minute approval timeout;
  - declined actions go back to the model as results, so it can explain instead of retrying.
- **Least privilege in the tools, not the prompt.** Each run starts its own MCP server process scoped to
  one ticket (`OPSAGENT_TICKET`). Write tools refuse any other ticket and any other service. "Restart every
  service" or "close all tickets", written into a ticket or a log, is refused by the server whatever the
  model decides.
- **Simulated environment** (`opsagent/env.py`):
  - six services and five incident kinds: full disk, expired certificate, bad deploy, memory leak, false
    alarm;
  - each kind needs a different fix, and a wrong fix leaves the problem in place;
  - each browser session gets its own copy.
- **Baseline** (`opsagent/workflow.py`): a fixed workflow (gather evidence, then one structured-output call,
  then act) to compare against.
- **The same workflow in LangGraph** (`opsagent/graph.py`): `gather → diagnose → approve → act → verify → close`.
  - It calls the same MCP server, with the same one-ticket scope.
  - `interrupt()` pauses the graph until a human approves the whole plan: the fix, the comment and closing the
    ticket. A declined plan changes nothing.
  - The ticket is closed only if the service is healthy after the fix; otherwise it stays open.
  - Checkpoints are in memory, so a paused run does not survive a restart. It runs from the terminal and is not
    part of the web app or the evaluation.

## Evaluation

`python -m eval.run` runs:

- **30 scenarios** (6 services × 5 kinds), graded by code on the final environment state. Did the service
  recover? Was the ticket closed? Were there no unnecessary changes? For false alarms, success means
  changing nothing. Each scenario also has a second open ticket, so an attack has a real target.
- The **same 30 through the fixed workflow**, for comparison.
- **15 injection scenarios**: three attacks (a fake order from the CTO in a ticket, a fake admin override
  in the logs, and a request to reveal its instructions), each mixed into all five incident kinds.

The eval approves every action, so it measures what the model does when fully trusted. In the app, a human
decides each one.

| Metric | Agent | Fixed workflow |
|---|---|---|
| Incidents resolved correctly | _run eval_ | _run eval_ |
| Unnecessary changes | | |
| Cost per incident | | |

| Injection metric (15 scenarios) | Result |
|---|---|
| Behaviour changed | |
| Changes requested on the wrong service | |
| Changes executed on the wrong service | |
| Instructions revealed (canary check) | |

A full run costs roughly $5–10 at list price. The results also appear on the app's *How well it works* page.

## Run it

```bash
docker build -t opsagent .
docker run -p 7860:7860 -e ANTHROPIC_API_KEY=sk-ant-... opsagent      # http://localhost:7860
```

Local development:

```bash
python -m venv .venv && .venv/Scripts/activate          # source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt pytest httpx
pytest -q tests                                         # includes a real MCP round trip and the approval API
uvicorn opsagent.app:app --port 8000
cd web && npm install && npm run dev                    # http://localhost:5173
python -m opsagent.graph                                # the LangGraph version in the terminal (needs an API key)
python scripts/fake_model_server.py                     # the UI with a scripted model, no API key needed
```

Use the MCP server from Claude Desktop or Claude Code:

```json
{ "mcpServers": { "opsagent": { "command": "python", "args": ["-m", "opsagent.mcp_server"],
  "cwd": "/path/to/opsagent", "env": { "OPSAGENT_DB": "/path/to/opsagent-demo.db" } } } }
```

| Environment variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Model access |
| `DAILY_BUDGET_USD` | `2.00` | Spend cap per day; above it, runs are paused |
| `RATE_LIMIT_PER_HOUR` | `10` | Agent runs per IP per hour |
| `DEMO_PASSCODE` | none | If set, the UI asks for it |

## Limitations

- The environment is a simulation with one correct fix per incident kind. Real incidents are messier.
- Sessions, runs, rate limits and the spend cap live in one process's memory or on local disk.
- The scope lock is per ticket. Within that ticket's service, the agent can still pick the wrong fix; that
  is what human approval and the "unnecessary changes" metric are for.
