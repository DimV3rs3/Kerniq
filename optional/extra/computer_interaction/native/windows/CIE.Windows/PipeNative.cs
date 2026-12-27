// Named-pipe P/Invoke layer. Byte-mode pipes only: raw CreateNamedPipeW on
// this Windows build rejects message-mode flags (error 87), so message
// boundaries are provided by the 4-byte length-prefix framing instead —
// identical to the Python ipc/server.py implementation.
using System.Runtime.InteropServices;

namespace Cie.WindowsRuntime;

internal static class PipeNative
{
    public const int PIPE_ACCESS_DUPLEX = 0x00000003;
    public const int PIPE_WAIT = 0x00000000;
    public const int ERROR_BROKEN_PIPE = 109;
    public const int ERROR_NO_DATA = 232;

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern IntPtr CreateNamedPipe(
        string lpName,
        uint dwOpenMode,
        uint dwPipeMode,
        uint nMaxInstances,
        uint nOutBufferSize,
        uint nInBufferSize,
        uint nDefaultTimeOut,
        IntPtr lpSecurityAttributes);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool ConnectNamedPipe(IntPtr hNamedPipe, IntPtr lpOverlapped);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool DisconnectNamedPipe(IntPtr hNamedPipe);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool CloseHandle(IntPtr hObject);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool ReadFile(IntPtr hFile, byte[] buffer, uint nNumberOfBytesToRead,
        out int lpNumberOfBytesRead, IntPtr lpOverlapped);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool WriteFile(IntPtr hFile, byte[] buffer, uint nNumberOfBytesToWrite,
        out int lpNumberOfBytesWritten, IntPtr lpOverlapped);

    /// <summary>Write the whole buffer; returns true on success.</summary>
    public static bool WriteAll(IntPtr hFile, byte[] buffer)
    {
        return WriteFile(hFile, buffer, (uint)buffer.Length, out _, IntPtr.Zero);
    }

    /// <summary>Read up to <paramref name="length"/> bytes into buffer at offset.</summary>
    public static bool ReadFileSegment(IntPtr hFile, byte[] buffer, int offset, int length, out int bytesRead)
    {
        bytesRead = 0;
        if (length <= 0) return true;
        GCHandle handle = GCHandle.Alloc(buffer, GCHandleType.Pinned);
        try
        {
            IntPtr ptr = IntPtr.Add(handle.AddrOfPinnedObject(), offset);
            return TryReadFile(hFile, ptr, (uint)length, out bytesRead, IntPtr.Zero);
        }
        finally
        {
            handle.Free();
        }
    }

    [DllImport("kernel32.dll", SetLastError = true, EntryPoint = "ReadFile")]
    private static extern bool TryReadFile(IntPtr hFile, IntPtr buffer, uint nNumberOfBytesToRead,
        out int lpNumberOfBytesRead, IntPtr lpOverlapped);
}