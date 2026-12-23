"""Python application dispatcher; all TCP networking is implemented in C."""
from __future__ import annotations
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from .common import ApiError, SERVER, fail
from .auth import AuthMixin
from .questions import QuestionMixin
from .rooms import RoomMixin
from .practice import PracticeMixin
from .history import HistoryMixin

TYPES = set("PING REGISTER LOGIN LOGOUT GET_MY_PROFILE UPDATE_MY_PROFILE LIST_QUESTIONS CREATE_QUESTION UPDATE_QUESTION IMPORT_QUESTIONS LIST_ROOMS CREATE_ROOM JOIN_ROOM GET_ROOM_LOBBY START_ROOM END_ROOM GET_EXAM SAVE_ANSWER SUBMIT_EXAM GET_MY_ACTIVE_EXAM GET_ROOM_RESULTS GET_LEADERBOARD START_PRACTICE SAVE_PRACTICE_ANSWER SUBMIT_PRACTICE GET_MY_HISTORY GET_MY_STATS".split())

class Application(AuthMixin, QuestionMixin, RoomMixin, PracticeMixin, HistoryMixin):
    def __init__(self, db: sqlite3.Connection, event_sink=None):
        self.db = db
        self.failures: dict[str, tuple[int, float]] = {}
        self.event_sink = event_sink
        self._pending_events = None

    def one(self, sql: str, args=()):
        return self.db.execute(sql, args).fetchone()

    def rows(self, sql: str, args=()):
        return [dict(row) for row in self.db.execute(sql, args)]

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        self._pending_events = []
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            if self.event_sink is not None:
                for event in self._pending_events:
                    try:
                        self.event_sink(event)
                    except Exception as error:
                        print(f"event delivery error: {type(error).__name__}", file=__import__("sys").stderr)
        finally:
            self._pending_events = None

    def queue_room_event(self, kind, room_id, data=None, recipients=None):
        if self._pending_events is None:
            raise RuntimeError("Events must be queued inside a transaction")
        if recipients is None:
            recipients = [row[0] for row in self.db.execute(
                "SELECT owner_id FROM exam_rooms WHERE id=? UNION SELECT user_id FROM room_participants WHERE room_id=?",
                (room_id, room_id),
            )]
        self._pending_events.append({"recipients": recipients, "event": {
            "type": kind, "data": {"room_id": room_id, **(data or {})},
        }})

    def log(self, actor, action, entity_type="user", entity_id="self", detail=None):
        detail = detail or {}
        self.db.execute("INSERT INTO activity_logs(actor_id,action,entity_type,entity_id,detail_json) VALUES(?,?,?,?,?)",
                        (actor, action, entity_type, str(entity_id), json.dumps(detail, ensure_ascii=False)))
        log_dir = SERVER / "logs"
        log_dir.mkdir(exist_ok=True)
        with (log_dir / "server.log").open("a", encoding="utf-8") as stream:
            stream.write(f"action={action} entity={entity_type}:{entity_id}\n")

    def user(self, token):
        if not isinstance(token, str) or not token:
            self.log(None, "ACCESS_DENIED", "session", "missing")
            fail("UNAUTHORIZED", "Session token is required")
        row = self.one("SELECT u.id,u.username,u.role,u.display_name,u.created_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.revoked_at IS NULL AND s.expires_at>datetime('now')", (hashlib.sha256(token.encode()).hexdigest(),))
        if row is None:
            self.log(None, "ACCESS_DENIED", "session", "invalid")
            fail("UNAUTHORIZED", "Session is invalid or expired")
        return dict(row)

    def audit_denied(self, user):
        self.log(user["id"] if user else None, "ACCESS_DENIED")

    def admin(self, user):
        if user["role"] != "ADMIN":
            self.audit_denied(user)
            fail("FORBIDDEN", "Administrator access required")

    def room(self, room_id):
        row = self.one("SELECT * FROM exam_rooms WHERE id=?", (room_id,))
        if row is None:
            fail("NOT_FOUND", "Room not found")
        return dict(row)

    def participant(self, room_id, user_id):
        row = self.one("SELECT * FROM room_participants WHERE room_id=? AND user_id=?", (room_id, user_id))
        return dict(row) if row else None

    def handle_request(self, request: dict, peer_ip: str) -> dict:
        request_id = request.get("request_id") if isinstance(request, dict) else None
        if not isinstance(request_id, str) or not request_id or len(request_id.encode()) >= 128:
            request_id = None
        try:
            if not isinstance(request, dict):
                fail("BAD_REQUEST", "Message must be a JSON object")
            if request_id is None:
                fail("BAD_REQUEST", "request_id must be a JSON string")
            kind = request.get("type")
            if not isinstance(kind, str) or not kind:
                fail("BAD_REQUEST", "type must be a JSON string")
            if kind not in TYPES:
                fail("NOT_FOUND", "Unsupported request type")
            payload = request.get("payload", {})
            if not isinstance(payload, dict):
                fail("BAD_REQUEST", "payload must be a JSON object")
            if kind == "PING":
                data = {"message": "pong"}
            elif kind == "REGISTER":
                data = self.register(payload)
            elif kind == "LOGIN":
                data = self.login(payload, peer_ip)
            else:
                user = self.user(request.get("token"))
                data = getattr(self, kind.lower())(user, payload, request.get("token"))
            return {"type": "OK", "request_id": request_id, "data": data}
        except ApiError as error:
            return {"type": "ERROR", "request_id": request_id, "error": {"code": error.code, "message": str(error)}}
        except (sqlite3.Error, ValueError, TypeError) as error:
            print(f"backend error: {type(error).__name__}: {error}", file=__import__("sys").stderr)
            return {"type": "ERROR", "request_id": request_id, "error": {"code": "INTERNAL_ERROR", "message": "Internal server error"}}

    def expire(self):
        for room in self.rows("SELECT id FROM exam_rooms WHERE status='RUNNING' AND ended_at<=datetime('now')"):
            with self.transaction():
                self.finish_room(room["id"])
        for attempt in self.rows("SELECT id,user_id FROM practice_sessions WHERE state='IN_PROGRESS' AND ended_at<=datetime('now')"):
            with self.transaction():
                self.finish_practice(attempt["id"], attempt["user_id"])
