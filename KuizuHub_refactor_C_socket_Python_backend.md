# Yêu cầu refactor KuizuHub: socket bằng C, nghiệp vụ server bằng Python

> **Trạng thái triển khai:** Mã chạy hiện tại nằm tại `server/src/gateway.c`,
> `server/backend/`, `client/native/transport.c` và wrapper
> `client/app/services/network_client.py`. Hướng dẫn chạy/test và sơ đồ tại
> [README.md](README.md), [docs/architecture.md](docs/architecture.md). Bộ test
> server 41 ca và client 8 ca đã qua trên Windows/MinGW; Ubuntu chưa chạy trực
> tiếp trong môi trường phát triển này.

> **Ranh giới đã chốt:** C chịu toàn bộ phần lập trình mạng của hệ thống thi,
> gồm server TCP nhiều client, vòng đời kết nối, framing, timeout, truyền nhận,
> kết nối lại phía client và cầu nối IPC. Python xử lý JSON và nghiệp vụ server,
> timer, logging, migration và SQLite.

> Các đường dẫn C nghiệp vụ trong mục **Hiện trạng cần đọc trước khi sửa** là
> bản trước refactor và hiện chỉ còn trong lịch sử Git. Các file Python tương
> ứng nằm ở `server/backend/auth.py`, `questions.py`, `rooms.py`, `practice.py`,
> `history.py`, `database.py`; `app.py` là dispatcher.

> Tài liệu giao việc cho Codex agent. Đầu vào là mã nguồn trong `KuizuHub-main.zip`. Mục tiêu là tạo một bản dự án chạy được, không chỉ viết ví dụ minh họa.

## 1. Mục tiêu và ranh giới ngôn ngữ

- Chỉ phần **giao tiếp mạng TCP/socket** cần viết bằng C: phía server mở cổng, nhận nhiều kết nối, nhận/gửi đủ byte, ghép/tách khung thông điệp; phía client kết nối, gửi/nhận thông điệp, đóng và kết nối lại. Giữ C thật sự tham gia đường chạy chính, không phải mã ví dụ nằm ngoài ứng dụng.
- Các thao tác xử lý JSON, phân luồng theo `type`, đăng ký/đăng nhập, phân quyền, quản lý câu hỏi, phòng thi, làm bài, chấm điểm, luyện tập, lịch sử, thống kê, migrations, truy cập SQLite, mật khẩu, session, log nghiệp vụ và tác vụ hết hạn dùng Python.
- Giữ GUI PySide6, tên API, nội dung request/response, hành vi và dữ liệu hiện có. Không thay bằng REST/HTTP hoặc WebSocket. Không dùng Python `socket` cho đường TCP sản phẩm. Python có thể dùng `ctypes`, `json`, `sqlite3`, `hashlib`, `secrets`, `subprocess`, `threading` và các thư viện nghiệp vụ phù hợp.
- Nếu thầy xác nhận chỉ **server socket** phải bằng C, có thể giữ client Python hiện tại; theo mặc định của tài liệu này, chuyển cả socket client sang C để không còn chỗ gây tranh cãi khi bảo vệ.

## 2. Hiện trạng cần đọc trước khi sửa

| Thành phần | Vị trí | Hiện trạng |
| --- | --- | --- |
| Entry point server | `server/src/main.c`, `server/Makefile` | Build toàn bộ server và nghiệp vụ bằng C. |
| TCP server | `server/src/core/server_socket.c` | `socket/bind/listen/accept`, thread mỗi kết nối, timeout; `handle_message` hiện gọi trực tiếp các hàm nghiệp vụ C. |
| Framing và trả lời | `server/src/protocol/ndjson.c`, `server/include/protocol.h` | NDJSON, buffer theo kết nối, `recv`, `send_all`, lỗi giao thức. |
| Nghiệp vụ C | `server/src/{auth,question,room,practice,history,core/db,log}/` | Toàn bộ handler, SQLite, phiên đăng nhập, timer. |
| TCP client | `client/app/services/network_client.py` | Dùng Python `socket.create_connection`, `sendall`, `recv`. |
| UI và API service | `client/app/services/tcp_api_service.py`, `client/app/ui/live_main_window.py` | PySide6 QThread; gọi `NetworkClient`, truyền JSON đến server. |
| Hợp đồng và dữ liệu | `docs/protocol.md`, `server/migrations/001_initial.sql` đến `005_profile_analytics.sql` | Giao thức, schema phải giữ tương thích. |
| Mã cũ | `server/server.c`, `server/network/protocol.c`, các trang mock trong `client/app/ui/`, `client/data/` | Không nằm trong `server/Makefile`/entry point GUI hiện tại; không lấy làm nguồn triển khai mới. |

Trước khi sửa, lập bảng tất cả `type` ở `server/src/core/server_socket.c` và payload/response tương ứng trong `docs/protocol.md`; đọc test hiện có để tránh bỏ sót chức năng. Nếu tài liệu khác mã chạy thật, lấy mã chạy thật và test làm chuẩn, ghi rõ điểm khác biệt.

## 3. Kiến trúc đích

```text
GUI PySide6 → ctypes → C client transport → TCP/NDJSON → C server gateway
                                                     ↓ pipe nội bộ có framing
                                              Python application → SQLite
                                                     ↑ pipe nội bộ có framing
GUI PySide6 ← ctypes ← C client transport ← TCP/NDJSON ← C server gateway
```

Gợi ý triển khai để giữ lượng C nhỏ:

1. C server là gateway duy nhất lắng nghe cổng TCP (mặc định 5050). Nó nhận từng JSON line tối đa 64 KiB, chuyển **nguyên bytes request** cùng IP peer sang một Python worker/service qua pipe hoặc IPC không dùng socket; gửi nguyên JSON line response về client. C chỉ xử lý lỗi framing/IO cần thiết, không chứa `if (type == ...)` cho từng tính năng và không liên kết SQLite/OpenSSL.
2. Chạy Python application như process con lâu dài và trao đổi qua `stdin/stdout` hoặc pipe riêng. Đặt framing nội bộ rõ ràng, chẳng hạn 4 byte độ dài + UTF-8 JSON, giới hạn kích thước; `stdout` chỉ dành cho dữ liệu IPC, log ghi `stderr`. Nếu nhiều C worker cùng dùng một process Python, serialize **toàn bộ cặp ghi request/đọc response** bằng mutex hoặc thiết kế dispatcher tương ứng request ID; không cho hai thread đọc chung một pipe tùy tiện. Tránh khóa toàn bộ server lâu: đo tải 15 client, dùng worker pool/process pool nếu cần. Mất worker, EOF, timeout hoặc response lỗi phải trả `INTERNAL_ERROR` có `request_id` khi còn đọc được; không treo client.
3. Python application có một dispatcher `handle_request(request: dict, peer_ip: str) -> dict`. Nó kiểm tra `type`, `request_id`, `token`, `payload`; thực hiện logic và trả envelope `OK`/`ERROR`. Toàn bộ truy cập DB, điều kiện tranh chấp, thao tác hết hạn phòng/luyện tập nằm ở Python. Chạy lịch hết hạn mỗi giây ở process Python hoặc xử lý hết hạn một cách tương đương có test; không để đồng hồ hết hạn phụ thuộc một client đang kết nối.
4. C client transport dạng thư viện chung (`.so` trên Linux, `.dll` trên Windows nếu vẫn hỗ trợ Windows) có API tối thiểu `open(host, port, timeout)`, `exchange(bytes_request, bytes_response, capacity)`, `close` và mã lỗi. Dùng handle riêng cho từng client, không biến trạng thái toàn cục. `exchange` phải giữ các byte dư sau newline; không giả định mỗi `recv` là một JSON. Python `NetworkClient` chỉ `json.dumps/json.loads`, quản lý `request_id`, token, gọi thư viện C bằng `ctypes` trong QThread sẵn có; bỏ `import socket` và mọi `sendall/recv/create_connection` trong đường chạy chính. Định nghĩa rõ quyền sở hữu buffer, kích thước response tối đa 8 MiB và khi nào đóng kết nối lỗi.
5. Khởi động server bằng một lệnh `make run`/script tương đương khởi chạy C gateway và Python worker, thiết lập đường dẫn DB/migrations độc lập với thư mục gọi lệnh; dừng server phải dừng worker. `make` không còn compile các module nghiệp vụ C, không link `sqlite3` hoặc `crypto`. Ghi lại hướng dẫn chạy trên Ubuntu; nếu giữ Windows, build và kiểm thử Winsock/DLL tương ứng.

Có thể chọn một phương án IPC khác nếu đơn giản và tin cậy hơn, nhưng C vẫn phải là nơi gọi socket TCP ở **cả hai đầu** theo mặc định; Python không mở listener TCP ẩn phía sau gateway.

## 4. Tương thích bắt buộc

- Giữ TCP/NDJSON: một JSON object UTF-8 + `\n` cho mỗi message, kết nối persistent; request tối đa 64 KiB và response tối đa 8 MiB. Phải chịu được một message bị tách qua nhiều `recv` và nhiều message trong một `recv`.
- Giữ `type`, `request_id` (echo đúng), `token`, `payload`; response `OK` + `data` hoặc `ERROR` + `error.code/message`. Giữ các mã `BAD_REQUEST`, `UNAUTHORIZED`, `FORBIDDEN`, `NOT_FOUND`, `CONFLICT`, `INTERNAL_ERROR` và nội dung trường mà GUI/test đang sử dụng.
- Giữ schema/migration 001–005 và dữ liệu đang có. Password hash cũ có dạng `pbkdf2_sha256$<iterations>$<salt hex>$<digest hex>` (xem `server/src/auth/auth.c`); dùng `hashlib.pbkdf2_hmac` để xác thực tài khoản cũ. Session token lưu hash SHA-256, thời hạn và revoked vẫn có hiệu lực. Không reset DB mặc định, không yêu cầu người dùng tạo lại tài khoản.
- Giữ phân quyền HOST/STUDENT/ADMIN; không lộ đáp án đúng trước khi phòng kết thúc; snapshot đề khi bắt đầu phòng; autosave/đổi đáp án; nộp sớm và tự nộp khi hết giờ; submit lặp không chấm hai lần. Giữ rate limit login theo username/IP, reconnect `GET_MY_ACTIVE_EXAM`, idle timeout, logging không lộ password/token.
- SQLite dùng `PRAGMA foreign_keys=ON`, transaction cho thao tác nhiều bảng và cấu hình đồng thời phù hợp; tránh race condition khi 2 học viên cùng join/save/submit.
- Không gọi `MockApiService` từ entry point GUI. Giữ chạy nhiều GUI trên một máy và máy khác cùng LAN như hiện tại.

## 5. Chức năng dùng socket và nơi xử lý sau refactor

**Mọi request từ GUI sang server đều dùng socket TCP**, không riêng phần thi. C transport chỉ truyền thông điệp, Python dispatcher xử lý toàn bộ loại request:

| Nhóm chức năng | `type` hiện có |
| --- | --- |
| Kiểm tra kết nối, tài khoản | `PING`, `REGISTER`, `LOGIN`, `LOGOUT`, `GET_MY_PROFILE`, `UPDATE_MY_PROFILE` |
| Ngân hàng câu hỏi | `LIST_QUESTIONS`, `CREATE_QUESTION`, `UPDATE_QUESTION`, `IMPORT_QUESTIONS` |
| Phòng thi và sảnh chờ | `LIST_ROOMS`, `CREATE_ROOM`, `JOIN_ROOM`, `GET_ROOM_LOBBY`, `START_ROOM`, `END_ROOM` |
| Làm và nộp bài, phục hồi | `GET_EXAM`, `SAVE_ANSWER`, `SUBMIT_EXAM`, `GET_MY_ACTIVE_EXAM` |
| Kết quả | `GET_ROOM_RESULTS`, `GET_LEADERBOARD` |
| Luyện tập, lịch sử và thống kê | `START_PRACTICE`, `SAVE_PRACTICE_ANSWER`, `SUBMIT_PRACTICE`, `GET_MY_HISTORY`, `GET_MY_STATS` |

Luồng minh họa: học viên chọn đáp án → GUI gọi `SAVE_ANSWER` → C client gửi JSON line qua TCP → C gateway nhận và chuyển vào Python → Python kiểm tra token, thời gian, quyền và lưu SQLite → C gateway gửi response → GUI hiển thị đã lưu.

## 6. Các bước Codex cần thực hiện

1. **Đo chuẩn cũ:** ghi nhận cây thư mục, lệnh chạy, danh sách request, schema, shape response. Chạy test cũ nếu môi trường có đủ dependencies; nếu không, ghi rõ dependencies thiếu. Không dùng `scripts/reset_demo.sh` trên DB có dữ liệu thật.
2. **Tách transport:** thiết lập C server gateway và IPC Python, bắt đầu bằng `PING`, lỗi JSON/framing, nhiều request trên một connection. Đảm bảo một response cho một request hợp lệ và `request_id` khớp.
3. **Chuyển nghiệp vụ theo nhóm:** auth/profile → questions → rooms/exam → practice → history/stats; chuyển từng handler C sang Python theo hành vi hiện tại, giữ DB cũ, so sánh response và lỗi bằng test tích hợp. Dọn C nghiệp vụ khỏi build khi đã thay thế hết.
4. **Chuyển client transport:** tạo thư viện C và Python wrapper giữ nguyên public interface `NetworkClient.request/ping/close`; giữ `PhaseOneApiService` và QThread, cập nhật test client cho thư viện C thật.
5. **Cập nhật vận hành:** Makefile, script chạy, README, docs/protocol, sơ đồ kiến trúc; nêu rõ những file C hiện còn được biên dịch và vai trò của chúng. Loại hoặc đánh dấu rõ code server cũ để người chấm không nhầm vào đường chạy.
6. **Kiểm tra end-to-end:** hoàn tất checklist dưới đây, sửa đến khi chạy được; báo cáo đường dẫn file đã thay đổi, lệnh chạy, các test đã qua và hạn chế thực tế.

## 7. Tiêu chí nghiệm thu tối thiểu

- `make && make run` khởi chạy server, `python3 main.py` mở GUI, `PING` thành công; build server C không cần `libsqlite3-dev`/`libssl-dev` nếu phần C không dùng chúng nữa (Python `sqlite3` là ngoại lệ hợp lý).
- Kiểm tra mã nguồn và luồng chạy: server có `socket/bind/listen/accept/recv/send` ở C; client có `connect/send/recv` ở C; Python backend không dùng TCP socket. Mọi tính năng trên bảng request có handler Python.
- Test request bị chia nhỏ, nhiều request trong một lần gửi, request >64 KiB, JSON sai, Unicode, response lớn, socket mất kết nối và client reconnect.
- Test end-to-end HOST + 2 STUDENT: đăng nhập, tạo/join/start phòng, lobby, autosave và sửa đáp án, disconnect/reconnect, submit sớm và auto-submit, kết quả sau khi phòng kết thúc, phân quyền và leaderboard.
- Test ADMIN quản lý câu hỏi/CSV; luyện tập, lịch sử, thống kê; xác nhận tài khoản từ DB cũ đăng nhập được, migration không làm mất dữ liệu, token sai/hết hạn bị chặn.
- Test 15 client đồng thời và GUI không đứng khi response chậm; trường hợp Python worker lỗi phải trả lỗi hoặc đóng kết nối có kiểm soát.
- Cập nhật test cũ: các test Python hiện tại giả lập Python socket có thể phải đổi vì transport đã chuyển sang C; giữ các test kiểm tra hành vi thật, không xóa test chỉ để báo xanh.

## 8. Câu lệnh giao việc ngắn cho Codex

> Hãy refactor toàn bộ dự án KuizuHub theo tài liệu này. Tạo code chạy được: C phụ trách socket TCP/NDJSON ở server và client, Python phụ trách toàn bộ nghiệp vụ server, SQLite, auth và timer; GUI vẫn PySide6. Giữ giao thức, dữ liệu và chức năng hiện có. Tiến hành theo từng nhóm, chạy test tích hợp, sửa lỗi và cập nhật Makefile/README. Không chỉ lập kế hoạch hoặc tạo skeleton; hoàn thành bản chạy thực tế và báo cáo test.
