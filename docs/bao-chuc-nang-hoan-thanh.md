# Chức năng đã hoàn thành trong luồng thi

Các chức năng dưới đây chạy qua C TCP server và client; xử lý nghiệp vụ nằm trong các module Python `server/backend/{auth,questions,rooms,practice,history}.py`. `app.py` chỉ dispatch request. Xem [sơ đồ kiến trúc](architecture.md) và [giao thức](protocol.md).

| Nhóm | API | Hành vi |
|---|---|---|
| Tài khoản | `REGISTER`, `LOGIN`, `LOGOUT`, `GET_MY_PROFILE`, `UPDATE_MY_PROFILE` | PBKDF2, session token hash, role, cập nhật hồ sơ |
| Ngân hàng câu hỏi | `LIST_QUESTIONS`, `CREATE_QUESTION`, `UPDATE_QUESTION`, `IMPORT_QUESTIONS` | ADMIN quản lý câu hỏi, import atomic |
| Phòng thi | `LIST_ROOMS`, `CREATE_ROOM`, `JOIN_ROOM`, `GET_ROOM_LOBBY`, `START_ROOM`, `END_ROOM` | Nhiều client join, owner kiểm soát, snapshot đề |
| Làm bài | `GET_EXAM`, `SAVE_ANSWER`, `SUBMIT_EXAM`, `GET_MY_ACTIVE_EXAM` | Autosave, đổi đáp án, chấm idempotent, reconnect |
| Kết quả | `GET_ROOM_RESULTS`, `GET_LEADERBOARD` | Công bố sau `ENDED`, giới hạn theo quyền |
| Luyện tập | `START_PRACTICE`, `SAVE_PRACTICE_ANSWER`, `SUBMIT_PRACTICE` | Snapshot riêng, đổi đáp án, chấm một lần |
| Lịch sử/thống kê | `GET_MY_HISTORY`, `GET_MY_STATS` | Chỉ dữ liệu của user, taxonomy snapshot |

## Vòng đời phòng và thời hạn

```text
WAITING -- JOIN_ROOM --> WAITING -- START_ROOM --> RUNNING
RUNNING -- SUBMIT_EXAM --> participant SUBMITTED
RUNNING -- hết giờ/END_ROOM --> participant AUTO_SUBMITTED, room ENDED
```

Python worker quét hạn mỗi giây, độc lập với việc client còn kết nối. C gateway giữ nhiều kết nối TCP đồng thời, tách dòng NDJSON và chuyển request đến Python; C client giữ kết nối persistent và có thể mở lại sau lỗi.

## Bảo mật và dữ liệu

- Client không nhận đáp án đúng trước khi room `ENDED`; `GET_ROOM_RESULTS` chỉ trả review sau khi kết thúc.
- Mật khẩu và token không ghi vào log. DB cũ với PBKDF2 và migration 001–005 được giữ.
- `BEGIN IMMEDIATE` bảo vệ các thao tác tạo/start/join/lưu/nộp/chấm có nhiều bảng; SQLite bật `foreign_keys`, WAL và busy timeout.

## Bằng chứng kiểm thử

Build MinGW thành công, 41 test server và 8 test client qua trên Windows; gồm framing bị chia/dính, request >64 KiB, 15 client đồng thời, phân quyền, timer, worker lỗi và tích hợp C client → C gateway → Python. Chưa chạy trực tiếp trên Ubuntu trong môi trường phát triển này.
