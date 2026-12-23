# Công việc của Bảo — luồng phòng thi và luyện tập

Tài liệu này ghi nhận phần việc của luồng thi trong kiến trúc hiện tại. [Giao thức](protocol.md) là hợp đồng API; [kiến trúc](architecture.md) chỉ rõ ranh giới C/Python.

## Ranh giới triển khai

| Việc | Nơi triển khai |
|---|---|
| Nhiều client kết nối đồng thời, TCP NDJSON, timeout, mất kết nối | `server/src/gateway.c` |
| Client kết nối lại, gửi/nhận đủ byte và giữ byte dư | `client/native/transport.c` |
| Kiểm tra token/quyền | `server/backend/auth.py` |
| Tạo phòng, snapshot đề, autosave, nộp/chấm, tự nộp | `server/backend/rooms.py` |
| Timer hết giờ độc lập với client | `server/backend/worker.py` gọi `Application.expire()` |
| UI và QThread | `client/app/ui/live_main_window.py`, `client/app/services/tcp_api_service.py` |

Các handler C cũ đã được gỡ khỏi cây mã; bản trước refactor có trong lịch sử Git.

## Luồng cần giữ

1. HOST/ADMIN tạo phòng `WAITING` theo rule có đủ câu hỏi active.
2. STUDENT join khi phòng còn `WAITING`; thao tác ghi phòng và participant dùng transaction.
3. Owner start: Python chốt snapshot câu hỏi, lựa chọn, đáp án nội bộ và chuyển phòng sang `RUNNING`.
4. Student lấy đề không có đáp án đúng, chọn và đổi đáp án bằng `SAVE_ANSWER`.
5. Student nộp sớm bằng `SUBMIT_EXAM`; gọi lặp lại trả kết quả cũ.
6. Timer Python auto-submit khi hết giờ ngay cả khi client đã ngắt, rồi chuyển phòng `ENDED`.
7. Kết quả cá nhân/review chỉ trả sau `ENDED`; owner xem toàn phòng, student chỉ xem của mình. Leaderboard công bố sau `ENDED`.
8. Luyện tập dùng snapshot riêng và cùng nguyên tắc autosave, tự nộp, chấm điểm.

## Kiểm tra

`server/tests/test_phase2_create_room.py`, `test_phase2_practice.py` và `test_phase2_reliability.py` bao phủ tạo/join/start, phân quyền, snapshot, autosave, submit idempotent, timer, reconnect, framing và 15 client đồng thời. Chạy từ gốc repository bằng `make test` hoặc `mingw32-make test`. Test toàn tuyến C client nằm ở `client/tests/test_c_gateway_integration.py`.

## Việc cần rà khi phát triển tiếp

- Giữ tên `type`, payload, response và mã lỗi theo [protocol.md](protocol.md).
- Mọi thay đổi trạng thái nhiều bảng phải dùng transaction Python; C chỉ quản lý truyền thông mạng.
- Thêm test cho thay đổi hành vi thật và cập nhật tài liệu cùng lúc.
