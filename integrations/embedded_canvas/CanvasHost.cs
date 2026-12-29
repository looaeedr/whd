using System;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

internal static class WhdCanvasHost
{
    private const string Origin = "https://whd-preview.invalid/";
    private const string Page = Origin + "index.html";
    [DllImport("user32.dll")] private static extern bool GetClientRect(IntPtr parent, out Rect rect);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr parent, out uint pid);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr parent);
    [StructLayout(LayoutKind.Sequential)] private struct Rect { public int L, T, R, B; }
    private static CoreWebView2Controller controller;
    private static bool closed;
    private static string runtime;

    [STAThread]
    private static int Main(string[] args)
    {
        long h;
        uint pid;
        if (args.Length != 3 || !long.TryParse(args[0], NumberStyles.None, CultureInfo.InvariantCulture, out h)
            || !uint.TryParse(args[1], out pid)) return 2;
        var parent = new IntPtr(h);
        runtime = Path.GetFullPath(args[2]);
        if (!OwnWindow(parent, pid) || !File.Exists(Path.Combine(runtime, "site", "index.html"))) return 2;
        Application.EnableVisualStyles();
        using (var dispatcher = new Control())
        using (var timer = new Timer())
        {
            var handle = dispatcher.Handle; // install native STA message dispatch
            timer.Interval = 70;
            timer.Tick += delegate {
                if (!OwnWindow(parent, pid) || File.Exists(Path.Combine(runtime, "close"))) {
                    Application.ExitThread(); return;
                }
                if (controller != null) Size(parent);
            };
            timer.Start();
            dispatcher.BeginInvoke((Action)(() => Start(parent)));
            Application.Run();
            closed = true;
            timer.Stop();
            if (controller != null) controller.Close();
        }
        return 0;
    }

    private static bool OwnWindow(IntPtr parent, uint expected)
    {
        uint actual;
        return GetWindowThreadProcessId(parent, out actual) != 0 && actual == expected;
    }

    private static void Size(IntPtr parent)
    {
        Rect rect;
        if (!GetClientRect(parent, out rect)) return;
        var size = new Rectangle(0, 0, rect.R - rect.L, rect.B - rect.T);
        if (controller.Bounds != size) controller.Bounds = size;
        var visible = IsWindowVisible(parent);
        if (controller.IsVisible != visible) controller.IsVisible = visible;
    }

    private static async void Start(IntPtr parent)
    {
        try {
            var env = await CoreWebView2Environment.CreateAsync(
                null, Path.Combine(runtime, "profile"), null);
            if (closed) return;
            controller = await env.CreateCoreWebView2ControllerAsync(parent);
            if (closed) { controller.Close(); return; }
            var web = controller.CoreWebView2;
            web.Settings.AreDevToolsEnabled = false;
            web.Settings.AreDefaultContextMenusEnabled = false;
            web.Settings.AreHostObjectsAllowed = false;
            web.Settings.IsStatusBarEnabled = false;
            web.Settings.IsZoomControlEnabled = false;
            web.NavigationStarting += (sender, e) => e.Cancel = !String.Equals(e.Uri, Page, StringComparison.Ordinal);
            web.NewWindowRequested += (sender, e) => e.Handled = true;
            web.PermissionRequested += (sender, e) => e.State = CoreWebView2PermissionState.Deny;
            web.DownloadStarting += (sender, e) => e.Cancel = true;
            web.SetVirtualHostNameToFolderMapping(
                "whd-preview.invalid", Path.Combine(runtime, "site"), CoreWebView2HostResourceAccessKind.Deny);
            web.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            web.WebResourceRequested += (sender, e) => {
                if (!e.Request.Uri.StartsWith(Origin, StringComparison.Ordinal))
                    e.Response = env.CreateWebResourceResponse(null, 403, "Offline preview", "");
            };
            web.ProcessFailed += (sender, e) => Fail("WebView2 stopped.");
            web.NavigationCompleted += (sender, e) => { if (!e.IsSuccess) Fail("Preview page could not load."); };
            web.WebMessageReceived += (sender, e) => {
                if (!String.Equals(e.Source, Page, StringComparison.Ordinal)) return;
                string message;
                try { message = e.TryGetWebMessageAsString(); }
                catch (ArgumentException) { return; }
                if (message == "ready") {
                    File.WriteAllText(Path.Combine(runtime, "ready"), "WebView2");
                } else if (message == "no-webgl") {
                    Fail("WebGL unavailable.");
                }
            };
            Size(parent);
            web.Navigate(Page);
        } catch (Exception e) { Fail(e.GetType().Name + ": " + e.Message); }
    }

    private static void Fail(string message)
    {
        try { File.WriteAllText(Path.Combine(runtime, "error"), message); }
        finally { Application.ExitThread(); }
    }
}
