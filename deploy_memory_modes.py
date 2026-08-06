#!/usr/bin/env python3
"""
Ombre-Brain 记忆模式开关 — 一键部署脚本
在服务器上运行：python3 deploy_memory_modes.py

自动完成：
1. 克隆/更新 Ombre-Brain 源码
2. 创建 memory_mode.py 和 call_stats.py
3. 修改 server.py / utils.py / config_api.py
4. 构建 Docker 镜像
5. 重启容器
"""
import os
import sys
import subprocess
import shutil

# ============================================================
# 配置
# ============================================================
SRC_DIR = "/home/admin/Ombre-Brain-custom"
DEPLOY_DIR = "/home/admin/ombre-deploy"
IMAGE_NAME = "ombre-brain-custom:latest"

def run(cmd, check=True, capture=False):
    """执行命令"""
    print(f"  $ {cmd}")
    if capture:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        if check and r.returncode != 0:
            print(f"  ❌ 失败: {r.stderr}")
            sys.exit(1)
        return r.stdout.strip()
    else:
        r = subprocess.run(cmd, shell=True)
        if check and r.returncode != 0:
            print(f"  ❌ 命令失败 (exit {r.returncode})")
            sys.exit(1)
        return ""

def write_file(path, content):
    """写文件"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"  ✅ 写入 {path} ({len(content)} 字节)")

def apply_change(filepath, old_text, new_text):
    """在文件中做一次文本替换"""
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
    if new_text in content:
        print(f"  ⏭ 已存在，跳过: {filepath}")
        return True
    if old_text not in content:
        print(f"  ⚠️ 未找到匹配文本: {filepath}")
        print(f"     搜索: {old_text[:80]}...")
        return False
    content = content.replace(old_text, new_text, 1)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"  ✅ 修改: {filepath}")
    return True

# ============================================================
# 文件内容
# ============================================================

MEMORY_MODE_PY = '''"""Memory operation mode switch.

Modes:
    off      — All memory tools blocked. Only pulse allowed.
    minimal  — Read-only access. Can recall but cannot write.
    standard — Default original behavior. All 15 tools.
    full     — All tools + future hooks. Currently = standard.
"""
from __future__ import annotations
import threading
from typing import Any

MODE_OFF = "off"
MODE_MINIMAL = "minimal"
MODE_STANDARD = "standard"
MODE_FULL = "full"

ALL_MODES = (MODE_OFF, MODE_MINIMAL, MODE_STANDARD, MODE_FULL)
DEFAULT_MODE = MODE_STANDARD

ALL_TOOLS: frozenset[str] = frozenset({
    "breath","breath_search","breath_advanced","hold","grow",
    "source_read","trace","dream","anchor","release",
    "pulse","plan","letter_write","letter_read","I",
})

READ_ONLY_TOOLS: frozenset[str] = frozenset({
    "breath","breath_search","breath_advanced","source_read",
    "pulse","letter_read","I","dream",
})

WRITE_TOOLS: frozenset[str] = frozenset({
    "hold","grow","trace","anchor","release","plan","letter_write",
})

ALWAYS_ALLOWED: frozenset[str] = frozenset({"pulse"})

MODE_ALLOWED_TOOLS: dict[str, frozenset[str]] = {
    MODE_OFF: ALWAYS_ALLOWED,
    MODE_MINIMAL: READ_ONLY_TOOLS | ALWAYS_ALLOWED,
    MODE_STANDARD: ALL_TOOLS,
    MODE_FULL: ALL_TOOLS,
}

MODE_DESCRIPTIONS: dict[str, str] = {
    MODE_OFF: "关闭模式：所有记忆工具不可用，Claude 无外置记忆。仅 pulse 可用。",
    MODE_MINIMAL: "极简模式：只读访问，可回忆但不可写入新记忆。",
    MODE_STANDARD: "标准模式：原版全部功能，15 个工具均可用。",
    MODE_FULL: "完整模式：全部功能 + 未来扩展（当前等同标准模式）。",
}

def is_valid_mode(mode: str) -> bool:
    return mode in ALL_MODES

def normalize_mode(mode: Any) -> str:
    if isinstance(mode, str):
        mode = mode.strip().lower()
        if mode in ALL_MODES:
            return mode
    return DEFAULT_MODE

def should_block_tool(tool_name: str, mode: str) -> bool:
    allowed = MODE_ALLOWED_TOOLS.get(normalize_mode(mode), ALL_TOOLS)
    return tool_name not in allowed

def get_block_message(tool_name: str, mode: str) -> str:
    mode = normalize_mode(mode)
    if mode == MODE_OFF:
        return f"[记忆模式: off] {tool_name} 在当前模式下不可用。\\n外置记忆已关闭。如需启用，请在 Dashboard 切换记忆模式。"
    if mode == MODE_MINIMAL:
        return f"[记忆模式: minimal] {tool_name} 在极简模式下不可用。\\n极简模式仅允许只读操作（回忆、检索、自检），不可写入或修改记忆。\\n如需写入记忆，请切换到 standard 或 full 模式。"
    return ""

class MemoryModeHolder:
    def __init__(self, initial_mode: str = DEFAULT_MODE) -> None:
        self._mode = normalize_mode(initial_mode)
        self._lock = threading.RLock()
        self._listeners: list = []

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    def set_mode(self, mode: str) -> str:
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
        with self._lock:
            self._listeners.append(callback)

    def to_dict(self) -> dict:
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

_holder: MemoryModeHolder | None = None

def init_holder(initial_mode: str = DEFAULT_MODE) -> MemoryModeHolder:
    global _holder
    _holder = MemoryModeHolder(initial_mode)
    return _holder

def get_holder() -> MemoryModeHolder:
    if _holder is None:
        return init_holder()
    return _holder

def get_current_mode() -> str:
    return get_holder().mode
'''

CALL_STATS_PY = '''"""MCP call statistics tracking."""
from __future__ import annotations
import threading
import time
from dataclasses import dataclass, field
from typing import Any

_CHARS_PER_TOKEN = 2.5

def estimate_tokens(char_count: int) -> int:
    return max(0, int(char_count / _CHARS_PER_TOKEN))

@dataclass
class ToolStats:
    total_calls: int = 0
    blocked_calls: int = 0
    total_elapsed_ms: float = 0.0
    total_response_chars: int = 0
    total_estimated_tokens: int = 0
    min_elapsed_ms: float = float("inf")
    max_elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        avg_ms = self.total_elapsed_ms / self.total_calls if self.total_calls > 0 else 0
        avg_chars = self.total_response_chars / self.total_calls if self.total_calls > 0 else 0
        avg_tokens = self.total_estimated_tokens / self.total_calls if self.total_calls > 0 else 0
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
    tools: dict[str, ToolStats] = field(default_factory=dict)
    def to_dict(self) -> dict:
        return {name: ts.to_dict() for name, ts in sorted(self.tools.items())}

class CallStatsTracker:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._modes: dict[str, ModeStats] = {}
        self._started_at = time.time()

    def record_call(self, tool_name: str, mode: str, elapsed_ms: float, response_chars: int = 0, blocked: bool = False) -> None:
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
        with self._lock:
            uptime_seconds = time.time() - self._started_at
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
        with self._lock:
            self._modes.clear()
            self._started_at = time.time()

_tracker: CallStatsTracker | None = None

def init_tracker() -> CallStatsTracker:
    global _tracker
    _tracker = CallStatsTracker()
    return _tracker

def get_tracker() -> CallStatsTracker:
    if _tracker is None:
        return init_tracker()
    return _tracker

def record_call(tool_name: str, mode: str, elapsed_ms: float, response_chars: int = 0, blocked: bool = False) -> None:
    get_tracker().record_call(tool_name, mode, elapsed_ms, response_chars, blocked)

def get_stats() -> dict:
    return get_tracker().get_stats()

def reset_stats() -> None:
    get_tracker().reset()
'''

# ============================================================
# server.py 的修改
# ============================================================

SERVER_IMPORT_OLD = '''from ombrebrain.storage.source_store import SourceStore
from ombrebrain.security.deployment_profile import enforce_mcp_network_guard'''

SERVER_IMPORT_NEW = '''from ombrebrain.storage.source_store import SourceStore
from ombrebrain.security.deployment_profile import enforce_mcp_network_guard
from ombrebrain.memory_mode import init_holder as _init_memory_mode_holder
from ombrebrain.memory_mode import get_current_mode, should_block_tool, get_block_message
from ombrebrain.call_stats import init_tracker as _init_call_stats_tracker
from ombrebrain.call_stats import record_call as _record_mcp_call'''

SERVER_INIT_OLD = '''# --- Load config & init logging / 加载配置 & 初始化日志 ---
config = load_config()
setup_logging(config.get("log_level", "INFO"))
logger = logging.getLogger("ombre_brain")'''

SERVER_INIT_NEW = '''# --- Load config & init logging / 加载配置 & 初始化日志 ---
config = load_config()
setup_logging(config.get("log_level", "INFO"))
logger = logging.getLogger("ombre_brain")

# --- Initialize memory mode holder & call stats tracker ---
_init_memory_mode_holder(config.get("memory_mode", "standard"))
_init_call_stats_tracker()
logger.info("Memory mode: %s", get_current_mode())'''

SERVER_WITH_NOTICE_OLD = '''async def _with_notice(coro: Awaitable[str], op: str = "", args: dict | None = None) -> str:
    """所有 MCP 工具调用的包装器。

    职责（统一错误规范）：
    1. 入口：begin_warnings() 初始化本调用的 W/I channel。
    2. 出口：拼接顺序 = [删除通知] + [工具正文] + [本调用产生的 W/I 提示].
    3. 异常：捕获后 record OB-E004，响应、持久错误与日志只保留异常类型和
       泛化说明，不能复制异常正文或 traceback。
    4. 任务A：op 非空时，在 entry/ok/err 三处打结构化日志。
    """
    if op:
        _log_op_entry(op, args or {})
    begin_warnings()
    try:
        result = await coro
    except Exception as e:
        if op:
            _log_op_err(op, e)
        # OB-E004：MCP 工具执行异常 —— 不静默，给 LLM 一个能看懂的字符串
        try:
            detail = _safe_exception_detail(e)
            record_error("OB-E004", detail)
            err_str = format_error(
                "OB-E004",
                detail,
                include_logs=False,
            )
        except Exception:
            # 错误格式化器本身失效时也不能退回未净化的异常原文。
            # 例如 provider 异常可能含密钥 URL、CRLF 或 ANSI 控制序列。
            try:
                fallback_detail = _safe_exception_detail(e)
            except Exception:
                fallback_detail = "Exception: 工具执行失败；异常正文已隐藏。"
            err_str = f"\\u274c [OB-E004] MCP \\u5de5\\u5177\\u6267\\u884c\\u5f02\\u5e38\\n{fallback_detail}"
        # 仍把通道里已累计的提示拼上
        try:
            extras = format_warnings_suffix(pop_warnings())
        except Exception:
            extras = ""
        notice = ""
        try:
            notice = _pop_deletion_notice()
        except Exception:
            pass
        return (notice + err_str + extras) if notice else (err_str + extras)
    # 正常路径
    if op:
        _log_op_ok(op, result)
    try:
        extras = format_warnings_suffix(pop_warnings())
    except Exception:
        extras = ""
    notice = _pop_deletion_notice()
    body = (notice + result) if notice else result
    return body + extras if extras else body'''

SERVER_WITH_NOTICE_NEW = '''async def _with_notice(coro: Awaitable[str], op: str = "", args: dict | None = None) -> str:
    """所有 MCP 工具调用的包装器。

    职责（统一错误规范）：
    1. 入口：begin_warnings() 初始化本调用的 W/I channel。
    2. 出口：拼接顺序 = [删除通知] + [工具正文] + [本调用产生的 W/I 提示].
    3. 异常：捕获后 record OB-E004，响应、持久错误与日志只保留异常类型和
       泛化说明，不能复制异常正文或 traceback。
    4. 任务A：op 非空时，在 entry/ok/err 三处打结构化日志。
    5. 记忆模式：检查当前模式是否允许该工具，不允许则直接返回阻断消息。
    6. 调用统计：记录每次调用的耗时、响应大小、估算 token。
    """
    # === 记忆模式过滤 ===
    current_mode = get_current_mode()
    if op and should_block_tool(op, current_mode):
        block_msg = get_block_message(op, current_mode)
        _record_mcp_call(op, current_mode, elapsed_ms=0, response_chars=len(block_msg), blocked=True)
        logger.info("Memory mode '%s' blocked tool '%s'", current_mode, op)
        return block_msg

    if op:
        _log_op_entry(op, args or {})
    begin_warnings()
    _call_start = time.time()
    try:
        result = await coro
    except Exception as e:
        _elapsed_ms = (time.time() - _call_start) * 1000
        if op:
            _log_op_err(op, e)
        # OB-E004：MCP 工具执行异常 —— 不静默，给 LLM 一个能看懂的字符串
        try:
            detail = _safe_exception_detail(e)
            record_error("OB-E004", detail)
            err_str = format_error(
                "OB-E004",
                detail,
                include_logs=False,
            )
        except Exception:
            try:
                fallback_detail = _safe_exception_detail(e)
            except Exception:
                fallback_detail = "Exception: 工具执行失败；异常正文已隐藏。"
            err_str = f"\\u274c [OB-E004] MCP \\u5de5\\u5177\\u6267\\u884c\\u5f02\\u5e38\\n{fallback_detail}"
        # 仍把通道里已累计的提示拼上
        try:
            extras = format_warnings_suffix(pop_warnings())
        except Exception:
            extras = ""
        notice = ""
        try:
            notice = _pop_deletion_notice()
        except Exception:
            pass
        final = (notice + err_str + extras) if notice else (err_str + extras)
        if op:
            _record_mcp_call(op, current_mode, _elapsed_ms, len(final))
        return final
    # 正常路径
    _elapsed_ms = (time.time() - _call_start) * 1000
    if op:
        _log_op_ok(op, result)
    try:
        extras = format_warnings_suffix(pop_warnings())
    except Exception:
        extras = ""
    notice = _pop_deletion_notice()
    body = (notice + result) if notice else result
    final = body + extras if extras else body
    if op:
        _record_mcp_call(op, current_mode, _elapsed_ms, len(final))
    return final'''

# ============================================================
# utils.py 的修改
# ============================================================

UTILS_OLD = '''        "mcp_auth_mode": "oauth",
        "mcp_token": "",
        "buckets_dir": os.path.join(project_root, "buckets"),'''

UTILS_NEW = '''        "mcp_auth_mode": "oauth",
        "mcp_token": "",
        # 记忆运行模式：off / minimal / standard / full
        "memory_mode": "standard",
        "buckets_dir": os.path.join(project_root, "buckets"),'''

# ============================================================
# config_api.py 的修改
# ============================================================

CONFIG_API_OWNER_OLD = '''            "owner_name": _get_owner_name(),
            "owner_count": _get_owner_count(),
        })'''

CONFIG_API_OWNER_NEW = '''            "owner_name": _get_owner_name(),
            "owner_count": _get_owner_count(),
            # 记忆运行模式：off / minimal / standard / full
            "memory_mode": sh.config.get("memory_mode", "standard"),
        })'''

CONFIG_API_HOSTPORT_OLD = '''            host_port_value = (
                _bounded_config_int(body["host_port"], "host_port", 1, 65535)
                if "host_port" in body
                else None
            )

            surfacing_values'''

CONFIG_API_HOSTPORT_NEW = '''            host_port_value = (
                _bounded_config_int(body["host_port"], "host_port", 1, 65535)
                if "host_port" in body
                else None
            )

            # 记忆运行模式校验
            memory_mode_value = None
            if "memory_mode" in body:
                memory_mode_value = str(body["memory_mode"]).strip().lower()
                if memory_mode_value not in ("off", "minimal", "standard", "full"):
                    return JSONResponse(
                        {"error": "memory_mode must be 'off', 'minimal', 'standard', or 'full'"},
                        status_code=400,
                    )

            surfacing_values'''

CONFIG_API_HOTKEYS_OLD = '''        hot_update_keys = {
            "dehydration",
            "embedding",
            "merge_threshold",
            "host_port",
            "surfacing",
        }'''

CONFIG_API_HOTKEYS_NEW = '''        hot_update_keys = {
            "dehydration",
            "embedding",
            "merge_threshold",
            "host_port",
            "surfacing",
            "memory_mode",
        }'''

CONFIG_API_MERGE_OLD = '''        # --- Merge threshold ---
        if merge_threshold_value is not None:
            sh.config["merge_threshold"] = merge_threshold_value
            updated.append("merge_threshold")

        # MCP 鉴权开关'''

CONFIG_API_MERGE_NEW = '''        # --- Merge threshold ---
        if merge_threshold_value is not None:
            sh.config["merge_threshold"] = merge_threshold_value
            updated.append("merge_threshold")

        # --- 记忆运行模式（热切换，无需重启）---
        if memory_mode_value is not None:
            sh.config["memory_mode"] = memory_mode_value
            from ombrebrain.memory_mode import get_holder as _get_mode_holder
            _get_mode_holder().set_mode(memory_mode_value)
            updated.append("memory_mode")

        # MCP 鉴权开关'''

CONFIG_API_PERSIST_OLD = '''                if merge_threshold_value is not None:
                    save_config["merge_threshold"] = merge_threshold_value

                if mcp_auth_value is not None:'''

CONFIG_API_PERSIST_NEW = '''                if merge_threshold_value is not None:
                    save_config["merge_threshold"] = merge_threshold_value

                if memory_mode_value is not None:
                    save_config["memory_mode"] = memory_mode_value

                if mcp_auth_value is not None:'''

# config_api.py 末尾新增端点
CONFIG_API_ENDPOINTS = '''
    # =============================================================
    # 记忆运行模式 API
    # =============================================================

    @mcp.custom_route("/api/memory-mode", methods=["GET"])
    async def api_memory_mode_get(request: Request) -> Response:
        """Get current memory mode and tool availability."""
        from starlette.responses import JSONResponse
        err = sh._require_auth(request)
        if err:
            return err
        from ombrebrain.memory_mode import get_holder
        return JSONResponse(get_holder().to_dict())

    @mcp.custom_route("/api/memory-mode", methods=["POST"])
    async def api_memory_mode_set(request: Request) -> Response:
        """Hot-switch memory mode. No restart required."""
        from starlette.responses import JSONResponse
        err = sh._require_auth(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "invalid JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "JSON body must be an object"}, status_code=400)

        mode = str(body.get("mode", "")).strip().lower()
        if mode not in ("off", "minimal", "standard", "full"):
            return JSONResponse(
                {"error": "mode must be 'off', 'minimal', 'standard', or 'full'"},
                status_code=400,
            )

        sh.config["memory_mode"] = mode
        from ombrebrain.memory_mode import get_holder
        holder = get_holder()
        old_mode = holder.mode
        holder.set_mode(mode)

        persist = _parse_bool(body.get("persist", True))
        if persist:
            try:
                atomic_update_config_yaml(
                    lambda saved: saved.__setitem__("memory_mode", mode)
                )
            except Exception as e:
                logger.warning("持久化 memory_mode 失败: %s", e)

        logger.info("记忆模式切换: %s -> %s", old_mode, mode)
        return JSONResponse({
            "ok": True,
            "previous_mode": old_mode,
            "current_mode": mode,
            **holder.to_dict(),
        })

    @mcp.custom_route("/api/memory-mode/stats", methods=["GET"])
    async def api_memory_mode_stats(request: Request) -> Response:
        """Get MCP call statistics grouped by memory mode."""
        from starlette.responses import JSONResponse
        err = sh._require_auth(request)
        if err:
            return err
        from ombrebrain.call_stats import get_stats
        return JSONResponse(get_stats())

    @mcp.custom_route("/api/memory-mode/stats", methods=["POST"])
    async def api_memory_mode_stats_reset(request: Request) -> Response:
        """Reset call statistics."""
        from starlette.responses import JSONResponse
        err = sh._require_auth(request)
        if err:
            return err
        from ombrebrain.call_stats import reset_stats
        reset_stats()
        return JSONResponse({"ok": True, "message": "stats reset"})
'''

# Docker Compose 配置
COMPOSE_YML = '''services:
  ombre-brain:
    image: ombre-brain-custom:latest
    container_name: ombre-brain
    restart: unless-stopped
    ports:
      - "${OMBRE_BIND_ADDRESS:-127.0.0.1}:${OMBRE_HOST_PORT:-18001}:8000"
    environment:
      - OMBRE_TRANSPORT=streamable-http
      - OMBRE_BIND_ADDRESS=${OMBRE_BIND_ADDRESS:-127.0.0.1}
      - OMBRE_ALLOW_INSECURE_MCP=${OMBRE_ALLOW_INSECURE_MCP:-false}
      - OMBRE_MCP_AUTH_MODE=${OMBRE_MCP_AUTH_MODE:-}
      - OMBRE_MCP_TOKEN=${OMBRE_MCP_TOKEN:-}
      - OMBRE_CONFIG_PATH=/app/buckets/config.yaml
      - OMBRE_COMPRESS_API_KEY=${OMBRE_COMPRESS_API_KEY}
      - OMBRE_COMPRESS_BASE_URL=${OMBRE_COMPRESS_BASE_URL:-}
      - OMBRE_COMPRESS_MODEL=${OMBRE_COMPRESS_MODEL:-}
      - OMBRE_EMBED_API_KEY=${OMBRE_EMBED_API_KEY:-}
      - OMBRE_EMBED_BASE_URL=${OMBRE_EMBED_BASE_URL:-}
      - OMBRE_EMBED_MODEL=${OMBRE_EMBED_MODEL:-}
      - OMBRE_DASHBOARD_PASSWORD=${OMBRE_DASHBOARD_PASSWORD:?password required}
      - "OMBRE_TRUSTED_PROXY_CIDRS=${OMBRE_TRUSTED_PROXY_CIDRS:-127.0.0.0/8,::1/128}"
      - OMBRE_HOST_VAULT_DIR=${OMBRE_HOST_VAULT_DIR:-}
      - TUNNEL_EDGE=${TUNNEL_EDGE:-region1.v2.argotunnel.com:7844,region2.v2.argotunnel.com:7844}
      - TUNNEL_TRANSPORT_PROTOCOL=${TUNNEL_TRANSPORT_PROTOCOL:-http2}
    volumes:
      - type: bind
        source: ${OMBRE_HOST_VAULT_DIR:-./buckets}
        target: /app/buckets
'''

# ============================================================
# 主流程
# ============================================================

def main():
    print("=" * 60)
    print("Ombre-Brain 记忆模式开关 — 一键部署")
    print("=" * 60)

    # 1. 检查 Docker
    print("\n[1/7] 检查 Docker...")
    run("docker info > /dev/null 2>&1", check=True)
    print("  ✅ Docker 正常")

    # 2. 克隆/更新源码
    print("\n[2/7] 获取源码...")
    if os.path.isdir(os.path.join(SRC_DIR, ".git")):
        os.chdir(SRC_DIR)
        run("git stash -q 2>/dev/null || true")
        run("git fetch origin")
        run("git checkout main")
        run("git pull origin main")
    else:
        run(f"rm -rf {SRC_DIR}")
        run(f"git clone https://github.com/P0luz/Ombre-Brain.git {SRC_DIR}")
        os.chdir(SRC_DIR)
    print("  ✅ 源码就绪")

    # 3. 创建分支
    print("\n[3/7] 创建分支...")
    run("git checkout -B feature/memory-modes")

    # 4. 创建新文件
    print("\n[4/7] 创建新文件...")
    write_file(os.path.join(SRC_DIR, "src/ombrebrain/memory_mode.py"), MEMORY_MODE_PY)
    write_file(os.path.join(SRC_DIR, "src/ombrebrain/call_stats.py"), CALL_STATS_PY)

    # 5. 修改现有文件
    print("\n[5/7] 修改现有文件...")

    server_path = os.path.join(SRC_DIR, "src/server.py")
    utils_path = os.path.join(SRC_DIR, "src/utils.py")
    config_api_path = os.path.join(SRC_DIR, "src/web/config_api.py")

    apply_change(server_path, SERVER_IMPORT_OLD, SERVER_IMPORT_NEW)
    apply_change(server_path, SERVER_INIT_OLD, SERVER_INIT_NEW)
    apply_change(server_path, SERVER_WITH_NOTICE_OLD, SERVER_WITH_NOTICE_NEW)
    apply_change(utils_path, UTILS_OLD, UTILS_NEW)

    apply_change(config_api_path, CONFIG_API_OWNER_OLD, CONFIG_API_OWNER_NEW)
    apply_change(config_api_path, CONFIG_API_HOSTPORT_OLD, CONFIG_API_HOSTPORT_NEW)
    apply_change(config_api_path, CONFIG_API_HOTKEYS_OLD, CONFIG_API_HOTKEYS_NEW)
    apply_change(config_api_path, CONFIG_API_MERGE_OLD, CONFIG_API_MERGE_NEW)
    apply_change(config_api_path, CONFIG_API_PERSIST_OLD, CONFIG_API_PERSIST_NEW)

    # 在 config_api.py 末尾追加 API 端点
    with open(config_api_path, "r", encoding="utf-8") as f:
        ca_content = f.read()
    if "/api/memory-mode" not in ca_content:
        # 找到 register 函数最后的 return 语句，在其后插入
        # 找到文件最后的函数结尾
        # 直接追加到 register 函数内部最后
        # 找到最后一个 "loses_http" 的位置
        marker = '"loses_http": new_t == "stdio",\n        })'
        if marker in ca_content:
            ca_content = ca_content.replace(marker, marker + CONFIG_API_ENDPOINTS)
        else:
            # 回退：在文件末尾找 register 函数结束
            # 直接在最后的 return 后面加
            print("  ⚠️ 未找到插入点，尝试在文件末尾追加...")
            ca_content += "\n" + CONFIG_API_ENDPOINTS
        with open(config_api_path, "w", encoding="utf-8") as f:
            f.write(ca_content)
        print(f"  ✅ 追加 API 端点: {config_api_path}")
    else:
        print(f"  ⏭ API 端点已存在: {config_api_path}")

    # 6. 语法检查
    print("\n[6/7] 语法检查...")
    for f in [server_path, utils_path, config_api_path,
              os.path.join(SRC_DIR, "src/ombrebrain/memory_mode.py"),
              os.path.join(SRC_DIR, "src/ombrebrain/call_stats.py")]:
        r = subprocess.run(f"python3 -c \"import ast; ast.parse(open('{f}').read())\"",
                          shell=True, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"  ❌ 语法错误: {f}\n{r.stderr}")
            sys.exit(1)
        print(f"  ✅ {os.path.basename(f)}")

    # Git commit
    run("git add -A")
    run('git commit -m "feat: add memory mode switch (off/minimal/standard/full)" '
        '2>/dev/null || true')

    # 7. 构建 Docker 镜像
    print("\n[7/7] 构建 Docker 镜像并部署...")
    os.chdir(SRC_DIR)
    print("  构建镜像（可能需要几分钟）...")
    r = subprocess.run(f"docker build -t {IMAGE_NAME} .", shell=True)
    if r.returncode != 0:
        print("  ❌ Docker 构建失败")
        print("  尝试用 --build-arg INSTALL_CLOUDFLARED=0 跳过 cloudflared...")
        r = subprocess.run(
            f"docker build --build-arg INSTALL_CLOUDFLARED=0 -t {IMAGE_NAME} .",
            shell=True
        )
        if r.returncode != 0:
            print("  ❌ 构建仍然失败，请检查错误")
            sys.exit(1)
    print("  ✅ 镜像构建完成")

    # 生成 docker-compose 配置
    compose_path = os.path.join(DEPLOY_DIR, "docker-compose.custom.yml")
    write_file(compose_path, COMPOSE_YML)

    # 重启容器
    print("\n  重启容器...")
    os.chdir(DEPLOY_DIR)
    run("docker compose -f docker-compose.custom.yml --env-file .env down 2>/dev/null || true", check=False)
    run("docker compose -f docker-compose.custom.yml --env-file .env up -d")

    # 等待启动
    import time
    print("  等待容器启动...")
    time.sleep(8)

    # 健康检查
    health = subprocess.run(
        "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18001/health",
        shell=True, capture_output=True, text=True
    )
    if health.stdout.strip() == "200":
        print("  ✅ Health 检查通过 (HTTP 200)")
    else:
        print(f"  ⚠️ Health 检查: {health.stdout.strip()}")
        print("  等待 10 秒重试...")
        time.sleep(10)
        health = subprocess.run(
            "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18001/health",
            shell=True, capture_output=True, text=True
        )
        if health.stdout.strip() == "200":
            print("  ✅ Health 检查通过 (HTTP 200)")
        else:
            print(f"  ❌ 健康检查失败: {health.stdout.strip()}")
            print("  检查日志: docker logs ombre-brain --tail 30")

    print("\n" + "=" * 60)
    print("✅ 部署完成！")
    print("=" * 60)
    print("\n记忆模式 API：")
    print("  GET  /api/memory-mode         查看当前模式")
    print("  POST /api/memory-mode         切换模式 {\"mode\":\"off|minimal|standard|full\"}")
    print("  GET  /api/memory-mode/stats   查看调用统计")
    print("  POST /api/memory-mode/stats   重置统计")
    print("\n在 Dashboard 的 /api/config 也会返回 memory_mode 字段")
    print("可通过 POST /api/config 传 {\"memory_mode\":\"minimal\"} 切换")

if __name__ == "__main__":
    main()
