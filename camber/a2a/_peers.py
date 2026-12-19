"""Per-peer bearer tokens and facility scopes for ``camber a2a`` (0.114, #280 phase 2).

Without ``--peers`` there is one bearer token (``$CAMBER_A2A_TOKEN`` or a generated one) and it
reads the whole launch allowlist. With ``--peers FILE`` there is one token per peer and no other:
each peer reads only its own facilities (a subset of the launch allowlist, never wider), sees only
its own tasks, and its extended card names only its facilities. The file holds no secret when it
gives each token as its SHA-256::

    {"peers": [
      {"name": "planner", "token_sha256": "<64 hex digits>", "allow": ["hq"]},
      {"name": "auditor", "token_env": "AUDITOR_A2A_TOKEN", "allow": ["hq", "annex"]}
    ]}

A token is matched in constant time against every peer (no early exit), by its SHA-256.
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import os
import re
from typing import Any

from .. import _access
from ..mcp._launch import LaunchError

#: a peer's name: lower-case letters, digits, ``-`` and ``_``, 1 to 40 of them
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
#: the most peers one file may name
MAX_PEERS = 64
_PEER_KEYS = frozenset({"name", "token_sha256", "token_env", "allow"})


def token_digest(token: str) -> bytes:
    """The SHA-256 of a token (its UTF-8 bytes)."""
    return hashlib.sha256(str(token).encode("utf-8")).digest()


@dataclasses.dataclass(frozen=True)
class Peer:
    """One accepted bearer token. ``facilities`` ``None``: the whole launch allowlist (the
    single-token launch); else the facilities this peer may read. ``name`` ``""``: the single
    token's (tasks are then not scoped)."""

    name: str
    digest: bytes = dataclasses.field(repr=False)
    facilities: frozenset | None = None


def single(token: str) -> Peer:
    """The one peer of a launch without ``--peers``."""
    return Peer(name="", digest=token_digest(token), facilities=None)


def match(peers: Any, bearer: str | None) -> Peer | None:
    """The peer whose token ``bearer`` is, else ``None``; every peer is compared, in constant
    time."""
    if not bearer:
        return None
    given = token_digest(bearer)
    found = None
    for peer in peers:
        if hmac.compare_digest(given, peer.digest) and found is None:
            found = peer
    return found


def _fail(path: str, why: str) -> LaunchError:
    return LaunchError(f"--peers {os.path.basename(str(path))}: {why}")


def load(path: str, allowed: Any, env: Any = None) -> list[Peer]:
    """The peers of a ``--peers`` file, checked against the launch allowlist ``allowed``;
    :class:`~camber.mcp._launch.LaunchError` (one line) for any mistake."""
    env = os.environ if env is None else env
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except OSError as exc:
        raise _fail(path, f"cannot be read ({exc.strerror or exc})") from None
    except ValueError as exc:
        raise _fail(path, f"is not JSON ({str(exc).splitlines()[0][:80]})") from None
    if not isinstance(doc, dict) or set(doc) != {"peers"} or not isinstance(doc["peers"], list):
        raise _fail(path, 'must be one object {"peers": [...]}')
    rows = doc["peers"]
    if not rows:
        raise _fail(path, "names no peer")
    if len(rows) > MAX_PEERS:
        raise _fail(path, f"names more than {MAX_PEERS} peers")
    allowed = frozenset(allowed)
    peers: list[Peer] = []
    names: set = set()
    digests: set = set()
    for i, row in enumerate(rows):
        where = f"peer {i + 1}"
        if not isinstance(row, dict):
            raise _fail(path, f"{where} must be an object")
        extra = sorted(str(k) for k in row if k not in _PEER_KEYS)
        if extra:
            raise _fail(path, f"{where} has unknown field(s) {', '.join(extra[:3])}")
        name = row.get("name")
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise _fail(path, f"{where}: name must be 1-40 of a-z, 0-9, - and _")
        where = f"peer {name!r}"
        if name in names:
            raise _fail(path, f"{where} is named twice")
        names.add(name)
        digest = _digest_of(path, where, row, env)
        if digest in digests:
            raise _fail(path, f"{where} has the token of another peer")
        digests.add(digest)
        allow = row.get("allow")
        if (
            not isinstance(allow, list)
            or not allow
            or not all(isinstance(f, str) and f for f in allow)
        ):
            raise _fail(path, f"{where}: allow must be a non-empty list of facility ids")
        wider = sorted(set(allow) - allowed)
        if wider:
            raise _fail(
                path,
                f"{where} allows {', '.join(wider[:3])}, outside the launch allowlist (--allow)",
            )
        peers.append(Peer(name=name, digest=digest, facilities=frozenset(allow)))
    return peers


def _digest_of(path: str, where: str, row: dict, env: Any) -> bytes:
    has_hash, has_env = "token_sha256" in row, "token_env" in row
    if has_hash == has_env:
        raise _fail(path, f"{where}: give exactly one of token_sha256 and token_env")
    if has_hash:
        value = row["token_sha256"]
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
            raise _fail(path, f"{where}: token_sha256 must be 64 hex digits")
        return bytes.fromhex(value)
    var = row["token_env"]
    if not isinstance(var, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", var):
        raise _fail(path, f"{where}: token_env must be an environment variable name")
    token = env.get(var)
    if not token:
        raise _fail(path, f"{where}: {var} is not set")
    if len(token) < _access.MIN_TOKEN_LEN or not token.isprintable() or " " in token:
        raise _fail(
            path,
            f"{where}: {var} must be at least {_access.MIN_TOKEN_LEN} printable characters "
            "with no space",
        )
    return token_digest(token)
