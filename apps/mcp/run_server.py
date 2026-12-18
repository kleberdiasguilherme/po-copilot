"""Entry point for MCP clients: `python <path>/apps/mcp/run_server.py`.

Works from any working directory (Claude Desktop starts servers elsewhere):
it puts this folder on the import path, then runs the stdio server.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from po_copilot_mcp.server import main  # noqa: E402

if __name__ == "__main__":
    main()
