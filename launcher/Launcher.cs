// CFA Launcher: updates Vanguard.exe even when the player's DNS cannot resolve
// cardfight.ru, then starts the game. See README.md in this folder.
// C# 5 / .NET Framework 4.x only, so it builds with the csc.exe shipped in Windows.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Authentication;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("CFA Launcher")]
[assembly: AssemblyProduct("CFA Launcher")]
[assembly: AssemblyVersion("1.0.0.0")]

class NotFoundException : Exception { public NotFoundException(string m) : base(m) { } }
class CancelledException : Exception { }

// Minimal HTTPS client. It connects to an address found by DNS-over-HTTPS, while the
// TLS name and certificate check still use the real host name.
class Response : IDisposable
{
    public int Status;
    public Dictionary<string, string> Headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
    public Stream Body;
    public TcpClient Client;

    public string Header(string name) { string v; return Headers.TryGetValue(name, out v) ? v : ""; }

    public long Length
    {
        get { long n; return long.TryParse(Header("Content-Length"), out n) ? n : -1; }
    }

    public void Dispose()
    {
        if (Body != null) Body.Dispose();
        if (Client != null) Client.Close();
    }
}

static class Net
{
    const int TimeoutMs = 20000;
    static readonly Dictionary<string, List<IPAddress>> cache = new Dictionary<string, List<IPAddress>>();

    // resolver address, its certificate name, path
    static readonly string[][] Doh = {
        new[] { "1.1.1.1", "cloudflare-dns.com", "/dns-query?type=A&name=" },
        new[] { "8.8.8.8", "dns.google", "/resolve?type=A&name=" },
    };

    static List<IPAddress> Resolve(string host)
    {
        List<IPAddress> ips;
        if (cache.TryGetValue(host, out ips)) return ips;
        ips = new List<IPAddress>();
        foreach (string[] d in Doh)
        {
            try
            {
                using (Response r = Send(IPAddress.Parse(d[0]), d[1], d[2] + host, "GET", 8000))
                {
                    if (r.Status != 200) throw new IOException("HTTP " + r.Status);
                    foreach (Match m in Regex.Matches(ReadText(r), "\"type\"\\s*:\\s*1\\s*,[^}]*?\"data\"\\s*:\\s*\"([0-9.]+)\""))
                        ips.Add(IPAddress.Parse(m.Groups[1].Value));
                }
                if (ips.Count > 0) break;
            }
            catch (CancelledException) { throw; }
            catch (Exception e) { Log.Write("DoH " + d[1] + " failed: " + e.Message); }
        }
        // the system resolver is the last resort, e.g. where DoH is blocked
        try
        {
            foreach (IPAddress ip in Dns.GetHostAddresses(host))
                if (ip.AddressFamily == AddressFamily.InterNetwork && !ips.Contains(ip)) ips.Add(ip);
        }
        catch (SocketException) { }
        if (ips.Count == 0) throw new IOException("cannot find the address of " + host);
        cache[host] = ips;
        return ips;
    }

    static Response Send(IPAddress ip, string host, string path, string method, int timeout)
    {
        Program.CheckCancel();
        Response r = new Response();
        r.Client = new TcpClient(AddressFamily.InterNetwork);
        try
        {
            IAsyncResult ar = r.Client.BeginConnect(ip, 443, null, null);
            if (!ar.AsyncWaitHandle.WaitOne(timeout)) throw new IOException("connection timed out");
            r.Client.EndConnect(ar);
            r.Client.ReceiveTimeout = r.Client.SendTimeout = timeout;
            SslStream ssl = new SslStream(r.Client.GetStream(), false);
            r.Body = ssl;
            ssl.AuthenticateAsClient(host, null, (SslProtocols)3072 /* TLS 1.2 */, false);
            byte[] req = Encoding.ASCII.GetBytes(method + " " + path + " HTTP/1.1\r\nHost: " + host +
                "\r\nUser-Agent: CFA-Launcher/1.0\r\nAccept: " +
                (path.StartsWith("/dns-query") ? "application/dns-json" : "*/*") + "\r\nConnection: close\r\n\r\n");
            ssl.Write(req, 0, req.Length);

            string line = ReadLine(ssl);
            string[] parts = line.Split(' ');
            if (parts.Length < 2 || !int.TryParse(parts[1], out r.Status)) throw new IOException("bad HTTP answer");
            while ((line = ReadLine(ssl)).Length > 0)
            {
                int c = line.IndexOf(':');
                if (c > 0) r.Headers[line.Substring(0, c)] = line.Substring(c + 1).Trim();
            }
            return r;
        }
        catch { r.Dispose(); throw; }
    }

    static string ReadLine(Stream s)
    {
        StringBuilder sb = new StringBuilder();
        for (int b; (b = s.ReadByte()) != '\n';)
        {
            if (b < 0) throw new IOException("connection closed");
            if (sb.Length > 16384) throw new IOException("header too long");
            if (b != '\r') sb.Append((char)b);
        }
        return sb.ToString();
    }

    // Follows https redirects. A missing file on cardfight.ru redirects to the http home page.
    public static Response Open(string url, string method)
    {
        for (int hop = 0; hop < 6; hop++)
        {
            Uri u = new Uri(url);
            if (u.Scheme != "https") throw new NotFoundException(url);
            Response r = null;
            Exception last = null;
            foreach (IPAddress ip in Resolve(u.Host))
            {
                try { r = Send(ip, u.Host, u.PathAndQuery, method, TimeoutMs); break; }
                catch (CancelledException) { throw; }
                catch (Exception e) { last = e; Log.Write(u.Host + " (" + ip + "): " + e.Message); }
            }
            if (r == null) throw new IOException(u.Host + ": " + last.Message, last);
            if (r.Status == 200) return r;
            string location = r.Header("Location");
            int status = r.Status;
            r.Dispose();
            if (status == 404 || status == 410) throw new NotFoundException(url);
            if (status < 300 || status > 399 || location == "") throw new IOException(u.Host + ": HTTP " + status);
            url = new Uri(u, location).AbsoluteUri;
        }
        throw new IOException("too many redirects");
    }

    public static string ReadText(Response r)
    {
        MemoryStream ms = new MemoryStream();
        if (r.Header("Transfer-Encoding").ToLowerInvariant().Contains("chunked"))
        {
            for (; ; )
            {
                int n = Convert.ToInt32(ReadLine(r.Body).Split(';')[0].Trim(), 16);
                if (n == 0) break;
                Copy(r.Body, ms, n);
                ReadLine(r.Body);
            }
        }
        else if (r.Length >= 0) Copy(r.Body, ms, r.Length);
        else r.Body.CopyTo(ms);
        return Encoding.UTF8.GetString(ms.ToArray());
    }

    static void Copy(Stream from, Stream to, long count)
    {
        if (count > 1 << 20) throw new IOException("answer too large");
        byte[] buf = new byte[8192];
        while (count > 0)
        {
            int n = from.Read(buf, 0, (int)Math.Min(buf.Length, count));
            if (n <= 0) throw new IOException("connection closed");
            to.Write(buf, 0, n);
            count -= n;
        }
    }

    public static string GetText(string url)
    {
        using (Response r = Open(url, "GET")) return ReadText(r);
    }

    static long FileLength(Response r, string url)
    {
        if (r.Header("Content-Type").Contains("html")) throw new NotFoundException(url);
        if (r.Length <= 0) throw new IOException("the server did not tell the file size");
        return r.Length;
    }

    public static long GetSize(string url)
    {
        using (Response r = Open(url, "HEAD")) return FileLength(r, url);
    }

    public static void Download(string url, string dest, Action<long, long> progress)
    {
        using (Response r = Open(url, "GET"))
        {
            long total = FileLength(r, url), done = 0;
            using (FileStream f = File.Create(dest))
            {
                byte[] buf = new byte[65536];
                while (done < total)
                {
                    Program.CheckCancel();
                    int n = r.Body.Read(buf, 0, (int)Math.Min(buf.Length, total - done));
                    if (n <= 0) throw new IOException("the download was cut off");
                    f.Write(buf, 0, n);
                    done += n;
                    progress(done, total);
                }
            }
        }
    }
}

static class Log
{
    public static string Path;
    public static void Write(string s)
    {
        try { File.AppendAllText(Path, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + s + "\r\n"); }
        catch (Exception) { }
    }
}

class Updater
{
    static readonly string[] VersionUrls = {
        "https://raw.githubusercontent.com/uniquekid/cfa-texts/master/Version.ini",
        "https://cdn.jsdelivr.net/gh/uniquekid/cfa-texts@master/Version.ini",
    };
    // {0} = path on the official site, {1} = bare file name. The official site first, then our mirror.
    public string[] ClientSources = {
        "https://www.cardfight.ru/Areaup/{0}",
        "https://github.com/Mrcocacola21/cfa-fork/releases/download/client-mirror/{1}",
    };
    const int FirstUpdater = 3;     // Autoupdater_v3.exe is current for client v468

    readonly string dir;
    readonly Action<string, int> status;    // text, percent (-1 = unknown)
    readonly Dictionary<string, string> state = new Dictionary<string, string>();

    public Updater(string dir, Action<string, int> status)
    {
        this.dir = dir;
        this.status = status;
        if (File.Exists(P("cfa_launcher.ini")))
            foreach (string line in File.ReadAllLines(P("cfa_launcher.ini")))
            {
                int i = line.IndexOf('=');
                if (i > 0) state[line.Substring(0, i).Trim()] = line.Substring(i + 1).Trim();
            }
    }

    string P(string name) { return Path.Combine(dir, name); }

    long State(string key)
    {
        string v; long n;
        return state.TryGetValue(key, out v) && long.TryParse(v, out n) ? n : 0;
    }

    void SaveState(string name, int version)
    {
        state[name + "_version"] = version.ToString();
        state[name + "_size"] = SizeOf(name == "client" ? "Vanguard.exe" : "Autoupdater.exe").ToString();
        StringBuilder sb = new StringBuilder("[launcher]\r\n");
        foreach (KeyValuePair<string, string> kv in state) sb.Append(kv.Key + "=" + kv.Value + "\r\n");
        File.WriteAllText(P("cfa_launcher.ini"), sb.ToString());
    }

    long SizeOf(string name)
    {
        FileInfo f = new FileInfo(P(name));
        return f.Exists ? f.Length : 0;
    }

    // The version we recorded, valid only while the file is still the one we saw.
    int Known(string name, string file)
    {
        return State(name + "_size") == SizeOf(file) && SizeOf(file) > 0 ? (int)State(name + "_version") : 0;
    }

    static int LatestClient()
    {
        Exception last = null;
        foreach (string url in VersionUrls)
        {
            try
            {
                Match m = Regex.Match(Net.GetText(url), @"^\s*Client\s*=\s*(\d+)", RegexOptions.Multiline);
                if (m.Success) return int.Parse(m.Groups[1].Value);
                last = new IOException("unexpected Version.ini");
            }
            catch (CancelledException) { throw; }
            catch (Exception e) { last = e; Log.Write("version check: " + e.Message); }
        }
        throw new IOException("Could not check for updates: " + last.Message, last);
    }

    static string Address(string source, string file)
    {
        return string.Format(source, file, file.Substring(file.LastIndexOf('/') + 1));
    }

    // Size on the first source that has the file; NotFound only if no source failed otherwise.
    long RemoteSize(string file)
    {
        Exception error = null;
        foreach (string s in ClientSources)
        {
            try { return Net.GetSize(Address(s, file)); }
            catch (CancelledException) { throw; }
            catch (NotFoundException) { }
            catch (Exception e) { error = e; Log.Write(file + ": " + e.Message); }
        }
        if (error != null) throw error;
        throw new NotFoundException(file);
    }

    void Install(string remote, string local, string backup, string title)
    {
        string part = P(local + ".part");
        Exception error = null;
        bool ok = false;
        try
        {
            foreach (string s in ClientSources)
            {
                string url = Address(s, remote);
                try
                {
                    status(title, 0);
                    Net.Download(url, part, delegate(long done, long total)
                    {
                        status(string.Format("{0} {1:0.0} / {2:0.0} MB", title, done / 1048576.0, total / 1048576.0),
                               (int)(done * 100 / total));
                    });
                    CheckExe(part);
                    Log.Write("downloaded " + url);
                    ok = true;
                    break;
                }
                catch (CancelledException) { throw; }
                catch (NotFoundException e) { if (error == null) error = e; Log.Write("not found: " + e.Message); }
                catch (Exception e) { error = e; Log.Write(url + ": " + e.Message); }
            }
            if (!ok) throw error;

            if (File.Exists(P(local)))
            {
                File.Delete(P(backup));
                File.Move(P(local), P(backup));     // works even while the exe is running
            }
            try { File.Move(part, P(local)); }
            catch
            {
                if (!File.Exists(P(local)) && File.Exists(P(backup))) File.Move(P(backup), P(local));
                throw;
            }
        }
        finally { try { File.Delete(part); } catch (Exception) { } }
    }

    // A real 32-bit Windows program, not an error page.
    static void CheckExe(string path)
    {
        using (BinaryReader r = new BinaryReader(File.OpenRead(path)))
        {
            long len = r.BaseStream.Length;
            if (len > 1024 && r.ReadUInt16() == 0x5A4D)
            {
                r.BaseStream.Position = 0x3C;
                uint pe = r.ReadUInt32();
                if (pe < len - 6)
                {
                    r.BaseStream.Position = pe;
                    if (r.ReadUInt32() == 0x4550 && r.ReadUInt16() == 0x14C) return;
                }
            }
        }
        throw new IOException("the downloaded file is not a valid program");
    }

    public void Run()
    {
        status("Checking for updates...", -1);
        int latest = LatestClient();
        int have = Known("client", "Vanguard.exe");
        bool clientCurrent = have >= latest;
        if (!clientCurrent)
        {
            string file = "Vanguard_v" + latest + ".exe";
            if (SizeOf("Vanguard.exe") > 0 && SizeOf("Vanguard.exe") == RemoteSize(file))
                Log.Write("client is already v" + latest);
            else
            {
                Install(file, "Vanguard.exe", "Vanguard_backup.exe", "Downloading client v" + latest + "...");
                Log.Write("client updated to v" + latest);
            }
            SaveState("client", latest);
        }
        // The client checks the MD5 of Autoupdater.exe and, if a new one is needed, downloads
        // it from cardfight.ru itself, which is what fails for our players. So bring it too.
        if (!clientCurrent || Known("updater", "Autoupdater.exe") == 0)
        {
            try { UpdateUpdater(); }
            catch (CancelledException) { throw; }
            catch (Exception e)
            {
                if (SizeOf("Autoupdater.exe") == 0) throw;
                Log.Write("card updater not checked, will retry next time: " + e.Message);
            }
        }
    }

    static string UpdaterFile(int v) { return "Autoupdater/Autoupdater_v" + v + ".exe"; }

    void UpdateUpdater()
    {
        status("Checking the card updater...", -1);
        int v = Math.Max(FirstUpdater, (int)State("updater_version"));
        long size = RemoteSize(UpdaterFile(v));
        try
        {
            for (; ; ) { size = RemoteSize(UpdaterFile(v + 1)); v++; }
        }
        catch (CancelledException) { throw; }
        catch (Exception) { }       // no newer one, or a source is down: v is good enough
        if (SizeOf("Autoupdater.exe") != size)
        {
            Install(UpdaterFile(v), "Autoupdater.exe", "Autoupdater_backup.exe", "Downloading the card updater...");
            Log.Write("Autoupdater.exe updated to v" + v);
        }
        SaveState("updater", v);
    }
}

class MainForm : Form
{
    readonly Label label = new Label();
    readonly ProgressBar bar = new ProgressBar();

    public MainForm()
    {
        Text = "CFA Launcher";
        Font = new Font("Segoe UI", 9f);
        AutoScaleMode = AutoScaleMode.Dpi;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(400, 84);
        label.SetBounds(16, 14, 368, 22);
        bar.SetBounds(16, 42, 368, 22);
        Controls.Add(label);
        Controls.Add(bar);
        FormClosing += delegate { Program.Cancelled = true; };
    }

    public void Status(string text, int percent)
    {
        label.Text = text;
        bar.Style = percent < 0 ? ProgressBarStyle.Marquee : ProgressBarStyle.Continuous;
        if (percent >= 0) bar.Value = percent;
    }
}

static class Program
{
    public static volatile bool Cancelled;
    public static void CheckCancel() { if (Cancelled) throw new CancelledException(); }

    // --dir PATH      game folder (default: the launcher's own folder)
    // --no-launch     only update, no window or questions; exit code 1 on failure
    // --sources A;B   download addresses, {0} = path, {1} = file name
    [STAThread]
    static int Main(string[] args)
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string sources = null;
        bool noLaunch = false;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--no-launch") noLaunch = true;
            else if (args[i] == "--dir" && i + 1 < args.Length) dir = Path.GetFullPath(args[++i]);
            else if (args[i] == "--sources" && i + 1 < args.Length) sources = args[++i];
        }
        Log.Path = Path.Combine(dir, "cfa_launcher.log");

        bool first;
        using (Mutex mutex = new Mutex(true, "CFA-Launcher-" + dir.TrimEnd('\\').ToLowerInvariant().GetHashCode(), out first))
        {
            if (!first) return 1;
            if (noLaunch) return Update(dir, sources, delegate { }) == null ? 0 : 1;

            Application.EnableVisualStyles();
            if (!Directory.Exists(Path.Combine(dir, "Text")))
            {
                MessageBox.Show("Put CFA-Launcher.exe into the game folder, next to Vanguard.exe.", "CFA Launcher",
                                MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 1;
            }
            Exception error = null;
            MainForm form = new MainForm();
            form.Shown += delegate
            {
                Thread t = new Thread(delegate()
                {
                    error = Update(dir, sources, delegate(string s, int p)
                    {
                        try { form.BeginInvoke((Action)delegate { form.Status(s, p); }); }
                        catch (InvalidOperationException) { }   // window closed
                    });
                    try { form.BeginInvoke((Action)delegate { if (!Cancelled) { form.Hide(); Finish(dir, error); form.Close(); } }); }
                    catch (InvalidOperationException) { }
                });
                t.Start();      // foreground: lets a cancelled download clean up
            };
            Application.Run(form);
            return error == null ? 0 : 1;
        }
    }

    static Exception Update(string dir, string sources, Action<string, int> status)
    {
        try
        {
            Updater u = new Updater(dir, status);
            if (sources != null) u.ClientSources = sources.Split(';');
            u.Run();
            return null;
        }
        catch (Exception e)
        {
            Log.Write(e is CancelledException ? "cancelled" : "update failed: " + e);
            return e;
        }
    }

    static void Finish(string dir, Exception error)
    {
        string exe = Path.Combine(dir, "Vanguard.exe");
        if (!File.Exists(exe))
        {
            MessageBox.Show("Could not download the game client.\n\n" + (error == null ? "" : error.Message),
                            "CFA Launcher", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }
        if (error != null && MessageBox.Show("Could not update the game:\n" + error.Message +
                "\n\nStart the installed version anyway?", "CFA Launcher",
                MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes) return;
        try
        {
            ProcessStartInfo si = new ProcessStartInfo(exe);
            si.WorkingDirectory = dir;
            Process.Start(si);
        }
        catch (Exception e)
        {
            Log.Write("start failed: " + e);
            MessageBox.Show("Could not start Vanguard.exe:\n" + e.Message, "CFA Launcher",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
