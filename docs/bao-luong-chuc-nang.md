# Luồng hoạt động các chức năng KuizuHub

## Đường đi của một request

```text
PySide6 (QThread)
  -> NetworkClient: tạo JSON, request_id, token
  -> client/native/transport.c: TCP connect/send/recv, NDJSON
  -> server/src/gateway.c: accept nhiều client, tách/gộp dòng, timeout
  -> pipe IPC 4-byte length + JSON
  -> server/backend/worker.py
  -> server/backend/app.py: JSON, dispatch
  -> server/backend/{auth,questions,rooms,practice,history,database}.py
  -> response qua cùng đường ngược lại
```

Toàn bộ phần **lập trình mạng** chạy trong C. Python backend không mở TCP socket. Kết nối TCP persistent có buffer riêng; mỗi client có thể gửi nhiều request, request bị chia hoặc gộp trong một lần `recv` vẫn được xử lý đúng. Gateway quản lý nhiều client cùng lúc bằng thread theo kết nối và serialize request/response trên pipe đến một worker Python.

## Vào phòng và bắt đầu thi

1. HOST/ADMIN gửi `CREATE_ROOM`; Python kiểm tra role, rule và số câu active, tạo room `WAITING` trong transaction.
2. Hai hoặc nhiều STUDENT gửi `JOIN_ROOM` trên các kết nối TCP riêng. C nhận đồng thời; Python kiểm tra trạng thái phòng và ghi participant trong transaction để không tạo trùng.
3. Owner gửi `START_ROOM`; Python chọn câu hỏi theo rule, snapshot nội dung, bốn lựa chọn và đáp án đúng nội bộ, rồi chuyển phòng sang `RUNNING`.
4. `GET_ROOM_LOBBY` trả danh sách người tham gia; `GET_EXAM` trả đề snapshot cho participant nhưng không có đáp án đúng.

## Làm bài, mất kết nối và kết thúc

1. `SAVE_ANSWER` ghi hoặc thay đáp án theo snapshot, kiểm tra hạn bằng thời gian server.
2. Nếu TCP đứt, C client đóng handle; lần request sau mở kết nối mới. `GET_MY_ACTIVE_EXAM` dùng token còn hạn để lấy đề và đáp án đã lưu của chính người dùng.
3. `SUBMIT_EXAM` chấm theo snapshot, lưu trạng thái và điểm; gọi lại trả kết quả cũ.
4. Timer Python quét mỗi giây dù không còn client kết nối. Hết giờ hoặc owner `END_ROOM` sẽ auto-submit người chưa nộp và chuyển room sang `ENDED`.
5. `GET_ROOM_RESULTS` trả review cá nhân sau khi room kết thúc. Owner xem toàn bộ kết quả; người ngoài phòng nhận `FORBIDDEN`. `GET_LEADERBOARD` công bố thứ hạng sau `ENDED`.

## Luyện tập và thống kê

`START_PRACTICE` snapshot bộ câu hỏi riêng, `SAVE_PRACTICE_ANSWER` UPSERT đáp án, `SUBMIT_PRACTICE` chấm một lần; timer tự nộp khi hết hạn. `GET_MY_HISTORY` và `GET_MY_STATS` đọc kết quả của user, dùng topic/difficulty snapshot để giữ thống kê khi admin sửa câu hỏi.

## File kiểm chứng

- Mã mạng: `server/src/gateway.c`, `client/native/transport.c`.
- Nghiệp vụ: `server/backend/auth.py`, `questions.py`, `rooms.py`, `practice.py`, `history.py`; dispatcher: `app.py`; SQLite: `database.py`; timer và IPC: `worker.py`.
- Giao thức: [protocol.md](protocol.md); schema: [database.md](database.md).
- Test: `server/tests/` và `client/tests/test_c_gateway_integration.py`.

Mã handler C cũ đã được gỡ khỏi cây mã; bản trước refactor có trong lịch sử Git.
