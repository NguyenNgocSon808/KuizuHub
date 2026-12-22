# KuizuHub — Online Exam TCP

KuizuHub là ứng dụng thi trắc nghiệm desktop PySide6 dùng TCP/NDJSON. **C đảm nhiệm toàn bộ lập trình mạng**: server mở cổng, phục vụ nhiều client đồng thời, quản lý kết nối, timeout và truyền nhận bản tin; client kết nối, nhận/gửi và kết nối lại qua thư viện C. Backend Python xử lý JSON, tài khoản, phân quyền, phòng thi, chấm điểm, luyện tập, thống kê, timer và SQLite. Xem [sơ đồ kiến trúc](docs/architecture.md), [giao thức](docs/protocol.md) và [schema](docs/database.md).

## Yêu cầu

- Ubuntu 24.04: `build-essential`, `python3`, `python3-venv`. Phần C không cần thư viện SQLite/OpenSSL.
- Windows: Python 3.12+, MinGW-w64 có `gcc` và `mingw32-make`. Thư viện C dùng Winsock; Python dùng `sqlite3` và `hashlib` chuẩn.
- GUI: cài `requirements.txt` trong môi trường ảo.

## Chạy

### Ubuntu

```bash
sudo apt update
sudo apt install -y build-essential python3 python3-venv
make
make run
```

Mở terminal khác tại gốc dự án:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 main.py
```

### Windows PowerShell

Tại thư mục gốc dự án, mở terminal thứ nhất để build và chạy server:

```powershell
mingw32-make
mingw32-make run
```

Mở terminal khác:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Để có sẵn câu hỏi mẫu, khi chưa có `server/data/exam.db`, chạy `python scripts/seed_db.py` trước khi khởi động server. Lệnh này từ chối ghi đè database đã tồn tại.

`make run` khởi động C gateway cùng Python worker. Server mặc định bind `0.0.0.0:5050`; GUI mặc định dùng `127.0.0.1:5050`. Đặt `KUIZUHUB_HOST`/`KUIZUHUB_PORT` cho client LAN. Đặt `KUIZUHUB_DB_PATH` cho server nếu cần DB khác; đường dẫn được giải quyết độc lập với thư mục gọi lệnh. Khi thiếu DB, backend tự áp dụng migration 001–005; khi đã có dữ liệu, migration chỉ chạy phần còn thiếu.

Đăng ký tài khoản HOST, STUDENT, ADMIN trong GUI. Nếu đã seed dữ liệu demo, có thể dùng `admin`, `sinhvien`, `chuphong` với mật khẩu `12345678`. Không chạy lệnh reset trên DB có dữ liệu cần giữ.

## Kiểm thử

```bash
make test
python3 -m pytest client/tests -q
```

Trên Windows dùng `mingw32-make test` và `.\.venv\Scripts\python.exe -m pytest client/tests -q`. Có thể kiểm tra đường TCP thật bằng `python3 client/ping_client.py`. Bộ test server gồm framing, auth/session, câu hỏi, phòng thi, reconnect, timer, practice và analytics; test client gọi thư viện C thật.

## Thư mục

| Đường dẫn | Vai trò |
|---|---|
| `server/src/gateway.c` | Server TCP/NDJSON C |
| `server/backend/app.py` | Dispatcher request và các tiện ích chung |
| `server/backend/{auth,questions,rooms,practice,history,database}.py` | Nghiệp vụ Python, migration và SQLite |
| `server/backend/worker.py` | IPC và timer hết hạn |
| `client/native/transport.c` | Client TCP/NDJSON C, build thành `.so`/`.dll` |
| `client/app/services/network_client.py` | Wrapper `ctypes`, JSON và `request_id` |
| `server/migrations/` | Schema 001–005 |
| `docs/` | Giao thức, kiến trúc, DB và test |

Các handler C cũ đã được gỡ khỏi cây mã; có thể xem lại trong lịch sử Git. Xem [client/README.md](client/README.md) cho màn hình GUI và [docs/test-plan.md](docs/test-plan.md) cho checklist demo.
