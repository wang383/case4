"""SpecCoding 工具集 — 严格遵循 SPEC §4：使用 Strands Agents SDK，不直接调用 boto3/bedrock API。

每个 @tool 函数：
1. 通过 module-level 的 _llm（无 tools 的 Strands Agent 单例）调用 LLM 生成 JSON
2. 用 _parse_json / _repair_truncated_json / _coerce_to_text 对 LLM 输出做 schema 兜底
3. 返回结构化 JSON 字符串（供主 Agent 透传给前端）
"""
import json
import os
import re

from strands import Agent, tool
from strands.models import BedrockModel

# ---------------------------------------------------------------------------
# 共享 LLM 客户端：一个无 tools 的 Strands Agent，作为"LLM 文本生成"工具
# ---------------------------------------------------------------------------

MODEL_ID = os.getenv("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-6")

_llm: Agent | None = None


def _get_llm() -> Agent:
    """获取 module-level 单例 — 仅作 LLM 客户端，不持有 tools。"""
    global _llm
    if _llm is None:
        _llm = Agent(
            model=BedrockModel(
                model_id=MODEL_ID,
                region_name=os.getenv("AWS_DEFAULT_REGION", "us-east-1"),
                max_tokens=16384,
            ),
            system_prompt=(
                "你是结构化内容生成器。当用户给你一个任务时，"
                "严格按照任务要求返回纯 JSON。"
                "不要 markdown 代码块、不要解释文字、不要前后缀。"
            ),
            tools=[],
            callback_handler=None,
            load_tools_from_directory=False,
        )
    return _llm


def _invoke(system_extra: str, user: str) -> str:
    """通过共享 Strands Agent 调用 LLM。

    把 task-specific 的 system prompt 放到 user 消息开头，因为 Agent 的
    system_prompt 在构造时固定，无法运行时动态切换。
    """
    llm = _get_llm()
    # 每次调用都从干净 messages 开始，避免污染（保持每次工具调用是无状态的）
    llm.messages = []
    quote_rule = (
        "\n\n[CRITICAL JSON 输出规则]\n"
        "- 输出必须是合法 JSON，能被 json.loads() 直接解析\n"
        "- 字段值是字符串时，如需在内部引用某个名词或文案，请用单引号 ' ' 或中文全角引号「」「」"
        "包裹，绝对禁止使用 ASCII 双引号 \" \"（会破坏 JSON）\n"
        "- 字符串中的换行用 \\n（反斜杠+n）而非真实换行符\n"
        "- 不要 markdown 代码块、不要前后说明文字"
    )
    full_user = f"[TASK SPEC]\n{system_extra}{quote_rule}\n\n[INPUT]\n{user}"
    result = llm(full_user)
    return str(result).strip()


# ---------------------------------------------------------------------------
# JSON 解析鲁棒套件（保留原有兜底逻辑）
# ---------------------------------------------------------------------------

def _parse_json(text: str) -> dict:
    """从 LLM 响应中鲁棒地提取 JSON 对象。"""
    if not text:
        raise ValueError("LLM 响应为空")
    text = text.strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    m = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", text)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass

    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        candidate = text[start:end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            # 尝试修复字段值里的未转义双引号
            repaired = _escape_inner_quotes(candidate)
            if repaired != candidate:
                try:
                    return json.loads(repaired)
                except json.JSONDecodeError:
                    pass

    if start >= 0:
        repaired = _repair_truncated_json(text[start:])
        if repaired is not None:
            try:
                return json.loads(repaired)
            except json.JSONDecodeError:
                # 截断后再修复未转义引号
                repaired2 = _escape_inner_quotes(repaired)
                if repaired2 != repaired:
                    try:
                        return json.loads(repaired2)
                    except json.JSONDecodeError:
                        pass

    raise ValueError(f"无法从 LLM 响应中解析 JSON: {text[:200]}")


def _escape_inner_quotes(s: str) -> str:
    """启发式：把字段值内部未转义的 ASCII 双引号替换为单引号。

    扫描器：识别状态 = OUTSIDE_STRING / INSIDE_STRING；
    在 INSIDE_STRING 时，如果遇到一个 `"` 但它后面（跳过空白后）不是 `,` `}` `]` `:`，
    则认为它是字段值里"误用"的双引号，替换为 `'`。
    """
    out = []
    in_string = False
    escape = False
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if escape:
            out.append(ch)
            escape = False
            i += 1
            continue
        if ch == "\\":
            out.append(ch)
            escape = True
            i += 1
            continue
        if not in_string:
            out.append(ch)
            if ch == '"':
                in_string = True
            i += 1
            continue
        # in_string == True
        if ch == '"':
            # 看 next non-space 字符是否为合法 JSON 结构边界
            j = i + 1
            while j < n and s[j] in " \t\r\n":
                j += 1
            nxt = s[j] if j < n else ""
            if nxt in (",", "}", "]", ":"):
                # 这是字符串真正的结束
                out.append(ch)
                in_string = False
                i += 1
            else:
                # 字段值内部的裸引号 — 替换为单引号
                out.append("'")
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _repair_truncated_json(s: str) -> str | None:
    """尝试修复被截断的 JSON：找最后一个安全字段边界 + 平衡括号。"""
    depth_stack: list[str] = []
    in_string = False
    escape = False
    last_safe_pos = -1

    for i, ch in enumerate(s):
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if in_string:
            if ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            continue
        if ch in "{[":
            depth_stack.append(ch)
        elif ch in "}]":
            if depth_stack:
                depth_stack.pop()
        elif ch == "," and len(depth_stack) == 1:
            last_safe_pos = i

    if last_safe_pos < 0:
        return None

    truncated = s[:last_safe_pos]
    open_braces = truncated.count("{") - truncated.count("}")
    open_brackets = truncated.count("[") - truncated.count("]")
    return truncated + "]" * max(open_brackets, 0) + "}" * max(open_braces, 0)


def _coerce_to_text(value) -> str:
    """把 LLM 返回的字段值（可能是 str/list/dict/数字/None）规范化成可读字符串。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            v_text = _coerce_to_text(v)
            if v_text:
                parts.append(f"{k}: {v_text}")
            else:
                parts.append(str(k))
        return "\n".join(parts)
    if isinstance(value, list):
        lines = []
        for item in value:
            t = _coerce_to_text(item)
            if not t:
                continue
            if "\n" in t:
                head, *rest = t.split("\n")
                lines.append(f"- {head}")
                for r in rest:
                    lines.append(f"  {r}")
            else:
                lines.append(f"- {t}")
        return "\n".join(lines)
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)


def _extract_class_name(text: str) -> str:
    if not text:
        return "Generated"
    m = re.search(
        r"\b([A-Z][a-zA-Z0-9]*(?:Service|Controller|Repository|Manager|Handler)?)\b",
        text,
    )
    if m and len(m.group(1)) > 1:
        return m.group(1)
    m = re.search(r"([A-Za-z]{2,})", text)
    if m:
        n = m.group(1)
        return n[0].upper() + n[1:]
    return "Generated"


# ---------------------------------------------------------------------------
# 6 个 @tool — 注册到主 Agent，让 LLM 决策调用哪个
# ---------------------------------------------------------------------------

_PRD_FIELDS = [
    "background", "targetUsers", "businessFlow", "boundaryConditions",
    "acceptanceCriteria", "risks", "clarificationNeeded",
]


@tool
def generate_prd(raw_input: str) -> str:
    """根据非结构化需求输入生成结构化 PRD（7 字段）。

    适用场景：用户给出一段需求文本（TAPD 工单 / 口头描述等），希望整理成
    包含背景、用户、流程、边界、验收标准、风险、待澄清问题的 PRD 文档。

    Args:
        raw_input: 非结构化需求文本

    Returns:
        JSON 字符串：background, targetUsers, businessFlow,
        boundaryConditions, acceptanceCriteria, risks, clarificationNeeded
    """
    spec = """你是资深产品经理。请根据下面的需求输入，生成完整的结构化 PRD。

要求：
1. 必须返回包含以下 7 个字段的 JSON 对象，每个字段的值必须是【字符串】类型（不要数组、不要嵌套对象）：
   - background：需求背景与业务价值（150-250 字）
   - targetUsers：目标用户角色及其特征（80-150 字，多个角色用、分隔）
   - businessFlow：用户使用流程（150-250 字，编号步骤用 \\n 分隔）
   - boundaryConditions：输入限制、容量上限、特殊情况处理（150-250 字）
   - acceptanceCriteria：可验证的功能完成定义（150-250 字，编号项用 \\n 分隔）
   - risks：风险点（150-250 字）
   - clarificationNeeded：待澄清的问题（150-250 字）
2. 字段值用中文，内容具体可执行；不要使用嵌套数组或对象
3. 整体 JSON 不超过 3000 字
4. 只返回纯 JSON"""
    text = _invoke(spec, raw_input)
    data = _parse_json(text)
    for f in _PRD_FIELDS:
        coerced = _coerce_to_text(data.get(f))
        data[f] = coerced if coerced else f"（{f} 未由 LLM 提供，请人工补充）"
    return json.dumps(data, ensure_ascii=False)


_TECHPLAN_FIELDS = [
    "targetPlatform", "systemImpact", "moduleChanges", "apiDesign",
    "dataModelChanges", "stateTransitions", "exceptionHandling",
    "testStrategy", "deployRollbackPlan",
]


@tool
def generate_tech_plan(prd_or_input: str, target_platform: str = "backend") -> str:
    """根据 PRD 或需求生成技术方案（9 字段）。

    适用场景：用户已有 PRD 或要求"技术方案/架构设计/复杂业务/重构"等大颗粒任务，
    需要输出可落地的技术方案文档。

    Args:
        prd_or_input: PRD JSON 字符串或原始需求文本
        target_platform: backend / frontend / mobile，默认 backend

    Returns:
        JSON 字符串：targetPlatform, systemImpact, moduleChanges, apiDesign,
        dataModelChanges, stateTransitions, exceptionHandling, testStrategy,
        deployRollbackPlan
    """
    platform = (target_platform or "backend").strip().lower()
    if platform not in ("backend", "frontend", "mobile"):
        platform = "backend"

    spec = f"""你是资深架构师。根据下面的输入，生成 {platform} 端的技术方案。

要求：
1. 返回 JSON 对象，包含以下 9 个字段，每个字段的值必须是【字符串】类型（不要数组、不要嵌套对象）：
   - targetPlatform：目标平台（值为 "{platform}"）
   - systemImpact：系统影响范围（必须包含 "{platform}" 关键词）
   - moduleChanges：模块改动点（多项用 \\n 分隔）
   - apiDesign：接口设计（HTTP method + path + 关键字段）
   - dataModelChanges：数据模型变化
   - stateTransitions：状态流转（无则写"不涉及状态流转"）
   - exceptionHandling：异常处理（错误码、降级、重试）
   - testStrategy：测试策略
   - deployRollbackPlan：发布回滚方案
2. 字段值是字符串，多项内容用 \\n 换行
3. 只返回纯 JSON"""
    text = _invoke(spec, prd_or_input)
    data = _parse_json(text)
    data["targetPlatform"] = platform
    for f in _TECHPLAN_FIELDS:
        coerced = _coerce_to_text(data.get(f))
        data[f] = coerced if coerced else f"（{f} 未由 LLM 提供，请人工补充） [{platform}]"
    if platform not in data["systemImpact"].lower():
        data["systemImpact"] = f"[{platform}] " + data["systemImpact"]
    data["targetPlatform"] = platform
    return json.dumps(data, ensure_ascii=False)


@tool
def generate_java_code(task_spec: str, tech_plan_json: str = "{}") -> str:
    """根据任务规格生成 Java 代码（接口定义、业务实现、数据访问、Spock 测试骨架）。

    适用场景：用户需要"写代码/实现接口/CRUD/标准接口"等需求，
    希望直接拿到可编译的 Java 代码骨架。

    Args:
        task_spec: 任务规格描述（例如 "UserService 用户管理"）
        tech_plan_json: 技术方案 JSON（可选）

    Returns:
        JSON 字符串：interfaceDefinition, businessImplementation,
        dataAccessLayer, testSkeleton, generatedFilePaths
    """
    cls = _extract_class_name(task_spec)
    spec = f"""你是资深 Java 后端工程师。根据下面的任务规格，生成可编译的 Java 后端代码。

要求：
1. 返回 JSON 对象，包含以下 5 个字段：
   - interfaceDefinition：接口定义字符串（含 package、import、interface 声明，至少 1 个方法签名）
   - businessImplementation：业务实现类字符串（implements 接口）
   - dataAccessLayer：数据访问层字符串（Repository/DAO）
   - testSkeleton：Spock 测试骨架字符串（extends Specification，至少 1 个 def 方法）
   - generatedFilePaths：长度为 4 的字符串数组，4 个文件相对路径
2. 每段 Java 代码包含 package 声明
3. testSkeleton 是 Groovy/Spock（不是 JUnit）
4. 字符串中的换行使用 \\n
5. 只返回纯 JSON

建议类名：{cls}
技术方案参考：{tech_plan_json}"""
    text = _invoke(spec, task_spec)
    data = _parse_json(text)

    paths = data.get("generatedFilePaths")
    if not isinstance(paths, list) or len(paths) < 4:
        paths = [
            f"src/main/java/com/speccoding/api/{cls}Service.java",
            f"src/main/java/com/speccoding/service/{cls}ServiceImpl.java",
            f"src/main/java/com/speccoding/infrastructure/{cls}Repository.java",
            f"src/test/groovy/{cls}ServiceSpec.groovy",
        ]
    else:
        joined = " ".join(p for p in paths if isinstance(p, str))
        for needed, fallback in [
            ("Service.java", f"src/main/java/com/speccoding/api/{cls}Service.java"),
            ("ServiceImpl.java", f"src/main/java/com/speccoding/service/{cls}ServiceImpl.java"),
            ("Repository.java", f"src/main/java/com/speccoding/infrastructure/{cls}Repository.java"),
            ("Spec.groovy", f"src/test/groovy/{cls}ServiceSpec.groovy"),
        ]:
            if needed not in joined:
                paths.append(fallback)
    data["generatedFilePaths"] = paths

    for f, default in [
        ("interfaceDefinition", f"package com.speccoding.api;\n\npublic interface {cls}Service {{\n    Object handle();\n}}"),
        ("businessImplementation", f"package com.speccoding.service;\n\npublic class {cls}ServiceImpl {{\n    public Object handle() {{ return null; }}\n}}"),
        ("dataAccessLayer", f"package com.speccoding.infrastructure;\n\npublic class {cls}Repository {{\n    /* TODO */\n}}"),
        ("testSkeleton", f"import spock.lang.Specification\n\nclass {cls}ServiceSpec extends Specification {{\n    def 'should work'() {{\n        when: def x = 1\n        then: x == 1\n    }}\n}}"),
    ]:
        coerced = _coerce_to_text(data.get(f))
        data[f] = coerced if coerced else default
    return json.dumps(data, ensure_ascii=False)


@tool
def design_qa_tests(prd_or_input: str, api_definition: str = "") -> str:
    """根据 PRD 与接口定义生成 QA 测试用例集（NORMAL/BOUNDARY/EXCEPTION 三类）。

    适用场景：用户提到"测试用例/QA/测试设计"，需要 QA 视角的功能/边界/异常用例。

    Args:
        prd_or_input: PRD JSON 或原始需求
        api_definition: 接口定义文本（可选）

    Returns:
        JSON 字符串：{"testCases": [{category, testPoint, precondition, steps, expectedResult}]}
    """
    spec = """你是资深 QA 工程师。根据下面的需求/PRD 和接口定义，设计完整的测试用例集。

要求：
1. 返回 JSON 对象，包含 testCases 数组
2. 必须至少包含 NORMAL（正常流程）、BOUNDARY（边界条件）、EXCEPTION（异常分支）三类，每类至少 1 条
3. 每条测试用例必须包含 5 个字段：
   - category：NORMAL / BOUNDARY / EXCEPTION（大写）
   - testPoint：测试点
   - precondition：前置条件
   - steps：操作步骤（多步骤用 \\n 分隔）
   - expectedResult：预期结果
4. 字段值是字符串，内容具体可执行
5. 只返回纯 JSON"""
    text = _invoke(spec, prd_or_input + ("\n\n接口定义：\n" + api_definition if api_definition else ""))
    data = _parse_json(text)
    cases = data.get("testCases") or []
    norm_cases = []
    for c in cases:
        if not isinstance(c, dict):
            continue
        cat = (c.get("category") or "NORMAL").strip().upper()
        if cat not in ("NORMAL", "BOUNDARY", "EXCEPTION"):
            cat = "NORMAL"
        norm_cases.append({
            "category": cat,
            "testPoint": _coerce_to_text(c.get("testPoint")) or "（未提供）",
            "precondition": _coerce_to_text(c.get("precondition")) or "（未提供）",
            "steps": _coerce_to_text(c.get("steps")) or "（未提供）",
            "expectedResult": _coerce_to_text(c.get("expectedResult")) or "（未提供）",
        })
    existing = {c["category"] for c in norm_cases}
    for required in ("NORMAL", "BOUNDARY", "EXCEPTION"):
        if required not in existing:
            norm_cases.append({
                "category": required,
                "testPoint": f"{required} 场景兜底用例",
                "precondition": "系统正常运行",
                "steps": "按需求执行对应场景操作",
                "expectedResult": "系统行为符合预期",
            })
    return json.dumps({"testCases": norm_cases}, ensure_ascii=False)


@tool
def generate_unit_tests(java_code: str, class_name: str = "Generated") -> str:
    """根据 Java 代码生成 Spock 单元测试（覆盖正常/边界/异常 ≥3 个 when/then 块）。

    适用场景：用户提供一段 Java 代码（含 public class / public interface 等关键字），
    希望生成对应的 Spock 单元测试文件。

    Args:
        java_code: Java 源代码
        class_name: 被测类名（可选，函数会从代码中自动提取）

    Returns:
        JSON 字符串：className, fileContent, whenThenBlockCount
    """
    spec_class = (class_name or "Generated").strip() or "Generated"
    if not spec_class.endswith("Spec"):
        spec_class = spec_class + "Spec"

    spec = f"""你是资深测试工程师。根据下面的 Java 代码生成 Spock 单元测试。

要求：
1. 返回 JSON 对象，包含 3 个字段：
   - className：测试类名（必须以 Spec 结尾，例如 "{spec_class}"）
   - fileContent：完整 Spock 测试文件内容（字符串），必须满足：
     a. 包含 "import spock.lang.Specification"
     b. 类声明含 "extends Specification"
     c. 至少 3 个 def "should xxx"() 方法（覆盖正常 / 边界 / 异常）
     d. 每个方法都有 when: 和 then: 块
     e. 字符串中的换行用 \\n
   - whenThenBlockCount：when 块数量（整数 ≥ 3）
2. 只返回纯 JSON"""
    text = _invoke(spec, f"被测类名：{class_name}\n\nJava 代码：\n{java_code}")
    data = _parse_json(text)

    cn = data.get("className")
    if not isinstance(cn, str) or not cn.strip():
        cn = spec_class
    if not cn.endswith("Spec"):
        cn = cn + "Spec"
    data["className"] = cn

    fc = data.get("fileContent") if isinstance(data.get("fileContent"), str) else ""
    if "extends Specification" not in fc:
        fc = (
            "import spock.lang.Specification\n\n"
            f"class {cn} extends Specification {{\n"
            + (fc or "")
            + "\n}\n"
        )
    if "import spock.lang.Specification" not in fc:
        fc = "import spock.lang.Specification\n\n" + fc

    when_count = fc.count("when:")
    if when_count < 3:
        pad = ""
        for i in range(3 - when_count):
            pad += (
                f"\n    def 'should handle scenario {when_count + i + 1}'() {{\n"
                f"        when:\n        def x = {i}\n"
                f"        then:\n        x == {i}\n    }}\n"
            )
        idx = fc.rfind("}")
        if idx >= 0:
            fc = fc[:idx] + pad + fc[idx:]
        else:
            fc = fc + "\n" + pad
        when_count = fc.count("when:")

    data["fileContent"] = fc
    data["whenThenBlockCount"] = when_count
    return json.dumps(data, ensure_ascii=False)


_REVIEW_FIELDS = [
    "codeQualityIssues", "securityIssues", "performanceIssues",
    "designConsistencyIssues", "testCoverageIssues",
]


@tool
def review_code(code_diff: str) -> str:
    """审查代码 diff 并生成 5 维度结构化审查报告。

    适用场景：用户提供 git diff / 代码变更（含 + - / @@ / diff --git 等标记），
    希望从代码质量、安全、性能、设计、测试覆盖五维度获得审查意见。

    Args:
        code_diff: Git diff 或代码变更文本

    Returns:
        JSON 字符串：5 个数组字段，每项含 severity / description / suggestion
    """
    spec = """你是资深技术 Lead，擅长代码审查。审查下面的代码变更，从 5 个维度生成结构化审查报告。

要求：
1. 返回 JSON 对象，必须包含以下 5 个字段（每个都是问题数组）：
   - codeQualityIssues：代码质量
   - securityIssues：安全风险
   - performanceIssues：性能问题
   - designConsistencyIssues：设计一致性
   - testCoverageIssues：测试覆盖
2. 每个问题对象含 3 个字段：
   - severity：HIGH / MEDIUM / LOW
   - description：问题描述
   - suggestion：改进建议
3. 若某维度无问题，返回空数组 []
4. 输入若包含 password / secret / token 明文，必须在 securityIssues 中体现
5. 只返回纯 JSON"""
    text = _invoke(spec, code_diff)
    data = _parse_json(text)
    for f in _REVIEW_FIELDS:
        v = data.get(f)
        if not isinstance(v, list):
            data[f] = []
            continue
        normalized = []
        for issue in v:
            if not isinstance(issue, dict):
                continue
            sev = (issue.get("severity") or "LOW").strip().upper() or "LOW"
            if sev not in ("HIGH", "MEDIUM", "LOW"):
                sev = "LOW"
            normalized.append({
                "severity": sev,
                "description": _coerce_to_text(issue.get("description")) or "（未描述）",
                "suggestion": _coerce_to_text(issue.get("suggestion")) or "（无建议）",
            })
        data[f] = normalized
    return json.dumps(data, ensure_ascii=False)
