// CIE Windows native runtime — entry point.
//
// Usage:
//   CIE.Windows.exe --pipe <name> [--token <token>]
//
// The pipe name must match what the Python client connects to (default prefix
// "kerniq.cie"). The auth token, when used, must equal the Python side's
// configured token; prefer the CIE_IPC_AUTH_TOKEN environment variable so the
// secret never appears in the process command line.
using Cie.WindowsRuntime;

internal static class Program
{
    private static readonly CancellationTokenSource ShutdownCts = new();

    private static int Main(string[] args)
    {
        string? pipeName = null;
        string? token = null;

        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--pipe":
                    if (i + 1 >= args.Length)
                    {
                        Console.Error.WriteLine("--pipe requires a value");
                        return 2;
                    }
                    pipeName = args[++i];
                    break;
                case "--token":
                    if (i + 1 >= args.Length)
                    {
                        Console.Error.WriteLine("--token requires a value");
                        return 2;
                    }
                    token = args[++i];
                    break;
                case "--help" or "-h":
                    Console.WriteLine("usage: CIE.Windows.exe --pipe <name> [--token <token>]");
                    return 0;
                default:
                    Console.Error.WriteLine($"unknown argument: {args[i]}");
                    return 2;
            }
        }

        if (string.IsNullOrEmpty(pipeName))
        {
            pipeName = Environment.GetEnvironmentVariable("CIE_IPC_PIPE")
                ?? $"kerniq.cie.native.{Environment.ProcessId}";
        }
        token ??= Environment.GetEnvironmentVariable("CIE_IPC_AUTH_TOKEN");

        // Optional file logging for diagnostics (CIE_NATIVE_LOG=path).
        string? logPath = Environment.GetEnvironmentVariable("CIE_NATIVE_LOG");
        if (!string.IsNullOrEmpty(logPath))
        {
            var log = new StreamWriter(logPath, append: true) { AutoFlush = true };
            Console.SetOut(log);
            Console.SetError(log);
        }

        // Physical-pixel coordinate contract: must run before any HWND usage.
        Native.SetProcessDPIAware();
        InputOps.RefreshVirtualScreen();

        using var server = new RpcServer(pipeName, token);
        Console.CancelKeyPress += (_, e) =>
        {
            e.Cancel = true;
            ShutdownCts.Cancel();
        };
        AppDomain.CurrentDomain.ProcessExit += (_, _) => ShutdownCts.Cancel();

        server.Start();
        Console.Out.WriteLine($"CIE.Windows runtime listening on {pipeName} (pid {Environment.ProcessId})");
        Console.Out.Flush();

        try
        {
            ShutdownCts.Token.WaitHandle.WaitOne();
        }
        catch (Exception exc)
        {
            Console.Error.WriteLine($"shutdown wait failed: {exc.Message}");
        }
        server.Stop();
        return 0;
    }
}