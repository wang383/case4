# SPEC.md — SpecCoding Agent 结构化规约

> 版本: 1.0 | 来源: prd.md | 状态: APPROVED

---

## 1. 核心目标（WHY）

将 AI 嵌入需求开发全流程，使产品、开发、QA 在统一规格基础上协同工作。
核心价值：用户输入非结构化需求 → Agent 输出有实际内容的结构化产物（PRD / 技术方案 / 代码 / 测试用例 / 审查报告）。

---

## 2. 功能需求（WHAT）

### FR-01: PRD 生成
- 输入：非结构化需求文本（TAPD 工单、口头描述等）
- 输出：包含 7 个字段的结构化 PRD
  - 需求背景、目标用户、业务流程、边界条件、验收标准、风险点、待澄清问题
- 实现：调用 LLM（Claude Sonnet 4 via Bedrock）理解并生成

### FR-02: 技术方案生成
- 输入：结构化 PRD + 目标平台（backend/frontend/mobile）
- 输出：包含 8 个字段的技术方案
  - 系统影响范围、模块改动点、接口设计、数据模型变化、状态流转、异常处理、测试策略、发布回滚建议
- 实现：LLM 基于 PRD 生成

### FR-03: Java 代码生成
- 输入：任务规格 + 技术方案
- 输出：4 类文件内容（接口定义、业务实现、数据访问层、测试骨架）
- 实现：LLM 生成可用的 Java 代码

### FR-04: QA 测试用例生成
- 输入：PRD + 接口定义
- 输出：覆盖正常/边界/异常三类的测试用例集，每条含 4 字段
- 实现：LLM 生成针对性测试用例

### FR-05: 单元测试生成（Spock）
- 输入：Java 代码 + 类名
- 输出：Spock 测试文件（extends Specification，≥3 个 when/then 块）
- 实现：LLM 生成符合 Spock 规范的测试

### FR-06: 代码审查
- 输入：代码 diff
- 输出：5 维度审查报告（代码质量/安全/性能/设计一致性/测试覆盖），每条含 severity/description/suggestion
- 实现：LLM 分析 diff

### FR-07: 颗粒度自动匹配
- 小颗粒（改文案/调样式/小配置）→ 对话式直接处理
- 中颗粒（CRUD/标准接口）→ 模板驱动
- 大颗粒（复杂业务/重构）→ 完整 Spec 工作流（PRD→方案→代码→测试→审查）
- 实现：LLM 判断颗粒度，自动路由

### FR-08: REST API 接口
- `POST /api/process`：统一入口，接收 input + mode，返回对应产物
- `GET /api/health`：健康检查
- 支持 CORS（前端 localhost:5173 访问）

### FR-09: 前端页面
- 复用已有 Vue 3 + Element Plus 项目
- 输入框 + 模式选择 + 结果展示
- 对接新 Python 后端（端口 8000）

---

## 3. 非功能需求（HOW WELL）

- **响应时间**：LLM 调用 ≤ 30s（可接受，本地运行）
- **技术栈**：Python 3.11+，Strands Agents SDK，FastAPI，AWS Bedrock
- **模型**：`anthropic.claude-sonnet-4-20250514-v1:0`
- **认证**：`AWS_BEARER_TOKEN_BEDROCK` 环境变量
- **运行环境**：本地 macOS

---

## 4. 约束条件（BOUNDARIES）

- 必须使用 Strands Agents SDK（不直接调用 boto3/bedrock API）
- 后端语言：Python（不是 Java）
- 前端复用现有 Vue 3 项目，仅修改 API 地址（8080 → 8000）
- 不对接 TAPD / Wiki / Git（本期不做）
- 本地运行，不需要部署

---

## 5. 验收标准（DONE WHEN）

- AC-01: `POST /api/process` 输入需求文本，返回包含 7 个非空字段的 PRD JSON
- AC-02: `POST /api/process` mode=techplan，返回包含 8 个非空字段的技术方案 JSON
- AC-03: `POST /api/process` mode=code，返回包含 4 类代码内容的 JSON
- AC-04: `POST /api/process` mode=qa，返回包含 NORMAL/BOUNDARY/EXCEPTION 三类测试用例
- AC-05: `POST /api/process` mode=unittest，返回包含 ≥3 个 when/then 块的 Spock 测试内容
- AC-06: `POST /api/process` mode=review，返回包含 5 维度的审查报告
- AC-07: 不传 mode 时，Agent 自动判断颗粒度并路由
- AC-08: 前端页面可正常展示所有模式的返回结果
- AC-09: `GET /api/health` 返回 200

---

## 6. 非目标（NOT DOING）

- 不对接 TAPD / Wiki / Git
- 不做用户认证/登录
- 不做持久化存储（无数据库）
- 不部署到云端
- 不支持流式输出（本期）
- 不做多轮对话记忆

---

## 7. 依赖与前置条件（NEEDS FIRST）

- Python 3.11+ 已安装
- `pip install strands-agents fastapi uvicorn` 可执行
- `AWS_BEARER_TOKEN_BEDROCK` 环境变量已设置
- 前端项目 `/Users/wangey/Desktop/speccoding-ui` 已存在
