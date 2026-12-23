from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading

from client.app.services.network_client import NetworkClient


def _read_line(connection: socket.socket) -> dict[str, object]:
    received = bytearray()
    while b"\n" not in received:
        chunk = connection.recv(4096)
        if not chunk:
            raise AssertionError("Peer closed before newline")
        received.extend(chunk)
    return json.loads(received.split(b"\n", 1)[0].decode("utf-8"))


def test_network_client_auto_reconnects_after_idle_drop() -> None:
    accepted: list[int] = []
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(2)
    host, port = listener.getsockname()

    def server() -> None:
        try:
            # First connection answers PING then immediately closes (simulates server idle timeout)
            conn1, _ = listener.accept()
            accepted.append(1)
            with conn1:
                req1 = _read_line(conn1)
                conn1.sendall((json.dumps({"type": "OK", "request_id": req1["request_id"], "data": {"message": "pong"}}) + "\n").encode())
            # Second connection should be opened transparently by NetworkClient retry
            conn2, _ = listener.accept()
            accepted.append(2)
            with conn2:
                req2 = _read_line(conn2)
                conn2.sendall((json.dumps({"type": "OK", "request_id": req2["request_id"], "data": {"rooms": []}}) + "\n").encode())
        finally:
            listener.close()

    thread = threading.Thread(target=server, daemon=True)
    thread.start()
    client = NetworkClient(str(host), int(port), timeout=2.0)
    try:
        assert client.ping(request_id="p1")["data"]["message"] == "pong"
        resp = client.request("LIST_ROOMS", {}, request_id="r2")
        assert resp["type"] == "OK"
        assert resp["data"] == {"rooms": []}
    finally:
        client.close()
    thread.join(timeout=2.0)
    assert accepted == [1, 2]


def test_desktop_ui_regression_fixes() -> None:
    script = r'''
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from client.app.ui.live_main_window import (
    CreateRoomDialog,
    LiveExamPage,
    LiveHistoryPage,
    LiveLobbyDialog,
    LiveRoomsPage,
    LiveUser,
)
from client.app.ui.phase1_main_window import LiveAuthPage, QuestionDialog

class FakeService(QObject):
    request_succeeded = Signal(str, object)
    request_failed = Signal(str, str)
    event_received = Signal(object)

    def __init__(self):
        super().__init__()
        self.host = "10.0.0.5"
        self.port = 5055
        self.counter = 0
        self.endpoints = []

    def _next(self):
        self.counter += 1
        return str(self.counter)

    def set_endpoint(self, host, port):
        self.host, self.port = host, port
        self.endpoints.append((host, port))

    def register(self, u, p, r): return self._next()
    def login(self, u, p): return self._next()
    def list_rooms(self): return self._next()
    def get_room_lobby(self, rid): return self._next()
    def save_answer(self, rid, qid, oid): return self._next()

app = QApplication([])
svc = FakeService()

# 1. Weighted topic accuracy (1/1 easy + 0/9 hard = 10.0%, NOT 50%)
labels, values = LiveHistoryPage.aggregate_topic_accuracy([
    {"topic": "TCP Socket", "difficulty": "easy", "correct_count": 1, "total": 1, "accuracy_percent": 100.0},
    {"topic": "TCP Socket", "difficulty": "hard", "correct_count": 0, "total": 9, "accuracy_percent": 0.0},
])
assert labels == ["TCP Socket"]
assert values == [10.0], f"Expected weighted 10.0, got {values}"

# 2. LiveAuthPage resets error notice color back to red after a green registration success
auth = LiveAuthPage(svc)
assert "10.0.0.5:5055" in auth.endpoint_caption.text()
auth.register_username.setText("son_test")
auth.register_password.setText("Password123")
auth.register_confirm.setText("Password123")
auth._register()
svc.request_succeeded.emit("1", {"type": "OK", "data": {"user": {"id": 1, "username": "son_test", "role": "STUDENT"}}})
assert "#16A34A" in auth.login_notice.styleSheet()
auth.login_password.setText("WrongPass123")
auth._login()
svc.request_failed.emit("2", "UNAUTHORIZED: Invalid username or password")
assert "#DC2626" in auth.login_notice.styleSheet()

# 3. QuestionDialog distinguishes Add vs Edit title
add_dlg = QuestionDialog(None)
edit_dlg = QuestionDialog({"id": 1, "content": "Q", "topic": "UDP", "difficulty": "easy", "options": ["A", "B", "C", "D"], "correct_option_index": 0})
assert add_dlg.windowTitle() == "Thêm câu hỏi"
assert edit_dlg.windowTitle() == "Sửa câu hỏi"

# 4. LiveLobbyDialog reveals "Vào làm bài ngay" when room becomes RUNNING for participant
lobby = LiveLobbyDialog(
    svc,
    {
        "room": {"id": 9, "name": "Room 9", "status": "RUNNING", "duration_seconds": 600},
        "is_owner": False,
        "participants": [{"user_id": 2, "display_name": "An", "state": "IN_PROGRESS"}],
    },
    user_id=2,
)
entered = []
lobby.enter_exam_requested.connect(entered.append)
assert not lobby.enter_exam_button.isHidden()
assert lobby.start_room_button.isHidden()
lobby._on_enter_exam_clicked()
assert entered == [9]

# 5. LiveExamPage prev/next buttons and nav grid stay synchronized
exam = LiveExamPage(svc)
exam.load_exam(
    {
        "room_id": 9,
        "remaining_seconds": 300,
        "questions": [
            {"id": 1, "position": 1, "content": "Q1", "options": [{"id": 10, "label": "A", "content": "1"}]},
            {"id": 2, "position": 2, "content": "Q2", "options": [{"id": 20, "label": "A", "content": "2"}]},
        ],
    },
    practice=False,
)
assert len(exam._nav_buttons) == 2
assert not exam.prev_button.isEnabled()
assert exam.next_button.isEnabled()
exam.next_button.click()
assert exam.current_index == 1
assert exam.navigator.currentIndex() == 1
assert exam.prev_button.isEnabled()
assert not exam.next_button.isEnabled()
exam.stop()

# 6. LiveRoomsPage search/status filter and smart participant_state buttons
rooms_page = LiveRoomsPage(svc, LiveUser(2, "student", "STUDENT"))
rooms_page.rooms = [
    {"id": 1, "name": "TCP Final", "owner_id": 1, "owner_name": "host", "status": "WAITING", "duration_seconds": 600, "participant_count": 1, "participant_state": "JOINED"},
    {"id": 2, "name": "DNS Quiz", "owner_id": 1, "owner_name": "host", "status": "RUNNING", "duration_seconds": 300, "participant_count": 2, "participant_state": None},
]
rooms_page._render()
assert rooms_page.table.rowCount() == 2
rooms_page.search_input.setText("TCP")
assert rooms_page.table.rowCount() == 1
rooms_page.search_input.clear()
rooms_page.status_filter.setCurrentIndex(2)  # RUNNING
assert rooms_page.table.rowCount() == 1

# 7. CreateRoomDialog editable topic combo produces valid payload
dlg = CreateRoomDialog()
dlg.name.setText("Room Test")
payload = dlg.payload()
assert payload["rules"][0]["topic"] == "TCP Socket"
'''
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    subprocess.run([sys.executable, "-c", script], env=env, check=True, timeout=30)
