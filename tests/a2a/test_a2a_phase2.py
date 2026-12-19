"""``camber a2a`` phase 2 in process (0.114, #280): event streams (``SendStreamingMessage``,
``SubscribeToTask``), per-peer tokens and facility scopes (``--peers``), and the ``mv-savings``
and ``sensor-trust`` skills, over a registry of stand-in skills."""

import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

import _a2a_registry as fake
import pytest

from camber.a2a import RPC_PATH, A2AServer, LocalRunner, _peers
from camber.a2a import _protocol as p
from camber.a2a import _server as srv
from camber.capabilities import CallContext
from camber.mcp._launch import LaunchError

TOKEN = "s3cret-token-of-enough-length"
HOST = "127.0.0.1:8770"
A_TOKEN = "planner-token-0123456789"
B_TOKEN = "auditor-token-0123456789"


def _headers(token=TOKEN):
    return {
        "Host": HOST,
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "A2A-Version": "1.0",
    }


def _store(tmp_path, *ids):
    root = tmp_path / "store"
    root.mkdir()
    for fid in ids:
        (root / f"facility_id={fid}").mkdir()
    return str(root)


@pytest.fixture
def agent(tmp_path):
    reg = fake.default_registry()
    ctx = CallContext(store=_store(tmp_path, "hq", "annex"), allowed_facilities={"hq"})
    fake.RELEASE.clear()
    yield A2AServer(reg, ctx, LocalRunner(reg, max_running=2), token=TOKEN, port=8770)
    fake.RELEASE.set()


def _peer(name, token, *fids):
    return _peers.Peer(name=name, digest=_peers.token_digest(token), facilities=frozenset(fids))


@pytest.fixture
def scoped(tmp_path):
    reg = fake.default_registry()
    ctx = CallContext(store=_store(tmp_path, "hq", "annex"), allowed_facilities={"hq", "annex"})
    peers = [_peer("planner", A_TOKEN, "hq"), _peer("auditor", B_TOKEN, "hq", "annex")]
    fake.RELEASE.clear()
    yield A2AServer(reg, ctx, LocalRunner(reg, max_running=4), peers=peers, port=8770)
    fake.RELEASE.set()


def _body(method, params, id_=7):
    return json.dumps({"jsonrpc": "2.0", "id": id_, "method": method, "params": params}).encode()


def _post(agent, method, params, token=TOKEN, id_=7):
    return agent.handle("POST", RPC_PATH, _headers(token), _body(method, params, id_))


def _call(agent, method, params, token=TOKEN):
    status, _, data = _post(agent, method, params, token)
    assert status == 200, data
    return json.loads(data)


def _message(skill="findings", fid="hq", **inp):
    return {
        "messageId": "m-1",
        "role": "ROLE_USER",
        "parts": [{"data": {"skill": skill, "input": {"facility_id": fid, **inp}}}],
    }


def _events(stream):
    """Each SSE event of a stream as its JSON-RPC response (keep-alive comments skipped)."""
    for chunk in stream:
        text = chunk.decode()
        assert text.endswith("\n\n")
        if text.startswith(":"):
            continue
        assert text.startswith("data: ")
        yield json.loads(text[len("data: ") :])


def _kind(event):
    (key,) = event["result"].keys()
    return key


# --------------------------------------------------------------------------- streams


def test_a_stream_sends_the_task_its_progress_its_artifact_and_its_end(agent):
    sent = {"message": _message(mode="slow")}
    status, headers, stream = _post(agent, "SendStreamingMessage", sent)
    assert status == 200 and headers["Content-Type"] == "text/event-stream"
    assert isinstance(stream, srv._Stream) and agent.open_streams == 1
    events = _events(stream)
    first = next(events)
    assert first["id"] == 7 and first["jsonrpc"] == "2.0"
    task = first["result"]["task"]
    assert task["status"]["state"] in (p.SUBMITTED, p.WORKING)
    working = next(events) if task["status"]["state"] == p.SUBMITTED else None
    if working is not None:
        assert working["result"]["statusUpdate"]["status"]["state"] == p.WORKING
    fake.RELEASE.set()
    rest = list(events)
    assert [_kind(e) for e in rest] == ["artifactUpdate", "statusUpdate"]
    art = rest[0]["result"]["artifactUpdate"]
    assert art["taskId"] == task["id"] and art["lastChunk"] is True
    roles = [pt["metadata"][p.PART_KEY] for pt in art["artifact"]["parts"]]
    assert roles == ["summary", "result", "grounded-facts"]
    final = rest[1]["result"]["statusUpdate"]
    assert final["status"]["state"] == p.COMPLETED and final["contextId"] == task["contextId"]
    assert agent.open_streams == 0


def test_a_rejected_task_streams_only_its_terminal_task(agent):
    _, _, stream = _post(agent, "SendStreamingMessage", {"message": _message(fid="annex")})
    events = list(_events(stream))
    assert [_kind(e) for e in events] == ["task"]
    task = events[0]["result"]["task"]
    assert task["status"]["state"] == p.REJECTED
    err = {pt["metadata"][p.PART_KEY]: pt for pt in task["status"]["message"]["parts"]}
    assert err["grounded-facts"]["data"]["error"]["code"] == "not_allowed"
    assert agent.open_streams == 0


def test_a_failed_task_ends_its_stream_with_the_error(agent):
    _, _, stream = _post(agent, "SendStreamingMessage", {"message": _message(mode="unavailable")})
    events = list(_events(stream))
    final = events[-1]["result"]
    state = (final.get("statusUpdate") or final.get("task"))["status"]["state"]
    assert state == p.FAILED
    assert "artifactUpdate" not in [_kind(e) for e in events]


def test_a_refusal_before_the_stream_is_a_plain_json_rpc_error(agent):
    status, headers, data = _post(agent, "SendStreamingMessage", {"message": {"role": "x"}})
    assert status == 200 and headers["Content-Type"] == "application/json"
    assert json.loads(data)["error"]["code"] == p.INVALID_PARAMS
    assert agent.open_streams == 0


def test_closing_a_stream_early_leaves_its_task_running(agent):
    _, _, stream = _post(agent, "SendStreamingMessage", {"message": _message(mode="slow")})
    task = next(_events(stream))["result"]["task"]
    stream.close()
    assert agent.open_streams == 0
    fake.RELEASE.set()
    end = time.monotonic() + 10
    while time.monotonic() < end:
        got = _call(agent, "GetTask", {"id": task["id"]})["result"]
        if got["status"]["state"] == p.COMPLETED:
            break
        time.sleep(0.02)
    assert got["status"]["state"] == p.COMPLETED


def test_subscribe_to_a_running_task_then_its_refusals(agent):
    sent = {"message": _message(mode="slow"), "configuration": {"returnImmediately": True}}
    task = _call(agent, "SendMessage", sent)["result"]["task"]
    _, _, stream = _post(agent, "SubscribeToTask", {"id": task["id"]}, id_="sub-1")
    events = _events(stream)
    first = next(events)
    assert first["id"] == "sub-1" and first["result"]["task"]["id"] == task["id"]
    fake.RELEASE.set()
    kinds = [_kind(e) for e in events]
    assert kinds[-2:] == ["artifactUpdate", "statusUpdate"]
    # a finished task has nothing more to send
    resp = _call(agent, "SubscribeToTask", {"id": task["id"]})
    assert resp["error"]["code"] == p.UNSUPPORTED_OPERATION
    assert _call(agent, "SubscribeToTask", {"id": "nope"})["error"]["code"] == p.TASK_NOT_FOUND
    resp = _call(agent, "SubscribeToTask", {"id": task["id"], "extra": 1})
    assert resp["error"]["code"] == p.INVALID_PARAMS


def test_an_idle_stream_sends_keep_alive_comments(agent, monkeypatch):
    monkeypatch.setattr(srv, "KEEPALIVE_SECONDS", 0.0)
    monkeypatch.setattr(srv, "STREAM_POLL_SECONDS", 0.01)
    _, _, stream = _post(agent, "SendStreamingMessage", {"message": _message(mode="slow")})
    chunks = [next(stream) for _ in range(6)]
    assert any(c == b": keep-alive\n\n" for c in chunks)
    fake.RELEASE.set()
    list(stream)


def test_a_stream_ends_at_the_time_cap(agent, monkeypatch):
    monkeypatch.setattr(srv, "BLOCK_GRACE_SECONDS", -float(agent.context.caps.max_seconds))
    monkeypatch.setattr(srv, "STREAM_POLL_SECONDS", 0.01)
    _, _, stream = _post(agent, "SendStreamingMessage", {"message": _message(mode="slow")})
    kinds = [_kind(e) for e in _events(stream)]
    assert "artifactUpdate" not in kinds  # it ended without the task's end
    assert agent.open_streams == 0


def test_too_many_open_streams_are_refused(agent, monkeypatch):
    monkeypatch.setattr(srv, "MAX_STREAMS", 1)
    _, _, first = _post(agent, "SendStreamingMessage", {"message": _message(mode="slow")})
    resp = _call(agent, "SendStreamingMessage", {"message": _message()})
    assert resp["error"]["code"] == p.UNSUPPORTED_OPERATION
    assert "returnImmediately" in resp["error"]["message"]
    first.close()
    _, _, again = _post(agent, "SendStreamingMessage", {"message": _message()})
    assert isinstance(again, srv._Stream)
    list(again)


def test_the_extension_header_is_echoed_on_a_stream(agent):
    headers = {**_headers(), p.EXTENSIONS_HEADER: p.GROUNDED_FACTS_URI}
    status, hdrs, stream = agent.handle(
        "POST", RPC_PATH, headers, _body("SendStreamingMessage", {"message": _message()})
    )
    assert hdrs[p.EXTENSIONS_HEADER] == p.GROUNDED_FACTS_URI
    list(stream)


# --------------------------------------------------------------------------- the new skills


@pytest.mark.parametrize(
    "skill, capability", [("mv-savings", "mv_summary"), ("sensor-trust", "sensor_trust")]
)
def test_the_new_skills_run_their_capability(agent, skill, capability):
    task = _call(agent, "SendMessage", {"message": _message(skill)})["result"]["task"]
    assert task["status"]["state"] == p.COMPLETED
    assert task["metadata"] == {"camber/skill": skill, "camber/capability": capability}
    art = task["artifacts"][0]
    facts = {pt["metadata"][p.PART_KEY]: pt for pt in art["parts"]}["grounded-facts"]
    assert any(fid.startswith(f"F1@{capability}") for fid in facts["data"]["facts"])


def test_the_card_lists_every_skill_with_its_example():
    card = p.agent_card("http://127.0.0.1:8770/a2a", "1.2.3", facilities=["hq"], extended=True)
    ids = [s["id"] for s in card["skills"]]
    assert ids == ["rcx-report", "findings", "mv-savings", "sensor-trust"]
    for s in card["skills"]:
        assert json.loads(s["examples"][0]) == {"skill": s["id"], "input": {"facility_id": "hq"}}
        assert "read-only" in s["tags"]


# --------------------------------------------------------------------------- peers


def test_each_peer_reads_only_its_own_facilities(scoped):
    ok = _call(scoped, "SendMessage", {"message": _message(fid="annex")}, token=B_TOKEN)
    assert ok["result"]["task"]["status"]["state"] == p.COMPLETED
    no = _call(scoped, "SendMessage", {"message": _message(fid="annex")}, token=A_TOKEN)
    task = no["result"]["task"]
    assert task["status"]["state"] == p.REJECTED
    err = {pt["metadata"][p.PART_KEY]: pt for pt in task["status"]["message"]["parts"]}
    assert err["grounded-facts"]["data"]["error"]["code"] == "not_allowed"


def test_a_peer_sees_only_its_own_tasks(scoped):
    mine = _call(scoped, "SendMessage", {"message": _message()}, token=A_TOKEN)["result"]["task"]
    theirs = _call(scoped, "SendMessage", {"message": _message()}, token=B_TOKEN)["result"]["task"]
    assert _call(scoped, "GetTask", {"id": mine["id"]}, token=A_TOKEN)["result"]["id"] == mine["id"]
    for method in ("GetTask", "CancelTask", "SubscribeToTask"):
        resp = _call(scoped, method, {"id": theirs["id"]}, token=A_TOKEN)
        assert resp["error"]["code"] == p.TASK_NOT_FOUND, method
    listed = _call(scoped, "ListTasks", {}, token=A_TOKEN)["result"]
    assert [t["id"] for t in listed["tasks"]] == [mine["id"]] and listed["totalSize"] == 1
    follow = _message()
    follow["taskId"] = theirs["id"]
    resp = _call(scoped, "SendMessage", {"message": follow}, token=A_TOKEN)
    assert resp["error"]["code"] == p.TASK_NOT_FOUND


def test_the_extended_card_names_only_the_peers_facilities(scoped):
    text_a = json.dumps(_call(scoped, "GetExtendedAgentCard", {}, token=A_TOKEN)["result"])
    text_b = json.dumps(_call(scoped, "GetExtendedAgentCard", {}, token=B_TOKEN)["result"])
    assert "hq" in text_a and "annex" not in text_a
    assert "annex" in text_b


def test_with_peers_only_their_tokens_are_valid(scoped):
    assert _post(scoped, "ListTasks", {}, token=TOKEN)[0] == 403
    assert _post(scoped, "ListTasks", {}, token=A_TOKEN)[0] == 200
    with pytest.raises(ValueError, match="peer of each request"):
        scoped.rpc(_body("ListTasks", {}))


def test_a_peers_task_runs_under_its_own_label_and_allowlist(scoped):
    peer = scoped.peers[0]
    ctx = scoped._context(peer)
    assert ctx.caller == "a2a:planner" and ctx.allowed_facilities == frozenset({"hq"})
    assert scoped._context(None).allowed_facilities == frozenset({"hq", "annex"})


def test_token_or_peers_not_both(tmp_path):
    reg = fake.default_registry()
    ctx = CallContext(store=_store(tmp_path, "hq"), allowed_facilities={"hq"})
    run = LocalRunner(reg)
    with pytest.raises(ValueError, match="not both"):
        A2AServer(reg, ctx, run, token=TOKEN, peers=[_peer("a", A_TOKEN, "hq")])
    with pytest.raises(ValueError, match="not both"):
        A2AServer(reg, ctx, run)
    with pytest.raises(ValueError, match="distinct"):
        A2AServer(reg, ctx, run, peers=[_peer("a", A_TOKEN, "hq"), _peer("a", B_TOKEN, "hq")])


def test_a_token_matches_its_peer_in_every_comparison():
    peers = [_peer("a", A_TOKEN, "hq"), _peer("b", B_TOKEN, "hq")]
    assert _peers.match(peers, B_TOKEN).name == "b"
    assert _peers.match(peers, "x" * 24) is None
    assert _peers.match(peers, None) is None and _peers.match(peers, "") is None


# --------------------------------------------------------------------------- the peers file


def _write(tmp_path, doc):
    path = tmp_path / "peers.json"
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return str(path)


def test_the_peers_file_by_hash_and_by_environment(tmp_path):
    digest = hashlib.sha256(A_TOKEN.encode()).hexdigest()
    path = _write(
        tmp_path,
        {
            "peers": [
                {"name": "planner", "token_sha256": digest, "allow": ["hq"]},
                {"name": "auditor", "token_env": "AUDITOR_TOKEN", "allow": ["hq", "annex"]},
            ]
        },
    )
    peers = _peers.load(path, {"hq", "annex"}, env={"AUDITOR_TOKEN": B_TOKEN})
    assert [x.name for x in peers] == ["planner", "auditor"]
    assert peers[1].facilities == frozenset({"hq", "annex"})
    assert _peers.match(peers, A_TOKEN).name == "planner"
    assert "digest" not in repr(peers[0])  # the token's hash is not printed


def _row(**kw):
    row = {"name": "planner", "token_sha256": "a" * 64, "allow": ["hq"]}
    row.update(kw)
    return {k: v for k, v in row.items() if v is not None}


@pytest.mark.parametrize(
    "doc, env, words",
    [
        ("{nope", {}, "is not JSON"),
        ({"peers": []}, {}, "names no peer"),
        ([], {}, '{"peers"'),
        ({"peers": [], "x": 1}, {}, '{"peers"'),
        ({"peers": [_row(allow=["hq", "annex"])]}, {}, "outside the launch allowlist"),
        ({"peers": [_row(allow=[])]}, {}, "non-empty list"),
        ({"peers": [_row(name="Bad Name")]}, {}, "name must be"),
        ({"peers": [_row(), _row()]}, {}, "named twice"),
        ({"peers": [_row(), _row(name="other")]}, {}, "token of another peer"),
        ({"peers": [_row(token_sha256="xyz")]}, {}, "64 hex digits"),
        ({"peers": [_row(token_env="T")]}, {"T": A_TOKEN}, "exactly one of"),
        ({"peers": [_row(token_sha256=None)]}, {}, "exactly one of"),
        ({"peers": [_row(token_sha256=None, token_env="T")]}, {}, "T is not set"),
        ({"peers": [_row(token_sha256=None, token_env="T")]}, {"T": "short"}, "16"),
        ({"peers": [_row(token_sha256=None, token_env="1x")]}, {}, "variable name"),
        ({"peers": [_row(extra=1)]}, {}, "unknown field"),
        ({"peers": ["x"]}, {}, "must be an object"),
    ],
)
def test_every_peers_file_mistake_is_one_launch_error(tmp_path, doc, env, words):
    path = _write(tmp_path, doc)
    with pytest.raises(LaunchError) as err:
        _peers.load(path, {"hq"}, env=env)
    message = str(err.value)
    assert words in message and "\n" not in message
    assert message.startswith("--peers peers.json:")  # the file's name, never its directory
    assert A_TOKEN not in message


def test_a_missing_peers_file(tmp_path):
    with pytest.raises(LaunchError, match="cannot be read"):
        _peers.load(str(tmp_path / "none.json"), {"hq"})
