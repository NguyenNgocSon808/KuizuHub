# Kiến trúc đang chạy — C quản lý mạng, Python xử lý nghiệp vụ

```text
PySide6 / QThread
  -> NetworkClient (JSON, request_id, token)
  -> ctypes -> client/native/transport.c (connect/send/recv, NDJSON)
  -> TCP 0.0.0.0:5050
  -> server/src/gateway.c (accept/recv/send, tách dòng)
  -> pipe stdin/stdout: 4 byte độ dài big endian + JSON UTF-8
  -> server/backend/worker.py
  -> server/backend/app.py (dispatcher)
  -> server/backend/{auth,questions,rooms,practice,history,database}.py
  -> server/data/exam.db
```

## Phân công trách nhiệm

- `server/src/gateway.c`: mã C duy nhất trong binary server. Nó mở listener TCP, nhận đồng thời nhiều client, quản lý vòng đời từng kết nối bằng thread, timeout/đóng kết nối, tách/gộp dòng NDJSON, giới hạn request 64 KiB, chuyển nguyên JSON sang worker, và gửi đủ response tối đa 8 MiB. Gateway không link SQLite/OpenSSL và không phân nhánh theo các loại request nghiệp vụ.
- `server/backend/worker.py`: process con Python lâu dài. `stdin/stdout` chỉ chứa IPC có framing; lỗi ghi `stderr`. Gateway serialize toàn bộ cặp ghi request/đọc response bằng mutex. Worker chạy timer mỗi giây độc lập với kết nối client. Khi gateway dừng bình thường, nó dừng worker; trên Windows worker cũng theo dõi PID cha khi gateway bị kết thúc đột ngột.
- `server/backend/app.py`: validate envelope và dispatch toàn bộ `type`. `auth.py`, `questions.py`, `rooms.py`, `practice.py`, `history.py` chứa các handler nghiệp vụ tương ứng; `database.py` áp dụng migration 001–005 và mở SQLite. SQLite dùng `foreign_keys=ON`, WAL và busy timeout 5 giây. Các thao tác nhiều bảng dùng `BEGIN IMMEDIATE`.
- `client/native/transport.c`: thư viện C dùng Winsock/POSIX socket để kết nối, gửi đủ byte, nhận đến newline và giữ byte dư cho lần trao đổi sau. Mỗi `NetworkClient` có một handle riêng. `kz_exchange` nhận buffer do Python cấp và trả độ dài, không giữ con trỏ sang buffer đó sau khi hàm kết thúc. Lỗi kết nối làm wrapper đóng handle để lần request sau kết nối lại.
- `client/app/services/network_client.py`: chỉ tạo/đọc JSON, sinh và kiểm tra `request_id`, gọi thư viện C bằng `ctypes`. `PhaseOneApiService` vẫn chạy lời gọi này trong QThread.

API thư viện client: `kz_open(host, port, timeout_ms)` trả handle hoặc `NULL`;
`kz_exchange(handle, request, request_size, output, capacity, output_size)` trả
`0` khi thành công, `-1` cho tham số sai, `-2` cho I/O lỗi/đứt kết nối, `-3`
cho response vượt 8 MiB, `-4` cho buffer output quá nhỏ (kích thước cần cấp
nằm trong `output_size`); `kz_close(handle)` giải phóng handle. Thư viện giữ
buffer nhận riêng cho mỗi handle; Python sở hữu buffer request/response và chỉ
cần giữ chúng sống trong thời gian gọi `kz_exchange`.

## IPC và giới hạn

Mỗi request IPC có 4 byte độ dài big endian và JSON chứa `peer_ip`, `connection_id`, cờ `internal` do gateway đặt và request gốc. Frame trả về chứa 4 byte độ dài response, response JSON, sau đó là các cặp `connection_id`, độ dài và nội dung event. Gateway gửi response và định tuyến event đến đúng socket; cờ nội bộ không do client TCP quyết định. Worker kiểm tra session còn hiệu lực khi chọn người nhận.

Gateway hỏi worker về event mỗi 200 ms; timer Python có thể tạo event ngay cả khi không có request client. Event chỉ phát sau commit, không lưu để phát lại khi ngắt kết nối hoặc worker khởi động lại. Client phân biệt event không có `request_id` với response và GUI tải lại trạng thái. Worker và pipe dùng chung một mutex, nên request nghiệp vụ vẫn xử lý lần lượt. Khi worker mất kết nối hoặc trả frame sai, gateway trả `INTERNAL_ERROR` và khởi động lại worker.

## Mã cũ

Các handler và header C nghiệp vụ cũ đã được xóa khỏi cây mã sau khi chuyển sang Python; bản trước refactor còn trong lịch sử Git. Server chỉ build `server/src/gateway.c`; client chỉ build `client/native/transport.c`. GUI đang dùng `LiveMainWindow`; các trang mock trong `client/app/ui/` và `client/data/` không tham gia đường chạy chính.

| Mã trước refactor | Nơi chạy hiện tại |
|---|---|
| `server/src/auth/auth.c` | `server/backend/auth.py` |
| `server/src/question/question.c` | `server/backend/questions.py` |
| `server/src/room/room.c` | `server/backend/rooms.py` |
| `server/src/practice/practice.c` | `server/backend/practice.py` |
| `server/src/history/history.c` | `server/backend/history.py` |
| `server/src/core/db.c` | `server/backend/database.py` |
| `server/src/log/logger.c` | `server/backend/app.py` và log nghiệp vụ trong các handler |
| `server/src/core/server_socket.c`, `server/src/protocol/ndjson.c` | `server/src/gateway.c` |

## Chạy và kiểm tra

Từ thư mục gốc: `make && make run` trên Ubuntu, hoặc `mingw32-make && mingw32-make run` trên Windows. `make test` chạy test server, `python -m pytest client/tests -q` chạy test client. Không chạy script reset với DB thật; chỉ dùng `scripts/reset_demo.sh` hoặc `.ps1` khi muốn xóa dữ liệu demo.
