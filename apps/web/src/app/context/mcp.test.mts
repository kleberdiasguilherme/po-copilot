// Roda com `npm test`. F7-S4 (US-083): a configuracao do servidor MCP
// somente leitura, com o token escondido ate o "Show".

import assert from "node:assert/strict";
import { test } from "node:test";

import { MCP_TOOLS, mcpClaudeCodeCommand, mcpDesktopConfig } from "./mcp.ts";

const creds = { id: "0b5c6f7e-1a2b-4c3d-8e9f-0123456789ab", token: "secret-token-123" };

test("the desktop config hides the token until revealed", () => {
  const hidden = mcpDesktopConfig("https://api.example.test/", creds, false);
  assert.ok(!hidden.includes(creds.token));
  const parsed = JSON.parse(mcpDesktopConfig("https://api.example.test/", creds, true));
  const server = parsed.mcpServers["po-copilot"];
  assert.equal(server.command, "python");
  assert.match(server.args[0], /apps\/mcp\/run_server\.py$/);
  assert.deepEqual(server.env, {
    PO_COPILOT_API_URL: "https://api.example.test",
    PO_COPILOT_WORKSPACE_ID: creds.id,
    PO_COPILOT_WORKSPACE_TOKEN: creds.token,
  });
});

test("the Claude Code command has the same values", () => {
  assert.ok(!mcpClaudeCodeCommand("https://api.example.test", creds, false).includes(creds.token));
  const shown = mcpClaudeCodeCommand("https://api.example.test", creds, true);
  assert.ok(shown.startsWith("claude mcp add po-copilot "));
  assert.ok(shown.includes(`-e PO_COPILOT_WORKSPACE_ID=${creds.id}`));
  assert.ok(shown.includes(`-e PO_COPILOT_WORKSPACE_TOKEN=${creds.token}`));
  assert.ok(shown.endsWith("-- python /path/to/po-copilot/apps/mcp/run_server.py"));
});

test("only the three read-only tools are announced", () => {
  assert.deepEqual([...MCP_TOOLS], ["search_context", "get_story", "list_backlog"]);
});
