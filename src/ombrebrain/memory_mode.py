"""Memory operation mode switch.

Provides four switchable modes that control which MCP tools are available,
allowing comparison of token consumption and user experience across modes.

Modes:
    off      — All memory tools blocked. Claude operates without external memory.
               Only `pulse` (self-check) is allowed so the user can still see state.
    minimal  — Read-only access. Claude can recall memories but cannot write new ones.
               Tools: breath, breath_search, breath_advanced, source_read, pulse,
                      letter_read, I (read), dream
    standard — Default original behavior. All 15 tools available. (baseline)
    full     — All tools available + future hooks for auto-dream, enhanced surfacing.
               Currently equivalent to standard; reserved for future expansion.

Design principles:
    — Modes never delete or modify existing memory data.
    — Mode switching is hot (no restart required).
    — The mode filter is a gate before tool dispatch, not a replacement for it.
    — `pulse` is always allowed so the Dashboard and user can verify connectivity.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

# ============================================================
# Mode definitions
# ============================================================

MODE_OFF = "off"
MODE_MINIMAL = "minimal"
MODE_STANDARD = "standard"
MODE_FULL = "full"

ALL_MODES = (MODE_OFF, MODE_MINIMAL, MODE_STANDARD, MODE_FULL)
DEFAULT_MODE = MODE_STANDARD

# ============================================================
# Tool classification
# ============================================================

# Every MCP tool name registered in server.py
ALL_TOOLS: frozenset[str] = frozenset({
    "breath",
    "breath_search",
    "breath_advanced",
    "hold",
    "grow",
    "source_read",
    "trace",
    "dream",
    "anchor",
    "release",
    "pulse",
    "plan",
    "letter_write",
    "letter_read",
    "I",
})

# Tools that only read memory (no side effects)
READ_ONLY_TOOLS: frozenset[str] = frozenset({
    "breath",
    "breath_search",
    "breath_advanced",
    "source_read",
    "pulse",
    "letter_read",
    "I",
    "dream",  # dream processes but doesn't create new buckets
})

# Tools that write/modify memory
WRITE_TOOLS: frozenset[str] = frozenset({
    "hold",
    "grow",
    "trace",
    "anchor",
    "release",
    "plan",
    "letter_write",
})

# Always-allowed tools regardless of mode (connectivity check)
ALWAYS_ALLOWED: frozenset[str] = frozenset({"pulse"})

# Mode → allowed tools mapping
MODE_ALLOWED_TOOLS: dict[str, frozenset[str]] = {
    MODE_OFF: ALWAYS_ALLOWED,
    MODE_MINIMAL: READ_ONLY_TOOLS | ALWAYS_ALLOWED,
    MODE_STANDARD: ALL_TOOLS,
    MODE_FULL: ALL_TOOLS,
}

# Mode → human-readable description (Chinese)
MODE_DESCRIPTIONS: dict[str, str] = {
    MODE_OFF: "关闭模式：所有记忆工具不可用，Claude 无外置记忆。仅 pulse 可用。",
    MODE_MINIMAL: "极简模式：只读访问，可回忆但不可写入新记忆。",
    MODE_STANDARD: "标准模式：原版全部功能，15 个工具均可用。",
    MODE_FULL: "完整模式：全部功能 + 未来扩展（当前等同标准模式）。",
}


def is_valid_mode(mode: str) -> bool:
    """Check if a mode string is valid."""
    return mode in ALL_MODES


def normalize_mode(mode: Any) -> str:
    """Normalize a mode value to a valid mode string, falling back to default."""
    if isinstance(mode, str):
        mode = mode.strip().lower()
        if mode in ALL_MODES:
            return mode
    return DEFAULT_MODE


def should_block_tool(tool_name: str, mode: str) -> bool:
    """Return True if the tool should be blocked in the given mode."""
    allowed = MODE_ALLOWED_TOOLS.get(normalize_mode(mode), ALL_TOOLS)
    return tool_name not in allowed


def get_block_message(tool_name: str, mode: str) -> str:
    """Return a user-friendly message explaining why a tool is blocked."""
    mode = normalize_mode(mode)
    if mode == MODE_OFF:
        return (
            f"[记忆模式: off] {tool_name} 在当前模式下不可用。\n"
            f"外置记忆已关闭。如需启用，请在 Dashboard 切换记忆模式。"
        )
    if mode == MODE_MINIMAL:
        return (
            f"[记忆模式: minimal] {tool_name} 在极简模式下不可用。\n"
            f"极简模式仅允许只读操作（回忆、检索、自检），不可写入或修改记忆。\n"
            f"如需写入记忆，请切换到 standard 或 full 模式。"
        )
    # standard / full should never block
    return ""


# ============================================================
# In-memory mode holder (hot-switchable, thread-safe)
# ============================================================

class MemoryModeHolder:
    """Thread-safe holder for the current memory mode.

    The mode is read from config on startup and can be hot-updated
    via the Dashboard API without restart.
    """

    def __init__(self, initial_mode: str = DEFAULT_MODE) -> None:
        self._mode = normalize_mode(initial_mode)
        self._lock = threading.RLock()
        self._listeners: list = []

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    def set_mode(self, mode: str) -> str:
        """Set a new mode. Returns the normalized mode that was set."""
        new_mode = normalize_mode(mode)
        with self._lock:
            old = self._mode
            self._mode = new_mode
        if old != new_mode:
            for listener in self._listeners:
                try:
                    listener(old, new_mode)
                except Exception:
                    pass
        return new_mode

    def on_change(self, callback) -> None:
        """Register a callback(old_mode, new_mode) for mode changes."""
        with self._lock:
            self._listeners.append(callback)

    def to_dict(self) -> dict:
        """Return a serializable snapshot of the current mode state."""
        with self._lock:
            mode = self._mode
        allowed = MODE_ALLOWED_TOOLS.get(mode, ALL_TOOLS)
        return {
            "mode": mode,
            "description": MODE_DESCRIPTIONS.get(mode, ""),
            "allowed_tools": sorted(allowed),
            "blocked_tools": sorted(ALL_TOOLS - allowed),
            "all_modes": list(ALL_MODES),
            "mode_descriptions": {m: MODE_DESCRIPTIONS[m] for m in ALL_MODES},
        }


# Singleton instance — initialized on startup
_holder: MemoryModeHolder | None = None


def init_holder(initial_mode: str = DEFAULT_MODE) -> MemoryModeHolder:
    """Initialize the global mode holder. Called once on startup."""
    global _holder
    _holder = MemoryModeHolder(initial_mode)
    return _holder


def get_holder() -> MemoryModeHolder:
    """Get the global mode holder. Raises if not initialized."""
    if _holder is None:
        return init_holder()
    return _holder


def get_current_mode() -> str:
    """Convenience: get the current mode string."""
    return get_holder().mode
