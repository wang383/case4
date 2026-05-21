# TASKS.md — SpecCoding Agent 原子任务 DAG

> 版本: 1.0 | 来源: SPEC.md | 状态: APPROVED

---

## 任务依赖图

```
T-01 (项目骨架)
    ↓
T-02 (Agent 核心 + 工具函数)
    ↓
T-03 (FastAPI 接口)
    ↓
T-04 (前端对接)
```

---

## T-01: 项目骨架 + 依赖

- **产出物**: `pyproject.toml` / `requirements.txt` + 目录结构 + `.env.example`
- **依赖**: 无
- **验收**: `pip install -r requirements.txt` 成功，`python -c "import strands, fastapi"` 无报错

```
speccoding-agent/
  agent/
    __init__.py
    tools.py        # 6 个 @tool 函数
    agent.py        # Strands Agent 定义
  api/
    __init__.py
    main.py         # FastAPI app
  requirements.txt
  .env.example
```

---

## T-02: Agent 核心（tools.py + agent.py）

- **产出物**: `agent/tools.py` + `agent/agent.py`
- **依赖**: T-01
- **验收**: `python -c "from agent.agent import process; print(process('测试', 'prd'))"` 返回非空 JSON

### tools.py — 6 个 @tool 函数

```python
@tool
def generate_prd(raw_input: str) -> dict:
    """调用 LLM 生成结构化 PRD，返回 7 字段 dict"""

@tool
def generate_tech_plan(prd_json: str, target_platform: str) -> dict:
    """调用 LLM 生成技术方案，返回 8 字段 dict"""

@tool
def generate_java_code(task_spec: str, tech_plan_json: str) -> dict:
    """调用 LLM 生成 Java 代码，返回 4 类文件内容"""

@tool
def design_qa_tests(prd_json: str, api_definition: str) -> dict:
    """调用 LLM 生成测试用例，返回 testCases 列表"""

@tool
def generate_unit_tests(java_code: str, class_name: str) -> dict:
    """调用 LLM 生成 Spock 测试，返回 fileContent + whenThenBlockCount"""

@tool
def review_code(code_diff: str) -> dict:
    """调用 LLM 审查代码，返回 5 维度报告"""
```

### agent.py — Strands Agent

```python
# 使用 BedrockModel(model_id="anthropic.claude-sonnet-4-20250514-v1:0")
# Agent 根据 mode 路由到对应 tool
# 自动颗粒度判断逻辑
def process(input: str, mode: str | None) -> dict
```

---

## T-03: FastAPI 接口（main.py）

- **产出物**: `api/main.py`
- **依赖**: T-02
- **验收**: `uvicorn api.main:app --port 8000` 启动，V-09-A 通过

```python
POST /api/process  # 调用 agent.process()
GET  /api/health   # 返回 {"status": "ok"}
CORS: origins=["http://localhost:5173"]
```

---

## T-04: 前端对接

- **产出物**: 修改 `speccoding-ui/src/App.vue` 中的 API 地址（8080 → 8000）
- **依赖**: T-03
- **验收**: V-08-A 手动验证通过

---

## 执行顺序

```
顺序 1: T-01
顺序 2: T-02
顺序 3: T-03
顺序 4: T-04
```

## 任务状态

| 任务 | 描述 | 状态 |
|------|------|------|
| T-01 | 项目骨架 | ⬜ TODO |
| T-02 | Agent 核心 | ⬜ TODO |
| T-03 | FastAPI 接口 | ⬜ TODO |
| T-04 | 前端对接 | ⬜ TODO |
