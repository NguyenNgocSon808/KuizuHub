"""Both C transports and the Python worker on a real TCP connection."""
from __future__ import annotations

import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from client.app.services.network_client import NetworkClient


def test_c_client_to_c_gateway_to_python_backend() -> None:
    server_dir = Path(__file__).resolve().parents[2] / "server"
    binary = server_dir / "build" / ("kuizuhub-server.exe" if os.name == "nt" else "kuizuhub-server")
    assert binary.exists(), "Build the C gateway and client library with make first"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory() as temporary:
        env = dict(os.environ, KUIZUHUB_DB_PATH=str(Path(temporary) / "integration.db"))
        server = subprocess.Popen([str(binary), str(port)], cwd=server_dir, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 5
            with NetworkClient("127.0.0.1", port, timeout=1) as client:
                while True:
                    try:
                        assert client.ping(request_id="ping-c")["data"] == {"message": "pong"}
                        break
                    except Exception:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.05)
                registration = client.request("REGISTER", {"username": "c_transport_user", "password": "password123"}, request_id="reg-c")
                assert registration["type"] == "OK"
                login = client.request("LOGIN", {"username": "c_transport_user", "password": "password123"}, request_id="login-c")
                assert login["type"] == "OK"
                rooms = client.request("LIST_ROOMS", token=login["data"]["token"], request_id="rooms-c")
                assert rooms["type"] == "OK" and rooms["request_id"] == "rooms-c"
        finally:
            server.terminate()
            server.wait(timeout=5)
            if server.stderr:
                server.stderr.close()
            if os.name == "nt":
                time.sleep(0.2)  # Let the child worker release its SQLite file.
