"""读取 trace.json，生成 sequence-diagram.html（标准 Agent + Tool-Use 模式）。"""
import html
import json
from pathlib import Path

trace = json.loads(Path("trace.json").read_text(encoding="utf-8"))

ts0 = trace[0]["ts"]
total = trace[-1]["ts"] - ts0


def fmt_dt(s):
    return f"+{round((s['ts']-ts0)*1000)} ms"


def code(obj):
    if isinstance(obj, str):
        s = obj
    else:
        s = json.dumps(obj, ensure_ascii=False, indent=2, default=str)
    return f"<pre><code class=\"json\">{html.escape(s)}</code></pre>"


# 计算关键指标
llm_reqs = [s for s in trace if s["step"].startswith("llm_request_")]
tool_inner = [s for s in trace if s["step"] == "tool_inner_llm_call_end"]
http_resp = next(s for s in trace if s["step"] == "frontend_http_response")

# 决策耗时（llm_request_1 到 tool_inner_llm_call_start）
def find(name):
    return next(s for s in trace if s["step"] == name)

t_main_invoke_start = find("main_agent_invoke_start")["ts"]
t_inner_start = find("tool_inner_llm_call_start")["ts"]
t_inner_end = find("tool_inner_llm_call_end")["ts"]
t_main_invoke_end = find("main_agent_invoke_end")["ts"]

call1_elapsed = round(t_inner_start - t_main_invoke_start, 1)
call2_elapsed = find("tool_inner_llm_call_end")["elapsed"]
call3_elapsed = round(t_main_invoke_end - t_inner_end, 1)

step_meta = {
    "frontend_http_request": ("①", "前端 HTTP 请求", "Vue → FastAPI"),
    "fastapi_handler": ("②", "FastAPI 受理", "api.main.process_request"),
    "main_agent_prompt_built": ("③", "主 Agent 构造 prompt", "agent._build_prompt"),
    "main_agent_invoke_start": ("④", "进入 Strands Agent.invoke()", "tool-use loop 开始"),
    "llm_request_1": ("⑤", "🧠 LLM 调用 #1：决策选哪个 tool", "BedrockModel.format_request (with toolConfig)"),
    "tool_inner_llm_call_start": ("⑥", "Strands 执行 tool（generate_prd）", "tool 内部即将调 LLM"),
    "llm_request_2": ("⑦", "🧠 LLM 调用 #2：tool 内部生成 JSON", "BedrockModel.format_request (no tools)"),
    "tool_inner_llm_call_end": ("⑧", "tool 内部 LLM 完成 + 后处理", "_parse_json + _coerce_to_text 兜底"),
    "llm_request_3": ("⑨", "🧠 LLM 调用 #3：让 LLM 总结 toolResult", "Strands 默认行为，但我们会丢弃"),
    "main_agent_invoke_end": ("⑩", "Strands Agent.invoke() 返回", "包含完整对话历史"),
    "extract_tool_result": ("⑪", "从 messages 抽 toolResult（关键!）", "绕过 LLM 二次总结"),
    "messages_history_dump": ("⑫", "完整对话历史（4 条消息）", "user → assistant.toolUse → user.toolResult → assistant.text"),
    "frontend_http_response": ("⑬", "FastAPI 响应回前端", "FastAPI → Vue"),
}

cards_html = ""
for s in trace:
    icon, title, sub = step_meta.get(s["step"], ("•", s["step"], ""))
    body_parts = []
    for k, v in s.items():
        if k in ("step", "ts"):
            continue
        body_parts.append(f"<div class='kv'><div class='k'>{html.escape(k)}</div><div class='v'>{code(v)}</div></div>")

    is_llm = s["step"].startswith("llm_request_")
    open_default = is_llm or s["step"] == "messages_history_dump"

    cards_html += f"""
    <details class="card{' llm' if is_llm else ''}" {'open' if open_default else ''}>
      <summary>
        <span class="icon">{icon}</span>
        <span class="title">{html.escape(title)}</span>
        <span class="sub">{html.escape(sub)}</span>
        <span class="dt">{fmt_dt(s)}</span>
        <span class="step-name">{html.escape(s['step'])}</span>
      </summary>
      <div class="body">{''.join(body_parts)}</div>
    </details>"""


mermaid_src = f"""
sequenceDiagram
    autonumber
    actor U as 用户
    participant V as Vue<br/>(localhost:5173)
    participant F as FastAPI<br/>(localhost:8000)
    participant A as Main Agent<br/>(注册 6 tools)
    participant M as BedrockModel<br/>(Strands SDK)
    participant E as Strands<br/>Tool Executor
    participant T as @tool<br/>generate_prd
    participant I as Inner LLM Agent<br/>(no tools)
    participant C as AWS Bedrock<br/>Claude Sonnet 4.6

    U->>V: 输入需求 + mode=prd
    V->>F: POST /api/process<br/>{{"input":"...","mode":"prd"}}
    F->>A: process_with_meta(input,mode)
    Note over A: agent.messages = []<br/>构造 prompt 引导调 generate_prd
    A->>M: invoke(prompt)
    Note right of A: 🧠 LLM #1 — 决策

    M->>C: Converse API call<br/>带 6 个 toolSpec
    Note right of C: 决策耗时 ~{call1_elapsed}s
    C-->>M: stop_reason=tool_use<br/>toolUse(name=generate_prd,<br/>input={{raw_input:...}})
    M-->>A: response

    Note right of A: 🔧 Tool 执行
    A->>E: 执行 generate_prd
    E->>T: 调用 tool 函数
    Note right of T: 🧠 LLM #2 — 内容生成
    T->>I: _invoke(spec, user)
    I->>M: invoke(prompt)<br/>(无 tools)
    M->>C: Converse API call<br/>仅 system + messages
    Note right of C: 内容生成 ~{call2_elapsed}s
    C-->>M: text(JSON 字符串)
    M-->>I: response
    I-->>T: raw text
    Note over T: _parse_json<br/>+ _coerce_to_text<br/>+ 兜底 7 字段
    T-->>E: JSON 字符串
    E-->>A: 把 toolResult 加入 messages

    Note right of A: 🧠 LLM #3 — 总结（丢弃）
    A->>M: invoke(messages with toolResult)
    M->>C: Converse API call<br/>带 toolResult 块
    Note right of C: 总结耗时 ~{call3_elapsed}s
    C-->>M: 自然语言总结
    M-->>A: AgentResult

    Note over A: ⚠️ 不读 result.message<br/>直接从 agent.messages<br/>抽最后一个 toolResult
    A->>A: _extract_tool_result(messages)
    A-->>F: dict
    F-->>V: 200 {{success,mode,tool,result}}
    V-->>U: ResultView 展示
"""

html_doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>SpecCoding 真实交互时序图（标准 Agent + Tool-Use）</title>
<script src="https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"></script>
<style>
  :root {{
    --bg:#0f1419; --panel:#1a2129; --border:#2a323d; --text:#e6edf3;
    --muted:#8b949e; --accent:#58a6ff; --green:#3fb950; --orange:#d29922;
    --purple:#bc8cff; --code-bg:#161b22; --code-text:#c9d1d9;
  }}
  *{{box-sizing:border-box;margin:0;padding:0}}
  body{{background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.6;padding:32px;max-width:1400px;margin:0 auto}}
  h1{{font-size:28px;margin-bottom:8px}}
  h2{{font-size:18px;margin:32px 0 12px;border-left:3px solid var(--accent);padding-left:12px}}
  .meta{{color:var(--muted);font-size:14px;margin-bottom:24px}}
  .meta strong{{color:var(--accent)}}
  .stat-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:16px 0 32px}}
  .stat{{background:var(--panel);border:1px solid var(--border);border-radius:8px;padding:12px 16px}}
  .stat .label{{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:0.5px}}
  .stat .value{{font-size:20px;font-weight:600;margin-top:4px;color:var(--accent);font-family:'SF Mono','Monaco',monospace}}
  .stat .value.purple{{color:var(--purple)}}
  .stat .value.green{{color:var(--green)}}
  .mermaid-wrap{{background:#fff;border-radius:8px;padding:24px;overflow-x:auto;margin-bottom:32px}}
  .card{{background:var(--panel);border:1px solid var(--border);border-radius:8px;margin-bottom:12px;overflow:hidden}}
  .card.llm{{border-color:var(--purple);box-shadow:0 0 0 1px rgba(188,140,255,0.25)}}
  .card summary{{cursor:pointer;padding:14px 18px;display:grid;grid-template-columns:auto 1fr auto auto;gap:12px;align-items:center;font-weight:500;list-style:none;user-select:none}}
  .card summary::-webkit-details-marker{{display:none}}
  .card summary:hover{{background:#1f2630}}
  .card[open] summary{{border-bottom:1px solid var(--border)}}
  .icon{{font-size:20px;color:var(--accent)}}
  .card.llm .icon{{color:var(--purple)}}
  .title{{font-size:15px}}
  .sub{{color:var(--muted);font-size:12px;font-family:'SF Mono','Monaco',monospace}}
  .dt{{color:var(--orange);font-size:12px;font-family:'SF Mono','Monaco',monospace}}
  .step-name{{color:var(--muted);font-size:11px;font-family:'SF Mono','Monaco',monospace;background:#0d1117;padding:2px 8px;border-radius:4px}}
  .body{{padding:18px}}
  .kv{{margin-bottom:14px;display:grid;grid-template-columns:200px 1fr;gap:12px;align-items:start}}
  .kv:last-child{{margin-bottom:0}}
  .k{{font-family:'SF Mono','Monaco',monospace;color:var(--green);font-size:13px;padding-top:8px}}
  pre{{background:var(--code-bg);border:1px solid var(--border);border-radius:6px;padding:12px;overflow-x:auto;max-height:400px}}
  code{{font-family:'SF Mono','Monaco','Menlo',monospace;font-size:12px;color:var(--code-text);white-space:pre-wrap;word-break:break-all}}
  .note{{background:#1a2530;border-left:3px solid var(--accent);padding:12px 16px;margin:16px 0;border-radius:0 6px 6px 0;font-size:13px;color:var(--muted)}}
  .note strong{{color:var(--text)}}
  .note.purple{{border-color:var(--purple)}}
  table{{width:100%;border-collapse:collapse;background:var(--panel);border-radius:8px;overflow:hidden;margin:16px 0}}
  th,td{{padding:10px 14px;text-align:left;border-bottom:1px solid var(--border);font-size:13px}}
  th{{background:#1f2630;color:var(--accent);font-weight:600}}
  .badge-purple{{background:rgba(188,140,255,0.18);color:var(--purple);padding:2px 8px;border-radius:4px;font-family:'SF Mono','Monaco',monospace;font-size:12px}}
  .badge-green{{background:rgba(63,185,80,0.18);color:var(--green);padding:2px 8px;border-radius:4px;font-family:'SF Mono','Monaco',monospace;font-size:12px}}
  .badge-orange{{background:rgba(210,153,34,0.22);color:var(--orange);padding:2px 8px;border-radius:4px;font-family:'SF Mono','Monaco',monospace;font-size:12px}}
  .badge-red{{background:rgba(248,81,73,0.22);color:#f85149;padding:2px 8px;border-radius:4px;font-family:'SF Mono','Monaco',monospace;font-size:12px}}

  /* Tool cards (6 个 tool 详解) */
  .tools-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:16px;margin:16px 0 32px}}
  .tool-card{{background:var(--panel);border:1px solid var(--border);border-radius:8px;padding:18px;display:flex;flex-direction:column;gap:10px}}
  .tool-card:hover{{border-color:var(--accent)}}
  .tool-head{{display:flex;align-items:center;gap:10px;border-bottom:1px solid var(--border);padding-bottom:10px;margin-bottom:4px}}
  .tool-num{{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:50%;background:var(--accent);color:#0d1117;font-weight:700;font-size:14px;flex-shrink:0}}
  .tool-name{{flex:1;font-size:15px;color:var(--accent);font-weight:600}}
  .tool-fr{{font-size:11px;color:var(--muted);background:#0d1117;padding:3px 10px;border-radius:4px;font-family:'SF Mono','Monaco',monospace}}
  .tool-purpose{{font-size:14px;color:var(--text);font-weight:500;line-height:1.5}}
  .tool-row{{font-size:13px;color:var(--muted);line-height:1.6}}
  .tool-row code{{background:#0d1117;padding:1px 6px;border-radius:3px;font-size:12px;color:var(--green)}}
  .tag{{display:inline-block;background:rgba(88,166,255,0.15);color:var(--accent);padding:1px 8px;border-radius:3px;font-size:11px;font-weight:600;margin-right:6px;font-family:'SF Mono','Monaco',monospace}}

  /* Common rules (5 条共同规律) */
  .rules-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(380px,1fr));gap:16px;margin:16px 0 32px}}
  .rule{{background:var(--panel);border:1px solid var(--border);border-radius:8px;padding:18px;position:relative}}
  .rule-num{{position:absolute;top:12px;right:14px;font-size:48px;font-weight:800;color:var(--border);line-height:1;font-family:'SF Mono','Monaco',monospace}}
  .rule-title{{font-size:15px;font-weight:600;color:var(--accent);margin-bottom:10px;padding-right:50px}}
  .rule-body{{font-size:13px;color:var(--muted);line-height:1.7}}
  .rule-body code{{background:#0d1117;padding:1px 6px;border-radius:3px;font-size:12px;color:var(--green)}}
  .rule-body strong{{color:var(--text)}}
  footer{{margin-top:48px;padding-top:24px;border-top:1px solid var(--border);color:var(--muted);font-size:12px;text-align:center}}
</style>
</head>
<body>

<h1>SpecCoding 真实交互时序图 · 标准 Agent + Tool-Use 模式</h1>
<div class="meta">
  从用户输入到结果展示的完整链路 ·
  数据来源：本地 instrumented 真实跑通的报文（<code>trace.json</code>） ·
  采样输入: <code>{html.escape(http_resp['body']['result'].get('background','')[:40])}...</code> · mode = <code>prd</code> · tool 由 LLM 选择 = <code>{http_resp['body']['tool']}</code>
</div>

<div class="stat-grid">
  <div class="stat"><div class="label">总耗时</div><div class="value">{round(total,2)} s</div></div>
  <div class="stat"><div class="label">LLM 调用次数</div><div class="value purple">{len(llm_reqs)} 次</div></div>
  <div class="stat"><div class="label">#1 决策选 tool</div><div class="value purple">{call1_elapsed} s</div></div>
  <div class="stat"><div class="label">#2 内容生成</div><div class="value purple">{call2_elapsed} s</div></div>
  <div class="stat"><div class="label">#3 LLM 总结(丢弃)</div><div class="value purple">{call3_elapsed} s</div></div>
  <div class="stat"><div class="label">注册 tool 数</div><div class="value green">6</div></div>
  <div class="stat"><div class="label">交互步骤数</div><div class="value">{len(trace)}</div></div>
</div>

<div class="note purple">
  <strong>什么是"标准 Agent + Tool-Use"？</strong><br>
  和上一版"简化 dispatch"不同，这版严格遵循 <code>SPEC.md §4</code>：
  <ul style="margin:8px 0 0 20px;color:var(--text)">
    <li>不再用 boto3 直调 Bedrock，全部走 <code>Strands Agents SDK</code></li>
    <li>主 Agent 把 6 个 <code>@tool</code> 的 schema 注入 LLM 请求的 <code>toolConfig</code></li>
    <li>由 <strong>LLM 自己决策</strong>调用哪个 tool（FR-07 颗粒度自动判断也是这么实现的）</li>
    <li>Strands 自动执行被选中的 tool，把 <code>toolResult</code> 加进 messages</li>
    <li><strong>关键 trick</strong>：Strands 默认会让 LLM 再调一次"总结" tool result（call #3），但我们要的是
      <strong>结构化 JSON</strong>不是自然语言。所以实现上 <code>process()</code> 直接从
      <code>agent.messages</code> 抽最后一个 <code>toolResult</code> 块的内容返回，
      <strong>丢弃 call #3 的输出</strong>（call #3 仍发生，但被忽略）</li>
  </ul>
</div>

<h2>3 次 LLM 调用对比</h2>
<table>
  <thead>
    <tr><th>调用</th><th>角色</th><th>是否带 tool schema</th><th>耗时</th><th>用途</th><th>本工程是否使用其输出</th></tr>
  </thead>
  <tbody>
    <tr>
      <td><span class="badge-purple">LLM #1</span></td><td>主 Agent</td>
      <td>✅ 带 6 个 tool schema</td><td>{call1_elapsed}s</td>
      <td>让 LLM 选 tool 并构造参数</td>
      <td>✅ 用（toolUse 块决定执行哪个 tool）</td>
    </tr>
    <tr>
      <td><span class="badge-purple">LLM #2</span></td><td>tool 内部</td>
      <td>❌ 无 tool（纯文本生成）</td><td>{call2_elapsed}s</td>
      <td>tool 函数内部生成结构化 JSON</td>
      <td>✅ 用（解析为 PRD 字段）</td>
    </tr>
    <tr>
      <td><span class="badge-purple">LLM #3</span></td><td>主 Agent</td>
      <td>✅ 仍带 6 个 tool schema</td><td>{call3_elapsed}s</td>
      <td>让 LLM 用自然语言"总结" tool result</td>
      <td>❌ <strong>丢弃</strong>（直接从 messages 抽 toolResult）</td>
    </tr>
  </tbody>
</table>

<h2>主流程 Sequence Diagram</h2>
<div class="mermaid-wrap">
<pre class="mermaid">
{mermaid_src}
</pre>
</div>

<h2>6 个 Tool 各自的作用</h2>
<div class="note">
  每个 <code>@tool</code> 对应 <code>SPEC.md</code> 中的一项功能需求 (FR)，把"非结构化输入"转为"特定 schema 的结构化产物"。
  <strong>主 Agent 把这 6 个 tool 的 docstring 注入 LLM 请求的 toolConfig，由 LLM 自己根据 mode 或颗粒度选择调谁</strong>（FR-07 核心机制）。
</div>

<div class="tools-grid">

  <div class="tool-card">
    <div class="tool-head">
      <span class="tool-num">1</span>
      <code class="tool-name">generate_prd</code>
      <span class="tool-fr">FR-01 / V-01</span>
    </div>
    <div class="tool-purpose">把一段非结构化需求转成结构化 PRD（7 字段）</div>
    <div class="tool-row"><span class="tag">触发</span> 用户选 <code>mode=prd</code>；或 LLM 识别到"小颗粒/改文案/调样式"等</div>
    <div class="tool-row"><span class="tag">入参</span> <code>raw_input: str</code> — 原始需求文本</div>
    <div class="tool-row"><span class="tag">出参</span>
      <code>background</code>(需求背景) ·
      <code>targetUsers</code>(目标用户) ·
      <code>businessFlow</code>(业务流程) ·
      <code>boundaryConditions</code>(边界条件) ·
      <code>acceptanceCriteria</code>(验收标准) ·
      <code>risks</code>(风险点) ·
      <code>clarificationNeeded</code>(待澄清问题)
    </div>
    <div class="tool-row"><span class="tag">兜底</span> LLM 漏字段或返回 list/dict → <code>_coerce_to_text</code> 平展为字符串；仍空则填占位</div>
  </div>

  <div class="tool-card">
    <div class="tool-head">
      <span class="tool-num">2</span>
      <code class="tool-name">generate_tech_plan</code>
      <span class="tool-fr">FR-02 / V-02</span>
    </div>
    <div class="tool-purpose">根据 PRD 或大颗粒需求生成可落地的技术方案（9 字段）</div>
    <div class="tool-row"><span class="tag">触发</span> 用户选 <code>mode=techplan</code>；或 LLM 识别到"重构/核心链路/复杂业务/架构设计"</div>
    <div class="tool-row"><span class="tag">入参</span> <code>prd_or_input: str</code> · <code>target_platform: str = "backend"</code>（backend/frontend/mobile）</div>
    <div class="tool-row"><span class="tag">出参</span>
      <code>targetPlatform</code> ·
      <code>systemImpact</code> ·
      <code>moduleChanges</code> ·
      <code>apiDesign</code> ·
      <code>dataModelChanges</code> ·
      <code>stateTransitions</code> ·
      <code>exceptionHandling</code> ·
      <code>testStrategy</code> ·
      <code>deployRollbackPlan</code>
    </div>
    <div class="tool-row"><span class="tag">兜底</span> targetPlatform 强制写为入参值；systemImpact 不含平台名时前缀强制写入 <code>[platform]</code></div>
  </div>

  <div class="tool-card">
    <div class="tool-head">
      <span class="tool-num">3</span>
      <code class="tool-name">generate_java_code</code>
      <span class="tool-fr">FR-03 / V-03</span>
    </div>
    <div class="tool-purpose">根据任务描述生成可编译的 Java 代码骨架（按分层架构）</div>
    <div class="tool-row"><span class="tag">触发</span> 用户选 <code>mode=code</code>；或 LLM 识别到"标准 CRUD/接口实现"等中颗粒</div>
    <div class="tool-row"><span class="tag">入参</span> <code>task_spec: str</code>（如 "UserService 用户管理"） · <code>tech_plan_json: str = "{{}}"</code></div>
    <div class="tool-row"><span class="tag">出参</span>
      <code>interfaceDefinition</code>(接口定义) ·
      <code>businessImplementation</code>(业务实现) ·
      <code>dataAccessLayer</code>(Repository/DAO) ·
      <code>testSkeleton</code>(Spock 测试骨架) ·
      <code>generatedFilePaths</code>(4 个文件路径)
    </div>
    <div class="tool-row"><span class="tag">兜底</span> 自动从 task_spec 提取类名；4 类路径若缺失按约定补齐 (Service.java / ServiceImpl.java / Repository.java / Spec.groovy)</div>
  </div>

  <div class="tool-card">
    <div class="tool-head">
      <span class="tool-num">4</span>
      <code class="tool-name">design_qa_tests</code>
      <span class="tool-fr">FR-04 / V-04</span>
    </div>
    <div class="tool-purpose">根据 PRD 和接口定义，从 QA 角度设计完整测试用例集</div>
    <div class="tool-row"><span class="tag">触发</span> 用户选 <code>mode=qa</code>；或 LLM 识别到"测试用例/QA/测试设计"</div>
    <div class="tool-row"><span class="tag">入参</span> <code>prd_or_input: str</code> · <code>api_definition: str = ""</code></div>
    <div class="tool-row"><span class="tag">出参</span>
      <code>testCases: [...]</code>，每条 5 字段：<br>
      <code>category</code> = <span class="badge-green">NORMAL</span> / <span class="badge-orange">BOUNDARY</span> / <span class="badge-red">EXCEPTION</span> · 三类必须齐全 ·
      <code>testPoint</code> · <code>precondition</code> · <code>steps</code> · <code>expectedResult</code>
    </div>
    <div class="tool-row"><span class="tag">兜底</span> 三类缺失时自动补占位用例；4 字段任一为空填 "（未提供）"；category 大小写归一</div>
  </div>

  <div class="tool-card">
    <div class="tool-head">
      <span class="tool-num">5</span>
      <code class="tool-name">generate_unit_tests</code>
      <span class="tool-fr">FR-05 / V-05</span>
    </div>
    <div class="tool-purpose">根据 Java 代码生成 Spock 单元测试文件</div>
    <div class="tool-row"><span class="tag">触发</span> 用户选 <code>mode=unittest</code>；或 LLM 识别到 <code>public class</code> / <code>public interface</code> 等 Java 关键字</div>
    <div class="tool-row"><span class="tag">入参</span> <code>java_code: str</code> · <code>class_name: str = "Generated"</code></div>
    <div class="tool-row"><span class="tag">出参</span>
      <code>className</code>（必须以 Spec 结尾） ·
      <code>fileContent</code>（完整 Spock 文件） ·
      <code>whenThenBlockCount</code>（必须 ≥ 3）
    </div>
    <div class="tool-row"><span class="tag">兜底</span> className 不以 Spec 结尾自动补；fileContent 不含 <code>extends Specification</code> 自动包裹；when 块数 &lt; 3 自动 pad 占位方法</div>
  </div>

  <div class="tool-card">
    <div class="tool-head">
      <span class="tool-num">6</span>
      <code class="tool-name">review_code</code>
      <span class="tool-fr">FR-06 / V-06</span>
    </div>
    <div class="tool-purpose">对代码 diff 做多维度审查，输出问题清单</div>
    <div class="tool-row"><span class="tag">触发</span> 用户选 <code>mode=review</code>；或 LLM 识别到 <code>+/-</code>、<code>@@</code>、<code>diff --git</code> 等 diff 标记</div>
    <div class="tool-row"><span class="tag">入参</span> <code>code_diff: str</code></div>
    <div class="tool-row"><span class="tag">出参</span> 5 个数组维度：
      <code>codeQualityIssues</code> · <code>securityIssues</code> · <code>performanceIssues</code> · <code>designConsistencyIssues</code> · <code>testCoverageIssues</code><br>
      每条 issue 含 <code>severity</code>(HIGH/MEDIUM/LOW) · <code>description</code> · <code>suggestion</code>
    </div>
    <div class="tool-row"><span class="tag">兜底</span> 输入含 password/secret/token 时强制识别为 securityIssues；某维度无问题返 <code>[]</code>；severity 大小写归一</div>
  </div>

</div>

<h2>这 6 个 Tool 的共同设计规律</h2>

<div class="rules-grid">
  <div class="rule">
    <div class="rule-num">1</div>
    <div class="rule-title">「LLM 生成 → 代码兜底」双层保障</div>
    <div class="rule-body">
      LLM 生成 → <code>_parse_json</code>（含截断修复 + 引号修复）→ <code>_coerce_to_text</code> 把 list/dict 平展 → 字段缺失时填占位 / 修正格式。
      <strong>无论 LLM 输出多离谱，最终输出都符合 schema 合约</strong>，前端展示永远不会因为 LLM 抽风而崩。
    </div>
  </div>

  <div class="rule">
    <div class="rule-num">2</div>
    <div class="rule-title">通过 <code>_llm</code> 单例（无 tools 的内嵌 Agent）调用 LLM</div>
    <div class="rule-body">
      避免在 tool 里再次触发 tool-use loop（否则会无限套娃 — 主 Agent 调 tool，tool 内部又是 Agent，LLM 又看到 6 个 tool 又决策…）。
      内嵌 Agent 是<strong>纯文本生成器</strong>，它的 messages 每次调用前都被 clear，保持无状态。
    </div>
  </div>

  <div class="rule">
    <div class="rule-num">3</div>
    <div class="rule-title">Tool 选择是 LLM 的工作，不是代码的工作（FR-07 核心）</div>
    <div class="rule-body">
      用户没传 mode 时，主 Agent 的 system_prompt 写明颗粒度判断规则，LLM 看 6 个 tool 的 docstring 自己决定调谁。
      代码层<strong>不再有</strong> <code>if "重构" in input: return "techplan"</code> 这种脆弱的关键词匹配。
    </div>
  </div>

  <div class="rule">
    <div class="rule-num">4</div>
    <div class="rule-title">Tool 之间没有依赖（无流水线）</div>
    <div class="rule-body">
      每个 tool 都直接吃"原始用户输入"，<strong>不会</strong>先调 <code>generate_prd</code> 再把结果喂给 <code>generate_tech_plan</code>。
      调 techplan 时不需先有 PRD，调 code 时不需先有 techplan — LLM 自己脑补缺失上下文。
      代价是每个 tool 拿到的上下文不如完整流水线丰富，但减少了 4-5 次 LLM 往返带来的 2 分钟延迟。
    </div>
  </div>

  <div class="rule">
    <div class="rule-num">5</div>
    <div class="rule-title">Tool 是「幂等的纯函数」</div>
    <div class="rule-body">
      没有任何状态、缓存、知识库。同一 tool 永远输出同样 schema 的 JSON，但因 LLM 的随机性，<strong>相同输入不一定得到相同内容</strong>。
      要再现某次输出，需要 trace 所有 LLM 请求 / 响应 — 也是 trace.json 存在的原因之一。
    </div>
  </div>
</div>

<h2>{len(trace)} 步真实报文（点击展开）</h2>
{cards_html}

<footer>
生成时间：{__import__('datetime').datetime.now().isoformat(timespec='seconds')} ·
trace 来源：<code>case4/speccoding-agent/trace.json</code> ·
模式：标准 Agent + Tool-Use
</footer>

<script>
mermaid.initialize({{
  startOnLoad: true,
  theme: 'default',
  sequence: {{ wrap: true, useMaxWidth: true, mirrorActors: false }}
}});
</script>

</body>
</html>
"""

Path("sequence-diagram.html").write_text(html_doc, encoding="utf-8")
print(f"生成完毕：sequence-diagram.html  ({len(html_doc)} bytes)")
print(f"  - {len(trace)} 步真实报文 + Mermaid 主图")
print(f"  - 总耗时 {round(total,2)}s（LLM 3 次：{call1_elapsed}s + {call2_elapsed}s + {call3_elapsed}s）")
