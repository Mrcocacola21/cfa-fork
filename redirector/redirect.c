/*
 * wsock32.dll proxy for Cardfight!! Area.
 *
 * The client enables the lobby only for 78.107.248.143:14800, and the exe itself
 * has an integrity check, so the address is changed on the fly instead of in the exe:
 * the game and its 39dll load wsock32.dll from the game folder first. This DLL
 * forwards every function to the real system wsock32.dll, and connect() to
 * 78.107.248.143:14800 goes to the chosen server. The player types the address
 * into the game's own "Enter IP-address" (ip, ip:port or a name) and "Enter port"
 * boxes; the DLL hands the game the official values so the lobby turns on. The last
 * server is saved to cfa_server.ini next to the exe; if the prompt was not caught
 * (78.107.248.143 left as is), connect() takes the address from there:
 *
 *     [server]
 *     host=26.1.2.3           ; IP or name
 *     port=14800
 *
 * The game is connected to a local socket and the DLL keeps the link to the server
 * underneath; with a server that supports it (cfa_server.py 1.2+) a dropped link is
 * resumed and nothing sent meanwhile is lost (see "resumable session").
 *
 * Log: cfa_redirect.log next to the exe.
 */
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <winhttp.h>
#include <stdio.h>
#include "names.h"

extern FARPROC g_real[];
static HMODULE real_dll;
static int (WINAPI *real_connect)(SOCKET, const struct sockaddr *, int);
static char ini_path[MAX_PATH], log_path[MAX_PATH];

#define OFFICIAL_IP   "78.107.248.143"
#define OFFICIAL_IP_W L"78.107.248.143"
#define OFFICIAL_PORT 14800

static void logmsg(const char *fmt, ...)
{
    FILE *f = fopen(log_path, "a");
    if (!f) return;
    SYSTEMTIME t; GetLocalTime(&t);
    fprintf(f, "%02d:%02d:%02d ", t.wHour, t.wMinute, t.wSecond);
    va_list ap; va_start(ap, fmt); vfprintf(f, fmt, ap); va_end(ap);
    fputc('\n', f);
    fclose(f);
}

static void init_paths(void)
{
    GetModuleFileNameA(NULL, ini_path, MAX_PATH);          /* exe folder */
    char *slash = strrchr(ini_path, '\\');
    if (slash) slash[1] = 0; else ini_path[0] = 0;
    strcpy(log_path, ini_path);
    strcat(ini_path, "cfa_server.ini");
    strcat(log_path, "cfa_redirect.log");
}

static BOOL load_real(void)
{
    char path[MAX_PATH];
    UINT n = GetSystemDirectoryA(path, MAX_PATH);  /* SysWOW64 for a 32-bit process */
    if (!n || n > MAX_PATH - 20) return FALSE;
    strcat(path, "\\wsock32.dll");
    real_dll = LoadLibraryA(path);
    if (!real_dll) return FALSE;
    for (unsigned i = 0; i < sizeof kNames / sizeof *kNames; i++)
        g_real[i] = GetProcAddress(real_dll, kNames[i]);
    real_connect = (void *)GetProcAddress(real_dll, "connect");
    return real_connect != NULL;
}

/* ---------- the game's own "Enter IP" / "Enter port" prompts ----------
 * They are drawn by gm82cfaext.dll, which reads the answer with GetDlgItemTextW.
 * The player types anything (ip, ip:port, a name) and the game gets the
 * "official" 78.107.248.143 / 14800, which turns the lobby on.
 * The real address is remembered and used in connect().
 */
static char typed_host[256];            /* typed during this run */
static int typed_port;
static int have_typed;

static void stash_ip(const wchar_t *w)
{
    char t[300], host[256];
    WideCharToMultiByte(CP_ACP, 0, w, -1, t, sizeof t, NULL, NULL);
    char *p = t;
    while (*p == ' ' || *p == '\t') p++;
    char *e = p + strlen(p);
    while (e > p && (e[-1] == ' ' || e[-1] == '\t')) *--e = 0;
    int port = 0;
    char *colon = strrchr(p, ':');
    if (colon && colon[1] != '/' && !strchr(colon, '/')) { *colon = 0; port = atoi(colon + 1); }
    lstrcpynA(host, p, sizeof host);
    if (!host[0]) { have_typed = 0; return; }
    lstrcpynA(typed_host, host, sizeof typed_host);
    if (port > 0 && port <= 65535) typed_port = port;
    have_typed = 1;
}

/* Which prompt this is: 1 = "Enter IP-address", 2 = "Enter port", 0 = other. */
static BOOL CALLBACK scan_static(HWND c, LPARAM lp)
{
    wchar_t txt[128];
    GetWindowTextW(c, txt, 128);
    if (wcsstr(txt, L"IP-address to connect")) { *(int *)lp = 1; return FALSE; }
    if (wcsstr(txt, L"port to connect"))       { *(int *)lp = 2; return FALSE; }
    return TRUE;
}

/* Hook USER32!GetDlgItemTextW. Hot-patch: the 5 bytes before the function get a
 * jmp to us, and its first 2 bytes (mov edi,edi) a short jump back to them.
 * The original is called at function + 2. */
typedef UINT (WINAPI *gdit_fn)(HWND, int, LPWSTR, int);
static gdit_fn orig_gdit;

static UINT WINAPI my_gdit(HWND dlg, int id, LPWSTR buf, int max)
{
    UINT n = orig_gdit(dlg, id, buf, max);
    if (!buf || max <= 0) return n;
    int kind = 0;
    EnumChildWindows(dlg, scan_static, (LPARAM)&kind);
    if (kind == 1) {
        char a[300];
        WideCharToMultiByte(CP_ACP, 0, buf, -1, a, sizeof a, NULL, NULL);
        typed_port = 0;
        stash_ip(buf);
        logmsg("IP prompt: '%s'", a);
        if (have_typed && lstrcmpA(typed_host, OFFICIAL_IP)) {
            lstrcpynW(buf, OFFICIAL_IP_W, max);
            n = lstrlenW(buf);
        }
    } else if (kind == 2) {
        int port = _wtoi(buf);
        logmsg("port prompt: %d", port);
        if (have_typed && lstrcmpA(typed_host, OFFICIAL_IP)) {
            if (!typed_port && port > 0 && port <= 65535) typed_port = port;
            lstrcpynW(buf, L"14800", max);
            n = lstrlenW(buf);
        }
    }
    return n;
}

static void hook_gdit(void)
{
    unsigned char *p = (unsigned char *)GetProcAddress(GetModuleHandleA("user32.dll"), "GetDlgItemTextW");
    if (!p || p[0] != 0x8B || p[1] != 0xFF) { logmsg("GetDlgItemTextW not hot-patchable"); return; }
    for (int i = 1; i <= 5; i++)
        if (p[-i] != 0xCC && p[-i] != 0x90) { logmsg("no hot-patch room"); return; }
    DWORD old;
    if (!VirtualProtect(p - 5, 7, PAGE_EXECUTE_READWRITE, &old)) return;
    orig_gdit = (gdit_fn)(p + 2);
    p[-5] = 0xE9;
    *(DWORD *)(p - 4) = (DWORD)((unsigned char *)my_gdit - p);
    *(volatile WORD *)p = 0xF9EB;          /* jmp short -7 */
    VirtualProtect(p - 5, 7, old, &old);
    FlushInstructionCache(GetCurrentProcess(), p - 5, 7);
    logmsg("GetDlgItemTextW hooked");
}


/* ---------- link to the server: plain TCP or WebSocket ----------
 * WebSocket for addresses like wss://host[/path], ws://host:port or *.onrender.com
 * (Render and other "HTTP only" hosts), plain TCP for everything else.
 * Either way the game talks to a local socket 127.0.0.1:N and this DLL keeps the
 * link to the server underneath, so a dropped link does not drop the game. */
typedef struct { int secure; char host[256]; int port; char path[256]; } wsurl;

static int parse_ws(const char *in, int port_hint, wsurl *u)
{
    const char *p = in;
    memset(u, 0, sizeof *u);
    if (!_strnicmp(p, "wss://", 6)) { u->secure = 1; p += 6; }
    else if (!_strnicmp(p, "ws://", 5)) { p += 5; }
    else if (!_strnicmp(p, "https://", 8)) { u->secure = 1; p += 8; }
    else if (!_strnicmp(p, "http://", 7)) { p += 7; }
    else if (strstr(in, ".onrender.com")) { u->secure = 1; }
    else return 0;
    const char *slash = strchr(p, '/');
    int hl = slash ? (int)(slash - p) : (int)strlen(p);
    if (hl <= 0 || hl >= (int)sizeof u->host) return 0;
    memcpy(u->host, p, hl);
    char *c = strchr(u->host, ':');
    if (c) { *c = 0; u->port = atoi(c + 1); }
    if (!u->port) u->port = (port_hint && port_hint != OFFICIAL_PORT) ? port_hint : (u->secure ? 443 : 80);
    lstrcpynA(u->path, slash ? slash : "/", sizeof u->path);
    return 1;
}

/* A small always-on-top notice ("Waking up the server...", "Reconnecting..."). */
static HANDLE ui_thr;
static volatile HWND ui_wnd;
static const char *ui_text;

static DWORD WINAPI ui_proc(LPVOID arg)
{
    (void)arg;
    int w = 460, h = 70;
    ui_wnd = CreateWindowExA(WS_EX_TOPMOST | WS_EX_TOOLWINDOW, "STATIC", ui_text,
        WS_POPUP | WS_BORDER | WS_VISIBLE | SS_CENTERIMAGE | SS_CENTER,
        (GetSystemMetrics(SM_CXSCREEN) - w) / 2, (GetSystemMetrics(SM_CYSCREEN) - h) / 2,
        w, h, NULL, NULL, NULL, NULL);
    MSG m;
    while (GetMessageA(&m, NULL, 0, 0) > 0) { TranslateMessage(&m); DispatchMessageA(&m); }
    if (ui_wnd) DestroyWindow(ui_wnd);
    ui_wnd = NULL;
    return 0;
}

static void ui_show(const char *text)
{
    if (ui_thr) return;
    ui_text = text;
    ui_thr = CreateThread(NULL, 0, ui_proc, NULL, 0, NULL);
}

static void ui_hide(void)
{
    if (!ui_thr) return;
    for (int i = 0; i < 100 && !ui_wnd; i++) Sleep(20);   /* let it create its queue */
    PostThreadMessageA(GetThreadId(ui_thr), WM_QUIT, 0, 0);
    WaitForSingleObject(ui_thr, 2000);
    CloseHandle(ui_thr);
    ui_thr = NULL;
}

static HINTERNET ws_try(HINTERNET ses, const wsurl *u, DWORD *status, HINTERNET *con_out)
{
    wchar_t host[256], path[256];
    MultiByteToWideChar(CP_UTF8, 0, u->host, -1, host, 256);
    MultiByteToWideChar(CP_UTF8, 0, u->path, -1, path, 256);
    HINTERNET con = WinHttpConnect(ses, host, (INTERNET_PORT)u->port, 0), req = NULL, ws = NULL;
    *status = 0;
    *con_out = NULL;
    if (!con) return NULL;
    req = WinHttpOpenRequest(con, L"GET", path, NULL, WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES,
                             u->secure ? WINHTTP_FLAG_SECURE : 0);
    if (req && WinHttpSetOption(req, WINHTTP_OPTION_UPGRADE_TO_WEB_SOCKET, NULL, 0)
        && WinHttpSendRequest(req, WINHTTP_NO_ADDITIONAL_HEADERS, 0, NULL, 0, 0, 0)
        && WinHttpReceiveResponse(req, NULL)) {
        DWORD len = sizeof *status;
        WinHttpQueryHeaders(req, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                            WINHTTP_HEADER_NAME_BY_INDEX, status, &len, WINHTTP_NO_HEADER_INDEX);
        if (*status == 101) ws = WinHttpWebSocketCompleteUpgrade(req, 0);
    }
    if (req) WinHttpCloseHandle(req);
    if (ws) *con_out = con; else WinHttpCloseHandle(con);
    return ws;
}

/* ---------- resumable session ----------
 * The server (cfa_server.py with sessions) is greeted with
 *     "CFAR" ver token[16] received[u64]          (token all zeros = new session)
 * and then both sides exchange frames  type u8, len u32 LE, data:
 *     2 WELCOME token + received   3 CLOSE   4 DATA   5 ACK received   6 PING   7 PONG   8 BYE
 * Each side counts the bytes of the other's game stream it got, keeps what it sent
 * until acknowledged, and after a reconnect resends what the other side missed.
 * The game sees a pause, not a disconnect. A server without sessions does not answer
 * the greeting; then the link is reopened as a plain pipe ("legacy", no resume). */
enum { F_WELCOME = 2, F_CLOSE = 3, F_DATA = 4, F_ACK = 5, F_PING = 6, F_PONG = 7, F_BYE = 8 };
#define RESUME_FOR_MS   120000      /* the server holds the player for 150 s */
#define DEAD_AFTER_MS   12000       /* nothing from the server for this long = the link is dead */
#define PING_EVERY_MS   4000
#define CHUNK           65536

typedef struct {
    int is_ws;
    wsurl u;                        /* WebSocket target */
    struct sockaddr_in addr;        /* TCP target */
    HINTERNET ses;
    CRITICAL_SECTION cs;
    SOCKET tcp;                     /* current link: one of these */
    HINTERNET ws, ws_con;
    volatile LONG up;               /* the link is usable for sending */
    char rx[CHUNK]; DWORD rx_len, rx_pos;   /* WebSocket receive buffer (net thread) */
    int legacy;
    unsigned char token[16];
    unsigned long long rcv, acked;  /* server stream: received, last acknowledged */
    char *out; size_t out_len, out_cap;     /* game stream sent but not acknowledged */
    unsigned long long out_base;            /* stream offset of out[0] */
    volatile DWORD last_rx;
    DWORD last_ping, last_tx;
    SOCKET lst, loc;
    volatile LONG over;
} session;

static session S;                   /* one game connection per run */

static int link_open(void)
{
    if (S.is_ws) {
        DWORD status;
        HINTERNET con;
        HINTERNET ws = ws_try(S.ses, &S.u, &status, &con);
        if (!ws) { logmsg("websocket %s:%d%s not ready (http %lu, err %lu)", S.u.host, S.u.port, S.u.path, status, GetLastError()); return 0; }
        EnterCriticalSection(&S.cs);
        S.ws = ws; S.ws_con = con; S.rx_len = S.rx_pos = 0;
        LeaveCriticalSection(&S.cs);
    } else {
        SOCKET s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        if (s == INVALID_SOCKET) return 0;
        u_long nb = 1;
        ioctlsocket(s, FIONBIO, &nb);
        real_connect(s, (struct sockaddr *)&S.addr, sizeof S.addr);
        fd_set wf, ef; FD_ZERO(&wf); FD_SET(s, &wf); FD_ZERO(&ef); FD_SET(s, &ef);
        struct timeval tv = {5, 0};
        int err = 0, el = sizeof err;
        if (select(0, NULL, &wf, &ef, &tv) <= 0 || FD_ISSET(s, &ef)
            || getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&err, &el) || err) {
            logmsg("tcp %s:%d not reachable (%d)", inet_ntoa(S.addr.sin_addr), ntohs(S.addr.sin_port), err ? err : WSAGetLastError());
            closesocket(s);
            return 0;
        }
        nb = 0;
        ioctlsocket(s, FIONBIO, &nb);
        int one = 1;
        setsockopt(s, IPPROTO_TCP, TCP_NODELAY, (char *)&one, sizeof one);
        EnterCriticalSection(&S.cs);
        S.tcp = s;
        LeaveCriticalSection(&S.cs);
    }
    S.last_rx = GetTickCount();
    return 1;
}

/* Break the link from any thread; the net thread notices and cleans up. */
static void link_abort(void)
{
    EnterCriticalSection(&S.cs);
    S.up = 0;
    if (S.tcp != INVALID_SOCKET) shutdown(S.tcp, SD_BOTH);
    if (S.ws) { WinHttpCloseHandle(S.ws); S.ws = NULL; }    /* cancels a pending receive */
    LeaveCriticalSection(&S.cs);
}

static void link_close(void)
{
    EnterCriticalSection(&S.cs);
    S.up = 0;
    if (S.tcp != INVALID_SOCKET) { closesocket(S.tcp); S.tcp = INVALID_SOCKET; }
    if (S.ws) { WinHttpCloseHandle(S.ws); S.ws = NULL; }
    if (S.ws_con) { WinHttpCloseHandle(S.ws_con); S.ws_con = NULL; }
    LeaveCriticalSection(&S.cs);
}

/* Send raw bytes on the link. Caller holds S.cs. */
static int link_write(const void *data, DWORD n)
{
    const char *p = data;
    if (S.is_ws) {
        if (!S.ws) return 0;
        while (n) {
            DWORD k = n > CHUNK ? CHUNK : n;
            if (WinHttpWebSocketSend(S.ws, WINHTTP_WEB_SOCKET_BINARY_MESSAGE_BUFFER_TYPE, (PVOID)p, k) != NO_ERROR) return 0;
            p += k; n -= k;
        }
        return 1;
    }
    if (S.tcp == INVALID_SOCKET) return 0;
    while (n) {
        int k = send(S.tcp, p, (int)n, 0);
        if (k <= 0) return 0;
        p += k; n -= k;
    }
    return 1;
}

/* One frame, split into DATA-sized pieces. Caller holds S.cs. */
static int send_frame(int type, const void *data, DWORD n)
{
    const char *p = data;
    do {
        DWORD k = n > CHUNK ? CHUNK : n;
        unsigned char h[5] = {(unsigned char)type};
        memcpy(h + 1, &k, 4);
        if (!link_write(h, 5) || (k && !link_write(p, k))) return 0;
        p += k; n -= k;
    } while (n);
    S.last_tx = GetTickCount();
    return 1;
}

/* Read some bytes from the link (net thread only). Returns count, 0 = link gone. */
static int link_read_some(char *dst, int max)
{
    if (!S.is_ws) {
        SOCKET s = S.tcp;
        int k = s == INVALID_SOCKET ? -1 : recv(s, dst, max, 0);
        return k > 0 ? k : 0;
    }
    while (S.rx_pos >= S.rx_len) {
        HINTERNET ws = S.ws;
        DWORD got = 0;
        WINHTTP_WEB_SOCKET_BUFFER_TYPE ty;
        if (!ws || WinHttpWebSocketReceive(ws, S.rx, sizeof S.rx, &got, &ty) != NO_ERROR) return 0;
        if (ty == WINHTTP_WEB_SOCKET_CLOSE_BUFFER_TYPE) return 0;
        if (ty == WINHTTP_WEB_SOCKET_BINARY_MESSAGE_BUFFER_TYPE || ty == WINHTTP_WEB_SOCKET_BINARY_FRAGMENT_BUFFER_TYPE) {
            S.rx_len = got; S.rx_pos = 0;
        }
    }
    int k = (int)(S.rx_len - S.rx_pos);
    if (k > max) k = max;
    memcpy(dst, S.rx + S.rx_pos, k);
    S.rx_pos += k;
    return k;
}

static int link_read(void *dst, int n)
{
    char *p = dst;
    while (n > 0) {
        int k = link_read_some(p, n);
        if (!k) return 0;
        p += k; n -= k;
        S.last_rx = GetTickCount();
    }
    return 1;
}

/* Drop what the server has acknowledged. Caller holds S.cs. */
static void out_ack(unsigned long long off)
{
    if (off > S.out_base && off <= S.out_base + S.out_len) {
        size_t k = (size_t)(off - S.out_base);
        memmove(S.out, S.out + k, S.out_len - k);
        S.out_len -= k;
        S.out_base = off;
    }
}

static int out_add(const char *p, int n)
{
    if (S.out_len + n > S.out_cap) {
        size_t cap = S.out_cap ? S.out_cap : 65536;
        while (cap < S.out_len + n) cap *= 2;
        char *q = realloc(S.out, cap);
        if (!q) return 0;
        S.out = q; S.out_cap = cap;
    }
    memcpy(S.out + S.out_len, p, n);
    S.out_len += n;
    return 1;
}

/* Greeting + answer, with a watchdog so a silent server cannot hang us.
 * Returns 1 = welcome, 0 = no/odd answer (old server or dead link), -1 = session refused. */
static HANDLE hs_done;
static DWORD WINAPI hs_watch(LPVOID arg)
{
    (void)arg;
    if (WaitForSingleObject(hs_done, 6000) == WAIT_TIMEOUT) link_abort();
    return 0;
}

static int handshake(void)
{
    unsigned char hello[29], h[5], body[24];
    memcpy(hello, "CFAR", 4);
    hello[4] = 1;
    memcpy(hello + 5, S.token, 16);
    memcpy(hello + 21, &S.rcv, 8);
    ResetEvent(hs_done);
    HANDLE w = CreateThread(NULL, 0, hs_watch, NULL, 0, NULL);
    EnterCriticalSection(&S.cs);
    int ok = link_write(hello, sizeof hello);
    LeaveCriticalSection(&S.cs);
    int rc = 0;
    if (ok && link_read(h, 5)) {
        DWORD n; memcpy(&n, h + 1, 4);
        if (h[0] == F_CLOSE) rc = -1;
        else if (h[0] == F_WELCOME && n == 24 && link_read(body, 24)) rc = 1;
    }
    SetEvent(hs_done);
    WaitForSingleObject(w, INFINITE);
    CloseHandle(w);
    if (rc == 1) {
        unsigned long long srv_rcv;
        memcpy(S.token, body, 16);
        memcpy(&srv_rcv, body + 16, 8);
        EnterCriticalSection(&S.cs);
        out_ack(srv_rcv);
        S.acked = S.rcv;
        S.up = 1;
        if (S.out_len && !send_frame(F_DATA, S.out, (DWORD)S.out_len)) S.up = 0;   /* what the server missed */
        S.last_ping = GetTickCount();
        LeaveCriticalSection(&S.cs);
        if (!S.up) rc = 0;
    }
    return rc;
}

/* Lost link -> try to resume for RESUME_FOR_MS. */
static int reconnect(void)
{
    DWORD start = GetTickCount();
    logmsg("link lost, reconnecting");
    ui_show("Connection lost. Reconnecting...\nThe game continues as soon as it is back.");
    int rc = 0;
    while (!S.over && GetTickCount() - start < RESUME_FOR_MS) {
        if (link_open()) {
            rc = handshake();
            if (rc == 1) break;
            link_close();
            if (rc < 0) { logmsg("server ended the session"); break; }
        }
        Sleep(2000);
    }
    ui_hide();
    if (rc == 1) logmsg("resumed after %lu ms, resent %u bytes", GetTickCount() - start, (unsigned)S.out_len);
    else if (!rc) logmsg("could not reconnect");
    return rc == 1;
}

static DWORD WINAPI net_thread(LPVOID arg)          /* server -> game */
{
    (void)arg;
    static char buf[CHUNK];
    while (!S.over) {
        if (S.legacy) {
            int k = link_read_some(buf, sizeof buf);
            if (!k) break;
            S.last_rx = GetTickCount();
            if (send(S.loc, buf, k, 0) != k) break;
            continue;
        }
        unsigned char h[5];
        DWORD n;
        if (!link_read(h, 5)) goto lost;
        memcpy(&n, h + 1, 4);
        if (h[0] == F_DATA) {
            while (n) {
                int k = link_read_some(buf, n > sizeof buf ? (int)sizeof buf : (int)n);
                if (!k) goto lost;
                S.last_rx = GetTickCount();
                for (int off = 0; off < k; ) {
                    int m = send(S.loc, buf + off, k - off, 0);
                    if (m <= 0) { S.over = 1; goto done; }     /* the game is gone */
                    off += m;
                }
                EnterCriticalSection(&S.cs);
                S.rcv += k;
                LeaveCriticalSection(&S.cs);
                n -= k;
            }
        } else {
            if (n > sizeof buf || (n && !link_read(buf, (int)n))) goto lost;
            if (h[0] == F_ACK && n == 8) {
                unsigned long long off; memcpy(&off, buf, 8);
                EnterCriticalSection(&S.cs); out_ack(off); LeaveCriticalSection(&S.cs);
            } else if (h[0] == F_PING) {
                EnterCriticalSection(&S.cs);
                if (S.up && !send_frame(F_PONG, NULL, 0)) S.up = 0;
                LeaveCriticalSection(&S.cs);
            } else if (h[0] == F_CLOSE) {
                logmsg("server closed the session");
                S.over = 1;
                break;
            }
        }
        continue;
lost:
        link_close();
        if (S.over || !reconnect()) { S.over = 1; break; }
    }
done:
    link_close();
    shutdown(S.loc, SD_SEND);                        /* the game sees "Disconnected" */
    return 0;
}

static void session_bye(const char *why);

static DWORD WINAPI game_thread(LPVOID arg)         /* game -> server, acks, pings */
{
    (void)arg;
    static char buf[CHUNK];
    S.loc = accept(S.lst, NULL, NULL);
    closesocket(S.lst);
    if (S.loc == INVALID_SOCKET) { link_close(); return 0; }
    int one = 1;
    setsockopt(S.loc, IPPROTO_TCP, TCP_NODELAY, (char *)&one, sizeof one);
    HANDLE net = CreateThread(NULL, 0, net_thread, NULL, 0, NULL);
    while (!S.over) {
        fd_set rf; FD_ZERO(&rf); FD_SET(S.loc, &rf);
        struct timeval tv = {1, 0};
        int r = select(0, &rf, NULL, NULL, &tv);
        if (r < 0) break;
        DWORD now = GetTickCount();
        if (r > 0) {
            int n = recv(S.loc, buf, sizeof buf, 0);
            if (n <= 0) {                            /* the game closed: end the session for real */
                session_bye("game closed its socket");
                break;
            }
            int failed = 0;                          /* while the link is down it just waits in out */
            EnterCriticalSection(&S.cs);
            if (S.legacy) {
                if (!link_write(buf, n)) S.up = 0;
                S.last_tx = now;
            } else if (!out_add(buf, n)) {
                S.over = 1;
            } else if (S.up && !send_frame(F_DATA, buf, n)) {
                S.up = 0;
                failed = 1;
            }
            LeaveCriticalSection(&S.cs);
            if (failed) link_abort();
            continue;
        }
        EnterCriticalSection(&S.cs);
        int dead = 0;
        if (S.up && !S.legacy) {
            if (S.rcv != S.acked) {
                if (send_frame(F_ACK, &S.rcv, 8)) S.acked = S.rcv; else S.up = 0;
            }
            if (S.up && now - S.last_ping >= PING_EVERY_MS) {
                if (!send_frame(F_PING, NULL, 0)) S.up = 0;
                S.last_ping = now;
            }
            dead = !S.up || now - S.last_rx > DEAD_AFTER_MS;
        } else if (S.up && S.legacy && S.is_ws && now - S.last_tx > 60000) {
            /* Render sleeps without inbound messages; an old server ignores text */
            WinHttpWebSocketSend(S.ws, WINHTTP_WEB_SOCKET_UTF8_MESSAGE_BUFFER_TYPE, "ka", 2);
            S.last_tx = now;
        }
        LeaveCriticalSection(&S.cs);
        if (dead && !S.over) {
            logmsg("no answer from the server for %lu ms", now - S.last_rx);
            link_abort();
        }
    }
    S.over = 1;
    link_abort();
    WaitForSingleObject(net, 5000);
    CloseHandle(net);
    closesocket(S.loc);
    logmsg("session ended");
    return 0;                                         /* buffers are not freed: one session per run */
}

/* Closing the game kills the process before our threads can say goodbye, and the
 * opponent would wait for a player who is not coming back. So the game window is
 * watched on the game's own thread: when it is destroyed, BYE goes out right there. */
static HWND game_wnd;
static HHOOK bye_hook;
static volatile LONG bye_sent;
static long best_area;

static BOOL CALLBACK pick_game_wnd(HWND w, LPARAM lp)
{
    (void)lp;
    RECT r;
    if (IsWindowVisible(w) && GetWindowRect(w, &r)) {
        long a = (r.right - r.left) * (r.bottom - r.top);
        if (a > best_area) { best_area = a; game_wnd = w; }
    }
    return TRUE;
}

static void session_bye(const char *why)
{
    if (InterlockedExchange(&bye_sent, 1)) return;
    EnterCriticalSection(&S.cs);
    if (S.up && !S.legacy) send_frame(F_BYE, NULL, 0);
    S.over = 1;
    LeaveCriticalSection(&S.cs);
    logmsg("goodbye sent (%s)", why);
}

static LRESULT CALLBACK bye_proc(int code, WPARAM wp, LPARAM lp)
{
    if (code == HC_ACTION) {
        const CWPSTRUCT *c = (const CWPSTRUCT *)lp;
        if (c->message == WM_DESTROY && game_wnd && c->hwnd == game_wnd)
            session_bye("game window closed");
    }
    return CallNextHookEx(bye_hook, code, wp, lp);
}

static void watch_game_window(void)             /* called on the game's thread (inside connect) */
{
    best_area = 0;
    game_wnd = NULL;
    EnumThreadWindows(GetCurrentThreadId(), pick_game_wnd, 0);
    if (game_wnd && !bye_hook)
        bye_hook = SetWindowsHookExA(WH_CALLWNDPROC, bye_proc, NULL, GetCurrentThreadId());
    logmsg("game window %p, %s", (void *)game_wnd, bye_hook ? "watched" : "not watched");
}

/* Open the link (waking a sleeping WebSocket host), greet the server, start the pumps.
 * out receives the local address to connect the game to. */
static int session_start(int is_ws, const wsurl *u, const struct sockaddr_in *addr, struct sockaddr_in *out)
{
    memset(&S, 0, sizeof S);
    InitializeCriticalSection(&S.cs);
    S.tcp = S.lst = S.loc = INVALID_SOCKET;
    S.is_ws = is_ws;
    if (is_ws) S.u = *u; else S.addr = *addr;
    if (!hs_done) hs_done = CreateEventA(NULL, TRUE, FALSE, NULL);
    if (is_ws) {
        S.ses = WinHttpOpen(L"CFA-redirector/1.2", WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY,
                            WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
        if (!S.ses) S.ses = WinHttpOpen(L"CFA-redirector/1.2", WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
                                        WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
        if (!S.ses) { logmsg("WinHttpOpen failed %lu", GetLastError()); return 0; }
        /* receive 20 s: the server pings every 5 s, so silence that long means a dead link */
        WinHttpSetTimeouts(S.ses, 10000, 10000, 15000, 20000);
    }
    DWORD start = GetTickCount();
    int opened = 0;
    for (;;) {
        if (link_open()) { opened = 1; break; }
        if (!is_ws || GetTickCount() - start > 180000) break;
        ui_show("Waking up the server... this can take about a minute.");
        Sleep(3000);
    }
    ui_hide();
    if (!opened) {
        MessageBoxA(NULL, "The server did not answer. Check the address or try again later.", "CFA", MB_ICONERROR);
        return 0;
    }
    int hs = handshake();
    if (hs < 0) { link_close(); return 0; }
    if (hs == 0) {                                     /* an older server: plain pipe, no resume */
        link_close();
        if (!link_open()) return 0;
        S.legacy = 1;
        S.up = 1;
        logmsg("server has no resumable sessions, plain connection");
    } else {
        logmsg("resumable session started");
    }
    S.lst = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    struct sockaddr_in a = {0};
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    int al = sizeof a;
    if (S.lst == INVALID_SOCKET || bind(S.lst, (struct sockaddr *)&a, sizeof a)
        || listen(S.lst, 1) || getsockname(S.lst, (struct sockaddr *)&a, &al)) {
        logmsg("local listener failed %d", WSAGetLastError());
        link_close();
        return 0;
    }
    CloseHandle(CreateThread(NULL, 0, game_thread, NULL, 0, NULL));
    if (!S.legacy) watch_game_window();
    *out = a;
    return 1;
}

/* Where to connect: what was typed into the game's prompt, else host:port from the ini.
 * Returns 1 = connect the game to *out, 0 = leave the connection as is, -1 = fail it. */
static int target(struct sockaddr_in *out)
{
    char host[256];
    int port;
    if (have_typed && lstrcmpA(typed_host, OFFICIAL_IP)) {
        lstrcpynA(host, typed_host, sizeof host);
        port = typed_port ? typed_port : OFFICIAL_PORT;
    } else {
        GetPrivateProfileStringA("server", "host", "", host, sizeof host, ini_path);
        port = GetPrivateProfileIntA("server", "port", OFFICIAL_PORT, ini_path);
    }
    if (!host[0] || !lstrcmpA(host, OFFICIAL_IP) || port <= 0 || port > 65535) {
        logmsg("no custom server chosen, connecting as is");
        return 0;
    }
    wsurl u;
    struct sockaddr_in addr = {0};
    int is_ws = parse_ws(host, port, &u);
    if (!is_ws) {
        struct addrinfo hints = {0}, *res = NULL;
        hints.ai_family = AF_INET;
        hints.ai_socktype = SOCK_STREAM;
        int rc = getaddrinfo(host, NULL, &hints, &res);
        if (rc || !res) {
            logmsg("cannot resolve %s (error %d)", host, rc);
            MessageBoxA(NULL, "Cannot find this server address.", "CFA", MB_ICONERROR);
            return -1;
        }
        addr = *(struct sockaddr_in *)res->ai_addr;
        addr.sin_port = htons((u_short)port);
        freeaddrinfo(res);
        logmsg("server %s (%s):%d", host, inet_ntoa(addr.sin_addr), port);
    } else {
        logmsg("server %s://%s:%d%s", u.secure ? "wss" : "ws", u.host, u.port, u.path);
    }
    if (!session_start(is_ws, &u, &addr, out)) return -1;
    char num[16];
    wsprintfA(num, "%d", port);
    WritePrivateProfileStringA("server", "host", host, ini_path);   /* remember */
    WritePrivateProfileStringA("server", "port", num, ini_path);
    logmsg("game -> 127.0.0.1:%d -> server", ntohs(out->sin_port));
    return 1;
}

int WINAPI my_connect(SOCKET s, const struct sockaddr *name, int namelen)
{
    if (name && namelen >= (int)sizeof(struct sockaddr_in) && name->sa_family == AF_INET) {
        const struct sockaddr_in *in = (const struct sockaddr_in *)name;
        if (in->sin_addr.s_addr == inet_addr(OFFICIAL_IP) && ntohs(in->sin_port) == OFFICIAL_PORT) {
            struct sockaddr_in to;
            int t = target(&to);
            if (t > 0)
                return real_connect(s, (const struct sockaddr *)&to, sizeof to);
            if (t < 0) { WSASetLastError(WSAECONNREFUSED); return SOCKET_ERROR; }
        }
    }
    return real_connect(s, name, namelen);
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r)
{
    (void)r;
    if (reason == DLL_PROCESS_DETACH && r && !bye_sent && S.up && !S.legacy && !S.is_ws
        && S.tcp != INVALID_SOCKET) {
        /* process exit without a window close: other threads are gone, no locks here */
        unsigned char bye[5] = {F_BYE, 0, 0, 0, 0};
        send(S.tcp, (char *)bye, 5, 0);
    }
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(h);
        init_paths();
        logmsg("wsock32 proxy loaded");
        hook_gdit();
        if (!load_real()) {
            MessageBoxA(NULL, "cfa wsock32 proxy: cannot load system wsock32.dll", "CFA", MB_ICONERROR);
            return FALSE;
        }
    }
    return TRUE;
}
