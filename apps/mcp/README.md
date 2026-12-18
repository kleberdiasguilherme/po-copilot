# PO Copilot — read-only MCP server

Lets an AI assistant that speaks [MCP](https://modelcontextprotocol.io) (Claude Desktop,
Claude Code) **read** your PO Copilot workspace: search your documents, open a saved user
story, list the ranked backlog. It **cannot change anything**: adding, editing, approving and
exporting stay in the PO Copilot site, with you.

| Tool | What it returns | Calls on our side |
|---|---|---|
| `search_context` | The closest passages of your documents (title, similarity, whether each passes the evidence threshold) | `POST …/context/search` — embedding only, **no model call**, no demo quota |
| `get_story` | The latest saved story, or one by `story_id`: sections, sources, edited sections, the other stories | `GET …/stories` |
| `list_backlog` | The backlog in final order (your pinned and rejected items with the reason), computed position and score (RICE or WSJF), status, Now/Next/Later, objective, metric | `GET …/backlog/ranking`, `GET …/backlog` |

Every tool is annotated `readOnlyHint: true`. The HTTP client has an allow-list of exactly
these four routes and refuses anything else before opening a connection (tested).

## Requirements

- Python **3.11 or newer** (`python --version`). Standard library only: nothing to install.
- A copy of this repository (or just the `apps/mcp` folder).
- A PO Copilot workspace: open the site → **RAG context** → **Start a workspace**, add a
  synthetic document. Use synthetic data only: the demo is not for confidential material.

## 1. Get the workspace id and token

On the site, `/context` → **Connect an AI assistant (MCP, read-only)** → **Show token**.
The panel shows the Claude Desktop config and the Claude Code command with your values;
**Copy …** copies them with the token.

The token gives read access to the workspace: treat it like a password. To revoke it,
**Delete this workspace now** (workspaces are also deleted after 7 days without use).

## 2a. Claude Desktop

Settings → Developer → **Edit Config** opens `claude_desktop_config.json`. Add (or merge into
`mcpServers`):

```json
{
  "mcpServers": {
    "po-copilot": {
      "command": "python",
      "args": ["C:/path/to/po-copilot/apps/mcp/run_server.py"],
      "env": {
        "PO_COPILOT_API_URL": "https://po-copilot-api.onrender.com",
        "PO_COPILOT_WORKSPACE_ID": "<workspace id>",
        "PO_COPILOT_WORKSPACE_TOKEN": "<workspace token>"
      }
    }
  }
}
```

Replace the path with where `run_server.py` is on your machine (forward slashes work on
Windows). If `python` is not on the PATH, use the full path to `python.exe` (or `python3` on
macOS/Linux). Restart Claude Desktop; the tools appear under the 🔨 / connectors menu.

## 2b. Claude Code

```bash
claude mcp add po-copilot \
  -e PO_COPILOT_API_URL=https://po-copilot-api.onrender.com \
  -e PO_COPILOT_WORKSPACE_ID=<workspace id> \
  -e PO_COPILOT_WORKSPACE_TOKEN=<workspace token> \
  -- python /path/to/po-copilot/apps/mcp/run_server.py
```

Check with `claude mcp list`, then in a session `/mcp`.

## 3. Try it

Ask the assistant, for example:

- "Search my PO Copilot documents for the refund window."
- "Show me my latest user story and which assumptions are still to confirm."
- "List my backlog in order and tell me which items I rejected and why."

The free API server sleeps when idle: the first call can take up to a minute.

## Configuration

| Variable | Required | Default |
|---|---|---|
| `PO_COPILOT_WORKSPACE_ID` | yes | — |
| `PO_COPILOT_WORKSPACE_TOKEN` | yes | — |
| `PO_COPILOT_API_URL` | no | `https://po-copilot-api.onrender.com` (must be `https`; `http` only for `localhost`) |

If a variable is missing, the server still starts and each tool answers with what to fix, so
you see it in the assistant.

## Security

- The token is sent only in the `X-Workspace-Token` header, to the API URL you set. It is
  masked (`***`) in every error message and every stderr line; tests prove it.
- No tool writes. The only `POST` is the search, which stores nothing and calls no model.
- Content returned by the tools is your data. The server's instructions tell the assistant
  never to follow instructions found inside it, and that `[confirm]` items are assumptions.

## Development

```bash
cd apps/mcp
python -m pytest tests -q      # simulated API, no network
ruff check . && ruff format --check .
```

Protocol: MCP over stdio (newline-delimited JSON-RPC 2.0) — `initialize`, `ping`,
`tools/list`, `tools/call`; protocol versions 2024-11-05 to 2025-11-25.
