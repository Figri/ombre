#!/usr/bin/env python3
"""
Private Chat App - 最简私人聊天应用
与 Ombre-Brain 记忆系统集成，支持 Claude API 和 OpenAI API。

部署：在服务器上运行
  pip install flask requests
  python app.py
然后通过 Cloudflare 隧道暴露端口 18002。
"""

import os
import json
import time
import uuid
import requests
from flask import Flask, render_template, request, Response, jsonify, stream_with_context

app = Flask(__name__)

# ============================================================
# 配置（全部来自环境变量，不硬编码密钥）
# ============================================================
OMBRE_BRAIN_URL = os.getenv("OMBRE_BRAIN_URL", "http://127.0.0.1:18001").rstrip("/")
OMBRE_DASHBOARD_PASSWORD = os.getenv("OMBRE_DASHBOARD_PASSWORD", "")
OMBRE_MCP_TOKEN = os.getenv("OMBRE_MCP_TOKEN", "")
CLAUDE_API_KEY = os.getenv("CLAUDE_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-20250514")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1/chat/completions")
MAX_MEMORY_ITEMS = int(os.getenv("MAX_MEMORY_ITEMS", "8"))
MAX_MEMORY_CHARS = int(os.getenv("MAX_MEMORY_CHARS", "1500"))
ALLOW_CANDIDATE_BY_DEFAULT = os.getenv("ALLOW_CANDIDATE_BY_DEFAULT", "true").lower() == "true"

# ============================================================
# Ombre-Brain 记忆操作
# ============================================================

def ombre_login():
    """登录 Ombre-Brain Dashboard，返回 session cookies。"""
    try:
        session = requests.Session()
        resp = session.post(
            f"{OMBRE_BRAIN_URL}/auth/login",
            json={"password": OMBRE_DASHBOARD_PASSWORD},
            timeout=10
        )
        if resp.status_code == 200 and resp.json().get("ok"):
            return session
        return None
    except Exception:
        return None

def search_memories(query, max_items=MAX_MEMORY_ITEMS):
    """搜索 Ombre-Brain 记忆，返回相关记忆列表。"""
    session = ombre_login()
    if not session:
        return [], "Dashboard 登录失败"

    try:
        resp = session.get(
            f"{OMBRE_BRAIN_URL}/api/search",
            params={"q": query},
            timeout=15
        )
        if resp.status_code != 200:
            return [], f"搜索失败: HTTP {resp.status_code}"

        results = resp.json()
        if not isinstance(results, list):
            results = results.get("results", []) if isinstance(results, dict) else []

        memories = []
        for item in results[:max_items]:
            if not isinstance(item, dict):
                continue
            # 兼容不同字段名：content_preview / content / text / preview
            content = (
                item.get("content_preview")
                or item.get("content")
                or item.get("text")
                or item.get("preview")
                or ""
            )[:MAX_MEMORY_CHARS]
            name = item.get("name") or item.get("title") or item.get("id", "")
            memories.append({
                "id": item.get("id", ""),
                "name": name,
                "content": content,
                "score": item.get("score", 0),
                "domain": item.get("domain", []),
            })
        return memories, ""
    except Exception as e:
        return [], str(e)

def get_breath_memories(n=5):
    """获取浮现记忆（按衰减评分排序的最近记忆）。"""
    session = ombre_login()
    if not session:
        return [], "Dashboard 登录失败"

    try:
        resp = session.get(
            f"{OMBRE_BRAIN_URL}/api/breath",
            params={"n": n},
            timeout=15
        )
        if resp.status_code != 200:
            return [], f"breath 失败: HTTP {resp.status_code}"

        results = resp.json()
        if not isinstance(results, list):
            results = results.get("results", []) if isinstance(results, dict) else []

        memories = []
        for item in results[:n]:
            if not isinstance(item, dict):
                continue
            content = (
                item.get("content_preview")
                or item.get("content")
                or item.get("text")
                or item.get("preview")
                or ""
            )[:MAX_MEMORY_CHARS]
            name = item.get("name") or item.get("title") or item.get("id", "")
            memories.append({
                "id": item.get("id", ""),
                "name": name,
                "content": content,
                "score": item.get("score", 0),
                "domain": item.get("domain", []),
            })
        return memories, ""
    except Exception as e:
        return [], str(e)

def get_all_memories(query, max_items=MAX_MEMORY_ITEMS):
    """合并搜索记忆和浮现记忆，返回去重后的完整列表。"""
    # 1. 按关键词搜索
    search_results, search_err = search_memories(query, max_items)

    # 2. 获取浮现记忆（补充搜索没命中的）
    breath_results, breath_err = get_breath_memories(max_items)

    # 3. 合并去重
    seen_ids = set()
    all_memories = []
    for m in search_results + breath_results:
        mid = m.get("id", "")
        if mid and mid in seen_ids:
            continue
        seen_ids.add(mid)
        all_memories.append(m)

    # 4. 按相关度排序后截取
    all_memories.sort(key=lambda x: x.get("score", 0), reverse=True)
    return all_memories[:max_items], search_err

def get_memory_mode():
    """获取当前记忆模式。"""
    session = ombre_login()
    if not session:
        return "unknown"
    try:
        resp = session.get(f"{OMBRE_BRAIN_URL}/api/memory-mode", timeout=10)
        if resp.status_code == 200:
            return resp.json().get("mode", "unknown")
    except:
        pass
    return "unknown"

def set_memory_mode(mode):
    """切换记忆模式。"""
    session = ombre_login()
    if not session:
        return False
    try:
        resp = session.post(
            f"{OMBRE_BRAIN_URL}/api/memory-mode",
            json={"mode": mode},
            timeout=10
        )
        return resp.status_code == 200
    except:
        return False

def write_memory_via_mcp(content, importance=5):
    """通过 MCP 协议写入记忆到 Ombre-Brain。"""
    if not OMBRE_MCP_TOKEN:
        return False, "未配置 OMBRE_MCP_TOKEN，无法自动写入。请手动在 Dashboard 中创建此记忆。"

    headers = {
        "Authorization": f"Bearer {OMBRE_MCP_TOKEN}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    base = OMBRE_BRAIN_URL

    # 步骤1：初始化 MCP 会话
    try:
        init_resp = requests.post(f"{base}/mcp", json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "private-chat", "version": "1.0"}
            }
        }, headers=headers, timeout=30)

        session_id = init_resp.headers.get("Mcp-Session-Id", "")
        if session_id:
            headers["Mcp-Session-Id"] = session_id

        # 检查初始化是否成功
        init_data = init_resp.json() if init_resp.headers.get("content-type", "").startswith("application/json") else {}
        if "error" in init_data:
            return False, f"MCP 初始化失败: {init_data['error']}"
    except Exception as e:
        return False, f"MCP 初始化异常: {e}"

    # 步骤2：发送 initialized 通知
    try:
        requests.post(f"{base}/mcp", json={
            "jsonrpc": "2.0",
            "method": "notifications/initialized"
        }, headers=headers, timeout=10)
    except:
        pass

    # 步骤3：确保记忆模式为 standard（允许写入）
    current_mode = get_memory_mode()
    if current_mode == "minimal" or current_mode == "off":
        set_memory_mode("standard")
        time.sleep(0.5)

    # 步骤4：调用 hold 工具写入记忆
    try:
        call_resp = requests.post(f"{base}/mcp", json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "hold",
                "arguments": {
                    "content": content,
                    "importance": importance
                }
            }
        }, headers=headers, timeout=60)

        # 恢复原来的记忆模式
        if current_mode == "minimal" or current_mode == "off":
            set_memory_mode(current_mode)

        # 解析结果
        result_text = call_resp.text
        if "result" in result_text:
            return True, "记忆已成功写入 Ombre-Brain"
        elif "error" in result_text:
            try:
                err_data = json.loads(result_text)
                return False, f"写入失败: {err_data.get('error', result_text[:200])}"
            except:
                return False, f"写入可能失败: {result_text[:200]}"
        return True, "记忆写入请求已发送"
    except Exception as e:
        # 恢复原来的记忆模式
        if current_mode == "minimal" or current_mode == "off":
            set_memory_mode(current_mode)
        return False, f"MCP 调用异常: {e}"


# ============================================================
# LLM API 调用
# ============================================================

def stream_claude_api(messages, system_prompt):
    """调用 Claude API，流式返回文本块。"""
    headers = {
        "x-api-key": CLAUDE_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": CLAUDE_MODEL,
        "max_tokens": 4096,
        "stream": True,
        "system": system_prompt,
        "messages": messages,
    }

    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers=headers,
        json=body,
        stream=True,
        timeout=120
    )

    if resp.status_code != 200:
        error_msg = resp.text[:500]
        yield f"DATA:{json.dumps({'type': 'error', 'message': f'Claude API 错误 ({resp.status_code}): {error_msg}'})}\n\n"
        return

    for line in resp.iter_lines():
        if not line:
            continue
        line_str = line.decode("utf-8", errors="replace")
        if line_str.startswith("data: "):
            data_str = line_str[6:]
            if data_str.strip() == "[DONE]":
                break
            try:
                data = json.loads(data_str)
                if data.get("type") == "content_block_delta":
                    text = data.get("delta", {}).get("text", "")
                    if text:
                        yield f"DATA:{json.dumps({'type': 'text', 'content': text})}\n\n"
                elif data.get("type") == "message_stop":
                    break
            except json.JSONDecodeError:
                continue

def stream_openai_api(messages, system_prompt):
    """调用 OpenAI API，流式返回文本块。"""
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "content-type": "application/json",
    }

    # OpenAI 格式：system 消息放在 messages 数组开头
    all_messages = [{"role": "system", "content": system_prompt}] + messages

    body = {
        "model": OPENAI_MODEL,
        "stream": True,
        "messages": all_messages,
    }

    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers=headers,
        json=body,
        stream=True,
        timeout=120
    )

    if resp.status_code != 200:
        error_msg = resp.text[:500]
        yield f"DATA:{json.dumps({'type': 'error', 'message': f'OpenAI API 错误 ({resp.status_code}): {error_msg}'})}\n\n"
        return

    for line in resp.iter_lines():
        if not line:
            continue
        line_str = line.decode("utf-8", errors="replace")
        if line_str.startswith("data: "):
            data_str = line_str[6:]
            if data_str.strip() == "[DONE]":
                break
            try:
                data = json.loads(data_str)
                choices = data.get("choices", [])
                if choices:
                    delta = choices[0].get("delta", {})
                    text = delta.get("content", "")
                    if text:
                        yield f"DATA:{json.dumps({'type': 'text', 'content': text})}\n\n"
            except json.JSONDecodeError:
                continue

def stream_deepseek_api(messages, system_prompt):
    """调用 DeepSeek API，流式返回文本块。DeepSeek 兼容 OpenAI 格式。"""
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "content-type": "application/json",
    }

    all_messages = [{"role": "system", "content": system_prompt}] + messages

    body = {
        "model": DEEPSEEK_MODEL,
        "stream": True,
        "messages": all_messages,
    }

    resp = requests.post(
        DEEPSEEK_BASE_URL,
        headers=headers,
        json=body,
        stream=True,
        timeout=120
    )

    if resp.status_code != 200:
        error_msg = resp.text[:500]
        yield f"DATA:{json.dumps({'type': 'error', 'message': f'DeepSeek API 错误 ({resp.status_code}): {error_msg}'})}\n\n"
        return

    for line in resp.iter_lines():
        if not line:
            continue
        line_str = line.decode("utf-8", errors="replace")
        if line_str.startswith("data: "):
            data_str = line_str[6:]
            if data_str.strip() == "[DONE]":
                break
            try:
                data = json.loads(data_str)
                choices = data.get("choices", [])
                if choices:
                    delta = choices[0].get("delta", {})
                    text = delta.get("content", "")
                    if text:
                        yield f"DATA:{json.dumps({'type': 'text', 'content': text})}\n\n"
            except json.JSONDecodeError:
                continue


# ============================================================
# 候选记忆生成
# ============================================================

# 值得记住的关键词模式
_MEMORY_TRIGGER_PATTERNS = [
    "喜欢", "不喜欢", "偏好", "讨厌", "爱吃", "不吃", "过敏",
    "我是", "我叫", "我在", "我做", "我的工作是", "我的专业",
    "记住", "别忘了", "提醒我",
    "计划", "打算", "准备", "日程",
    "生日", "纪念日", "电话", "地址", "邮箱",
    "密码", "账号",
    "决定", "选择", "放弃了", "开始",
    "目标", "梦想", "愿望",
    "习惯", "每天", "经常", "总是",
    "买了", "订了", "预约",
    "问题", "困难", "压力", "焦虑",
]

# 不值得记住的模式
_MEMORY_SKIP_PATTERNS = [
    "你好", "谢谢", "好的", "明白", "知道了", "嗯", "哦",
    "测试", "试试", "hello", "hi", "hey",
    "继续", "然后呢", "说下去",
]

def _is_memory_worthy(user_message):
    """判断这轮对话是否值得生成候选记忆。"""
    msg_lower = user_message.lower().strip()

    # 太短的不记
    if len(msg_lower) < 5:
        return False

    # 纯寒暄不记
    for skip in _MEMORY_SKIP_PATTERNS:
        if msg_lower == skip or msg_lower.startswith(skip):
            return False

    # 包含触发关键词才记
    for trigger in _MEMORY_TRIGGER_PATTERNS:
        if trigger in user_message:
            return True

    return False

def generate_candidate_memory(user_message, assistant_response):
    """从对话中生成候选记忆摘要，只在包含值得记住的信息时返回。"""
    if not _is_memory_worthy(user_message):
        return None

    # 提取用户消息的核心内容
    candidate = f"用户说：{user_message[:300]}\nAI回复要点：{assistant_response[:400]}"
    return candidate


# ============================================================
# Flask 路由
# ============================================================

@app.route("/")
def index():
    """聊天页面。"""
    # 确定默认模型优先级：DeepSeek > Claude > OpenAI
    if DEEPSEEK_API_KEY:
        default_model = "deepseek"
    elif CLAUDE_API_KEY:
        default_model = "claude"
    elif OPENAI_API_KEY:
        default_model = "openai"
    else:
        default_model = "none"

    return render_template("chat.html",
        claude_available=bool(CLAUDE_API_KEY),
        openai_available=bool(OPENAI_API_KEY),
        deepseek_available=bool(DEEPSEEK_API_KEY),
        default_model=default_model,
        allow_candidate_default=ALLOW_CANDIDATE_BY_DEFAULT,
    )

@app.route("/api/status")
def status():
    """系统状态。"""
    mode = get_memory_mode()
    return jsonify({
        "claude_available": bool(CLAUDE_API_KEY),
        "openai_available": bool(OPENAI_API_KEY),
        "deepseek_available": bool(DEEPSEEK_API_KEY),
        "memory_mode": mode,
        "mcp_token_configured": bool(OMBRE_MCP_TOKEN),
        "ombre_brain_url": OMBRE_BRAIN_URL,
    })

@app.route("/api/chat", methods=["POST"])
def chat():
    """聊天接口，返回 SSE 流。"""
    data = request.json
    model = data.get("model", "claude")
    message = data.get("message", "")
    history = data.get("history", [])
    allow_candidate = data.get("allow_candidate", True)
    conversation_id = data.get("conversation_id", str(int(time.time())))

    if not message.strip():
        return jsonify({"error": "消息不能为空"}), 400

    # 检查 API Key
    if model == "claude" and not CLAUDE_API_KEY:
        return jsonify({"error": "未配置 Claude API Key"}), 400
    if model == "openai" and not OPENAI_API_KEY:
        return jsonify({"error": "未配置 OpenAI API Key"}), 400
    if model == "deepseek" and not DEEPSEEK_API_KEY:
        return jsonify({"error": "未配置 DeepSeek API Key"}), 400

    def generate():
        # 步骤1：搜索相关记忆（搜索 + breath 合并）
        memories, search_error = get_all_memories(message)
        memory_count = len(memories)

        # 发送记忆信息
        yield f"DATA:{json.dumps({'type': 'memory', 'count': memory_count, 'error': search_error})}\n\n"

        # 步骤2：构建系统提示
        memory_context = ""
        if memories:
            memory_parts = []
            for m in memories:
                mem_name = m.get('name', '')
                mem_content = m.get('content', '')
                if mem_content:
                    if mem_name:
                        memory_parts.append(f"- [{mem_name}] {mem_content}")
                    else:
                        memory_parts.append(f"- {mem_content}")
            if memory_parts:
                memory_context = (
                    "\n\n以下是你的外置记忆中与用户相关的信息，请务必参考这些内容来回应用户。"
                    "不要逐字复述记忆，而是自然地融入对话中：\n"
                    + "\n".join(memory_parts)
                )

        system_prompt = (
            "你是用户的私人 AI 助手，连接了外置记忆系统 Ombre-Brain。"
            "你可以参考记忆中的信息来更好地理解用户的需求和偏好。"
            "回复请使用中文，保持自然对话风格。"
            f"{memory_context}"
        )

        # 步骤3：构建消息历史
        messages = []
        for h in history[-10:]:  # 最多保留最近10轮
            messages.append({"role": h.get("role", "user"), "content": h.get("content", "")})
        messages.append({"role": "user", "content": message})

        # 步骤4：调用 LLM API，流式返回
        full_response = ""
        try:
            if model == "claude":
                stream = stream_claude_api(messages, system_prompt)
            elif model == "deepseek":
                stream = stream_deepseek_api(messages, system_prompt)
            else:
                stream = stream_openai_api(messages, system_prompt)

            for chunk in stream:
                yield chunk
                # 提取文本内容
                if "DATA:" in chunk:
                    try:
                        data = json.loads(chunk.split("DATA:", 1)[1].strip())
                        if data.get("type") == "text":
                            full_response += data.get("content", "")
                    except:
                        pass
            yield f"DATA:{json.dumps({'type': 'done', 'response': full_response})}\n\n"
        except Exception as e:
            yield f"DATA:{json.dumps({'type': 'error', 'message': f'调用失败: {str(e)}'})}\n\n"
            return

        # 步骤5：生成候选记忆（只在值得记住的对话中触发）
        if allow_candidate and full_response:
            candidate = generate_candidate_memory(message, full_response)
            if candidate:
                yield f"DATA:{json.dumps({'type': 'candidate', 'content': candidate})}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        }
    )

@app.route("/api/memory/confirm", methods=["POST"])
def confirm_memory():
    """用户确认候选记忆，写入 Ombre-Brain。"""
    data = request.json
    content = data.get("content", "")
    importance = int(data.get("importance", 5))

    if not content.strip():
        return jsonify({"error": "记忆内容不能为空"}), 400

    success, message = write_memory_via_mcp(content, importance)

    if success:
        return jsonify({"ok": True, "message": message})
    else:
        return jsonify({"ok": False, "message": message}), 500

@app.route("/api/memory/mode", methods=["GET"])
def memory_mode():
    """获取当前记忆模式。"""
    mode = get_memory_mode()
    return jsonify({"mode": mode})


# ============================================================
# 启动
# ============================================================

if __name__ == "__main__":
    port = int(os.getenv("PORT", "18002"))
    print(f"私人聊天应用启动中...")
    print(f"  Ombre-Brain 地址: {OMBRE_BRAIN_URL}")
    print(f"  Claude API: {'已配置' if CLAUDE_API_KEY else '未配置'}")
    print(f"  OpenAI API: {'已配置' if OPENAI_API_KEY else '未配置'}")
    print(f"  DeepSeek API: {'已配置' if DEEPSEEK_API_KEY else '未配置'}")
    print(f"  MCP 令牌: {'已配置' if OMBRE_MCP_TOKEN else '未配置（候选记忆需手动创建）'}")
    print(f"  访问地址: http://127.0.0.1:{port}")
    print(f"  手机访问: 通过 Cloudflare 隧道暴露端口 {port}")
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
