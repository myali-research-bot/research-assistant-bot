# -*- coding: utf-8 -*-
"""Whether the production engine answers this request, read from the PRIVATE store, one request at a time.

The switch is a file in the private store (`config/engine.json` in the store repository, read with store.get, the same
way every other durable fact is read). It is never read from this repository: this repository is public, and a chat id
in it would be published. `config/engine.json` here is the closed default and nothing else.

Every failure - the store is not configured, the file is missing, unreadable, not JSON, the value is not a real
boolean, the chat list is not a list of numbers - leaves the engine OFF. A switch that cannot be read is not a switch
that is on, and the reader never learns about it as an exception: one line goes to the log and the old path runs.

Turning the engine on is writing that file in the store: no commit, no deploy, no restart.
"""
import logging
import os

_log = logging.getLogger(__name__)
STORE_PATH = "config/engine.json"      # the path inside the private store
KEY = "production_engine"
_said = set()          # one log line per reason, however many requests hit the same broken file
_BLOCK = "_engine_block"


def _say(reason, path):
    if reason in _said:
        return
    _said.add(reason)
    _log.warning("engine flag: %s (%s); the engine stays off", reason, path)


def _numbers(value):
    """A chat list as the ids it names, or None when it is not a list of ids. A boolean is not an id, and neither is a
    string that happens to look like one: a list the reader cannot trust closes the engine instead of opening it."""
    if not isinstance(value, list):
        return None
    out = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, int):
            return None
        out.append(v)
    return out


def _store_get(path):
    """The stored document, or None. The private store is the only place the switch is read from."""
    try:
        import store
    except Exception:
        _say("the store module cannot be imported", path)
        return None
    if not getattr(store, "ON", False):
        _say("the private store is not configured", path)
        return None
    try:
        return store.get(path)
    except Exception as ex:
        _say("the store read failed (%s)" % type(ex).__name__, path)
        return None


def _read_block(path=None, reader=None):
    """The stored engine block, or None for every reason it cannot be trusted."""
    path = path or STORE_PATH
    getter = reader or _store_get
    try:
        data = getter(path)
    except Exception as ex:
        _say("the store read raised (%s)" % type(ex).__name__, path)
        return None
    if data is None:
        _say("the store has no engine block at this path", path)
        return None
    if not isinstance(data, dict):
        _say("the stored block is not a JSON object", path)
        return None
    node = data.get(KEY)
    if not isinstance(node, dict):
        _say("%s is missing or not an object" % KEY, path)
        return None
    if not isinstance(node.get("enabled"), bool):
        _say("%s.enabled is not a boolean" % KEY, path)
        return None
    if "chats" in node:
        chats = _numbers(node.get("chats"))
        if chats is None:
            _say("%s.chats is not a list of chat ids" % KEY, path)
            return None
    else:
        chats = []
    return {"enabled": node["enabled"], "chats": chats}


def block(scope=None, path=None, reader=None):
    """The engine's block for one request: read once and held in that request's own dict, never across requests."""
    if isinstance(scope, dict) and _BLOCK in scope:
        return scope[_BLOCK]
    b = _read_block(path, reader)
    if isinstance(scope, dict):
        scope[_BLOCK] = b
    return b


def engine_enabled(scope=None, path=None, reader=None):
    """The switch itself, for a caller that has no chat to decide about. Off for every unreadable store."""
    b = block(scope, path, reader)
    return bool(b and b.get("enabled"))


def enabled_for(cid, scope=None, path=None, reader=None):
    """Whether this chat may be answered by the engine.

    Off wins over the list: a stored false closes it for every chat, whatever the list says. A stored true with an
    empty (or absent) list opens it to all; a list opens it to the chats it names and no others.
    """
    b = block(scope, path, reader)
    if not b or not b.get("enabled"):
        return False
    chats = b.get("chats") or []
    if not chats:
        return True
    try:
        return int(cid) in chats
    except (TypeError, ValueError):
        return False


def pick(build, build_with_engine, cid=None, scope=None, path=None, reader=None):
    """The function a job calls: the engine's when the store says this chat may use it, the old one otherwise. Same
    signature, same returned shape on both, so the caller never branches again after this line."""
    return build_with_engine if enabled_for(cid, scope, path, reader) else build
