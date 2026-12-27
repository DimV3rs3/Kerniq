// Method table for the CIE Windows native runtime.
//
// Method names mirror the Python IPC contract where they overlap, so a single
// client can drive either runtime. The runtime is a pure execution backend:
// policy, risk classification and auditing stay on the Python side (engine).
using System.Text.Json;

namespace Cie.WindowsRuntime;

internal static class Methods
{
    /// <summary>Sentinel returned for unknown methods (maps to JSON-RPC -32601).</summary>
    public static readonly object NotFound = new();

    public static object? Dispatch(string method, JsonElement parameters)
    {
        return method switch
        {
            "ping" => new { pong = true, pid = Environment.ProcessId },
            "server_info" => new
            {
                runtime = "cie.windows.native",
                version = typeof(Methods).Assembly.GetName().Version?.ToString() ?? "0.0.0",
                pid = (long)Environment.ProcessId,
                dotnet = Environment.Version.ToString(),
                os = Environment.OSVersion.VersionString,
                dpi_aware = true,
            },

            // ---- windows ---------------------------------------------------------
            "list_windows" => WindowOps.ListWindows(
                parameters.TryGetProperty("include_invisible", out var ii) && ii.GetBoolean()),
            "window_state" => WindowState(parameters),
            "activate_window" => new { ok = Native.SetForegroundWindow(Hwnd(parameters)) },
            "minimize_window" => new { ok = Native.ShowWindow(Hwnd(parameters), Native.SW_MINIMIZE) },
            "maximize_window" => new { ok = Native.ShowWindow(Hwnd(parameters), Native.SW_MAXIMIZE) },
            "restore_window" => new { ok = Native.ShowWindow(Hwnd(parameters), Native.SW_RESTORE) },
            "move_window" => new
            {
                ok = Native.MoveWindow(Hwnd(parameters),
                    parameters.GetProperty("x").GetInt32(),
                    parameters.GetProperty("y").GetInt32(),
                    parameters.GetProperty("width").GetInt32(),
                    parameters.GetProperty("height").GetInt32(), true),
            },
            "resize_window" => new
            {
                ok = Native.MoveWindow(Hwnd(parameters), 0, 0,
                    parameters.GetProperty("width").GetInt32(),
                    parameters.GetProperty("height").GetInt32(), true),
            },
            "close_window" => new
            {
                ok = Native.PostMessageW(Hwnd(parameters), Native.WM_CLOSE, IntPtr.Zero, IntPtr.Zero),
            },

            // ---- mouse -------------------------------------------------------------
            "mouse_move" => MouseMove(parameters),
            "mouse_click" => MouseClick(parameters),
            "mouse_scroll" => MouseScroll(parameters),
            "cursor_position" => CursorPosition(),
            "mouse_down" => MouseButtonOp(parameters, true),
            "mouse_up" => MouseButtonOp(parameters, false),

            // ---- keyboard --------------------------------------------------------------
            "key_tap" => KeyTap(parameters),
            "key_combo" => KeyCombo(parameters),
            "type_text" => TypeText(parameters),

            // ---- clipboard -------------------------------------------------------------
            "clipboard_read" => new { text = ClipboardOps.Read() },
            "clipboard_write" => ClipboardWrite(parameters),
            "clipboard_clear" => ClipboardClear(),

            // ---- processes ----------------------------------------------------------------
            "launch_process" => LaunchProcess(parameters),
            "terminate_process" => TerminateProcess(parameters),

            "shutdown" => Shutdown(),

            _ => NotFound,
        };
    }

    // ---- helpers -----------------------------------------------------------------

    private static string Button(JsonElement p) =>
        p.TryGetProperty("button", out var b) ? b.GetString() ?? "left" : "left";

    private static object MouseButtonOp(JsonElement p, bool down)
    {
        InputOps.MouseButton(down, Button(p));
        return new { ok = true, down };
    }

    private static IntPtr Hwnd(JsonElement p)
    {
        if (p.TryGetProperty("hwnd", out var h)) return new IntPtr(h.GetInt64());
        throw new ArgumentException("hwnd is required");
    }

    private static object? WindowState(JsonElement p)
    {
        if (p.TryGetProperty("hwnd", out var h))
            return WindowOps.StateByHwnd(h.GetInt64());
        if (p.TryGetProperty("title_contains", out var t))
        {
            string needle = t.GetString() ?? string.Empty;
            foreach (var w in WindowOps.ListWindows())
            {
                if (((string)w["title"]).Contains(needle, StringComparison.OrdinalIgnoreCase))
                    return w;
            }
            throw new ArgumentException($"no window with title containing '{needle}'");
        }
        throw new ArgumentException("hwnd or title_contains is required");
    }

    private static object? CursorPosition()
    {
        // Physical screen coordinates; process is DPI-aware (see Native.SetProcessDPIAware).
        var pt = new Native.POINT();
        if (!Native.GetCursorPos(out pt))
            throw new InvalidOperationException($"GetCursorPos failed (error {System.Runtime.InteropServices.Marshal.GetLastWin32Error()})");
        return new { x = pt.X, y = pt.Y };
    }

    private static object? MouseMove(JsonElement p)
    {
        // Refresh the virtual-screen mapping per call: display layout may change
        // while the runtime is alive (resolution/arrangement changes).
        InputOps.RefreshVirtualScreen();
        InputOps.MouseMove(p.GetProperty("x").GetInt32(), p.GetProperty("y").GetInt32());
        return new { ok = true };
    }

    private static object? MouseClick(JsonElement p)
    {
        if (p.TryGetProperty("x", out var x) && p.TryGetProperty("y", out var y))
        {
            InputOps.RefreshVirtualScreen();
            InputOps.MouseMove(x.GetInt32(), y.GetInt32());
        }
        string button = Button(p);
        bool doubleClick = p.TryGetProperty("double", out var dbl) && dbl.GetBoolean();
        InputOps.MouseButton(true, button);
        InputOps.MouseButton(false, button);
        if (doubleClick)
        {
            InputOps.MouseButton(true, button);
            InputOps.MouseButton(false, button);
        }
        return new { ok = true, button, @double = doubleClick };
    }

    private static object? MouseScroll(JsonElement p)
    {
        int amount = p.TryGetProperty("amount", out var a) ? a.GetInt32()
            : (p.TryGetProperty("delta", out var d) ? d.GetInt32() : 3);
        bool horizontal = p.TryGetProperty("horizontal", out var h) && h.GetBoolean();
        InputOps.MouseWheel(amount * 120, horizontal);
        return new { ok = true, amount, horizontal };
    }

    private static object? KeyTap(JsonElement p)
    {
        InputOps.KeyTap((ushort)p.GetProperty("vk").GetInt32());
        return new { ok = true };
    }

    private static object? KeyCombo(JsonElement p)
    {
        var vks = p.GetProperty("vks").EnumerateArray()
            .Select(e => (ushort)e.GetInt32()).ToArray();
        foreach (var vk in vks) InputOps.KeyDown(vk);
        foreach (var vk in vks.Reverse()) InputOps.KeyUp(vk);
        return new { ok = true, count = vks.Length };
    }

    private static object? TypeText(JsonElement p)
    {
        string text = p.GetProperty("text").GetString() ?? string.Empty;
        InputOps.TypeUnicode(text);
        return new { ok = true, chars = text.Length };
    }

    private static object? ClipboardWrite(JsonElement p)
    {
        ClipboardOps.Write(p.GetProperty("text").GetString() ?? string.Empty);
        return new { ok = true };
    }

    private static object? ClipboardClear()
    {
        if (Native.OpenClipboard(IntPtr.Zero) == IntPtr.Zero)
            throw new InvalidOperationException($"OpenClipboard failed (error {System.Runtime.InteropServices.Marshal.GetLastWin32Error()})");
        try { Native.EmptyClipboard(); }
        finally { Native.CloseClipboard(); }
        return new { ok = true };
    }

    private static object? LaunchProcess(JsonElement p)
    {
        string command = p.GetProperty("command").GetString()
            ?? throw new ArgumentException("command is required");
        string[] args = p.TryGetProperty("args", out var a)
            ? a.EnumerateArray().Select(e => e.GetString() ?? string.Empty).ToArray()
            : Array.Empty<string>();
        string? cwd = p.TryGetProperty("cwd", out var c) ? c.GetString() : null;
        bool hidden = p.TryGetProperty("hidden", out var h) && h.GetBoolean();
        long pid = ProcessOps.Launch(command, args, cwd, hidden);
        return new { pid };
    }

    private static object? TerminateProcess(JsonElement p)
    {
        int pid = p.GetProperty("pid").GetInt32();
        try
        {
            using var proc = System.Diagnostics.Process.GetProcessById(pid);
            proc.Kill(entireProcessTree: true);
            return new { ok = true, pid };
        }
        catch (InvalidOperationException)
        {
            return new { ok = false, pid, error = "process not found" };
        }
    }

    private static object Shutdown()
    {
        // Exit cleanly; the host process manager observes termination.
        _ = Task.Run(async () =>
        {
            await Task.Delay(100);
            Environment.Exit(0);
        });
        return new { ok = true, shutting_down = true };
    }
}