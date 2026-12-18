"use client";

// F7-S4 (US-083): how to read this workspace from Claude Desktop / Claude Code
// through the read-only MCP server (apps/mcp). Collapsed by default; the token
// stays masked until "Show".

import { useState } from "react";

import { MCP_README_URL, MCP_TOOLS, mcpClaudeCodeCommand, mcpDesktopConfig } from "./mcp";
import type { WorkspaceCredentials } from "./workspace";

const SECONDARY =
  "rounded-lg border border-black/15 px-3 py-1.5 text-sm hover:bg-black/5 dark:border-white/20 dark:hover:bg-white/10";

export function McpConnect({
  apiUrl,
  credentials,
}: {
  apiUrl: string;
  credentials: WorkspaceCredentials;
}) {
  const [reveal, setReveal] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);

  async function copy(label: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(label);
    } catch {
      setCopied(null);
    }
  }

  const desktop = mcpDesktopConfig(apiUrl, credentials, reveal);
  const code = mcpClaudeCodeCommand(apiUrl, credentials, reveal);

  return (
    <section aria-labelledby="mcp-heading" className="mt-8">
      <details className="rounded-xl border border-black/10 p-4 dark:border-white/15">
        <summary className="cursor-pointer">
          <h2 id="mcp-heading" className="inline text-lg font-medium">
            Connect an AI assistant (MCP, read-only)
          </h2>
        </summary>
        <p className="mt-3 text-sm text-black/70 dark:text-white/70">
          Read this workspace from Claude Desktop or Claude Code with a small local server
          (Python, nothing to install). It has three tools, all read-only:{" "}
          {MCP_TOOLS.map((t, i) => (
            <span key={t}>
              <code>{t}</code>
              {i < MCP_TOOLS.length - 1 ? ", " : ""}
            </span>
          ))}
          . It cannot add, edit, approve or export anything: that stays here, with you. The
          search returns passages only — no model is called on our side.
        </p>
        <p className="mt-2 text-sm text-amber-800 dark:text-amber-300">
          The token gives read access to this workspace. Treat it like a password, and delete the
          workspace to revoke it.
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className={SECONDARY} onClick={() => setReveal((r) => !r)}>
            {reveal ? "Hide token" : "Show token"}
          </button>
          <button type="button" className={SECONDARY} onClick={() => copy("desktop", mcpDesktopConfig(apiUrl, credentials, true))}>
            Copy Claude Desktop config
          </button>
          <button type="button" className={SECONDARY} onClick={() => copy("code", mcpClaudeCodeCommand(apiUrl, credentials, true))}>
            Copy Claude Code command
          </button>
        </div>
        <p aria-live="polite" className="mt-1 min-h-5 text-xs text-black/60 dark:text-white/60">
          {copied === "desktop" && "Copied, with the token. Replace the path to run_server.py."}
          {copied === "code" && "Copied, with the token. Replace the path to run_server.py."}
        </p>
        <p className="mt-2 text-sm font-medium">Claude Desktop — claude_desktop_config.json</p>
        <pre className="mt-1 overflow-x-auto rounded-lg bg-black/[0.04] p-3 text-xs dark:bg-white/[0.06]">
          {desktop}
        </pre>
        <p className="mt-3 text-sm font-medium">Claude Code</p>
        <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-all rounded-lg bg-black/[0.04] p-3 text-xs dark:bg-white/[0.06]">
          {code}
        </pre>
        <p className="mt-3 text-sm">
          Step by step:{" "}
          <a className="underline underline-offset-2" href={MCP_README_URL} target="_blank" rel="noreferrer">
            apps/mcp/README.md
          </a>
          .
        </p>
      </details>
    </section>
  );
}
