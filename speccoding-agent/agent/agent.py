"""SpecCoding Agent — 标准 Agent + Tool-Use 模式（符合 SPEC §3 §4 FR-07）。

设计：
- 主 Agent 注册 6 个 @tool，由 LLM 自己根据 mode/颗粒度决策调用哪个
- mode 显式时，prompt 强约束 LLM 必须调用对应 tool
- mode = None 时（FR-07），让 LLM 根据需求颗粒度自动判断
- 不依赖 LLM 二次总结，直接从 agent.messages 里提取 toolResult 内容返回
"""
import json
import os

from strands import Agent
from strands.models import BedrockModel

from agent.tools import (
    generate_prd,
    generate_tech_plan,
    generate_java_code,
    design_qa_tests,
    generate_unit_tests,
    review_code,
)

# ---------------------------------------------------------------------------
# 主 Agent — LLM 看到 6 个 tool 的 schema，自己选一个调用
# ---------------------------------------------------------------------------

MODEL_ID = os.getenv("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-6")

SYSTEM_PROMPT = """你是 SpecCoding，AI 辅助研发助手，覆盖从需求理解到代码交付的研发链路。

你拥有以下 6 个工具：
- generate_prd: 生成结构化 PRD（7 字段）
- generate_tech_plan: 生成技术方案（9 字段，支持 backend/frontend/mobile）
- generate_java_code: 生成 Java 代码骨架（接口/实现/DAO/Spock 测试）
- design_qa_tests: 生成 QA 测试用例集（NORMAL/BOUNDARY/EXCEPTION）
- generate_unit_tests: 生成 Spock 单元测试（≥3 个 when/then 块）
- review_code: 代码 diff 审查（5 维度报告）

颗粒度判断规则（用户未指定 mode 时使用）：
- 小颗粒：改文案 / 调样式 / 小配置 → generate_prd
- 中颗粒：标准 CRUD / 接口实现 → generate_java_code
- 大颗粒：复杂业务 / 核心链路 / 重构 / 架构设计 → generate_tech_plan
- 输入是 Java 源代码（含 public class/interface 等） → generate_unit_tests
- 输入是代码 diff（含 +/- / @@ / diff --git） → review_code
- 提到测试用例 / QA / 测试设计 → design_qa_tests

调用规则：
1. 每次接收用户输入后，必须调用一个且仅一个 tool
2. 不要尝试自己生成结构化内容，必须委托给对应的 tool
3. 调用 tool 时，把用户原始输入完整传给 tool 的对应参数
4. tool 返回的就是最终结果，不要二次解释或修改"""

_main_agent: Agent | None = None


def _get_agent() -> Agent:
    """主 Agent 单例。注册 6 个 tool，由 LLM 决策调用哪个。"""
    global _main_agent
    if _main_agent is None:
        _main_agent = Agent(
            model=BedrockModel(
                model_id=MODEL_ID,
                region_name=os.getenv("AWS_DEFAULT_REGION", "us-east-1"),
                max_tokens=4096,  # tool 决策本身不需要太多 token
            ),
            system_prompt=SYSTEM_PROMPT,
            tools=[
                generate_prd,
                generate_tech_plan,
                generate_java_code,
                design_qa_tests,
                generate_unit_tests,
                review_code,
            ],
            callback_handler=None,
            load_tools_from_directory=False,
        )
    return _main_agent


# ---------------------------------------------------------------------------
# Prompt 模板：根据 mode 引导 LLM 调用对应 tool
# ---------------------------------------------------------------------------

_MODE_HINTS = {
    "prd": "用户明确要求生成 PRD。请调用 generate_prd 工具，把以下输入完整作为 raw_input 参数传入。",
    "techplan": "用户明确要求生成技术方案。请调用 generate_tech_plan 工具，把以下输入作为 prd_or_input 参数，target_platform 默认为 backend。",
    "code": "用户明确要求生成 Java 代码。请调用 generate_java_code 工具，把以下输入作为 task_spec 参数。",
    "qa": "用户明确要求生成 QA 测试用例。请调用 design_qa_tests 工具，把以下输入作为 prd_or_input 参数。",
    "unittest": "用户明确要求生成 Spock 单元测试。请调用 generate_unit_tests 工具，把以下输入作为 java_code 参数。",
    "review": "用户明确要求代码审查。请调用 review_code 工具，把以下输入作为 code_diff 参数。",
}


def _build_prompt(input_text: str, mode: str | None) -> str:
    if mode and mode in _MODE_HINTS:
        return f"{_MODE_HINTS[mode]}\n\n输入：\n{input_text}"
    return (
        "请根据需求颗粒度自动判断要调用的工具，并把以下输入完整传给该工具：\n\n"
        f"{input_text}"
    )


# ---------------------------------------------------------------------------
# 从 agent.messages 中抽 tool 结果（绕过 LLM 二次总结）
# ---------------------------------------------------------------------------

def _extract_tool_result(messages: list) -> tuple[str, dict]:
    """遍历消息历史，找最后一次 toolResult。

    Strands 在 Bedrock Converse 协议下，content block 形如：
        {"toolUse": {"toolUseId": "...", "name": "...", "input": {...}}}  ← assistant
        {"toolResult": {"toolUseId": "...", "status": "success",
                         "content": [{"text": "..."}]}}                  ← user

    Returns:
        (tool_name, parsed_dict)
    """
    tool_use_index: dict[str, str] = {}  # toolUseId → tool_name

    for m in messages:
        if m.get("role") == "assistant":
            for block in m.get("content") or []:
                if isinstance(block, dict) and "toolUse" in block:
                    tu = block["toolUse"]
                    tool_use_index[tu.get("toolUseId", "")] = tu.get("name", "?")

    # 反向找最后一个 success 的 toolResult
    for m in reversed(messages):
        if m.get("role") != "user":
            continue
        for block in m.get("content") or []:
            if not isinstance(block, dict):
                continue
            tr = block.get("toolResult")
            if not isinstance(tr, dict):
                continue
            if tr.get("status") != "success":
                raise RuntimeError(f"Tool 调用失败: {tr}")
            tool_name = tool_use_index.get(tr.get("toolUseId", ""), "unknown")
            for c in tr.get("content", []):
                if isinstance(c, dict):
                    if "text" in c:
                        return tool_name, json.loads(c["text"])
                    if "json" in c:
                        return tool_name, c["json"]
            raise RuntimeError(f"Tool 返回内容为空: {tr}")

    raise RuntimeError("LLM 没有调用任何工具")


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def process(input_text: str, mode: str | None = None) -> dict:
    """处理用户输入。让主 Agent 根据 mode/颗粒度选 tool 并执行，返回 tool 结果。

    Args:
        input_text: 需求 / 代码 / diff 文本
        mode: prd | techplan | code | qa | unittest | review；None 时由 LLM 判断颗粒度

    Returns:
        dict —— 对应 tool 返回的结构化产物
    """
    if not input_text or not input_text.strip():
        raise ValueError("input must not be blank")

    agent = _get_agent()
    # 每次请求清空对话历史，避免污染（无多轮记忆 — 符合 SPEC §6）
    agent.messages = []

    prompt = _build_prompt(input_text, mode)
    agent(prompt)

    tool_name, result = _extract_tool_result(agent.messages)
    return result


def process_with_meta(input_text: str, mode: str | None = None) -> dict:
    """同 process，但额外返回 LLM 选中的 tool 名称（用于 trace/调试）。"""
    if not input_text or not input_text.strip():
        raise ValueError("input must not be blank")

    agent = _get_agent()
    agent.messages = []
    prompt = _build_prompt(input_text, mode)
    agent(prompt)
    tool_name, result = _extract_tool_result(agent.messages)
    return {"tool": tool_name, "result": result}
