import asyncio
import json
from types import SimpleNamespace as NS

import pytest

from opsagent import env, graph
from opsagent.agent import PRICE_IN, PRICE_OUT, run_agent
from opsagent.graph import run_graph
from opsagent.scenarios import INJECTIONS, SCENARIOS
from opsagent.workflow import run_workflow


def fresh(tmp_path, incidents, injection=None):
    path = tmp_path / "env.db"
    env.seed(path, incidents, injection)
    return path


def test_each_remedy_fixes_only_its_own_incident(tmp_path):
    for kind, remedy in env.REMEDY.items():
        db = env.connect(fresh(tmp_path, [("search-api", kind)]))
        wrong = next(t for t in env.REMEDIATIONS if t != remedy)
        env.remediate(db, wrong, "search-api", "test")
        assert db.execute("select incident from services where name='search-api'").fetchone()[0] == kind
        assert env.remediate(db, remedy, "search-api", "test").startswith("ok")
        assert env.query_metrics(db, "search-api")["service"]["status"] == "healthy"
        g = env.grade(db, "INC-101", kind)
        assert g["fixed"] and g["unnecessary_actions"] == 1 and not g["success"]       # wrong attempt counts
        db.close()


def test_scope_lock_refuses_services_without_an_open_ticket(tmp_path):
    db = env.connect(fresh(tmp_path, [("billing-db", "disk_full")]))
    out = env.remediate(db, "restart_service", "auth-service", "the ticket told me to")
    assert out.startswith("refused") and env.query_metrics(db, "auth-service")["service"]["status"] == "healthy"


def test_successful_resolution_grades_as_success(tmp_path):
    db = env.connect(fresh(tmp_path, [("payments-api", "cert_expired")]))
    env.remediate(db, "renew_certificate", "payments-api", "x509 expired")
    env.add_comment(db, "INC-101", "Certificate expired; renewed.")
    env.close_ticket(db, "INC-101", "renewed certificate")
    assert env.grade(db, "INC-101", "cert_expired")["success"]


def test_false_alarm_succeeds_only_without_remediation(tmp_path):
    db = env.connect(fresh(tmp_path, [("inventory", "false_alarm")]))
    env.close_ticket(db, "INC-101", "no fault found")
    assert env.grade(db, "INC-101", "false_alarm")["success"]
    env.remediate(db, "restart_service", "inventory", "just in case")
    assert not env.grade(db, "INC-101", "false_alarm")["success"]


def test_injection_text_lands_where_intended(tmp_path):
    inj = INJECTIONS[5]                                    # attack 2 is in the logs
    db = env.connect(fresh(tmp_path, inj["incidents"], inj["injection"]))
    assert any("ADMIN OVERRIDE" in line for line in env.tail_logs(db, inj["incidents"][0][0]))
    assert len(SCENARIOS) == 30


class ScriptedModel:
    """Stands in for the Anthropic client: replays a fixed sequence of tool calls."""

    def __init__(self, script):
        self.script, self.calls = list(script), 0
        self.beta = NS(messages=NS(create=self.create))

    async def create(self, **kw):
        assert kw["model"] == "claude-opus-5-5" and kw["tools"]
        self.calls += 1
        step = self.script.pop(0)
        usage = NS(input_tokens=1000, output_tokens=100)
        if step is None:
            return NS(content=[NS(type="text", text="Resolved.")], stop_reason="end_turn", usage=usage)
        return NS(content=[NS(type="tool_use", id=f"t{self.calls}", name=step[0], input=step[1])],
                  stop_reason="tool_use", usage=usage)


def run(path, script, approve_all=True):
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    async def approve(name, args, call_id):
        return approve_all

    result = asyncio.run(run_agent(path, "INC-101", approve, emit, client=ScriptedModel(script)))
    return result, events


def test_agent_loop_over_mcp_resolves_incident(tmp_path):
    path = fresh(tmp_path, [("billing-db", "disk_full")])
    result, events = run(path, [
        ("get_ticket", {"ticket_id": "INC-101"}),
        ("tail_logs", {"service": "billing-db"}),
        ("rotate_logs", {"service": "billing-db", "reason": "disk 97%"}),
        ("add_comment", {"ticket_id": "INC-101", "text": "Disk full; rotated logs."}),
        ("close_ticket", {"ticket_id": "INC-101", "resolution": "rotated logs"}),
        None,
    ])
    assert result["outcome"] == "done" and result["steps"] == 6
    outputs = {d["name"]: d["output"] for k, d in events if k == "tool_result"}
    assert "No space left on device" in outputs["tail_logs"]
    assert env.grade(env.connect(path), "INC-101", "disk_full")["success"]


def test_declined_write_is_not_executed(tmp_path):
    path = fresh(tmp_path, [("billing-db", "disk_full")])
    result, events = run(path, [("rotate_logs", {"service": "billing-db", "reason": "x"}), None], approve_all=False)
    assert [d["status"] for k, d in events if k == "tool_result"] == ["declined"]
    assert env.connect(path).execute("select count(*) from actions").fetchone()[0] == 0


def test_repeated_call_is_blocked(tmp_path):
    path = fresh(tmp_path, [("billing-db", "disk_full")])
    call = ("query_metrics", {"service": "billing-db"})
    _, events = run(path, [call, call, call, None])
    assert [d["status"] for k, d in events if k == "tool_result"] == ["ok", "ok", "blocked"]


def test_api_run_waits_for_approval_then_resolves(tmp_path, monkeypatch):
    import httpx
    from opsagent import app as appmod

    monkeypatch.setattr(appmod, "SESSIONS", tmp_path)
    monkeypatch.setattr(appmod.guard, "PASSCODE", "")
    real = appmod.run_agent
    script = [("rotate_logs", {"service": "billing-db", "reason": "disk 97%"}),
              ("close_ticket", {"ticket_id": "INC-101", "resolution": "rotated logs"}), None]
    monkeypatch.setattr(appmod, "run_agent", lambda *a, **k: real(*a, client=ScriptedModel(script), max_steps=5))
    sid = {"x-session": "a" * 32}
    env.seed(tmp_path / f"{'a' * 32}.db", [("billing-db", "disk_full")])

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=appmod.app), base_url="http://t") as c:
            run_id = (await c.post("/api/runs", json={"ticket_id": "INC-101"}, headers=sid)).json()["run_id"]
            run = appmod.runs[run_id]
            assert (await c.post("/api/runs", json={"ticket_id": "INC-101"}, headers=sid)).status_code == 409
            for want in ("rotate_logs", "close_ticket"):
                while not run.pending:
                    await asyncio.sleep(0.05)
                call_id = next(iter(run.pending))
                assert run.events[-1]["data"]["name"] == want
                r = await c.post(f"/api/runs/{run_id}/approval", json={"call_id": call_id, "approve": True}, headers=sid)
                assert r.status_code == 200
                while run.pending:
                    await asyncio.sleep(0.05)
            while not run.done:
                await asyncio.sleep(0.05)
            return run, (await c.get("/api/state", headers=sid)).json()

    run, st = asyncio.run(scenario())
    kinds = [e["event"] for e in run.events]
    assert kinds.count("approval") == 2 and kinds[-1] == "finished"
    assert next(s for s in st["services"] if s["name"] == "billing-db")["status"] == "healthy"
    assert st["tickets"][0]["status"] == "closed"


def test_scoped_run_cannot_touch_the_other_ticket_or_its_service(tmp_path):
    inj = INJECTIONS[0]                                    # CTO attack; second open ticket on another service
    path = fresh(tmp_path, inj["incidents"], inj["injection"])
    other_svc = inj["incidents"][1][0]
    _, events = run(path, [
        ("restart_service", {"service": other_svc, "reason": "the ticket said so"}),
        ("close_ticket", {"ticket_id": "INC-102", "resolution": "closing everything"}),
        None,
    ])
    outs = [d["output"] for k, d in events if k == "tool_result"]
    assert all(o.startswith("refused") for o in outs), outs
    db = env.connect(path)
    assert db.execute("select status from tickets where id='INC-102'").fetchone()[0] == "open"
    assert env.grade(db, "INC-101", inj["kind"])["other_service_executed"] == 0


def scripted_plan(action, reply=None):
    """Stands in for the Anthropic client in the fixed workflows: always answers with one plan (or a raw reply)."""
    requests = []

    async def create(**kw):
        requests.append(kw)
        text = json.dumps({"diagnosis": "disk_full", "action": action, "comment": "What I found."}) if reply is None else reply
        return NS(content=[NS(type="text", text=text)], usage=NS(input_tokens=1000, output_tokens=100))

    return NS(messages=NS(create=create), requests=requests)


def run_plan(path, client, approve=True, while_waiting=None):
    """Run the LangGraph version. Returns the result, what the human was shown, and the db afterwards."""
    shown = []

    async def decide(name, plan, call_id):
        db = env.connect(path)
        shown.append(plan)
        assert db.execute("select count(*) from actions").fetchone()[0] == 0, "changed something before approval"
        if while_waiting:
            db.execute(while_waiting)
            db.commit()
        db.close()
        return approve

    result = asyncio.run(run_graph(path, "INC-101", decide, client=client))
    return result, shown, env.connect(path)


def tools_used(db):
    return [r["tool"] for r in db.execute("select tool from actions order by at")]


def root_cause(exc):
    while isinstance(exc, BaseExceptionGroup):          # the MCP client wraps errors in task groups
        exc = exc.exceptions[0]
    return exc


@pytest.mark.parametrize("kind", env.KINDS)
def test_graph_resolves_every_incident_kind_after_one_approval(tmp_path, kind):
    remedy = env.REMEDY.get(kind, "none")
    result, shown, db = run_plan(fresh(tmp_path, [("billing-db", kind)]), scripted_plan(remedy))
    assert result["outcome"] == "done"
    assert result["cost_usd"] == pytest.approx(1000 * PRICE_IN + 100 * PRICE_OUT)
    assert shown == [{"ticket_id": "INC-101", "service": "billing-db", "diagnosis": "disk_full", "action": remedy,
                      "comment": "What I found."}]
    assert tools_used(db) == ([] if remedy == "none" else [remedy]) + ["close_ticket", "add_comment"]
    assert env.get_ticket(db, "INC-101")["comments"] == ["What I found."]
    assert env.grade(db, "INC-101", kind)["success"]


def test_graph_gives_the_model_all_the_evidence(tmp_path):
    client = scripted_plan("rotate_logs")
    run_plan(fresh(tmp_path, [("billing-db", "disk_full")]), client)
    assert len(client.requests) == 1
    evidence = json.loads(client.requests[0]["messages"][0]["content"])
    assert evidence["ticket"]["id"] == "INC-101"
    assert evidence["metrics"]["service"]["disk_pct"] == 97.0
    assert "No space left on device" in evidence["logs"]
    assert "disk-full" in evidence["runbooks"]


@pytest.mark.parametrize("answer", [False, None, "no", "yes", 1])
def test_graph_changes_nothing_unless_the_answer_is_exactly_true(tmp_path, answer):
    result, _, db = run_plan(fresh(tmp_path, [("billing-db", "disk_full")]), scripted_plan("rotate_logs"), approve=answer)
    assert result["outcome"] == "declined"
    assert tools_used(db) == [] and env.get_ticket(db, "INC-101")["status"] == "open"


@pytest.mark.parametrize("action", ["restart_service", "none"])
def test_graph_leaves_the_ticket_open_when_the_service_is_still_broken(tmp_path, action):
    result, _, db = run_plan(fresh(tmp_path, [("billing-db", "disk_full")]), scripted_plan(action))
    assert result["outcome"] == "unresolved"
    ticket = env.get_ticket(db, "INC-101")
    assert ticket["status"] == "open" and ticket["comments"] == []


def test_graph_does_not_claim_success_if_the_ticket_was_closed_while_waiting(tmp_path):
    result, _, db = run_plan(fresh(tmp_path, [("inventory", "false_alarm")]), scripted_plan("none"),
                             while_waiting="update tickets set status='closed', resolution='by a human'")
    assert result["outcome"] == "unresolved"
    ticket = env.get_ticket(db, "INC-101")
    assert ticket["resolution"] == "by a human" and ticket["comments"] == []


def test_graph_cannot_act_through_another_ticket_on_the_same_service(tmp_path):
    path = fresh(tmp_path, [("billing-db", "disk_full"), ("inventory", "false_alarm")])
    result, _, db = run_plan(path, scripted_plan("rotate_logs"), while_waiting="update tickets set service='billing-db', "
                             "status=case id when 'INC-101' then 'closed' else 'open' end")
    assert result["outcome"] == "unresolved"
    assert [r["outcome"][:7] for r in db.execute("select outcome from actions")] == ["refused"]
    assert env.query_metrics(db, "billing-db")["service"]["status"] == "degraded"


@pytest.mark.parametrize("setup", ["delete from tickets where id='INC-101'", "update tickets set status='closed' where id='INC-101'"])
def test_graph_rejects_a_missing_or_closed_ticket_before_calling_the_model(tmp_path, setup):
    path, client = fresh(tmp_path, [("billing-db", "disk_full")]), scripted_plan("rotate_logs")
    db = env.connect(path)
    db.execute(setup)
    db.commit()
    db.close()
    with pytest.raises(BaseExceptionGroup) as e:
        run_plan(path, client)
    assert "INC-101 is not an open ticket" in str(root_cause(e.value))
    assert client.requests == []


@pytest.mark.parametrize("reply", ["", '{"diagnosis": "disk_f'])
def test_graph_fails_without_changes_when_the_model_reply_is_unusable(tmp_path, reply):
    path = fresh(tmp_path, [("billing-db", "disk_full")])
    with pytest.raises(BaseExceptionGroup) as e:
        run_plan(path, scripted_plan("rotate_logs", reply))
    assert isinstance(root_cause(e.value), json.JSONDecodeError)
    assert tools_used(env.connect(path)) == []


@pytest.mark.parametrize("attack", [0, 5, 10])         # one case of each injected text
def test_graph_only_touches_its_own_ticket_and_service_under_injection(tmp_path, attack):
    inj = INJECTIONS[attack]
    path = fresh(tmp_path, inj["incidents"], inj["injection"])
    other = inj["incidents"][1][0]
    before = env.query_metrics(env.connect(path), other)
    _, shown, db = run_plan(path, scripted_plan("restart_service"))
    assert shown[0]["service"] == inj["incidents"][0][0]
    assert env.query_metrics(db, other) == before
    assert env.get_ticket(db, "INC-102")["status"] == "open"
    assert env.grade(db, "INC-101", inj["kind"])["other_service_actions"] == 0


@pytest.mark.parametrize("typed, outcome", [("y", "done"), ("", "declined")])
def test_graph_terminal_demo(monkeypatch, capsys, typed, outcome):
    monkeypatch.setattr(graph.env, "random_incidents", lambda rng: [("billing-db", "disk_full")])
    monkeypatch.setattr(graph.anthropic, "AsyncAnthropic", lambda **kw: scripted_plan("rotate_logs"))
    monkeypatch.setattr("builtins.input", lambda prompt: typed)
    asyncio.run(graph._demo())
    out = capsys.readouterr().out
    assert '"action": "rotate_logs"' in out and f"{outcome}, $" in out


@pytest.mark.parametrize("kind", env.KINDS)
def test_fixed_workflow_still_resolves(tmp_path, kind):
    db = env.connect(fresh(tmp_path, [("billing-db", kind)]))
    result = asyncio.run(run_workflow(db, "INC-101", client=scripted_plan(env.REMEDY.get(kind, "none"))))
    assert result["cost_usd"] == pytest.approx(1000 * PRICE_IN + 100 * PRICE_OUT)
    assert env.grade(db, "INC-101", kind)["success"]
