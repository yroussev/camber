"""The ``camber a2a`` HTTP server: :class:`A2AServer` answers one request (a pure function of the
method, path, headers and body), and a thin stdlib handler serves it.

Routes::

    GET  /.well-known/agent-card.json   the agent card (no token on a loopback bind)
    POST /a2a                           JSON-RPC 2.0, A2A 1.0 (the bearer token always)

Every request passes, in order: the ``Host`` allowlist (DNS rebinding) and the cross-site check
of :mod:`camber._access` (403), then the bearer token (401 without one, 403 for a wrong one):
the launch's one token, or one peer's of ``--peers`` (0.114), which reads only that peer's
facilities and tasks. The card on a loopback bind is the one exception to the token. A POST must
be ``application/json`` (415), give its length (411) and be at most :data:`BODY_LIMIT` bytes
(413, refused before it is read). A JSON-RPC request needs ``A2A-Version: 1.0`` (header or query
parameter); none means 0.3, which is ``VersionNotSupportedError``.

``SendStreamingMessage`` and ``SubscribeToTask`` (0.114) answer with a ``text/event-stream``:
each event's ``data`` is one JSON-RPC response whose result is a ``StreamResponse`` -- the task
first, then a ``statusUpdate`` when it starts working, and at the end its ``artifactUpdate`` (a
completed task) and its final ``statusUpdate``, after which the stream closes. A stream that
drops does not cancel its task; a refusal before the stream starts is a plain JSON-RPC error.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .. import _access
from .._grounding import error_info
from . import _peers
from . import _protocol as p
from ._tasks import Task, TaskStore

log = logging.getLogger("camber.a2a")

#: the largest request body, in bytes
BODY_LIMIT = 64 * 1024
#: how long a blocking ``SendMessage`` waits past the call's own time cap before it answers with
#: the task as it is (the peer then polls ``GetTask``)
BLOCK_GRACE_SECONDS = 30.0
#: ``ListTasks`` page sizes
DEFAULT_PAGE = 50
MAX_PAGE = 100
#: the most event streams open at once; beyond it a streaming request is refused (poll instead)
MAX_STREAMS = 32
#: an idle stream sends an SSE comment this often, so a dropped peer is noticed
KEEPALIVE_SECONDS = 15.0
#: how often an open stream looks at its task
STREAM_POLL_SECONDS = 0.25

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin",
}
#: the headers of an event stream
STREAM_HEADERS = {
    "Content-Type": "text/event-stream",
    **SECURITY_HEADERS,
    "X-Accel-Buffering": "no",
}

_METHODS_UNSUPPORTED = {
    "CreateTaskPushNotificationConfig": (
        p.PUSH_NOT_SUPPORTED,
        "push notifications are not supported",
    ),
    "GetTaskPushNotificationConfig": (p.PUSH_NOT_SUPPORTED, "push notifications are not supported"),
    "ListTaskPushNotificationConfigs": (
        p.PUSH_NOT_SUPPORTED,
        "push notifications are not supported",
    ),
    "DeleteTaskPushNotificationConfig": (
        p.PUSH_NOT_SUPPORTED,
        "push notifications are not supported",
    ),
}


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool))


def _error(id_: Any, code: int, message: str, data: Any = None) -> dict:
    err: dict = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": id_, "error": err}


class _DuplicateKey(ValueError):
    pass


def _no_duplicates(pairs: list) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise _DuplicateKey(k)
        out[k] = v
    return out


def _decode(body: bytes) -> Any:
    """The JSON of a request body: duplicate keys, NaN and infinities refused."""

    def no_constant(name):
        raise ValueError(f"{name} is not JSON")

    return json.loads(
        body.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=no_constant
    )


class A2AServer:
    """The A2A agent over a capability registry, under one call context.

    ``registry`` is :func:`camber.capabilities.default_registry` (or any registry of its shape),
    ``context`` the :class:`camber.capabilities.CallContext` every task runs under (store,
    allowlist, configs, trust floor), ``runner`` a :class:`camber.mcp.WorkerPool` or a
    :class:`~camber.a2a.LocalRunner`. ``token`` is the bearer token; ``bind_host`` and ``port``
    decide the Host allowlist and whether the card needs the token (any non-loopback bind).
    ``served`` are the facilities the extended card names (default: the allowlist).

    ``peers`` (0.114), in place of ``token``: the :class:`~camber.a2a._peers.Peer` tokens of
    ``--peers``, each reading only its own facilities (within the allowlist) and tasks.
    """

    def __init__(
        self,
        registry: Any,
        context: Any,
        runner: Any,
        *,
        token: str | None = None,
        peers: Any = None,
        bind_host: str = "127.0.0.1",
        port: int = 0,
        allowed_hosts=(),
        version: str | None = None,
        served: Any = None,
    ):
        if (token is None) == (peers is None):
            raise ValueError("give the access token or the peers, not both")
        if peers is None and (not token or len(str(token)) < _access.MIN_TOKEN_LEN):
            raise ValueError(
                f"the access token must be at least {_access.MIN_TOKEN_LEN} characters"
            )
        if peers is not None:
            peers = list(peers)
            names = [str(peer.name) for peer in peers]
            if not peers or "" in names or len(set(names)) != len(names):
                raise ValueError("the peers need distinct, non-empty names")
        if version is None:
            from .. import __version__ as version
        self.registry = registry
        self.context = context
        self.token = None if token is None else str(token)
        #: the accepted tokens: the one token's peer, or the ``--peers``
        self.peers: list = [_peers.single(str(token))] if peers is None else peers
        self.scoped = peers is not None
        self.version = str(version)
        self.bind_host = str(bind_host)
        self.loopback = _access.is_loopback(bind_host)
        self.hosts = _access.HostAllowlist(bind_host, int(port), allowed_hosts)
        self.served = sorted(served if served is not None else context.allowed_facilities)
        self.tasks = TaskStore(runner, self.version, notices=self._notices)
        self._stream_lock = threading.Lock()
        self.open_streams = 0
        for skill in p.SKILLS:
            registry.get(skill.capability)  # a registry without the capability: fail at start

    # ------------------------------------------------------------------ HTTP

    def handle(self, method: str, target: str, headers: dict, body: bytes = b"") -> tuple:
        """``(status, headers, body bytes)`` for one HTTP request (``headers``: any case)."""
        h = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        url = urlparse(target)
        query = parse_qs(url.query)
        path = url.path
        if not self.hosts.allows(h.get("host")):
            return self._http(403, {"error": "Host not allowed"})
        crossed = _access.cross_site_refusal(self.hosts, h, fetch_sites=_access.STRICT_FETCH_SITES)
        if crossed is not None:
            return self._http(403, {"error": f"cross-site request refused ({crossed[0]})"})
        card = path == p.CARD_PATH
        peer = None
        if not (card and self.loopback and method in ("GET", "HEAD")):
            peer, refused = self._auth(h)
            if refused is not None:
                return refused
        if card:
            if method not in ("GET", "HEAD"):
                return self._http(405, {"error": "the agent card is GET only"}, allow="GET")
            return self._http(200, self.card(h.get("host")), cache="no-cache")
        if path != p.RPC_PATH:
            return self._http(404, {"error": "not found"})
        if method != "POST":
            return self._http(405, {"error": "JSON-RPC requests are POSTs"}, allow="POST")
        ctype = h.get("content-type", "").split(";")[0].strip().lower()
        if ctype not in ("application/json", "application/a2a+json"):
            return self._http(415, {"error": "send application/json"})
        version = (h.get(p.VERSION_HEADER.lower()) or "").strip()
        if not version:
            version = ((query.get(p.VERSION_HEADER) or [""])[-1]).strip()
        reply = self.rpc(body, version or p.DEFAULT_VERSION, peer=peer)
        extra = {}
        wanted = [e.strip() for e in h.get(p.EXTENSIONS_HEADER.lower(), "").split(",")]
        if p.GROUNDED_FACTS_URI in wanted:
            extra[p.EXTENSIONS_HEADER] = p.GROUNDED_FACTS_URI
        if isinstance(reply, _Stream):
            return 200, {**STREAM_HEADERS, **extra}, reply
        return self._http(200, reply, extra=extra)

    def _auth(self, h: dict) -> tuple:
        """``(peer, None)`` for a valid bearer token, else ``(None, the refusal)``."""
        bearer = _access.bearer_token(h.get("authorization"))
        if bearer is None:
            return None, self._http(
                401, {"error": "this agent needs its bearer token"}, challenge=True
            )
        peer = _peers.match(self.peers, bearer)
        if peer is None:
            return None, self._http(403, {"error": "that token is not valid for this run"})
        return peer, None

    @staticmethod
    def _http(status: int, body: Any, *, allow=None, challenge=False, cache=None, extra=None):
        data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        hdrs = {"Content-Type": "application/json", **SECURITY_HEADERS}
        if cache:
            hdrs["Cache-Control"] = cache
        if allow:
            hdrs["Allow"] = allow
        if challenge:
            hdrs["WWW-Authenticate"] = 'Bearer realm="camber a2a"'
        hdrs.update(extra or {})
        return status, hdrs, data

    def facilities_of(self, peer: Any = None) -> list:
        """The facilities ``peer`` may read and is served (all served ones for ``None`` or the
        single token)."""
        own = getattr(peer, "facilities", None)
        return [f for f in self.served if own is None or f in own]

    def card(self, host: str | None = None, *, extended: bool = False, peer: Any = None) -> dict:
        """The agent card; its interface URL uses the request's (allowed) ``Host``. The extended
        card names the facilities of ``peer``."""
        if host:
            base = f"http://{host}"
        else:
            name = (
                "127.0.0.1"
                if _access.is_wildcard(self.bind_host)
                else _access.host_name(self.bind_host)
            )
            base = f"http://{name}:{self.hosts.port}"
        return p.agent_card(
            base + p.RPC_PATH, self.version, facilities=self.facilities_of(peer), extended=extended
        )

    # ------------------------------------------------------------------ JSON-RPC

    def rpc(self, body: bytes, version: str = p.PROTOCOL_VERSION, *, peer: Any = None) -> Any:
        """The JSON-RPC response to one request body, or for a streaming method the event
        stream (an iterator of bytes). ``peer``: who sent it (default: the single token's)."""
        if peer is None:
            if self.scoped:
                raise ValueError("a server with peers needs the peer of each request")
            peer = self.peers[0]
        try:
            msg = _decode(body)
        except (UnicodeDecodeError, ValueError):
            return _error(None, p.PARSE_ERROR, "Parse error")
        if not isinstance(msg, dict):
            return _error(None, p.INVALID_REQUEST, "Invalid Request: one JSON-RPC object, no batch")
        id_ = msg.get("id")
        if not _valid_id(id_):
            return _error(None, p.INVALID_REQUEST, "Invalid Request: id must be a string or number")
        method = msg.get("method")
        if msg.get("jsonrpc") != "2.0" or not isinstance(method, str):
            return _error(id_, p.INVALID_REQUEST, "Invalid Request")
        if version not in p.SUPPORTED_VERSIONS:
            shown = version if len(version) <= 16 and version.isprintable() else "?"
            return _error(
                id_,
                p.VERSION_NOT_SUPPORTED,
                f"A2A version {shown} is not supported; this agent speaks "
                + ", ".join(p.SUPPORTED_VERSIONS)
                + f" (send the {p.VERSION_HEADER} header)",
                [
                    p.error_detail(
                        p.REASONS[p.VERSION_NOT_SUPPORTED],
                        {"requested": shown, "supported": ",".join(p.SUPPORTED_VERSIONS)},
                    )
                ],
            )
        params = msg.get("params", {})
        if params is None:
            params = {}
        try:
            result = self._dispatch(method, params, peer, id_)
        except p.RpcError as e:
            return _error(id_, e.code, e.message, e.data)
        except Exception:  # noqa: BLE001 - a bug here must not end the server
            log.exception("internal error answering %s", method[:40])
            return _error(id_, p.INTERNAL_ERROR, "Internal error")
        if isinstance(result, _Stream):
            return result
        return {"jsonrpc": "2.0", "id": id_, "result": result}

    def _dispatch(self, method: str, params: Any, peer: Any, id_: Any) -> Any:
        if method in _METHODS_UNSUPPORTED:
            code, why = _METHODS_UNSUPPORTED[method]
            raise p.RpcError(code, why)
        streams: dict[str, Callable[[dict, Any, Any], _Stream]] = {
            "SendStreamingMessage": self._send_streaming,
            "SubscribeToTask": self._subscribe,
        }
        plain: dict[str, Callable[[dict, Any], dict]] = {
            "SendMessage": self._send,
            "GetTask": self._get_task,
            "CancelTask": self._cancel_task,
            "ListTasks": self._list_tasks,
            "GetExtendedAgentCard": self._extended_card,
        }
        if method not in streams and method not in plain:
            raise p.RpcError(p.METHOD_NOT_FOUND, "Method not found")
        if not isinstance(params, dict):
            raise p.RpcError(p.INVALID_PARAMS, "Invalid params: params must be an object")
        if method in streams:
            return streams[method](params, peer, id_)
        return plain[method](params, peer)

    def _extended_card(self, params: dict, peer: Any) -> dict:
        p._check_keys(params, frozenset({"tenant"}), "params")
        p.check_tenant(params)
        return self.card(extended=True, peer=peer)

    @staticmethod
    def _owner(peer: Any) -> str:
        return str(getattr(peer, "name", "") or "")

    def _begin(self, params: dict, peer: Any) -> tuple:
        """Check a ``SendMessage`` (or its streaming form) and start its task, or reject it:
        ``(the task, the request)``."""
        req = p.parse_send(params)
        owner = self._owner(peer)
        if req.task_id is not None:
            self.tasks.get(req.task_id, owner)  # TaskNotFoundError for an unknown one
            raise p.RpcError(
                p.UNSUPPORTED_OPERATION,
                "the tasks of this agent take no follow-up messages; send a new message "
                "without taskId",
            )
        cap = self.registry.get(req.skill.capability)
        ctx = self._context(peer)
        task = Task(req.skill, req.arguments, req.message, req.context_id or p.new_id(), owner)
        refused = self._precheck(cap, req.arguments, ctx)
        if refused is not None:
            self.tasks.reject(task, refused)
        else:
            self.tasks.start(task, ctx)
        return task, req

    def _wait_seconds(self) -> float:
        caps = getattr(self.context, "caps", None)
        return float(getattr(caps, "max_seconds", 120.0)) + BLOCK_GRACE_SECONDS

    def _send(self, params: dict, peer: Any) -> dict:
        task, req = self._begin(params, peer)
        if not req.return_immediately:
            task.done.wait(self._wait_seconds())
        return {"task": self.tasks.snapshot(task, history_length=req.history_length)}

    def _open_stream(self) -> None:
        with self._stream_lock:
            if self.open_streams >= MAX_STREAMS:
                raise p.RpcError(
                    p.UNSUPPORTED_OPERATION,
                    f"{MAX_STREAMS} streams are open already; use SendMessage with "
                    "returnImmediately, then poll GetTask",
                )
            self.open_streams += 1

    def _close_stream(self) -> None:
        with self._stream_lock:
            self.open_streams -= 1

    def _send_streaming(self, params: dict, peer: Any, id_: Any) -> _Stream:
        self._open_stream()
        try:
            task, req = self._begin(params, peer)
        except BaseException:
            self._close_stream()
            raise
        return _Stream(self, task, id_, req.history_length)

    def _subscribe(self, params: dict, peer: Any, id_: Any) -> _Stream:
        p._check_keys(params, frozenset({"tenant", "id"}), "params")
        p.check_tenant(params)
        task = self.tasks.get(params.get("id"), self._owner(peer))
        if self.tasks.snapshot(task)["status"]["state"] in p.TERMINAL_STATES:
            raise p.RpcError(
                p.UNSUPPORTED_OPERATION,
                "the task has finished: nothing more will be sent; GetTask returns it",
            )
        self._open_stream()
        return _Stream(self, task, id_, None)

    def _precheck(self, cap: Any, arguments: dict, context: Any = None) -> dict | None:
        """The input schema and the facility policy, before a worker is used: an error (the task
        is rejected, with the notices that apply, #343) or ``None``. Invalid input is
        ``invalid_params`` with the validator's ``errors``, as a ``camber mcp`` tool error; the
        policy check is repeated by the registry in the worker, which decides when this one
        cannot."""
        from ..capabilities._schema import validate

        context = self.context if context is None else context
        errors = validate(arguments, cap.input_schema)
        if errors:
            message = ("the skill input: " + "; ".join(errors[:3]))[:600]
            return error_info("invalid_params", message, {"errors": errors[:50]})
        try:
            from ..capabilities._policy import check_arguments

            check_arguments(context, arguments)
        except Exception as exc:  # noqa: BLE001 - only a refusal decides here
            code = getattr(exc, "code", None)
            if code in ("not_allowed", "refused_licence"):
                from ..capabilities._policy import known_roots, redact
                from ..capabilities._sanitize import one_line

                message = redact(one_line(str(getattr(exc, "message", ""))), *known_roots(context))
                return error_info(code, message, getattr(exc, "data", None))
        return None

    def _notices(self) -> list:
        """The notices a task refused or cancelled in this process carries (#343): those a call
        of the registry would carry however it ended (the facility registry's while it cannot be
        trusted); none for a registry of another shape."""
        try:
            from ..capabilities import _error_notices
            from ..capabilities._policy import known_roots
        except ImportError:
            return []
        return _error_notices(self.context, known_roots(self.context))

    def _context(self, peer: Any = None) -> Any:
        """The call context of a task of ``peer``: the launch's, labelled ``a2a`` (``a2a:<name>``
        for a peer of ``--peers``), its allowlist narrowed to the peer's facilities."""
        ctx = self.context
        if not (dataclasses.is_dataclass(ctx) and not isinstance(ctx, type)):
            return ctx
        name = self._owner(peer)
        own = getattr(peer, "facilities", None)
        changes: dict = {"caller": f"a2a:{name}" if name else "a2a"}
        if own is not None:
            launch = frozenset(getattr(ctx, "allowed_facilities", ()))
            changes["allowed_facilities"] = launch & frozenset(own)
        return dataclasses.replace(ctx, **changes)

    def _get_task(self, params: dict, peer: Any) -> dict:
        p._check_keys(params, frozenset({"tenant", "id", "historyLength"}), "params")
        p.check_tenant(params)
        task = self.tasks.get(params.get("id"), self._owner(peer))
        return self.tasks.snapshot(task, history_length=p.history_length(params))

    def _cancel_task(self, params: dict, peer: Any) -> dict:
        p._check_keys(params, frozenset({"tenant", "id", "metadata"}), "params")
        p.check_tenant(params)
        task = self.tasks.get(params.get("id"), self._owner(peer))
        self.tasks.cancel(task)
        return self.tasks.snapshot(task)

    def _list_tasks(self, params: dict, peer: Any) -> dict:
        keys = {
            "tenant",
            "contextId",
            "status",
            "pageSize",
            "pageToken",
            "historyLength",
            "statusTimestampAfter",
            "includeArtifacts",
        }
        p._check_keys(params, frozenset(keys), "params")
        p.check_tenant(params)
        size = params.get("pageSize")
        if size is None:
            size = DEFAULT_PAGE
        if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= MAX_PAGE:
            raise p.RpcError(p.INVALID_PARAMS, f"Invalid params: pageSize must be 1 to {MAX_PAGE}")
        token = params.get("pageToken") or ""
        if not isinstance(token, str) or (token and not token.isdigit()) or len(token) > 9:
            raise p.RpcError(
                p.INVALID_PARAMS, "Invalid params: pageToken is not one this agent gave"
            )
        start = int(token) if token else 0
        context_id = params.get("contextId")
        status = params.get("status")
        if status in (None, "", "TASK_STATE_UNSPECIFIED"):
            status = None
        elif status not in p.TASK_STATES:
            raise p.RpcError(p.INVALID_PARAMS, "Invalid params: status is not a task state")
        after = params.get("statusTimestampAfter")
        if after is not None:
            try:
                after = p.parse_time(after)
            except ValueError:
                raise p.RpcError(
                    p.INVALID_PARAMS, "Invalid params: statusTimestampAfter is no timestamp"
                ) from None
        with_artifacts = params.get("includeArtifacts", False)
        if not isinstance(with_artifacts, bool):
            raise p.RpcError(p.INVALID_PARAMS, "Invalid params: includeArtifacts: a boolean")
        hist = p.history_length(params)
        rows = []
        for task in reversed(self.tasks.all(self._owner(peer))):  # the newest first
            snap = self.tasks.snapshot(task, history_length=hist, artifacts=with_artifacts)
            if context_id not in (None, "") and snap["contextId"] != context_id:
                continue
            if status is not None and snap["status"]["state"] != status:
                continue
            if after is not None and p.parse_time(snap["status"]["timestamp"]) <= after:
                continue
            rows.append(snap)
        page = rows[start : start + size]
        nxt = start + size
        return {
            "tasks": page,
            "nextPageToken": str(nxt) if nxt < len(rows) else "",
            "pageSize": size,
            "totalSize": len(rows),
        }


# --------------------------------------------------------------------------- event streams


class _Stream:
    """The event stream of one task (``SendStreamingMessage`` / ``SubscribeToTask``): an
    iterator of SSE event bytes. The task first, a ``statusUpdate`` at each change of state, and
    at the end the artifact (a completed task) and the final status, then it stops. Closing it
    early (the peer went away) leaves the task running. Ends without a final event after the
    call's time cap plus :data:`BLOCK_GRACE_SECONDS` (the peer can subscribe again)."""

    def __init__(self, agent: A2AServer, task: Task, id_: Any, history_length: int | None):
        self.agent, self.task, self.id = agent, task, id_
        self.history_length = history_length
        self._events = self._run()
        self._closed = False

    def __iter__(self):
        return self

    def __next__(self) -> bytes:
        return next(self._events)

    def close(self) -> None:
        """End the stream; its slot is freed even if no event was sent (a generator closed before
        it starts runs no ``finally``)."""
        self._events.close()
        self._release()

    def _release(self) -> None:
        if not self._closed:
            self._closed = True
            self.agent._close_stream()

    def _event(self, result: dict) -> bytes:
        msg = {"jsonrpc": "2.0", "id": self.id, "result": result}
        return b"data: " + json.dumps(msg, ensure_ascii=False, allow_nan=False).encode() + b"\n\n"

    def _status(self, snap: dict) -> bytes:
        update = {
            "taskId": snap["id"],
            "contextId": snap["contextId"],
            "status": snap["status"],
            "metadata": snap.get("metadata", {}),
        }
        return self._event({"statusUpdate": update})

    def _run(self):
        agent, task = self.agent, self.task
        try:
            snap = agent.tasks.snapshot(task, history_length=self.history_length)
            yield self._event({"task": snap})
            state = snap["status"]["state"]
            if state in p.TERMINAL_STATES:
                return
            end = time.monotonic() + agent._wait_seconds()
            beat = time.monotonic()
            while True:
                task.done.wait(STREAM_POLL_SECONDS)
                snap = agent.tasks.snapshot(task, history_length=0)
                now_state = snap["status"]["state"]
                if now_state in p.TERMINAL_STATES:
                    for art in snap.get("artifacts", []):
                        update = {
                            "taskId": snap["id"],
                            "contextId": snap["contextId"],
                            "artifact": art,
                            "lastChunk": True,
                        }
                        yield self._event({"artifactUpdate": update})
                    yield self._status(snap)
                    return
                if now_state != state:
                    state = now_state
                    beat = time.monotonic()
                    yield self._status(snap)
                elif time.monotonic() - beat >= KEEPALIVE_SECONDS:
                    beat = time.monotonic()
                    yield b": keep-alive\n\n"
                if time.monotonic() > end:
                    log.info("task %s: its stream ended at the time cap", task.id)
                    return
        finally:
            self._release()


# --------------------------------------------------------------------------- the stdlib server


class A2AHandler(BaseHTTPRequestHandler):
    """Hands each request to ``server.agent`` (:class:`A2AServer`)."""

    server_version = "camber-a2a"
    sys_version = ""

    def _handle(self, method: str) -> None:
        agent: A2AServer = self.server.agent  # type: ignore[attr-defined]
        body = b""
        t0 = time.monotonic()
        if method == "POST":
            refused = self._body_problem()
            if refused is not None:
                status, payload = refused
                code, hdrs, data = agent._http(status, {"error": payload})
                self._send(code, hdrs, data, method)
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
        try:
            status, hdrs, data = agent.handle(method, self.path, dict(self.headers.items()), body)
        except Exception:  # noqa: BLE001 - last resort; handle answers its own errors
            log.exception("internal error answering a request")
            status, hdrs, data = agent._http(500, {"error": "internal error"})
        if isinstance(data, _Stream):
            self._stream(status, hdrs, data)
            return
        self._send(status, hdrs, data, method)
        if status >= 400:
            log.info("%s refused with %d in %.2fs", method, status, time.monotonic() - t0)

    def _body_problem(self):
        if self.headers.get("Transfer-Encoding"):
            return 411, "send Content-Length, not a chunked body"
        raw = self.headers.get("Content-Length")
        if raw is None or not raw.strip().isdigit():
            return 411, "send Content-Length"
        if int(raw) > BODY_LIMIT:
            self.close_connection = True
            return 413, f"the body is over {BODY_LIMIT} bytes"
        return None

    def _stream(self, status: int, hdrs: dict, events: _Stream) -> None:
        """Write an event stream until it ends or the peer goes away (its task keeps running);
        the connection closes after it."""
        self.close_connection = True
        try:
            self.send_response(status)
            for k, v in hdrs.items():
                self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            for chunk in events:
                self.wfile.write(chunk)
                self.wfile.flush()
        except OSError:  # the peer went away: only the stream ends
            log.info("task %s: its stream was closed by the peer", events.task.id)
        finally:
            events.close()

    def _send(self, status: int, hdrs: dict, data: bytes, method: str) -> None:
        self.send_response(status)
        for k, v in hdrs.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if method != "HEAD":
            self.wfile.write(data)

    def do_GET(self):  # noqa: N802 (stdlib naming)
        self._handle("GET")

    def do_HEAD(self):  # noqa: N802
        self._handle("HEAD")

    def do_POST(self):  # noqa: N802
        self._handle("POST")

    def do_PUT(self):  # noqa: N802
        self._handle("PUT")

    def do_DELETE(self):  # noqa: N802
        self._handle("DELETE")

    def do_PATCH(self):  # noqa: N802
        self._handle("PATCH")

    def do_OPTIONS(self):  # noqa: N802
        self._handle("OPTIONS")

    def log_message(self, *args):  # requests are logged by the agent, not to stderr raw
        pass


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _Server6(_Server):
    import socket as _socket

    address_family = _socket.AF_INET6


def make_server(host: str, port: int, build_agent) -> ThreadingHTTPServer:
    """Bind ``host:port`` (``port`` 0: any free one) and attach the agent ``build_agent(port)``
    returns (it needs the bound port for its Host allowlist). Not started: call
    ``serve_forever()``."""
    cls = _Server6 if ":" in str(host) else _Server
    bind = str(host)[1:-1] if str(host).startswith("[") else str(host)
    httpd = cls((bind, int(port)), A2AHandler)
    try:
        httpd.agent = build_agent(httpd.server_address[1])  # type: ignore[attr-defined]
    except BaseException:
        httpd.server_close()
        raise
    return httpd
