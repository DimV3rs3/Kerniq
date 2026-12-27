"""IPC subsystem: Named Pipe transport with JSON-RPC 2.0 (spec part IX).

The Python Runtime and a future native Windows Runtime (C#) communicate over
a local Named Pipe. Frames are length-prefixed JSON-RPC 2.0 messages.
"""