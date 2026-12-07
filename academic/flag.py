# -*- coding: utf-8 -*-
"""Whether the production engine answers this request, read from the store, one request at a time.

The switch lives in the store (`config/engine.json`), not in an environment variable: the owner changes a file, the
next request sees it, and nothing has to be restarted or redeployed. Every failure - the file is missing, unreadable,
not JSON, or the value is not a real boolean - leaves the engine OFF. A switch that cannot be read is not a switch
that is on, and the reader never learns about it as an exception: one line goes to the log and the old path runs.
"""
import io
import json
import logging
import os

_log = logging.getLogger(__name__)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_REL = os.path.join("config", "engine.json")
KEY = "production_engine"
_said = set()          # one log line per reason, however many requests hit the same broken file


def config_path():
    return os.path.join(ROOT, CONFIG_REL)


def _say(reason, path):
    if reason in _said:
        return
    _said.add(reason)
    _log.warning("engine flag: %s (%s); the engine stays off", reason, path)


def _read(path=None):
    """The stored switch as a boolean, or False for every reason it cannot be read."""
    path = path or config_path()
    try:
        with io.open(path, encoding="utf-8") as f:
            raw = f.read()
    except FileNotFoundError:
        _say("the file is missing", path)
        return False
    except OSError as ex:
        _say("the file cannot be read (%s)" % type(ex).__name__, path)
        return False
    except UnicodeError:
        _say("the file is not UTF-8 text", path)
        return False
    try:
        data = json.loads(raw)
    except ValueError:
        _say("the file is not valid JSON", path)
        return False
    if not isinstance(data, dict):
        _say("the file is not a JSON object", path)
        return False
    node = data.get(KEY)
    if not isinstance(node, dict):
        _say("%s is missing or not an object" % KEY, path)
        return False
    val = node.get("enabled")
    if not isinstance(val, bool):
        _say("%s.enabled is not a boolean" % KEY, path)
        return False
    return val


def engine_enabled(scope=None, path=None):
    """The switch for one request. `scope` is that request's own dict: the file is read once per request, never held
    across requests, so a change in the store is in force on the next request without a restart."""
    if isinstance(scope, dict) and KEY in scope:
        return bool(scope[KEY])
    val = _read(path)
    if isinstance(scope, dict):
        scope[KEY] = val
    return val


def pick(build, build_with_engine, scope=None, path=None):
    """The function a job calls: the engine's when the store says it is on, the old one otherwise. Same signature, same
    returned shape on both, so the caller never branches again after this line."""
    return build_with_engine if engine_enabled(scope, path) else build
