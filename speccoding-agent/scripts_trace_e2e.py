"""端到端 trace（标准 Agent + Tool-Use 模式）。

捕获完整链路：
- 前端 HTTP 请求 → FastAPI handler
- 主 Agent 第 1 次 LLM 调用（带 6 个 tool schema，让 LLM 选 tool）
- 主 Agent 收到 toolUse 块
- Strands 执行 tool，tool 内部触发第 2 次 LLM 调用（生成 JSON 内容）
- tool 后处理 + 返回
- 主 Agent 第 3 次 LLM 调用（让 LLM 总结 toolResult — 我们丢弃这次输出）
- process() 直接从 messages 抽 toolResult
- HTTP 响应回前端
"""
import json
import os
import time

from dotenv import load_dotenv
load_dotenv()

trace = []


def step(name: str, **kwargs):
    trace.append({"step": name, "ts": round(time.time(), 3), **kwargs})


# ---- patch BedrockModel.format_request 捕获每次 LLM request body ----
from strands.models import BedrockModel

original_format = BedrockModel.format_request
call_counter = {"n": 0}


def traced_format(self, messages, tool_specs=None, system_prompt=None):
    body = original_format(self, messages, tool_specs=tool_specs, system_prompt=system_prompt)
    call_counter["n"] += 1
    n = call_counter["n"]
    has_tools = bool(tool_specs)
    role = "main_agent" if has_tools else "tool_internal_llm"
    step(
        f"llm_request_{n}",
        role=role,
        modelId=body.get("modelId"),
        has_tools=has_tools,
        tool_count=len(tool_specs) if tool_specs else 0,
        tool_names=[t.get("name") for t in (tool_specs or [])],
        system_prompt_preview=(system_prompt or "")[:500],
        messages_summary=[
            {"role": m.get("role"),
             "content_types": [list(c.keys())[0] if isinstance(c, dict) else type(c).__name__
                               for c in (m.get("content") or [])]}
            for m in messages
        ],
        full_body_size_chars=len(json.dumps(body, default=str)),
    )
    return body


BedrockModel.format_request = traced_format


# ---- patch tools._invoke 捕获 tool 内部 LLM 调用 ----
import agent.tools as tools_module

original_invoke = tools_module._invoke


def traced_invoke(system_extra: str, user: str) -> str:
    step(
        "tool_inner_llm_call_start",
        system_extra_preview=system_extra[:300],
        user_preview=user[:300],
    )
    t0 = time.time()
    text = original_invoke(system_extra, user)
    step(
        "tool_inner_llm_call_end",
        elapsed=round(time.time() - t0, 2),
        text_length=len(text),
        text_preview=text[:300],
    )
    return text


tools_module._invoke = traced_invoke


# ---- 模拟 HTTP 入站 ----
INPUT = "用户需要一个登录功能，支持手机号和密码登录"
MODE = "prd"

step(
    "frontend_http_request",
    note="App.vue submit() 通过 fetch 发起",
    method="POST",
    url="http://localhost:8000/api/process",
    headers={"Content-Type": "application/json"},
    body={"input": INPUT, "mode": MODE},
)

step(
    "fastapi_handler",
    handler="api.main.process_request",
    pydantic_model="ProcessRequest(input=str, mode=Optional[str])",
    received={"input": INPUT, "mode": MODE},
)

# ---- 进入 agent.process_with_meta ----
from agent.agent import _build_prompt, _get_agent, _extract_tool_result

prompt = _build_prompt(INPUT, MODE)
step(
    "main_agent_prompt_built",
    prompt=prompt,
    rationale="mode=prd → 直接告诉 LLM 必须调 generate_prd",
)

main_agent = _get_agent()
main_agent.messages = []

step(
    "main_agent_invoke_start",
    note="agent(prompt) — Strands 内部会自动跑 tool-use loop",
    initial_messages=[],
    registered_tools=[t.tool_name if hasattr(t, "tool_name") else str(t) for t in main_agent.tool_registry.registry.values()] if hasattr(main_agent, "tool_registry") else [],
)

t_start = time.time()
result = main_agent(prompt)
total = round(time.time() - t_start, 2)

step(
    "main_agent_invoke_end",
    total_seconds=total,
    final_messages_count=len(main_agent.messages),
    stop_reason=str(result.stop_reason) if hasattr(result, "stop_reason") else "?",
    final_assistant_text=str(result)[:300],
    note="LLM 第 3 次调用（总结）的输出 — 我们会丢弃，直接抽 toolResult",
)

# ---- 抽 toolResult ----
tool_name, parsed = _extract_tool_result(main_agent.messages)
step(
    "extract_tool_result",
    selected_tool=tool_name,
    note="从 messages 中找到最后一个 success 的 toolResult，json.loads 它的 text content",
    result_keys=list(parsed.keys()),
    result_preview={k: (v[:80] + "..." if isinstance(v, str) and len(v) > 80 else v)
                    for k, v in list(parsed.items())[:3]},
)

# 把 messages 完整记录下来（用于 HTML 展示）
step(
    "messages_history_dump",
    messages=[
        {
            "index": i,
            "role": m.get("role"),
            "content": [
                {k: (v if not isinstance(v, str) or len(v) < 500 else v[:500] + "...")
                 for k, v in c.items()} if isinstance(c, dict) else c
                for c in (m.get("content") or [])
            ],
        }
        for i, m in enumerate(main_agent.messages)
    ],
)

# ---- HTTP 出站 ----
step(
    "frontend_http_response",
    http_status=200,
    headers={"Content-Type": "application/json"},
    body={
        "success": True,
        "mode": MODE,
        "tool": tool_name,
        "result": parsed,
    },
    total_seconds=total,
)

with open("trace.json", "w", encoding="utf-8") as f:
    json.dump(trace, f, ensure_ascii=False, indent=2, default=str)

print(f"trace saved ({len(trace)} steps, total {total}s)")
print("步骤一览：")
for s in trace:
    print(f"  - {s['step']}  ({s.get('ts')})")
print()
print(f"主 Agent 总共触发 {call_counter['n']} 次 LLM 请求")
