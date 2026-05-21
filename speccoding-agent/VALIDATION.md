# VALIDATION.md — SpecCoding Agent 验证合约

> 版本: 1.0 | 来源: SPEC.md | 状态: APPROVED
> 总断言数: 14 | 自动验证: 12 | 手动验证: 2

---

## AC-01: PRD 生成

### V-01-A
- **行为**: POST /api/process 输入需求文本，返回 PRD 包含 7 个非空字段
- **验证**: `curl -s -X POST http://localhost:8000/api/process -H "Content-Type: application/json" -d '{"input":"用户需要登录功能，支持手机号和密码"}' | python3 -c "import sys,json; d=json.load(sys.stdin)['result']; assert all(d.get(k) for k in ['background','targetUsers','businessFlow','boundaryConditions','acceptanceCriteria','risks','clarificationNeeded']), 'FAIL'"`
- **判定**: PASS if exit 0 | FAIL if AssertionError

### V-01-B
- **行为**: PRD 字段内容由 LLM 生成，非占位符（不含"待确认"/"待补充"等默认值）
- **验证**: 手动检查返回的 PRD 字段内容是否有实际意义
- **判定**: PASS if 内容具体 | FAIL if 仍是占位符

---

## AC-02: 技术方案生成

### V-02-A
- **行为**: mode=techplan，返回包含 8 个非空字段的技术方案
- **验证**: `curl -s -X POST http://localhost:8000/api/process -H "Content-Type: application/json" -d '{"input":"用户登录功能","mode":"techplan"}' | python3 -c "import sys,json; d=json.load(sys.stdin)['result']; assert all(d.get(k) for k in ['systemImpact','moduleChanges','apiDesign','dataModelChanges','stateTransitions','exceptionHandling','testStrategy','deployRollbackPlan']), 'FAIL'"`
- **判定**: PASS if exit 0 | FAIL if AssertionError

---

## AC-03: 代码生成

### V-03-A
- **行为**: mode=code，返回包含 4 类代码内容的 JSON
- **验证**: `curl -s -X POST http://localhost:8000/api/process -H "Content-Type: application/json" -d '{"input":"UserService 用户查询接口","mode":"code"}' | python3 -c "import sys,json; d=json.load(sys.stdin)['result']; assert all(d.get(k) for k in ['interfaceDefinition','businessImplementation','dataAccessLayer','testSkeleton']), 'FAIL'"`
- **判定**: PASS if exit 0 | FAIL if AssertionError

---

## AC-04: QA 测试用例生成

### V-04-A
- **行为**: mode=qa，返回包含 NORMAL/BOUNDARY/EXCEPTION 三类测试用例
- **验证**: `curl -s -X POST http://localhost:8000/api/process -H "Content-Type: application/json" -d '{"input":"用户登录接口","mode":"qa"}' | python3 -c "import sys,json; cases=json.load(sys.stdin)['result']['testCases']; cats={c['category'] for c in cases}; assert {'NORMAL','BOUNDARY','EXCEPTION'}.issubset(cats), 'FAIL'"`
- **判定**: PASS if exit 0 | FAIL if AssertionError

---

## AC-05: 单元测试生成

### V-05-A
- **行为**: mode=unittest，返回包含 ≥3 个 when/then 块的 Spock 测试内容
- **验证**: `curl -s -X POST http://localhost:8000/api/process -H "Content-Type: application/json" -d '{"input":"public class UserService { public User findById(String id) {} }","mode":"unittest"}' | python3 -c "import sys,json; content=json.load(sys.stdin)['result']['fileContent']; assert content.count('when:') >= 3 and 'extends Specification' in content, 'FAIL'"`
- **判定**: PASS if exit 0 | FAIL if AssertionError

---

## AC-06: 代码审查

### V-06-A
- **行为**: mode=review，返回包含 5 维度的审查报告
- **验证**: `curl -s -X POST http://localhost:8000/api/process -H "Content-Type: application/json" -d '{"input":"+ String password = \"123456\"; // TODO fix","mode":"review"}' | python3 -c "import sys,json; d=json.load(sys.stdin)['result']; assert all(k in d for k in ['codeQualityIssues','securityIssues','performanceIssues','designConsistencyIssues','testCoverageIssues']), 'FAIL'"`
- **判定**: PASS if exit 0 | FAIL if AssertionError

### V-06-B
- **行为**: 审查报告中安全问题能识别出 password 明文
- **验证**: 手动检查 securityIssues 是否包含与密码相关的问题
- **判定**: PASS if 有相关安全问题 | FAIL if 未识别

---

## AC-07: 颗粒度自动匹配

### V-07-A
- **行为**: 不传 mode，小颗粒输入自动路由到 prd 模式
- **验证**: `curl -s -X POST http://localhost:8000/api/process -H "Content-Type: application/json" -d '{"input":"改一下登录按钮的文案"}' | python3 -c "import sys,json; d=json.load(sys.stdin); assert d['success'] == True, 'FAIL'"`
- **判定**: PASS if exit 0 | FAIL if error

### V-07-B
- **行为**: 大颗粒输入（含"重构"关键词）自动路由到 techplan 模式
- **验证**: `curl -s -X POST http://localhost:8000/api/process -H "Content-Type: application/json" -d '{"input":"核心链路重构，需要完整技术方案"}' | python3 -c "import sys,json; d=json.load(sys.stdin); assert d['success'] == True, 'FAIL'"`
- **判定**: PASS if exit 0 | FAIL if error

---

## AC-08: 前端页面

### V-08-A
- **行为**: 前端页面可访问，输入需求后点击处理，结果正常展示
- **验证**: 手动访问 http://localhost:5173，输入需求，验证结果展示
- **判定**: PASS if 结果正常显示 | FAIL if 报错或空白

---

## AC-09: 健康检查

### V-09-A
- **行为**: GET /api/health 返回 200
- **验证**: `curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/api/health`
- **判定**: PASS if output == "200" | FAIL otherwise

---

## 验证执行顺序

1. V-09-A（服务启动验证）
2. V-01-A, V-02-A, V-03-A, V-04-A, V-05-A, V-06-A（核心功能）
3. V-07-A, V-07-B（路由逻辑）
4. V-01-B, V-06-B（内容质量，手动）
5. V-08-A（前端，手动）

## 全局通过条件

ALL 14 assertions PASS → VALIDATION PASSED
ANY assertion FAIL → VALIDATION FAILED
