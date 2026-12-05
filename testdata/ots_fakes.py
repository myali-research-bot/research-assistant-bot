"""A fake OpenTimestamps calendar and fake block explorers, all on 127.0.0.1, for the anchor tests.

Nothing here talks to the network: the calendar speaks the real protocol (`POST /digest`, `GET /timestamp/<hex>`) and
returns real serialized OpenTimestamps proofs built with the real library, and the explorers speak the real Esplora
paths (`/api/block-height/<h>`, `/api/block/<hash>/header`) and serve a block header that is actually mined so its own
proof of work holds. That way the code under test does its real work; only the other end is local.
"""
import hashlib
import json
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from opentimestamps.core.timestamp import Timestamp
from opentimestamps.core.op import OpAppend, OpSHA256
from opentimestamps.core.notary import BitcoinBlockHeaderAttestation, PendingAttestation
from opentimestamps.core.serialize import BytesSerializationContext


def sha256d(b):
    return hashlib.sha256(hashlib.sha256(b).digest()).digest()


def target_of(bits):
    exp = bits >> 24
    mant = bits & 0xffffff
    return mant * (1 << (8 * (exp - 3))) if exp > 3 else mant >> (8 * (3 - exp))


def mine(merkle_root, bits=0x207fffff, ntime=None, nonce_seed=0):
    """An 80 byte header that commits to merkle_root and satisfies its own target. bits=0x207fffff is trivially easy."""
    ntime = int(ntime if ntime is not None else time.time())
    head = struct.pack("<I", 1) + b"\x00" * 32 + merkle_root + struct.pack("<I", ntime) + struct.pack("<I", bits)
    n = nonce_seed
    while True:
        raw = head + struct.pack("<I", n)
        if int.from_bytes(sha256d(raw), "little") < target_of(bits):
            return raw
        n += 1


def proof_path(digest, rounds=2):
    """The commitment chain a calendar builds for a digest: (root Timestamp, the leaf node it attests)."""
    root = Timestamp(digest)
    node = root
    for i in range(rounds):
        node = node.ops.add(OpAppend(bytes([0x11 + i]) * 8))
        node = node.ops.add(OpSHA256())
    return root, node


def _serve(handler_cls):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t


class FakeCalendar(object):
    """mode: ok | fail (every request 500). upgrade: None until the test decides the proof is confirmed."""

    def __init__(self):
        self.mode = "ok"
        self.leafs = {}          # commitment hex -> (root Timestamp, leaf node)
        self.upgrade = None      # (height, header raw) once the "block" exists
        self.hits = {"digest": 0, "timestamp": 0}
        self.digests = []        # what the calendar was actually told: opaque digests only
        cal = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body=b""):
                self.send_response(code)
                self.send_header("Content-Type", "application/vnd.opentimestamps.v1")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n)
                if cal.mode == "fail":
                    return self._send(500, b"calendar down")
                if not self.path.endswith("/digest") or len(body) != 32:
                    return self._send(400, b"bad request")
                cal.hits["digest"] += 1
                cal.digests.append(body)
                root, leaf = proof_path(body)
                leaf.attestations.add(PendingAttestation(cal.url))
                cal.leafs[leaf.msg.hex()] = (root, leaf)
                ctx = BytesSerializationContext()
                root.serialize(ctx)
                self._send(200, ctx.getbytes())

            def do_GET(self):
                if cal.mode == "fail":
                    return self._send(500, b"calendar down")
                if "/timestamp/" not in self.path:
                    return self._send(404, b"no")
                commitment = self.path.rsplit("/", 1)[-1]
                cal.hits["timestamp"] += 1
                ent = cal.leafs.get(commitment)
                if not ent or cal.upgrade is None:
                    return self._send(404, b"pending")
                height, _raw = cal.upgrade
                # a calendar answers about the commitment itself: the reply's root IS that node, not the file digest
                node = Timestamp(bytes.fromhex(commitment))
                node.attestations.add(BitcoinBlockHeaderAttestation(height))
                ctx = BytesSerializationContext()
                node.serialize(ctx)
                self._send(200, ctx.getbytes())

        self.httpd, self.thread = _serve(H)

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def commitment(self):
        return list(self.leafs)[-1] if self.leafs else None

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class FakeExplorer(object):
    """mode: ok | disagree (serves a different valid header) | badpow (serves a header that fails its own target)
    | down (500)."""

    def __init__(self, name="e"):
        self.name = name
        self.mode = "ok"
        self.blocks = {}         # height -> raw header
        self.hits = 0
        exp = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body=b""):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_GET(self):
                exp.hits += 1
                if exp.mode == "down":
                    return self._send(500, b"down")
                if self.path.startswith("/api/block-height/"):
                    try:
                        h = int(self.path.rsplit("/", 1)[-1])
                    except ValueError:
                        return self._send(400, b"bad")
                    raw = exp.blocks.get(h)
                    if raw is None:
                        return self._send(404, b"no block")
                    if exp.mode == "disagree":
                        raw = mine(b"\x22" * 32, ntime=0)
                    if exp.mode == "badpow":
                        # a header with real difficulty and no mining: its hash is far above its own target
                        raw = (struct.pack("<I", 1) + b"\x00" * 32 + b"\x33" * 32
                               + struct.pack("<I", 0) + struct.pack("<I", 0x1d00ffff) + struct.pack("<I", 0))
                    exp._served = raw
                    return self._send(200, sha256d(raw)[::-1].hex().encode())
                if self.path.startswith("/api/block/") and self.path.endswith("/header"):
                    raw = getattr(exp, "_served", None)
                    if raw is None:
                        return self._send(404, b"no header")
                    return self._send(200, raw.hex().encode())
                return self._send(404, b"no")

        self.httpd, self.thread = _serve(H)

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
