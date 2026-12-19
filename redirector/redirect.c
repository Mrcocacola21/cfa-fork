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


/* ---------- WebSocket tunnel (Render and other "HTTP only" hosts) ----------
 * Addresses like wss://host[/path], ws://host:port or *.onrender.com.
 * The game connects to a local socket 127.0.0.1:N and we move the bytes as
 * binary WebSocket messages. A sleeping server is woken by retrying for up to ~3 minutes. */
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

static HWND wait_wnd;
static DWORD WINAPI wait_ui(LPVOID arg)
{
    (void)arg;
    int w = 420, h = 70;
    wait_wnd = CreateWindowExA(WS_EX_TOPMOST | WS_EX_TOOLWINDOW, "STATIC",
        "  Waking up the server... this can take about a minute.",
        WS_POPUP | WS_BORDER | WS_VISIBLE | SS_CENTERIMAGE,
        (GetSystemMetrics(SM_CXSCREEN) - w) / 2, (GetSystemMetrics(SM_CYSCREEN) - h) / 2,
        w, h, NULL, NULL, NULL, NULL);
    MSG m;
    while (GetMessageA(&m, NULL, 0, 0) > 0) { TranslateMessage(&m); DispatchMessageA(&m); }
    return 0;
}

static HINTERNET ws_try(HINTERNET ses, const wsurl *u, DWORD *status)
{
    wchar_t host[256], path[256];
    MultiByteToWideChar(CP_UTF8, 0, u->host, -1, host, 256);
    MultiByteToWideChar(CP_UTF8, 0, u->path, -1, path, 256);
    HINTERNET con = WinHttpConnect(ses, host, (INTERNET_PORT)u->port, 0), req = NULL, ws = NULL;
    *status = 0;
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
    if (!ws) WinHttpCloseHandle(con);   /* on success con lives on with ws */
    return ws;
}

typedef struct { SOCKET lst, loc; HINTERNET ws; volatile LONG dead; } tunnel;

static DWORD WINAPI ws_down(LPVOID arg)      /* server -> game */
{
    tunnel *t = arg;
    static char buf[65536];
    for (;;) {
        DWORD got = 0;
        WINHTTP_WEB_SOCKET_BUFFER_TYPE ty;
        if (WinHttpWebSocketReceive(t->ws, buf, sizeof buf, &got, &ty) != NO_ERROR) break;
        if (ty == WINHTTP_WEB_SOCKET_CLOSE_BUFFER_TYPE) break;
        if (ty == WINHTTP_WEB_SOCKET_BINARY_MESSAGE_BUFFER_TYPE || ty == WINHTTP_WEB_SOCKET_BINARY_FRAGMENT_BUFFER_TYPE) {
            for (DWORD off = 0; off < got; ) {
                int n = send(t->loc, buf + off, (int)(got - off), 0);
                if (n <= 0) goto out;
                off += n;
            }
        }
    }
out:
    InterlockedExchange(&t->dead, 1);
    shutdown(t->loc, SD_BOTH);
    return 0;
}

static DWORD WINAPI ws_up(LPVOID arg)        /* game -> server (+ keepalive) */
{
    tunnel *t = arg;
    static char buf[65536];
    t->loc = accept(t->lst, NULL, NULL);
    closesocket(t->lst);
    if (t->loc == INVALID_SOCKET) { WinHttpWebSocketClose(t->ws, 1000, NULL, 0); return 0; }
    int one = 1;
    setsockopt(t->loc, IPPROTO_TCP, TCP_NODELAY, (char *)&one, sizeof one);
    CloseHandle(CreateThread(NULL, 0, ws_down, t, 0, NULL));
    DWORD last = GetTickCount();
    while (!t->dead) {
        fd_set rf; FD_ZERO(&rf); FD_SET(t->loc, &rf);
        struct timeval tv = {20, 0};
        int r = select(0, &rf, NULL, NULL, &tv);
        if (r < 0) break;
        if (r == 0) {                          /* Render sleeps without inbound messages */
            if (GetTickCount() - last > 60000) {
                if (WinHttpWebSocketSend(t->ws, WINHTTP_WEB_SOCKET_UTF8_MESSAGE_BUFFER_TYPE, "ka", 2) != NO_ERROR) break;
                last = GetTickCount();
            }
            continue;
        }
        int n = recv(t->loc, buf, sizeof buf, 0);
        if (n <= 0) break;
        if (WinHttpWebSocketSend(t->ws, WINHTTP_WEB_SOCKET_BINARY_MESSAGE_BUFFER_TYPE, buf, n) != NO_ERROR) break;
        last = GetTickCount();
    }
    InterlockedExchange(&t->dead, 1);
    WinHttpWebSocketClose(t->ws, 1000, NULL, 0);
    closesocket(t->loc);
    logmsg("websocket tunnel closed");
    return 0;                                   /* tunnel/handles are not freed: one session per run, negligible */
}

/* Open the tunnel; out receives the local address to connect the game to. */
static int ws_tunnel(const wsurl *u, struct sockaddr_in *out)
{
    HINTERNET ses = WinHttpOpen(L"CFA-redirector/1.1", WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY,
                                WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
    if (!ses) ses = WinHttpOpen(L"CFA-redirector/1.1", WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
                                WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
    if (!ses) { logmsg("WinHttpOpen failed %lu", GetLastError()); return 0; }
    WinHttpSetTimeouts(ses, 15000, 15000, 30000, 0);
    HINTERNET ws = NULL;
    HANDLE ui = NULL;
    DWORD start = GetTickCount(), status = 0;
    for (int i = 0; ; i++) {
        ws = ws_try(ses, u, &status);
        if (ws) break;
        logmsg("websocket %s:%d%s not ready (try %d, http %lu, err %lu)", u->host, u->port, u->path,
               i + 1, status, GetLastError());
        if (GetTickCount() - start > 180000) break;
        if (!ui) ui = CreateThread(NULL, 0, wait_ui, NULL, 0, NULL);
        Sleep(3000);
    }
    if (ui) { if (wait_wnd) PostMessageA(wait_wnd, WM_CLOSE, 0, 0); PostThreadMessageA(GetThreadId(ui), WM_QUIT, 0, 0); CloseHandle(ui); }
    if (!ws) {
        MessageBoxA(NULL, "The server did not answer. Check the address or try again later.", "CFA", MB_ICONERROR);
        return 0;
    }
    WinHttpSetTimeouts(ses, 0, 0, 0, 0);
    tunnel *t = calloc(1, sizeof *t);
    t->ws = ws;
    t->lst = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    struct sockaddr_in a = {0};
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    int al = sizeof a;
    if (t->lst == INVALID_SOCKET || bind(t->lst, (struct sockaddr *)&a, sizeof a)
        || listen(t->lst, 1) || getsockname(t->lst, (struct sockaddr *)&a, &al)) {
        logmsg("local listener failed %d", WSAGetLastError());
        return 0;
    }
    CloseHandle(CreateThread(NULL, 0, ws_up, t, 0, NULL));
    *out = a;
    logmsg("websocket tunnel %s://%s:%d%s via 127.0.0.1:%d", u->secure ? "wss" : "ws",
           u->host, u->port, u->path, ntohs(a.sin_port));
    return 1;
}

/* Where to connect: what was typed into the game's prompt, else host:port from the ini. */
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
    if (parse_ws(host, port, &u)) {
        if (!ws_tunnel(&u, out)) return 0;
        char num[16];
        wsprintfA(num, "%d", port);
        WritePrivateProfileStringA("server", "host", host, ini_path);
        WritePrivateProfileStringA("server", "port", num, ini_path);
        return 1;
    }
    struct addrinfo hints = {0}, *res = NULL;
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    int rc = getaddrinfo(host, NULL, &hints, &res);
    if (rc || !res) {
        logmsg("cannot resolve %s (error %d)", host, rc);
        MessageBoxA(NULL, "Cannot find this server address.", "CFA", MB_ICONERROR);
        return 0;
    }
    *out = *(struct sockaddr_in *)res->ai_addr;
    out->sin_port = htons((u_short)port);
    freeaddrinfo(res);
    char num[16];
    wsprintfA(num, "%d", port);
    WritePrivateProfileStringA("server", "host", host, ini_path);   /* remember */
    WritePrivateProfileStringA("server", "port", num, ini_path);
    logmsg("redirect %s:%d -> %s (%s):%d", OFFICIAL_IP, OFFICIAL_PORT, host,
           inet_ntoa(out->sin_addr), port);
    return 1;
}

int WINAPI my_connect(SOCKET s, const struct sockaddr *name, int namelen)
{
    if (name && namelen >= (int)sizeof(struct sockaddr_in) && name->sa_family == AF_INET) {
        const struct sockaddr_in *in = (const struct sockaddr_in *)name;
        if (in->sin_addr.s_addr == inet_addr(OFFICIAL_IP) && ntohs(in->sin_port) == OFFICIAL_PORT) {
            struct sockaddr_in to;
            if (target(&to))
                return real_connect(s, (const struct sockaddr *)&to, sizeof to);
        }
    }
    return real_connect(s, name, namelen);
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r)
{
    (void)r;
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
