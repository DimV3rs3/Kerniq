# MCP Server

Language: **English** | [Русский](../ru/mcp/server.md)

Kerniq can act as an MCP **server** and expose selected internal tools to external MCP clients
(LM Studio chat, Claude Desktop, other agents, IDEs).

## Requirements

```bash
pip install -e ".[mcp]"
# or: pip install mcp
```

`kerniq` must be on `PATH` (or use the full path to `kerniq.exe` / `python -m Kerniq`).

## How it works

1. CLI starts `MCPServerAdapter` with the internal `ToolRegistry` (filesystem, web, terminal packs if enabled).
2. Tools advertised by `list_tools` come from `[mcp].published_tools`.
   An empty list is not a hardcoded snapshot: the server publishes every
   **currently discovered** tool the security policy would run without a human.
   Add a pack and it appears on the next `kerniq mcp serve`. `["*"]` publishes
   every non-critical tool. An explicit list is a manual allowlist.
3. On `call_tool`, the adapter maps the MCP request to the internal `Tool.execute(...)` with a workspace-bound context.
4. Transport is **stdio** (official `mcp` ≥ 2.0 low-level `Server` + `stdio_server`). Logs go to **stderr**.

**Not every Kerniq tool is published by default.** Tools whose risk sits above the auto-approve ceiling are skipped unless they come from a trusted source: an **installed plugin** (operator chose to install it) or a **configured external server** (bridge). Critical-risk tools and `agent_visible = False` commands stay off regardless. In other words, `list_tools` includes:

* built-in Kerniq packs the policy would run without a human,
* tool-pack tools of every enabled plugin (`skill_*`, `mail_*`, `binary_*`, `github_*`, …),
* tools of bridged external MCP servers (see below),
* three bridge management meta-tools: `mcp_bridge_status`, `mcp_bridge_add_server`, `mcp_bridge_remove_server`.

## External MCP servers (bridge)

Kerniq can connect **other** MCP servers and re-publish their tools through its own MCP server — a full proxy. Servers are declared under `[[mcp.servers]]` in `state/platform.toml`:

```toml
[[mcp.servers]]
name = "context7"
command = "npx"                 # stdio transport
args = ["-y", "@upstash/context7-mcp"]
env = {}

[[mcp.servers]]
name = "remote"                  # streamable HTTP transport
url = "http://127.0.0.1:8100/mcp"
```

Their tools appear as `<name>__<tool>` and follow the same publication rules.
Connections are lazy and self-healing: a server that dies is re-spawned on the next call.

Manage them from the CLI:

```bash
kerniq mcp servers list [--probe]        # configured servers (+ live tool counts)
kerniq mcp servers add NAME --command CMD --args A B [--env K=V]
kerniq mcp servers add NAME --url http://host/mcp
kerniq mcp servers remove NAME
```

…or at runtime through Kerniq's own MCP (persists to config immediately):

* `mcp_bridge_status` — transport, target, live status per server,
* `mcp_bridge_add_server {name, command|url, args?, env?}` — connect now + persist,
* `mcp_bridge_remove_server {name}` — unregister tools + delete config block.

## Run

```bash
kerniq mcp validate
kerniq mcp serve
kerniq mcp serve --workspace E:\path\to\workspace
```

## Configuration

```toml
[mcp]
enabled = true
servers = []
published_tools = [
  "list_directory",
  "read_file",
  "file_exists",
  "get_file_info",
  "web_search",
  "fetch_url",
]
```

Match by **tool name** or **tool_id**.

## Connect to LM Studio (0.4.x) chat as an agent with tools

LM Studio is an **MCP client**: it spawns your server and lets a tool-capable model call tools during normal chat. You do **not** need to paste a system prompt every time once MCP is configured.

### 1. Install Kerniq with MCP

```bat
cd E:\Kerniq
pip install -e ".[dev,mcp]"
```

Ensure the console script is reachable, e.g.:

```bat
where kerniq
kerniq mcp validate
```

If `kerniq` is not on PATH, use the full path to `kerniq.exe` under  
`%APPDATA%\Python\Python3xx\Scripts\` or:

```bat
python -m Kerniq mcp serve --workspace E:\Kerniq\workspace
```

### 2. Edit LM Studio `mcp.json`

In LM Studio:

1. Right sidebar → **Program** tab  
2. **Install → Edit mcp.json**  
3. Add (adapt paths):

```json
{
  "mcpServers": {
    "kerniq": {
      "command": "kerniq",
      "args": [
        "mcp",
        "serve",
        "--workspace",
        "E:\\Kerniq\\workspace"
      ]
    }
  }
}
```

Windows alternatives if `kerniq` is not on PATH:

```json
"command": "python",
"args": ["-m", "Kerniq", "mcp", "serve", "--workspace", "E:\\Kerniq\\workspace"]
```

or absolute path to `kerniq.exe`.

File location: `%USERPROFILE%\.lmstudio\mcp.json` (also editable via the UI).

### 3. Enable MCP in LM Studio

- Use a **tool-capable** model (function/tool calling in the model card).
- In chat / server settings, allow **MCP / tools** and “Allow calling servers from mcp.json” if present.
- After saving `mcp.json`, LM Studio loads the server; tool list should include Kerniq tools (`web_search`, `fetch_url`, …).

### 4. Chat

Ask something that needs the web, e.g. “What is the latest release of X? Search and summarize.”  
The model should call `web_search` / `fetch_url` without you rewriting a custom agent prompt each time. LM Studio may show a confirmation UI for tool calls.

### Reality check

| Expectation | Reality |
|-------------|---------|
| Model uses `web_search` + `fetch_url` in LM Studio chat | **Yes**, if MCP is configured and the model supports tools |
| Full Kerniq Orchestrator loop inside LM Studio | **No** – LM Studio is the agent loop; Kerniq only **executes tools** |
| All Kerniq tools auto-exposed | **No** – only `published_tools` allowlist |
| Zero prompt engineering | Mostly – still depends on model quality and LM Studio tool UI |
| Multi-step autonomous coding agent | Prefer `kerniq run` / Web UI agent, not only MCP |

## Security

- Allowlist only.
- Same workspace path policy as the agent for filesystem tools.
- Prefer read-only + web tools for untrusted chat clients.
- stdio MCP is local-trust; no auth layer.

## Implementation notes

- Adapter: `Kerniq.mcp.server.MCPServerAdapter`
- Client adapter exists (`Kerniq.mcp.client`) for the reverse direction (Kerniq → external MCP servers); not required for LM Studio chat.
- Results returned as MCP `TextContent`
