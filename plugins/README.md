# Plugins

Kerniq loads every folder under `plugins/` that has a manifest. It does not import a plugin by name. An empty `plugins/` directory is a valid install: the CLI and the MCP server work with no plugins at all.

The four base plugins are not installed until you ask for them. They live in `optional/base/` and are copied into `plugins/` by the installer or by `kerniq plugins install-defaults`. Each one runs on its own. Refusing one does not disable the others.

| Folder | Id | What it is |
|--------|-----|------------|
| `web_ui/` | `plugin_web_ui` | Browser UI. Host slots: `settings`, `panel`. |
| `context_compact/` | `plugin_context_compact` | Replaces older turns with a memory note when the window fills. |
| `plugin_manager/` | `plugin_plugin_manager` | Search, install, remove, and check updates for other plugins. |
| `skill_manager/` | `plugin_skill_manager` | Import Agent Skills (`SKILL.md`) from GitHub or a folder and offer them to the model. |

Anything else is a separate plugin under `optional/extra/` or a GitHub repository. It is not loaded from there. Install it into `plugins/` and restart, or use the Plugin Manager once that plugin is installed.

```bash
kerniq plugins install owner/repo
kerniq plugins updates
kerniq plugins remove name --yes
```

A plugin's tools stay inside the plugin unless its manifest says:

```toml
[tools]
expose_to_agent = true
```

The default is hidden. Hidden tools stay out of `kerniq tools list`, the system prompt, and MCP.

Exposed plugin tools are in the model tool list from the start. `view_plugin_tools` remains in the code as a beta helper and is not offered. MCP tools are not listed until this chat calls `view_mcps` and then `import_mcp_tools` with one server name. Those tools are named `mcp.<server>.<tool>`, are appended after the other tools, and stay in that chat only. `update_mcps` refreshes them and drops a server that does not answer.

A slow core tool (`run_command`, `git_clone`, `web_search`, `fetch_url`, `download_file`) accepts `background=true`. It keeps running while the model does other work. The result is read with `background_jobs`.

A plugin can add UI to another plugin only when that host returns the slot from `extension_slots()`. The guest lists the offer in `contributions()`.

```bash
kerniq plugins list
kerniq plugins ui
```

`kerniq plugins ui` needs `plugins/web_ui`. Without it the command explains how to install that one plugin and exits. Server mode is a Web UI setting, not a separate plugin.
