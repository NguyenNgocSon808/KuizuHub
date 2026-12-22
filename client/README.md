# KuizuHub desktop client

GUI PySide6 dùng `LiveMainWindow` và gọi server qua `PhaseOneApiService` trong QThread. `NetworkClient` tạo JSON, quản lý `request_id` và gọi `client/native/transport.c` bằng `ctypes`. Mọi lệnh TCP `connect/send/recv` trên đường chạy GUI nằm trong thư viện C này; một `NetworkClient` giữ một kết nối persistent và tự mở lại sau lỗi.

## Chạy

Tại gốc repository, build gateway và thư viện C trước:

```bash
make                 # Ubuntu; Windows dùng mingw32-make
make run
```

Ở terminal khác:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 main.py
```

Windows dùng `.\.venv\Scripts\python.exe` thay `python3`. Đổi server bằng `KUIZUHUB_HOST` và `KUIZUHUB_PORT`. `python3 client/ping_client.py` kiểm tra kết nối thật. `python3 -m pytest client/tests -q` chạy test client.

GUI hỗ trợ đăng ký/đăng nhập, hồ sơ, ngân hàng câu hỏi/CSV cho ADMIN, phòng thi, autosave, reconnect, luyện tập, kết quả, leaderboard, lịch sử và thống kê. Dữ liệu `client/data/` và các màn mock cũ chỉ để tham chiếu; entry point không dùng chúng. Xem [kiến trúc](../docs/architecture.md) và [giao thức](../docs/protocol.md).

Trang hồ sơ tải thành tích từ `GET_MY_STATS`: hoàn thành ít nhất 5 bài và học 5 ngày liên tiếp. Nút **Tải lại** cập nhật cả hồ sơ và thành tích.

GUI nhận thông báo khi có người vào phòng, phòng bắt đầu/kết thúc và bài bị tự nộp; sảnh chờ đang mở tự làm mới. Khi kết nối lại, hãy tải lại trạng thái phòng hoặc bài thi: event trong thời gian mất kết nối không được phát lại.
