"""MCP call statistics tracking.

Tracks per-tool call counts, response sizes, estimated token consumption,
and elapsed time. Statistics are grouped by memory mode, enabling direct
comparison of token overhead across off/minimal/standard/full modes.

Usage:
    from ombrebrain.call_stats import record_call, get_stats, reset_stats

    # After a tool call completes:
    record_call(
        tool_name="breath",
        mode="standard",
        elapsed_ms=490,
        response_chars=1756,
        blocked=False,
    )

    # Retrieve statistics:
    stats = get_stats()  # Returns a dict snapshot
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

# Rough token estimation: mixed Chinese/English averages ~2.5 chars per token
_CHARS_PER_TOKEN = 2.5


def estimate_tokens(char_count: int) -> int:
    """Estimate token count from character count."""
    return max(0, int(char_count / _CHARS_PER_TOKEN))


@dataclass
class ToolStats:
    """Statistics for a single tool within a mode."""

    total_calls: int = 0
    blocked_calls: int = 0
    total_elapsed_ms: float = 0.0
    total_response_chars: int = 0
    total_estimated_tokens: int = 0
    min_elapsed_ms: float = float("inf")
    max_elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        """Serialize to a plain dict for API responses."""
        avg_ms = (
            self.total_elapsed_ms / self.total_calls
            if self.total_calls > 0
            else 0
        )
        avg_chars = (
            self.total_response_chars / self.total_calls
            if self.total_calls > 0
            else 0
        )
        avg_tokens = (
            self.total_estimated_tokens / self.total_calls
            if self.total_calls > 0
            else 0
        )
        return {
            "total_calls": self.total_calls,
            "blocked_calls": self.blocked_calls,
            "successful_calls": self.total_calls - self.blocked_calls,
            "total_elapsed_ms": round(self.total_elapsed_ms, 1),
            "avg_elapsed_ms": round(avg_ms, 1),
            "min_elapsed_ms": round(self.min_elapsed_ms, 1) if self.min_elapsed_ms != float("inf") else 0,
            "max_elapsed_ms": round(self.max_elapsed_ms, 1),
            "total_response_chars": self.total_response_chars,
            "avg_response_chars": round(avg_chars, 1),
            "total_estimated_tokens": self.total_estimated_tokens,
            "avg_estimated_tokens": round(avg_tokens, 1),
        }


@dataclass
class ModeStats:
    """Aggregated statistics for one memory mode."""

    tools: dict[str, ToolStats] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {name: ts.to_dict() for name, ts in sorted(self.tools.items())}


class CallStatsTracker:
    """Thread-safe call statistics tracker."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._modes: dict[str, ModeStats] = {}
        self._started_at = time.time()

    def record_call(
        self,
        tool_name: str,
        mode: str,
        elapsed_ms: float,
        response_chars: int = 0,
        blocked: bool = False,
    ) -> None:
        """Record a single tool call."""
        with self._lock:
            if mode not in self._modes:
                self._modes[mode] = ModeStats()
            mode_stats = self._modes[mode]
            if tool_name not in mode_stats.tools:
                mode_stats.tools[tool_name] = ToolStats()
            ts = mode_stats.tools[tool_name]
            ts.total_calls += 1
            if blocked:
                ts.blocked_calls += 1
            else:
                ts.total_elapsed_ms += elapsed_ms
                ts.total_response_chars += response_chars
                ts.total_estimated_tokens += estimate_tokens(response_chars)
                ts.min_elapsed_ms = min(ts.min_elapsed_ms, elapsed_ms)
                ts.max_elapsed_ms = max(ts.max_elapsed_ms, elapsed_ms)

    def get_stats(self) -> dict:
        """Return a full statistics snapshot."""
        with self._lock:
            uptime_seconds = time.time() - self._started_at
            # Build per-mode summaries
            mode_summaries = {}
            for mode, ms in self._modes.items():
                total_calls = sum(ts.total_calls for ts in ms.tools.values())
                total_blocked = sum(ts.blocked_calls for ts in ms.tools.values())
                total_chars = sum(ts.total_response_chars for ts in ms.tools.values())
                total_tokens = sum(ts.total_estimated_tokens for ts in ms.tools.values())
                total_ms = sum(ts.total_elapsed_ms for ts in ms.tools.values())
                mode_summaries[mode] = {
                    "total_calls": total_calls,
                    "blocked_calls": total_blocked,
                    "successful_calls": total_calls - total_blocked,
                    "total_response_chars": total_chars,
                    "total_estimated_tokens": total_tokens,
                    "total_elapsed_ms": round(total_ms, 1),
                    "tool_count": len(ms.tools),
                }
            return {
                "uptime_seconds": round(uptime_seconds, 1),
                "started_at": self._started_at,
                "modes": {mode: ms.to_dict() for mode, ms in sorted(self._modes.items())},
                "mode_summaries": mode_summaries,
            }

    def reset(self) -> None:
        """Reset all statistics."""
        with self._lock:
            self._modes.clear()
            self._started_at = time.time()


# Singleton
_tracker: CallStatsTracker | None = None


def init_tracker() -> CallStatsTracker:
    """Initialize the global tracker. Called once on startup."""
    global _tracker
    _tracker = CallStatsTracker()
    return _tracker


def get_tracker() -> CallStatsTracker:
    """Get the global tracker."""
    if _tracker is None:
        return init_tracker()
    return _tracker


def record_call(
    tool_name: str,
    mode: str,
    elapsed_ms: float,
    response_chars: int = 0,
    blocked: bool = False,
) -> None:
    """Convenience: record a call via the global tracker."""
    get_tracker().record_call(tool_name, mode, elapsed_ms, response_chars, blocked)


def get_stats() -> dict:
    """Convenience: get stats from the global tracker."""
    return get_tracker().get_stats()


def reset_stats() -> None:
    """Convenience: reset the global tracker."""
    get_tracker().reset()
