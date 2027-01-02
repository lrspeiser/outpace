using System;
using System.IO;
using System.Text;
using System.Drawing;
using System.Diagnostics;
using System.Linq;
using System.Threading.Tasks;
using System.Collections.Generic;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

class Outpace : Form
{
    static readonly string Home = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Data =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Outpace");
    static readonly string Python = Path.Combine(Home, "Python", "python.exe");
    const string Origin = "https://outpace.invalid/";
    static readonly JavaScriptSerializer Json =
        new JavaScriptSerializer { MaxJsonLength = 16777216, RecursionLimit = 128 };
    static readonly Encoding Utf8 = new UTF8Encoding(false);
    readonly WebView2 web =
        new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = Color.FromArgb(17, 25, 32) };
    readonly string workspace, check;
    string initialFile;
    Process engine;
    bool pending, connected, restart;
    string trouble = "";
    int generation;
    [DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();

    [STAThread]
    public static int Main(string[] args)
    {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            Directory.CreateDirectory(Data);
            string qa = args.Length == 1 && args[0] == "--smoke-test"
                            ? Path.Combine(Data, "Tests", Guid.NewGuid().ToString("N"))
                            : null;
            string path = args.Length == 1 && File.Exists(args[0]) ? Path.GetFullPath(args[0]) : null;
            if (qa != null)
            {
                Directory.CreateDirectory(qa);
                File.WriteAllText(Path.Combine(Data, "last-test.txt"), qa);
                Environment.ExitCode = 1;
            }
            Application.Run(new Outpace(qa, path));
            return Environment.ExitCode;
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, "Outpace");
            return 1;
        }
    }

    Outpace(string qa, string file)
    {
        check = qa;
        initialFile = file;
        workspace = Path.Combine(check ?? Data, "Workspace");
        Directory.CreateDirectory(workspace);
        Text = "Outpace " + File.ReadAllText(Path.Combine(Home,"windows-version.txt")).Trim();
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition = FormStartPosition.CenterScreen;
        using (var graphics = CreateGraphics())
        {
            var scale = Math.Max(1, graphics.DpiX / 96.0);
            var area = Screen.PrimaryScreen.WorkingArea;
            Size = new Size(Math.Min(area.Width, (int)(1430 * scale)),
                            Math.Min(area.Height, (int)(920 * scale)));
            MinimumSize = new Size(Math.Min(area.Width, 960), Math.Min(area.Height, 660));
        }
        if (qa == null)
            WindowState = FormWindowState.Maximized;
        Controls.Add(web);
        Shown += LoadApp;
        if (qa == null)
        {
            // A separate worker keeps a large download out of the chat queue.
            var updateTimer = new Timer { Interval = 6 * 60 * 60 * 1000 };
            updateTimer.Tick += (s, e) => UpdateWorker("poll");
            Shown += (s, e) => { UpdateWorker("poll"); updateTimer.Start(); };
            FormClosed += (s, e) =>
            {
                updateTimer.Dispose();
                if (File.Exists(Path.Combine(Data, "Updates", "pending.json")))
                    UpdateWorker(restart ? "restart" : "apply");
            };
        }
        FormClosing += (s, e) =>
        {
            if ((pending || turns.Count > 0) && check == null &&
                MessageBox.Show("Stop the current operation and close Outpace?", "Outpace",
                                MessageBoxButtons.YesNo) != DialogResult.Yes)
            {
                e.Cancel = true;
                return;
            }
            foreach (var worker in turns.Values) Kill(worker);
            turns.Clear();
            StopEngine();
        };
    }

    async void LoadApp(object sender, EventArgs args)
    {
        try
        {
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(check ?? Data, "WebView"));
            await web.EnsureCoreWebView2Async(env);
            var core = web.CoreWebView2;
            core.Settings.IsZoomControlEnabled = false;
            Action adjust = () =>
            {
                using (var graphics = CreateGraphics())
                {
                    double scale = graphics.DpiX / 96.0;
                    var fit = Math.Min(ClientSize.Width / 1080.0, ClientSize.Height / 670.0);
                    web.ZoomFactor = Math.Min(1, Math.Max(.3, fit / scale));
                }
            };
            Resize += (s, e) =>
            {
                if (WindowState != FormWindowState.Minimized)
                    adjust();
            };
            adjust();
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.SetVirtualHostNameToFolderMapping("outpace.invalid", Path.Combine(Home, "ui"),
                                                   CoreWebView2HostResourceAccessKind.Deny);
            core.NavigationStarting += (s, e) =>
            {
                if (e.Uri != Origin + "index.html")
                    e.Cancel = true;
            };
            core.FrameNavigationStarting += (s, e) =>
            {
                if (e.Uri != "about:srcdoc" && e.Uri != "about:blank")
                    e.Cancel = true;
            };
            core.DownloadStarting += (s, e) =>
            { e.Cancel = true; };
            core.NewWindowRequested += (s, e) =>
            { e.Handled = true; };
            core.PermissionRequested += (s, e) =>
            { e.State = CoreWebView2PermissionState.Deny; };
            await core.AddScriptToExecuteOnDocumentCreatedAsync("window.OUTPACE_VERSION=" +
                Json.Serialize(File.ReadAllText(Path.Combine(Home, "windows-version.txt")).Trim()) + ";");
            core.WebMessageReceived += Receive;
            if (check != null)
            {
                await core.AddScriptToExecuteOnDocumentCreatedAsync("window.OUTPACE_TEST=true;");
                bool guide = Environment.GetEnvironmentVariable("OUTPACE_TEST_GUIDE") == "1";
                if (guide)
                    await core.AddScriptToExecuteOnDocumentCreatedAsync("window.OUTPACE_GUIDE_TEST=true;");
                var timer = new Timer { Interval = 900000 };
                timer.Tick += (s, e) =>
                {
                    timer.Stop();
                    Fail("Timed out");
                };
                timer.Start();
            }
            core.Navigate(Origin + "index.html");
        }
        catch (Exception ex)
        {
            Fail("Outpace needs Microsoft Edge WebView2. " + ex.Message);
        }
    }

    void Fail(string why)
    {
        if (check != null)
            File.WriteAllText(Path.Combine(check, "failure.txt"), why);
        else
            MessageBox.Show(this, why, "Outpace");
        Environment.ExitCode = 1;
        Close();
    }

    void StopEngine()
    {
        generation++;
        connected = false;
        if (engine != null)
        {
            Kill(engine);
            engine = null;
        }
        pending = false;
    }
    static void UpdateWorker(string mode)
    {
        try
        {
            var info = new ProcessStartInfo(Python, "-I -B -m mccad.windows_release " + mode) {
                WorkingDirectory = Home, UseShellExecute = false, CreateNoWindow = true
            };
            using (var process = Process.Start(info)) { }
        }
        catch (System.ComponentModel.Win32Exception) { }
    }

    ProcessStartInfo EngineInfo()
    {
        var info = new ProcessStartInfo(Python, "-X utf8 -u -B -m mccad.windows_ui") {
            WorkingDirectory = Home,       UseShellExecute = false,       CreateNoWindow = true,
            RedirectStandardInput = true,  RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Utf8, StandardErrorEncoding = Utf8
        };
        info.EnvironmentVariables["MCCAD_OUT"] = workspace;
        info.EnvironmentVariables["MCCAD_DESKTOP"] = "1";
        info.EnvironmentVariables["PYTHONUTF8"] = "1";
        info.EnvironmentVariables["MCCAD_STUDIO_DIR"] = Path.Combine(workspace, "studio");
        info.EnvironmentVariables.Remove("MCCAD_EXECUTABLE");
        return info;
    }

    void StartEngine()
    {
        engine = new Process { StartInfo = EngineInfo() };
        trouble = "";
        engine.ErrorDataReceived += (s, e) =>
        {
            if (e.Data != null)
                trouble = e.Data;
        };
        engine.Start();
        engine.BeginErrorReadLine();
    }
    // One process tree per project. Stopping one provider must not terminate
    // a different project's model build or the navigation engine.
    readonly Dictionary<string, Process> turns = new Dictionary<string, Process>();
    string verifiedProvider;

    static void Kill(Process proc)
    {
        try
        {
            if (!proc.HasExited)
            {
                var info = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "taskkill.exe"),
                    "/PID " + proc.Id + " /T /F") { UseShellExecute = false, CreateNoWindow = true };
                using (var killer = Process.Start(info)) killer.WaitForExit(3000);
            }
        }
        catch (InvalidOperationException) { }
        finally { proc.Dispose(); }
    }

    void StopTurn(string id)
    {
        Process proc;
        if (!turns.TryGetValue(id, out proc)) return;
        turns.Remove(id);
        Kill(proc);
        Send(new { turn = id, stopped = true, error = "Stopped" });
    }

    async Task RunTurn(Dictionary<string, object> req, string id)
    {
        if (!connected || verifiedProvider == null || engine == null || engine.HasExited)
        {
            Send(new { turn = id, error = "Check your connection before continuing.", locked = true });
            return;
        }
        if (turns.ContainsKey(id))
        {
            Send(new { turn = id, error = "This project is already working." });
            return;
        }
        Process proc = null;
        try
        {
            req.Remove("_path");
            var info = EngineInfo();
            info.Arguments += " --turn";
            proc = new Process { StartInfo = info };
            turns.Add(id, proc);
            proc.Start();
            proc.BeginErrorReadLine();
            byte[] input = Utf8.GetBytes(Json.Serialize(new { provider = verifiedProvider, request = req }) + "\n");
            await proc.StandardInput.BaseStream.WriteAsync(input, 0, input.Length);
            await proc.StandardInput.BaseStream.FlushAsync();
            for (;;)
            {
                string line = await proc.StandardOutput.ReadLineAsync();
                Process current;
                if (!turns.TryGetValue(id, out current) || current != proc) return;
                if (line == null) throw new Exception("The project worker stopped.");
                bool progress = line.StartsWith("{\"progress\":");
                if (!progress && !line.StartsWith("{\"result\":") && !line.StartsWith("{\"error\":")) continue;
                web.CoreWebView2.PostWebMessageAsJson("{\"turn\":" + Json.Serialize(id) + "," + line.Substring(1));
                if (!progress) break;
            }
        }
        catch (Exception ex)
        {
            Process current;
            if (!IsDisposed && (!turns.TryGetValue(id, out current) ? proc == null : current == proc))
                Send(new { turn = id, error = ex.Message });
        }
        finally
        {
            Process current;
            if (turns.TryGetValue(id, out current) && current == proc)
            {
                turns.Remove(id);
                proc.Dispose();
            }
        }
    }

    void Send(object data)
    {
        web.CoreWebView2.PostWebMessageAsJson(Json.Serialize(data));
    }
    async void Receive(object sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (e.Source != Origin + "index.html")
            return;
        int serial = generation;
        bool ownsRequest = false;
        try
        {
            var req = Json.Deserialize<Dictionary<string, object>>(e.WebMessageAsJson);
            string op = (string)req["action"];
            req.Remove("_approved");
            if (op == "steer")
            {
                Process target;
                if (connected && verifiedProvider == "codex" && turns.TryGetValue((string)req["turn"], out target))
                {
                    var body = new { id = (string)req["id"], text = (string)req["text"] };
                    byte[] bytes = Utf8.GetBytes(Json.Serialize(body) + "\n");
                    if (bytes.Length <= 32768)
                    {
                        try
                        {
                            await target.StandardInput.BaseStream.WriteAsync(bytes, 0, bytes.Length);
                            await target.StandardInput.BaseStream.FlushAsync();
                        }
                        catch (IOException) { } // The turn completed before accepting feedback.
                        catch (ObjectDisposedException) { }
                    }
                }
                return;
            }
            if (op == "stopTurn")
            {
                StopTurn((string)req["turn"]);
                return;
            }
            if (op == "chat")
            {
                string id = (string)req["project"] + "/" + (string)req["branch"];
                await RunTurn(req, id);
                return;
            }
            if (op == "cancel")
            {
                if (!pending) return;
                StopEngine();
                Send(new { error = "Operation stopped.", stopped = true });
                return;
            }
            if (pending)
                return;
            ownsRequest = true;
            pending = true;
            if (turns.Count > 0 && (op == "disconnect" || op == "signIn" || op == "account" || op == "activateKey" || op == "removeKey" || op == "restart"))
                throw new Exception("Finish or stop project work first.");
            req.Remove("_path");
            if (op == "finish" && check != null)
            {
                File.WriteAllText(Path.Combine(check, "report.json"), e.WebMessageAsJson);
                using (var image = File.Create(Path.Combine(check, "window.png")))
                    await web.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,
                                                               image);
                Environment.ExitCode = (bool)req["ok"] ? 0 : 1;
                pending = false;
                Close();
                return;
            }
            if (op == "restart" && check == null)
            {
                if (!File.Exists(Path.Combine(Data, "Updates", "pending.json")))
                    throw new Exception("No update is ready. Check again.");
                pending = false;
                if (MessageBox.Show(this, "Save any drafts first. Close this window and install the update?",
                    "Install and restart", MessageBoxButtons.OKCancel) == DialogResult.OK)
                {
                    restart = true;
                    Close();
                }
                else Send(new { cancelled = true });
                return;
            }
            bool checking = op == "account" || op == "signIn" || op == "activateKey" || op == "removeKey";
            if (checking || op == "startup" || op == "disconnect")
                connected = false;
            else if (op != "clientHelp" && op != "updates" && (!connected || engine == null || engine.HasExited))
            {
                Send(new { locked = true, error = "Check your connection before continuing." });
                return;
            }
            if (op == "printerOpen")
            {
                string file = (string)req["name"];
                if (check != null || String.IsNullOrWhiteSpace(file) || file.Length > 180 ||
                    file.Any(Char.IsControl) || MessageBox.Show(this,
                    "Open " + file + " in " +
                    (file.EndsWith(".form", StringComparison.OrdinalIgnoreCase) ? "PreForm" : "Bambu Studio") +
                    " for inspection? No job will be sent to a printer.",
                    "Review prepared file", MessageBoxButtons.OKCancel) != DialogResult.OK)
                {
                    Send(new { cancelled = true });
                    return;
                }
                req["_approved"] = true;
            }
            if (op == "formReview" && req.ContainsKey("queue") && true.Equals(req["queue"]))
            {
                string device = (string)req["serial"];
                if (check != null || String.IsNullOrWhiteSpace(device) || device.Length > 100 ||
                    device.Any(Char.IsControl) || MessageBox.Show(this,
                    "Queue this reviewed FORM file on " + device +
                    "? Check the build platform, resin and printer before starting. This approval is valid once.",
                    "Confirm Formlabs queue", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                {
                    Send(new { cancelled = true });
                    return;
                }
                req["_approved"] = true;
            }
            if (op == "clientHelp")
            {
                var pages = new Dictionary<string,string> {
                    { "bambu", "https://bambulab.com/en/download/studio" },
                    { "preform", "https://formlabs.com/software/preform/" },
                    { "apiKey", "https://platform.openai.com/api-keys" },
                    { "apiPrices", "https://developers.openai.com/api/docs/pricing" },
                    { "apiLimits", "https://platform.openai.com/settings/organization/limits" },
                    { "codex", "https://developers.openai.com/codex/cli/" },
                    { "claude", "https://code.claude.com/docs/en/quickstart" },
                    { "gemini", "https://antigravity.google/cli" }
                };
                Process.Start(new ProcessStartInfo(pages[(string)req["provider"]]) { UseShellExecute = true });
                Send(new { result = true });
                return;
            }
            if (op == "downloadPage")
            {
                Process.Start(new ProcessStartInfo("https://outpace.is/#windows-download") { UseShellExecute = true });
                Send(new { result = true });
                return;
            }
            if (op == "showFolder")
            {
                Process.Start("explorer.exe", "\"" + workspace + "\"");
                Send(new { result = true });
                return;
            }
            if (op == "connectFolder")
            {
                using (var dialog = new FolderBrowserDialog())
                {
                    dialog.ShowNewFolderButton = false;
                    dialog.Description = "Allow this project and its AI tools to read supported design " +
                                         "files in a local folder.";
                    if (dialog.ShowDialog(this) != DialogResult.OK)
                    {
                        Send(new { cancelled = true });
                        return;
                    }
                    req["_path"] = dialog.SelectedPath;
                }
            }
            if (op == "openFile" || op == "attach")
            {
                using (var dialog = new OpenFileDialog())
                {
                    dialog.Filter = op == "openFile" ? "Projects and STEP files|*.mccad;*.step;*.stp"
                                                     : "References|*.pdf;*.jpg;*.jpeg;*.png;*.txt;*.csv;*." +
                                                       "md;*.step;*.stp;*.svg;*.dxf|All files|*.*";
                    if (op == "openFile" && req.ContainsKey("initial") && initialFile != null)
                    {
                        req["_path"] = initialFile;
                        initialFile = null;
                    }
                    else if (dialog.ShowDialog(this) == DialogResult.OK)
                        req["_path"] = dialog.FileName;
                    else
                    {
                        Send(new { cancelled = true });
                        return;
                    }
                    if (op == "openFile")
                        req["action"] = "new";
                }
            }
            if (op == "copyOptions" || op == "supplierPage")
            {
                if (op == "copyOptions") Clipboard.SetText((string)req["text"]);
                else
                {
                    Uri link;
                    if (!Uri.TryCreate((string)req["url"], UriKind.Absolute, out link) ||
                        link.Scheme != Uri.UriSchemeHttps || !String.IsNullOrEmpty(link.UserInfo))
                        throw new Exception("Choose an HTTPS product link.");
                    if (check == null && MessageBox.Show(this, "Visit " + link.Host + " in your browser?",
                        "Supplier", MessageBoxButtons.OKCancel) == DialogResult.OK)
                        Process.Start(new ProcessStartInfo(link.AbsoluteUri) { UseShellExecute = true });
                }
                Send(new { result = true });
                return;
            }
            if (op == "savePrepared" || op == "save" || op == "export" || op == "partsCsv" || op == "mesh" || op == "exportPlate")
            {
                using (var dialog = new SaveFileDialog())
                {
                    string name = op == "save" ? "Project.mccad" : op == "mesh" ? "Model.stl" :
                                  op == "exportPlate" ? "Outpace-plate.3mf" : op == "partsCsv" ? "Parts.csv" : Path.GetFileName((string)req["name"]);
                    if ((op == "savePrepared" && name != (string)req["name"]) || name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0)
                        throw new Exception("Invalid filename");
                    dialog.FileName = name;
                    dialog.DefaultExt = Path.GetExtension(name).TrimStart('.');
                    dialog.OverwritePrompt = true;
                    if (check != null)
                        req["_path"] = Path.Combine(check, name);
                    else if (dialog.ShowDialog(this) == DialogResult.OK)
                        req["_path"] = dialog.FileName;
                    else
                    {
                        Send(new { cancelled = true });
                        return;
                    }
                }
            }
            if (op == "init" && initialFile != null)
                web.CoreWebView2.PostWebMessageAsJson("{\"initial\":true}");
            if (engine == null || engine.HasExited)
                StartEngine();
            var proc = engine;
            byte[] input = Utf8.GetBytes(Json.Serialize(req) + "\n");
            await proc.StandardInput.BaseStream.WriteAsync(input, 0, input.Length);
            await proc.StandardInput.BaseStream.FlushAsync();
            for (;;)
            {
                string line = await proc.StandardOutput.ReadLineAsync();
                if (serial != generation)
                    return;
                if (line == null)
                    throw new Exception("The engineering engine stopped. " + trouble);
                bool progress = line.StartsWith("{\"progress\":");
                if (!progress && !line.StartsWith("{\"result\":") && !line.StartsWith("{\"error\":"))
                    continue;
                if (!progress && checking)
                {
                    object result, ok;
                    var packet = Json.Deserialize<Dictionary<string, object>>(line);
                    if (packet.TryGetValue("result", out result) &&
                        ((Dictionary<string, object>)result).TryGetValue("connected", out ok))
                    {
                        connected = true.Equals(ok);
                        verifiedProvider = connected ? (string)((Dictionary<string, object>)result)["provider"] : null;
                    }
                }
                web.CoreWebView2.PostWebMessageAsJson(line);
                if (!progress)
                    break;
            }
        }
        catch (Exception ex)
        {
            if (serial == generation && !IsDisposed)
                Send(new { error = ex.Message });
        }
        finally
        {
            if (ownsRequest && serial == generation)
                pending = false;
        }
    }
}
