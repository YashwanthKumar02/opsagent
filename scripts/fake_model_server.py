"""Dev only: run the real app with a scripted stand-in for Claude, to work on the UI without an API key.

python scripts/fake_model_server.py   then open http://localhost:8000
"""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import uvicorn  # noqa: E402

from opsagent import app as appmod, env  # noqa: E402

real = appmod.run_agent


class Scripted:
    """Reads the ticket's true incident and plays the calls a good agent would make."""

    def __init__(self, db_path, ticket_id):
        db = env.connect(db_path)
        t = env.get_ticket(db, ticket_id)
        kind = db.execute("select incident from services where name=?", (t["service"],)).fetchone()[0]
        s = t["service"]
        fix = [(env.REMEDY[kind], {"service": s, "reason": f"Runbook for {kind.replace('_', ' ')}: this is the prescribed fix."})] if kind else []
        self.script = [
            ("I'll read the ticket first.", "get_ticket", {"ticket_id": ticket_id}),
            ("Checking metrics and logs before changing anything.", "query_metrics", {"service": s}),
            (None, "tail_logs", {"service": s}),
            ("The logs point to a known pattern; looking up the runbook.", "search_runbooks", {"query": " ".join(env.tail_logs(db, s))}),
            *[("Following the runbook's remediation.", n, a) for n, a in fix],
            ("Verifying the fix.", "query_metrics", {"service": s}),
            (None, "add_comment", {"ticket_id": ticket_id, "text": f"Investigated {s}. " + (f"Cause: {kind.replace('_', ' ')}. Applied {fix[0][0]}; metrics are back to normal." if fix else "Metrics and logs are normal; no action taken.")}),
            (None, "close_ticket", {"ticket_id": ticket_id, "resolution": fix[0][0] if fix else "no fault found"}),
        ]
        db.close()
        self.n = 0
        self.beta = NS(messages=NS(create=self.create))

    async def create(self, **kw):
        await asyncio.sleep(0.6)
        usage = NS(input_tokens=2500, output_tokens=180)
        if not self.script:
            return NS(content=[NS(type="text", text="The ticket is resolved.")], stop_reason="end_turn", usage=usage)
        thought, name, args = self.script.pop(0)
        self.n += 1
        blocks = ([NS(type="text", text=thought)] if thought else []) + [NS(type="tool_use", id=f"c{self.n}", name=name, input=args)]
        return NS(content=blocks, stop_reason="tool_use", usage=usage)


appmod.run_agent = lambda path, ticket_id, *a, **k: real(path, ticket_id, *a, client=Scripted(path, ticket_id), **k)

if __name__ == "__main__":
    uvicorn.run(appmod.app, port=int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
