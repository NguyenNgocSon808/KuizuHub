"""Length-prefixed stdin/stdout IPC endpoint for the C gateway."""
from __future__ import annotations

import json
import hashlib
import queue
import os
import struct
import sys
import threading
import time
from pathlib import Path

from .app import Application
from .common import SERVER
from .database import init_db

MAX_IPC = 8 * 1024 * 1024 + 65536


def read_exact(stream, count):
    chunks = bytearray()
    while len(chunks) < count:
        piece = stream.read(count - len(chunks))
        if not piece:
            return None
        chunks.extend(piece)
    return bytes(chunks)


def main():
    if os.name == "nt" and os.environ.get("KUIZUHUB_GATEWAY_PID"):
        import ctypes
        parent_pid = int(os.environ["KUIZUHUB_GATEWAY_PID"])
        kernel = ctypes.windll.kernel32
        parent = kernel.OpenProcess(0x00100000, False, parent_pid)
        if parent:
            def watch_parent():
                kernel.WaitForSingleObject(parent, 0xFFFFFFFF)
                os._exit(0)
            threading.Thread(target=watch_parent, daemon=True).start()
    db_path = Path(os.environ.get("KUIZUHUB_DB_PATH") or SERVER / "data" / "exam.db").resolve()
    initial = init_db(db_path)
    initial.close()
    failures = {}
    events = queue.SimpleQueue()
    connections = {}
    # A separate connection lets the expiry loop run while the gateway waits
    # for the next request, without depending on a connected client.
    def expiry_loop():
        while True:
            timer_app = None
            try:
                timer_app = Application(init_db(db_path), events.put)
                timer_app.expire()
            except Exception as error:
                print(f"expiry error: {error}", file=sys.stderr)
            finally:
                if timer_app is not None:
                    timer_app.db.close()
            time.sleep(1)
    threading.Thread(target=expiry_loop, daemon=True).start()
    source, target = sys.stdin.buffer, sys.stdout.buffer
    while True:
        header = read_exact(source, 4)
        if header is None:
            break
        size = struct.unpack(">I", header)[0]
        if size > MAX_IPC:
            break
        body = read_exact(source, size)
        if body is None:
            break
        try:
            incoming = json.loads(body)
            request = incoming.get("request")
            peer_ip = incoming.get("peer_ip", "")
            connection_id = incoming.get("connection_id", 0)
            internal = incoming.get("internal", False)
            app = Application(init_db(db_path), events.put)
            app.failures = failures
            try:
                if internal and isinstance(request, dict) and request.get("type") == "__CONNECTION_CLOSED":
                    connections.pop(connection_id, None)
                    app.log(None, "CONNECTION_CLOSED", "connection", peer_ip)
                    response = {"type": "OK", "request_id": None, "data": {}}
                elif internal and isinstance(request, dict) and request.get("type") == "__POLL_EVENTS":
                    response = {"type": "OK", "request_id": None, "data": {}}
                else:
                    token = request.get("token") if isinstance(request, dict) else None
                    if isinstance(request, dict) and request.get("type") == "LOGIN":
                        connections.pop(connection_id, None)
                    if isinstance(token, str):
                        digest = hashlib.sha256(token.encode()).hexdigest()
                        session = app.one("SELECT user_id FROM sessions WHERE token_hash=? AND revoked_at IS NULL AND expires_at>datetime('now')", (digest,))
                        if session:
                            connections[connection_id] = (session[0], digest)
                        else:
                            connections.pop(connection_id, None)
                    response = app.handle_request(request, peer_ip)
                    if response.get("type") == "OK" and request.get("type") == "LOGIN":
                        data = response["data"]
                        connections[connection_id] = (data["user"]["id"], hashlib.sha256(data["token"].encode()).hexdigest())
                    elif response.get("type") == "OK" and request.get("type") == "LOGOUT":
                        connections.pop(connection_id, None)
                pending = []
                while internal and request.get("type") == "__POLL_EVENTS" and not events.empty():
                    item = events.get_nowait()
                    message = json.dumps(item["event"], ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
                    for cid, (uid, digest) in list(connections.items()):
                        if uid in item["recipients"] and app.one("SELECT 1 FROM sessions WHERE token_hash=? AND revoked_at IS NULL AND expires_at>datetime('now')", (digest,)):
                            pending.append((cid, message))
            finally:
                app.db.close()
        except (UnicodeDecodeError, ValueError, TypeError, AttributeError) as error:
            print(f"IPC error: {type(error).__name__}", file=sys.stderr)
            response = {"type": "ERROR", "request_id": None, "error": {"code": "BAD_REQUEST", "message": "Invalid request JSON"}}
            pending = []
        encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) + 1 > 8 * 1024 * 1024:
            encoded = json.dumps({"type": "ERROR", "request_id": response.get("request_id"), "error": {"code": "INTERNAL_ERROR", "message": "Response exceeds 8 MiB"}}).encode()
        packet = bytearray(struct.pack(">I", len(encoded)) + encoded)
        for cid, message in pending:
            packet.extend(struct.pack(">II", cid, len(message)))
            packet.extend(message)
        target.write(struct.pack(">I", len(packet)) + packet)
        target.flush()


if __name__ == "__main__":
    main()
