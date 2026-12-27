// JSON-RPC 2.0 server over a Windows named pipe (byte mode) with 4-byte
// little-endian length-prefix framing — wire-compatible with the Python
// implementation in cie/ipc/ (protocol.py / server.py / client.py).
//
// Framing: [uint32 LE length][UTF-8 JSON body]. Max message size 16 MiB,
// matching the Python side. Optional auth-token handshake: when a token is
// configured, the first request must be method "auth" with params.token.
using System.Buffers.Binary;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

namespace Cie.WindowsRuntime;

internal sealed class RpcServer : IDisposable
{
    private const int MaxMessageSize = 16 * 1024 * 1024;
    private const string AuthMethod = "auth";

    private readonly string _pipeName;
    private readonly string? _authToken;
    private readonly CancellationTokenSource _cts = new();
    private Task? _loop;
    private volatile bool _running;

    public bool Running => _running;

    public RpcServer(string pipeName, string? authToken)
    {
        _pipeName = pipeName;
        _authToken = string.IsNullOrEmpty(authToken) ? null : authToken;
    }

    public void Start()
    {
        _running = true;
        _loop = Task.Run(ServerLoop);
    }

    public void Stop()
    {
        _cts.Cancel();
        try { _loop?.Wait(TimeSpan.FromSeconds(5)); } catch (AggregateException) { /* cancel fault */ }
        _running = false;
    }

    public void Dispose()
    {
        Stop();
        _cts.Dispose();
    }

    private void ServerLoop()
    {
        while (!_cts.IsCancellationRequested)
        {
            IntPtr handle = IntPtr.Zero;
            try
            {
                handle = PipeNative.CreateNamedPipe(
                    _pipeName,
                    PipeNative.PIPE_ACCESS_DUPLEX,
                    PipeNative.PIPE_WAIT,
                    1, 65536, 65536,
                    0, IntPtr.Zero);
                if (handle == new IntPtr(-1) || handle == IntPtr.Zero)
                {
                    int err = Marshal.GetLastWin32Error();
                    Console.Error.WriteLine($"CreateNamedPipe failed (error {err}) for {_pipeName}");
                    Task.Delay(500, _cts.Token).Wait();
                    continue;
                }

                while (!_cts.IsCancellationRequested)
                {
                    bool connected = PipeNative.ConnectNamedPipe(handle, IntPtr.Zero);
                    if (!connected)
                    {
                        int connErr = Marshal.GetLastWin32Error();
                        Log.Line($"ConnectNamedPipe failed (error {connErr})");
                        if (connErr == PipeNative.ERROR_BROKEN_PIPE) { Thread.Sleep(50); continue; }
                        // Timeouts / pending are normal on a blocking pipe.
                        if (connErr is 0 or 231 or 109 or 232 or 233) { Thread.Sleep(20); continue; }
                        Log.Line($"ConnectNamedPipe failed (error {connErr}); recreating pipe");
                        break;
                    }

                    Log.Line("client connected; serving");
                    bool alive = ServeConnection(handle);
                    Log.Line($"connection ended (alive={alive})");
                    PipeNative.DisconnectNamedPipe(handle);
                    if (!alive) break;
                }
            }
            catch (OperationCanceledException)
            {
                break;
            }
            catch (Exception exc)
            {
                Log.Line($"pipe loop error: {exc}");
                if (_cts.IsCancellationRequested) break;
                Task.Delay(500, _cts.Token).Wait();
            }
            finally
            {
                if (handle != IntPtr.Zero && handle != new IntPtr(-1))
                    PipeNative.CloseHandle(handle);
            }
        }
    }

    private bool ServeConnection(IntPtr handle)
    {
        bool authenticated = _authToken is null;
        while (!_cts.IsCancellationRequested)
        {
            byte[] frame = ReadFrame(handle);
            if (frame.Length == 0) { Log.Line("ReadFrame: empty (client gone)"); return true; }
            Log.Line($"ReadFrame: {frame.Length} bytes");

            JsonElement request;
            try
            {
                request = JsonSerializer.Deserialize<JsonElement>(frame, JsonContext.Options);
            }
            catch (JsonException)
            {
                WriteFrame(handle, ErrorEnvelope(default, -32700, "parse error"));
                continue;
            }

            var response = HandleMessage(request, ref authenticated);
            if (response is not null)
            {
                if (!WriteFrame(handle, response)) return true;
            }
        }
        return true;
    }

    private byte[] ReadFrame(IntPtr handle)
    {
        // The pipe is blocking (nDefaultTimeOut=0): ReadFile either fills the
        // buffer, blocks, or fails fatally (client gone). Any failure therefore
        // means the connection is over — signal it with an empty frame so the
        // caller re-arms ConnectNamedPipe instead of busy-spinning.
        byte[] header = new byte[4];
        int read;
        if (!ReadExact(handle, header, out read) || read < 4) return Array.Empty<byte>();
        uint length = BinaryPrimitives.ReadUInt32LittleEndian(header);
        if (length == 0) return Array.Empty<byte>();
        if (length > MaxMessageSize) return Array.Empty<byte>();
        byte[] body = new byte[length];
        if (!ReadExact(handle, body, out read) || read < length) return Array.Empty<byte>();
        return body;
    }

    private static bool ReadExact(IntPtr handle, byte[] buffer, out int totalRead)
    {
        totalRead = 0;
        while (totalRead < buffer.Length)
        {
            bool ok = PipeNative.ReadFileSegment(handle, buffer, totalRead, buffer.Length - totalRead, out int got);
            if (!ok)
            {
                int err = Marshal.GetLastWin32Error();
                if (err == PipeNative.ERROR_BROKEN_PIPE || err == PipeNative.ERROR_NO_DATA)
                    return false;
                if (err == 232 || err == 233) return false; // shared revoked / state change
                return false;
            }
            if (got <= 0) return false;
            totalRead += got;
        }
        return true;
    }

    private static bool WriteFrame(IntPtr handle, byte[] payload)
    {
        byte[] header = new byte[4];
        BinaryPrimitives.WriteUInt32LittleEndian(header, (uint)payload.Length);
        if (!PipeNative.WriteAll(handle, header)) return false;
        if (!PipeNative.WriteAll(handle, payload)) return false;
        return true;
    }

    private byte[]? HandleMessage(JsonElement request, ref bool authenticated)
    {
        if (request.ValueKind != JsonValueKind.Object)
            return ErrorEnvelope(request, -32600, "request is not a JSON object");

        string? method = request.TryGetProperty("method", out var m) ? m.GetString() : null;
        if (method is null)
            return ErrorEnvelope(request, -32600, "missing method");

        JsonElement id = request.TryGetProperty("id", out var idEl) ? idEl : default;
        request.TryGetProperty("params", out JsonElement parameters);

        // Auth gate: first request must carry the token when one is configured.
        if (_authToken is not null && !authenticated)
        {
            if (method != AuthMethod)
                return ErrorEnvelope(id, -32600, "authentication required");
            string? token = parameters.ValueKind == JsonValueKind.Object &&
                            parameters.TryGetProperty("token", out var t) ? t.GetString() : null;
            if (token != _authToken)
                return ErrorEnvelope(id, -32600, "invalid auth token");
            authenticated = true;
            return SuccessEnvelope(id, new { authenticated = true });
        }

        try
        {
            object? result = Methods.Dispatch(method, parameters);
            if (result == Methods.NotFound)
                return ErrorEnvelope(id, -32601, $"method not found: {method}");
            return SuccessEnvelope(id, result);
        }
        catch (Exceptions.RiskDeniedException exc)
        {
            return ErrorEnvelope(id, -32001, exc.Message);
        }
        catch (Exceptions.EmergencyStopException)
        {
            return ErrorEnvelope(id, -32000, "emergency stop");
        }
        catch (Exceptions.TimeoutException exc)
        {
            return ErrorEnvelope(id, -32002, exc.Message);
        }
        catch (Exception exc)
        {
            return ErrorEnvelope(id, -32603, exc.Message);
        }
    }

    private static byte[] SuccessEnvelope(JsonElement id, object? result)
    {
        using var ms = new MemoryStream();
        using (var writer = new Utf8JsonWriter(ms))
        {
            writer.WriteStartObject();
            writer.WriteString("jsonrpc", "2.0");
            WriteId(writer, id);
            writer.WritePropertyName("result");
            JsonSerializer.Serialize(writer, result, JsonContext.Options);
            writer.WriteEndObject();
        }
        return ms.ToArray();
    }

    private static byte[] ErrorEnvelope(JsonElement id, int code, string message)
    {
        using var ms = new MemoryStream();
        using (var writer = new Utf8JsonWriter(ms))
        {
            writer.WriteStartObject();
            writer.WriteString("jsonrpc", "2.0");
            WriteId(writer, id);
            writer.WriteStartObject("error");
            writer.WriteNumber("code", code);
            writer.WriteString("message", message);
            writer.WriteEndObject();
            writer.WriteEndObject();
        }
        return ms.ToArray();
    }

    private static void WriteId(Utf8JsonWriter writer, JsonElement id)
    {
        writer.WritePropertyName("id");
        if (id.ValueKind == JsonValueKind.Number) writer.WriteNumberValue(id.GetInt64());
        else if (id.ValueKind == JsonValueKind.String) writer.WriteStringValue(id.GetString());
        else writer.WriteNullValue();
    }

}

internal static class Log
{
    private static readonly object Gate = new();

    public static void Line(string message)
    {
        lock (Gate)
        {
            Console.Error.WriteLine($"[{DateTime.UtcNow:HH:mm:ss.fff}] {message}");
        }
    }
}

internal static class JsonContext
{
    public static readonly JsonSerializerOptions Options = new()
    {
        PropertyNameCaseInsensitive = false,
        DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.Never,
    };
}

internal static class Exceptions
{
    public sealed class RiskDeniedException : Exception
    {
        public RiskDeniedException(string message) : base(message) { }
    }

    public sealed class EmergencyStopException : Exception
    {
        public EmergencyStopException(string message) : base(message) { }
    }

    public sealed class TimeoutException : Exception
    {
        public TimeoutException(string message) : base(message) { }
    }
}