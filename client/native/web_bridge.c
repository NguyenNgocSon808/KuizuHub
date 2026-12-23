/* Loopback HTTP bridge: browser -> C transport -> TCP gateway. */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <pthread.h>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
typedef SOCKET sock_t;
#define CLOSE closesocket
#define CASECMP _strnicmp
#else
#include <strings.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <unistd.h>
#include <signal.h>
typedef int sock_t;
#define CLOSE close
#define CASECMP strncasecmp
#endif

extern void *kz_open(const char *, int, int);
extern int kz_exchange(void *, const unsigned char *, size_t, unsigned char *, size_t, size_t *);
extern void kz_close(void *);
static int web_port = 8080;
static int gateway_port = 5050;

static int send_all(sock_t fd, const void *data, size_t size) {
    const char *p = data;
    while (size) { int n = send(fd, p, (int)(size > 65536 ? 65536 : size), 0); if (n <= 0) return -1; p += n; size -= (size_t)n; }
    return 0;
}
static void reply(sock_t fd, const char *status, const char *type, const void *body, size_t size) {
    char head[512];
    int n = snprintf(head, sizeof(head), "HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %zu\r\nConnection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n\r\n", status, type, size);
    if (n > 0 && (size_t)n < sizeof(head) && !send_all(fd, head, (size_t)n)) (void)send_all(fd, body, size);
}
static void error_reply(sock_t fd, const char *status, const char *message) { reply(fd, status, "text/plain; charset=utf-8", message, strlen(message)); }
static const char *header_value(const char *headers, const char *name) {
    const char *line = strstr(headers, "\r\n");
    size_t n = strlen(name);
    while (line && line[2]) {
        line += 2;
        if (!CASECMP(line, name, n) && line[n] == ':') {
            line += n + 1;
            while (*line == ' ' || *line == '\t') ++line;
            return line;
        }
        line = strstr(line, "\r\n");
    }
    return NULL;
}
static int header_is(const char *value, const char *expected) {
    size_t n = strlen(expected);
    return value && !strncmp(value, expected, n) && !strncmp(value + n, "\r\n", 2);
}
static void *serve(void *arg) {
    sock_t fd = *(sock_t *)arg; free(arg);
    char *buf = malloc(82 * 1024); size_t used = 0; char *end = NULL;
    if (!buf) { CLOSE(fd); return NULL; }
    buf[0] = '\0';
#ifdef _WIN32
    DWORD timeout = 5000;
    (void)setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, (const char *)&timeout, sizeof(timeout));
    (void)setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, (const char *)&timeout, sizeof(timeout));
#else
    struct timeval timeout = {5, 0};
    (void)setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
    (void)setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
#endif
    while (used < 16384 && !(end = strstr(buf, "\r\n\r\n"))) {
        int n = recv(fd, buf + used, (int)(16384 - used), 0); if (n <= 0) goto done; used += (size_t)n; buf[used] = '\0';
    }
    if (!end) { error_reply(fd, "400 Bad Request", "Invalid HTTP request"); goto done; }
    size_t headers = (size_t)(end - buf) + 4;
    end[2] = '\0'; /* Only examine headers when validating host and origin. */
    const char *host = header_value(buf, "Host");
    char host_ip[64], host_name[64], origin_ip[80], origin_name[80];
    (void)snprintf(host_ip, sizeof(host_ip), "127.0.0.1:%d", web_port);
    (void)snprintf(host_name, sizeof(host_name), "localhost:%d", web_port);
    (void)snprintf(origin_ip, sizeof(origin_ip), "http://%s", host_ip);
    (void)snprintf(origin_name, sizeof(origin_name), "http://%s", host_name);
    if (!header_is(host, host_ip) && !header_is(host, host_name)) { error_reply(fd, "403 Forbidden", "Invalid host"); goto done; }
    if (!strncmp(buf, "GET / HTTP/1.", 13)) {
        FILE *f = fopen("client/web/index.html", "rb");
        if (!f) { error_reply(fd, "500 Internal Server Error", "Missing client/web/index.html; run from project root"); goto done; }
        if (fseek(f, 0, SEEK_END)) { fclose(f); goto done; } long len = ftell(f); rewind(f);
        if (len < 0 || len > 1024 * 1024) { fclose(f); goto done; }
        char *page = malloc((size_t)len + 1); if (!page) { fclose(f); goto done; }
        size_t got = fread(page, 1, (size_t)len, f); fclose(f); reply(fd, "200 OK", "text/html; charset=utf-8", page, got); free(page);
    } else if (!strncmp(buf, "POST /api HTTP/1.", 17)) {
        const char *origin = header_value(buf, "Origin");
        int origin_ok = header_is(origin, origin_name) || header_is(origin, origin_ip);
        const char *h = header_value(buf, "Content-Length"); if (!h) { error_reply(fd, "411 Length Required", "Content-Length required"); goto done; }
        char *tail; long len = strtol(h, &tail, 10);
        if (tail == h || len <= 0 || len >= 65536 || strncmp(tail, "\r\n", 2) || headers + (size_t)len + 1U >= 82U * 1024U) { error_reply(fd, "400 Bad Request", "Invalid content length"); goto done; }
        while (used < headers + (size_t)len) { int n = recv(fd, buf + used, (int)(headers + (size_t)len - used), 0); if (n <= 0) goto done; used += (size_t)n; }
        if (!origin_ok) { error_reply(fd, "403 Forbidden", "Invalid origin"); goto done; }
        if (memchr(buf + headers, '\n', (size_t)len) != NULL) { error_reply(fd, "400 Bad Request", "NDJSON body must not contain newlines"); goto done; }
        buf[headers + (size_t)len] = '\n';
        void *connection = kz_open("127.0.0.1", gateway_port, 5000);
        unsigned char *out = malloc(8U * 1024U * 1024U); size_t out_size = 0;
        if (!connection || !out || kz_exchange(connection, (unsigned char *)buf + headers, (size_t)len + 1, out, 8U * 1024U * 1024U, &out_size)) error_reply(fd, "502 Bad Gateway", "TCP server unavailable");
        else reply(fd, "200 OK", "application/json; charset=utf-8", out, out_size);
        if (connection) kz_close(connection);
        free(out);
    } else error_reply(fd, "404 Not Found", "Not found");
done:
    free(buf); CLOSE(fd); return NULL;
}
int main(int argc, char **argv) {
    if (argc > 3) return 1;
    if (argc > 1) web_port = atoi(argv[1]);
    if (argc > 2) gateway_port = atoi(argv[2]);
    if (web_port < 1 || web_port > 65535 || gateway_port < 1 || gateway_port > 65535) return 1;
#ifdef _WIN32
    WSADATA data; if (WSAStartup(MAKEWORD(2,2), &data)) return 1;
#else
    signal(SIGPIPE, SIG_IGN);
#endif
    sock_t server = socket(AF_INET, SOCK_STREAM, 0); if ((intptr_t)server == -1) return 1;
    int yes = 1; (void)setsockopt(server, SOL_SOCKET, SO_REUSEADDR, (const char *)&yes, sizeof(yes));
    struct sockaddr_in address; memset(&address, 0, sizeof(address)); address.sin_family = AF_INET; address.sin_addr.s_addr = htonl(INADDR_LOOPBACK); address.sin_port = htons((uint16_t)web_port);
    if (bind(server, (struct sockaddr *)&address, sizeof(address)) || listen(server, 64)) { perror("web bridge"); CLOSE(server); return 1; }
    printf("Web: http://127.0.0.1:%d\n", web_port); fflush(stdout);
    for (;;) { sock_t fd = accept(server, NULL, NULL); if ((intptr_t)fd == -1) continue; sock_t *p = malloc(sizeof(*p)); if (!p) { CLOSE(fd); continue; } *p = fd; pthread_t t; if (pthread_create(&t, NULL, serve, p)) { CLOSE(fd); free(p); continue; } pthread_detach(t); }
}
