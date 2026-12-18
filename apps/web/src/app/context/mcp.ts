// F7-S4 (US-083): "Connect an AI assistant" on /context. Builds the MCP client
// configuration for the read-only server in apps/mcp. Pure logic, no React:
// node --test checks it directly.
//
// The token is shown only after "Show", and only in this browser: it is the
// same secret this browser already keeps for the workspace.

import type { WorkspaceCredentials } from "./workspace";

export const MCP_TOOLS = ["search_context", "get_story", "list_backlog"] as const;

export const MCP_README_URL =
  "https://github.com/kleberdiasguilherme/po-copilot/blob/main/apps/mcp/README.md";

const MASK = "••••••••";

/** The `mcpServers` entry for Claude Desktop (claude_desktop_config.json). */
export function mcpDesktopConfig(
  apiUrl: string,
  credentials: WorkspaceCredentials,
  reveal: boolean,
  scriptPath = "C:/path/to/po-copilot/apps/mcp/run_server.py",
): string {
  return JSON.stringify(
    {
      mcpServers: {
        "po-copilot": {
          command: "python",
          args: [scriptPath],
          env: {
            PO_COPILOT_API_URL: apiUrl.replace(/\/+$/, ""),
            PO_COPILOT_WORKSPACE_ID: credentials.id,
            PO_COPILOT_WORKSPACE_TOKEN: reveal ? credentials.token : MASK,
          },
        },
      },
    },
    null,
    2,
  );
}

/** The same server for Claude Code, as one `claude mcp add` command. */
export function mcpClaudeCodeCommand(
  apiUrl: string,
  credentials: WorkspaceCredentials,
  reveal: boolean,
  scriptPath = "/path/to/po-copilot/apps/mcp/run_server.py",
): string {
  return [
    "claude mcp add po-copilot",
    `-e PO_COPILOT_API_URL=${apiUrl.replace(/\/+$/, "")}`,
    `-e PO_COPILOT_WORKSPACE_ID=${credentials.id}`,
    `-e PO_COPILOT_WORKSPACE_TOKEN=${reveal ? credentials.token : MASK}`,
    `-- python ${scriptPath}`,
  ].join(" ");
}
