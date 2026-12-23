import os
import subprocess
import sys


def test_profile_achievements_and_stats_failure():
    # A separate process avoids mixing QApplication with QCoreApplication in other tests.
    script = r'''
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from client.app.ui.live_main_window import LiveProfilePage, LiveUser

class Service(QObject):
    request_succeeded = Signal(str, object)
    request_failed = Signal(str, str)
    def __init__(self):
        super().__init__()
        self.n = 0
    def next(self):
        self.n += 1
        return str(self.n)
    def get_my_profile(self): return self.next()
    def get_my_stats(self): return self.next()

app = QApplication([])
service = Service()
page = LiveProfilePage(service, LiveUser(1, "student", "STUDENT"))
page.refresh()
service.request_succeeded.emit("1", {"type": "OK", "data": {"user": {"display_name": "An"}}})
service.request_succeeded.emit("2", {"type": "OK", "data": {"attempts": 4, "streak_days": 4}})
assert page.display_name.text() == "An"
assert "Chưa có thành tích" in page.achievements.text()
page.refresh()
service.request_succeeded.emit("4", {"type": "OK", "data": {"attempts": 5, "streak_days": 5}})
assert "Hoàn thành 5 bài" in page.achievements.text()
assert "Học 5 ngày liên tiếp" in page.achievements.text()
page.refresh()
service.request_failed.emit("6", "mất kết nối")
assert "mất kết nối" in page.achievements.text()
'''
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    subprocess.run([sys.executable, "-c", script], env=env, check=True, timeout=30)
