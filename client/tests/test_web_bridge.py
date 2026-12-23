import contextlib
import json
import os
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

pytestmark = pytest.mark.skip(reason="Web prototype is not part of the desktop build")


def test_web_http_bridge_login_and_rooms():
    root = Path(__file__).resolve().parents[2]
    suffix = ".exe" if os.name == "nt" else ""
    with socket.socket() as first, socket.socket() as second:
        first.bind(("127.0.0.1", 0))
        second.bind(("127.0.0.1", 0))
        tcp_port, web_port = first.getsockname()[1], second.getsockname()[1]
    base = f"http://127.0.0.1:{web_port}"
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, KUIZUHUB_DB_PATH=str(Path(tmp) / "web.db"))
        subprocess.run([os.sys.executable, str(root / "scripts" / "seed_db.py"), "--db", env["KUIZUHUB_DB_PATH"]], check=True, capture_output=True)
        server = subprocess.Popen([str(root / "server" / "build" / ("kuizuhub-server" + suffix)), str(tcp_port)], cwd=root / "server", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        web = subprocess.Popen([str(root / "server" / "build" / ("kuizuhub-web" + suffix)), str(web_port), str(tcp_port)], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 8
            while True:
                try:
                    with urllib.request.urlopen(base + "/", timeout=1) as response:
                        assert b"KuizuHub" in response.read()
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(.05)

            def rpc(kind, payload, token=None):
                data = {"type": kind, "request_id": kind, "payload": payload}
                if token:
                    data["token"] = token
                req = urllib.request.Request(base + "/api", data=json.dumps(data).encode(),
                    headers={"Origin": base, "Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=5) as response:
                    return json.load(response)
            assert rpc("REGISTER", {"username": "web_test", "password": "Password123"})["type"] == "OK"
            login = rpc("LOGIN", {"username": "web_test", "password": "Password123"})
            assert login["type"] == "OK"
            student_token = login["data"]["token"]
            assert rpc("REGISTER", {"username": "web_host", "password": "Password123", "role": "HOST"})["type"] == "OK"
            host_token = rpc("LOGIN", {"username": "web_host", "password": "Password123"})["data"]["token"]
            created = rpc("CREATE_ROOM", {"name": "web room", "duration_seconds": 60,
                "rules": [{"topic": "TCP Socket", "difficulty": "easy", "quantity": 1}]}, host_token)
            assert created["type"] == "OK"
            room_id = created["data"]["room_id"]
            assert rpc("JOIN_ROOM", {"room_id": room_id}, student_token)["type"] == "OK"
            assert rpc("START_ROOM", {"room_id": room_id}, host_token)["type"] == "OK"
            exam = rpc("GET_EXAM", {"room_id": room_id}, student_token)["data"]
            question = exam["questions"][0]
            assert rpc("SAVE_ANSWER", {"room_id": room_id, "question_id": question["id"], "option_id": question["options"][0]["id"]}, student_token)["type"] == "OK"
            assert rpc("SUBMIT_EXAM", {"room_id": room_id}, student_token)["type"] == "OK"
            assert rpc("END_ROOM", {"room_id": room_id}, host_token)["type"] == "OK"
            assert rpc("GET_ROOM_RESULTS", {"room_id": room_id}, student_token)["type"] == "OK"
            with pytest.raises(urllib.error.HTTPError) as error:
                req = urllib.request.Request(base + "/api", data=b"{}", headers={"Origin": "http://evil.example"})
                urllib.request.urlopen(req, timeout=5)
            assert error.value.code == 403
        finally:
            for process in (web, server):
                process.terminate()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=5)
            if os.name == "nt":
                time.sleep(.3)
