// Execution primitives for the CIE Windows native runtime.
// These mirror the Python executors (cie/execution/*) so the two runtimes
// offer the same capabilities; the Python side stays the policy boundary,
// this layer is a pure execution backend.
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

namespace Cie.WindowsRuntime;

internal static class WindowOps
{
    public static List<Dictionary<string, object>> ListWindows(bool includeInvisible = false)
    {
        var results = new List<Dictionary<string, object>>();
        Native.EnumWindows((hWnd, _) =>
        {
            bool visible = Native.IsWindowVisible(hWnd);
            if (!includeInvisible && !visible) return true;
            Native.GetWindowThreadProcessId(hWnd, out uint pid);
            var rect = new Native.RECT();
            Native.GetWindowRect(hWnd, out rect);
            results.Add(new Dictionary<string, object>
            {
                ["hwnd"] = hWnd.ToInt64(),
                ["pid"] = (long)pid,
                ["title"] = GetTitle(hWnd),
                ["visible"] = visible,
                ["minimized"] = Native.IsIconic(hWnd),
                ["rect"] = new Dictionary<string, object>
                {
                    ["left"] = rect.Left, ["top"] = rect.Top,
                    ["right"] = rect.Right, ["bottom"] = rect.Bottom,
                },
            });
            return true;
        }, IntPtr.Zero);
        return results;
    }

    public static string GetTitle(IntPtr hWnd)
    {
        int len = Native.GetWindowTextLengthW(hWnd);
        if (len <= 0) return string.Empty;
        var buffer = new char[len + 1];
        int copied = Native.GetWindowTextW(hWnd, buffer, buffer.Length);
        return new string(buffer, 0, Math.Max(0, copied));
    }

    public static Dictionary<string, object> StateByHwnd(long hwndValue)
    {
        var hWnd = new IntPtr(hwndValue);
        Native.GetWindowThreadProcessId(hWnd, out uint pid);
        var rect = new Native.RECT();
        Native.GetWindowRect(hWnd, out rect);
        return new Dictionary<string, object>
        {
            ["hwnd"] = hwndValue,
            ["pid"] = (long)pid,
            ["title"] = GetTitle(hWnd),
            ["visible"] = Native.IsWindowVisible(hWnd),
            ["minimized"] = Native.IsIconic(hWnd),
            ["foreground"] = Native.GetForegroundWindow() == hWnd,
            ["rect"] = new Dictionary<string, object>
            {
                ["left"] = rect.Left, ["top"] = rect.Top,
                ["right"] = rect.Right, ["bottom"] = rect.Bottom,
            },
        };
    }
}

internal static class InputOps
{
    private static int _virtualLeft;
    private static int _virtualTop;
    private static int _virtualWidth = 1;
    private static int _virtualHeight = 1;

    public static void RefreshVirtualScreen()
    {
        var r = Native.VirtualScreenRect();
        _virtualLeft = r.Left;
        _virtualTop = r.Top;
        _virtualWidth = Math.Max(1, r.Right - r.Left);
        _virtualHeight = Math.Max(1, r.Bottom - r.Top);
    }

    /// <summary>Convert physical screen coords to the SendInput normalized space.</summary>
    private static (int x, int y) Normalize(int px, int py)
    {
        int nx = (int)(((px - _virtualLeft) * 65535L) / (_virtualWidth - 1 == 0 ? 1 : _virtualWidth - 1));
        int ny = (int)(((py - _virtualTop) * 65535L) / (_virtualHeight - 1 == 0 ? 1 : _virtualHeight - 1));
        return (Math.Clamp(nx, 0, 65535), Math.Clamp(ny, 0, 65535));
    }

    private static uint SendAll(params Native.INPUT[] inputs)
    {
        uint sent = Native.SendInput((uint)inputs.Length, inputs, Marshal.SizeOf<Native.INPUT>());
        if (sent != inputs.Length)
            throw new InvalidOperationException($"SendInput sent {sent}/{inputs.Length}");
        return sent;
    }

    public static void MouseMove(int x, int y)
    {
        var (nx, ny) = Normalize(x, y);
        var inp = new Native.INPUT
        {
            Type = 0, // INPUT_MOUSE
            Union = new Native.InputUnion
            {
                Mi = new Native.MOUSEINPUT
                {
                    Dx = nx,
                    Dy = ny,
                    DwFlags = Native.MOUSEEVENTF_MOVE | Native.MOUSEEVENTF_ABSOLUTE
                              | Native.MOUSEEVENTF_VIRTUALDESK,
                },
            },
        };
        SendAll(inp);
    }

    public static void MouseButton(bool down, string button)
    {
        uint downFlag = button switch
        {
            "left" => Native.MOUSEEVENTF_LEFTDOWN,
            "right" => Native.MOUSEEVENTF_RIGHTDOWN,
            "middle" => Native.MOUSEEVENTF_MIDDLEDOWN,
            _ => throw new ArgumentException($"unknown mouse button: {button}"),
        };
        uint upFlag = downFlag + 2;
        var inp = new Native.INPUT
        {
            Type = 0,
            Union = new Native.InputUnion
            {
                Mi = new Native.MOUSEINPUT
                {
                    DwFlags = down ? downFlag : upFlag,
                },
            },
        };
        SendAll(inp);
    }

    public static void MouseWheel(int delta, bool horizontal = false)
    {
        var inp = new Native.INPUT
        {
            Type = 0,
            Union = new Native.InputUnion
            {
                Mi = new Native.MOUSEINPUT
                {
                    MouseData = (uint)delta,
                    DwFlags = horizontal ? Native.MOUSEEVENTF_HWHEEL : Native.MOUSEEVENTF_WHEEL,
                },
            },
        };
        SendAll(inp);
    }

    public static void KeyTap(ushort vk)
    {
        KeyDown(vk);
        KeyUp(vk);
    }

    public static void KeyDown(ushort vk)
    {
        var inp = new Native.INPUT
        {
            Type = 1, // INPUT_KEYBOARD
            Union = new Native.InputUnion { Ki = new Native.KEYBDINPUT { WVk = vk } },
        };
        SendAll(inp);
    }

    public static void KeyUp(ushort vk)
    {
        var inp = new Native.INPUT
        {
            Type = 1,
            Union = new Native.InputUnion
            {
                Ki = new Native.KEYBDINPUT { WVk = vk, DwFlags = Native.KEYEVENTF_KEYUP },
            },
        };
        SendAll(inp);
    }

    private static Native.INPUT UnicodeEvent(char c, bool up) => new Native.INPUT
    {
        Type = 1,
        Union = new Native.InputUnion
        {
            Ki = new Native.KEYBDINPUT
            {
                WScan = c,
                DwFlags = Native.KEYEVENTF_UNICODE | (up ? Native.KEYEVENTF_KEYUP : 0),
            },
        },
    };

    private static Native.INPUT VkEvent(ushort vk, bool up) => new Native.INPUT
    {
        Type = 1,
        Union = new Native.InputUnion
        {
            Ki = new Native.KEYBDINPUT
            {
                WVk = vk,
                DwFlags = up ? Native.KEYEVENTF_KEYUP : 0,
            },
        },
    };

    /// <summary>
    /// Type text via KEYEVENTF_UNICODE (layout-independent). Control characters
    /// are sent as virtual keys, matching the Python KeyboardExecutor contract:
    /// \n and \r send Enter (VK 0x0D), \t sends Tab (VK 0x09).
    /// </summary>
    public static void TypeUnicode(string text)
    {
        var inputs = new List<Native.INPUT>(text.Length * 2 + 8);
        foreach (char c in text)
        {
            if (c == '\n' || c == '\r')
            {
                inputs.Add(VkEvent(0x0D, false));
                inputs.Add(VkEvent(0x0D, true));
            }
            else if (c == '\t')
            {
                inputs.Add(VkEvent(0x09, false));
                inputs.Add(VkEvent(0x09, true));
            }
            else
            {
                inputs.Add(UnicodeEvent(c, false));
                inputs.Add(UnicodeEvent(c, true));
            }
        }
        if (inputs.Count > 0) SendAll(inputs.ToArray());
    }
}

internal static class ClipboardOps
{
    public static string Read()
    {
        if (Native.OpenClipboard(IntPtr.Zero) == IntPtr.Zero)
            throw new InvalidOperationException($"OpenClipboard failed (error {Marshal.GetLastWin32Error()})");
        try
        {
            if (!Native.IsClipboardFormatAvailable(Native.CF_UNICODETEXT))
                return string.Empty;
            IntPtr hData = Native.GetClipboardData(Native.CF_UNICODETEXT);
            if (hData == IntPtr.Zero) return string.Empty;
            IntPtr ptr = Native.GlobalLock(hData);
            if (ptr == IntPtr.Zero) return string.Empty;
            try
            {
                long size = Native.GlobalSize(hData).ToInt64();
                if (size <= 0) size = 4096;
                int charCount = (int)(size / 2);
                return Marshal.PtrToStringUni(ptr, charCount) ?? string.Empty;
            }
            finally
            {
                Native.GlobalUnlock(hData);
            }
        }
        finally
        {
            Native.CloseClipboard();
        }
    }

    public static void Write(string text)
    {
        if (Native.OpenClipboard(IntPtr.Zero) == IntPtr.Zero)
            throw new InvalidOperationException($"OpenClipboard failed (error {Marshal.GetLastWin32Error()})");
        try
        {
            Native.EmptyClipboard();
            int chars = text.Length;
            IntPtr hMem = Native.GlobalAlloc(Native.GMEM_MOVEABLE,
                new UIntPtr((uint)((chars + 1) * 2)));
            if (hMem == IntPtr.Zero)
                throw new InvalidOperationException($"GlobalAlloc failed (error {Marshal.GetLastWin32Error()})");
            IntPtr ptr = Native.GlobalLock(hMem);
            if (ptr == IntPtr.Zero)
                throw new InvalidOperationException($"GlobalLock failed (error {Marshal.GetLastWin32Error()})");
            Marshal.Copy(text.ToCharArray(), 0, ptr, chars);
            Marshal.WriteInt16(ptr, chars * 2, 0); // null terminator
            Native.GlobalUnlock(hMem);
            if (Native.SetClipboardData(Native.CF_UNICODETEXT, hMem) == IntPtr.Zero)
                throw new InvalidOperationException($"SetClipboardData failed (error {Marshal.GetLastWin32Error()})");
        }
        finally
        {
            Native.CloseClipboard();
        }
    }
}

internal static class ProcessOps
{
    public static long Launch(string command, string[] args, string? cwd, bool hidden)
    {
        var psi = new ProcessStartInfo
        {
            FileName = command,
            WorkingDirectory = cwd ?? Environment.CurrentDirectory,
            UseShellExecute = false,
            CreateNoWindow = hidden,
        };
        foreach (var a in args) psi.ArgumentList.Add(a);
        if (hidden)
        {
            psi.WindowStyle = ProcessWindowStyle.Hidden;
        }
        else
        {
            psi.WindowStyle = ProcessWindowStyle.Normal;
        }
        try
        {
            var proc = Process.Start(psi);
            return proc?.Id ?? 0;
        }
        catch (Exception exc)
        {
            throw new InvalidOperationException($"Failed to launch {command}: {exc.Message}");
        }
    }
}