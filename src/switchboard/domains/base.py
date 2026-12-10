"""Shared pieces for domain servers."""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError


class DomainError(ToolError):
    """A request the domain refuses: unknown ID, invalid move, missing field.

    A ToolError, so MCP passes its message to the calling model; any other exception
    reaches the model only as a generic failure.
    """


def data_dir() -> Path:
    """Where domains keep state: $SWITCHBOARD_DATA_DIR, else ~/.local/share/switchboard."""
    configured = os.environ.get("SWITCHBOARD_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".local" / "share" / "switchboard"
