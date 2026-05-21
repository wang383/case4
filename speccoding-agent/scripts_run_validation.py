"""跑 V-01-A ~ V-07-D 全部验证 — 标准 Agent + Tool-Use 模式。"""
from dotenv import load_dotenv
load_dotenv()
import json
import time
from agent.agent import process_with_meta


def run(name: str, mode: str | None, input_text: str, expected_tool: str, check_fn):
    t0 = time.time()
    try:
        out = process_with_meta(input_text, mode)
        elapsed = time.time() - t0
        tool_ok = out["tool"] == expected_tool
        ok, detail = check_fn(out["result"])
        flag = "✓ PASS" if (tool_ok and ok) else "✗ FAIL"
        msg = f"{name:10s} ({elapsed:5.1f}s) {flag}: tool={out['tool']}"
        if not tool_ok:
            msg += f" (期望 {expected_tool})"
        if not ok:
            msg += f" {detail}"
        elif tool_ok and ok:
            msg += f" {detail}"
        print(f"  {msg}")
        return tool_ok and ok
    except Exception as e:
        elapsed = time.time() - t0
        print(f"  {name:10s} ({elapsed:5.1f}s) ✗ ERROR: {type(e).__name__}: {e}")
        return False


def chk_v01(r):
    fields = ["background", "targetUsers", "businessFlow", "boundaryConditions",
              "acceptanceCriteria", "risks", "clarificationNeeded"]
    miss = [f for f in fields if not r.get(f) or "未由 LLM" in str(r.get(f))]
    if miss:
        return False, f"缺失字段 {miss}"
    return True, f"7 字段全 OK"


def chk_v02(r):
    fields = ["targetPlatform", "systemImpact", "moduleChanges", "apiDesign", "dataModelChanges",
              "stateTransitions", "exceptionHandling", "testStrategy", "deployRollbackPlan"]
    miss = [f for f in fields if not r.get(f)]
    if miss:
        return False, f"缺失字段 {miss}"
    if "backend" not in r["systemImpact"].lower():
        return False, "systemImpact 不含 backend"
    return True, f"9 字段 OK, target={r['targetPlatform']}"


def chk_v03(r):
    fields = ["interfaceDefinition", "businessImplementation", "dataAccessLayer", "testSkeleton"]
    miss = [f for f in fields if not r.get(f)]
    if miss:
        return False, f"缺失字段 {miss}"
    paths = r.get("generatedFilePaths", [])
    needed = ["Service.java", "ServiceImpl.java", "Repository.java", "Spec.groovy"]
    joined = " ".join(paths)
    miss_p = [n for n in needed if n not in joined]
    if miss_p:
        return False, f"缺路径 {miss_p}"
    return True, f"4 类代码 + {len(paths)} 路径 OK"


def chk_v04(r):
    cases = r.get("testCases", [])
    cats = {c["category"] for c in cases}
    if not {"NORMAL", "BOUNDARY", "EXCEPTION"}.issubset(cats):
        return False, f"缺 {set(['NORMAL','BOUNDARY','EXCEPTION']) - cats}"
    for c in cases:
        for f in ("testPoint", "precondition", "steps", "expectedResult"):
            if not c.get(f):
                return False, f"用例缺 {f}"
    return True, f"{len(cases)} 用例 3 类齐"


def chk_v05(r):
    fc = r.get("fileContent", "")
    if "extends Specification" not in fc:
        return False, "缺 extends Specification"
    n = fc.count("when:")
    if n < 3:
        return False, f"when={n} <3"
    return True, f"extends Spec + {n} when"


def chk_v06(r):
    fields = ["codeQualityIssues", "securityIssues", "performanceIssues",
              "designConsistencyIssues", "testCoverageIssues"]
    miss = [f for f in fields if f not in r]
    if miss:
        return False, f"缺维度 {miss}"
    counts = {f: len(r[f]) for f in fields}
    return True, f"5 维度 OK {counts}"


print("=" * 80)
print("V-01-A ~ V-06-A 显式 mode 验证（LLM 应该选对应 tool）")
print("=" * 80)

results = []
results.append(run("V-01-A", "prd",
                   "用户需要一个登录功能，支持手机号和密码登录",
                   "generate_prd", chk_v01))
results.append(run("V-02-A", "techplan",
                   "用户登录功能，需要后端技术方案",
                   "generate_tech_plan", chk_v02))
results.append(run("V-03-A", "code",
                   "UserService 用户管理，需要查询和创建接口",
                   "generate_java_code", chk_v03))
results.append(run("V-04-A", "qa",
                   "用户登录接口 POST /api/login",
                   "design_qa_tests", chk_v04))
results.append(run("V-05-A", "unittest",
                   "public class UserService { public User findById(String id) { return null; } }",
                   "generate_unit_tests", chk_v05))
results.append(run("V-06-A", "review",
                   '+ String password = "abc123"; // TODO fix\n+ for (User u : users) { db.query(...); }',
                   "review_code", chk_v06))

print()
print("=" * 80)
print("V-07-A ~ V-07-D：FR-07 颗粒度自动判断（mode=None，由 LLM 决策）")
print("=" * 80)

# 这些只验证 tool 选择是否合理（不强制等于某个具体 tool，因为 LLM 有判断空间）
def chk_any(r):
    return True, ""

# 大颗粒：重构 → 期望 tech_plan
results.append(run("V-07-A", None,
                   "我们需要对支付核心链路做重构，下单→库存→支付→物流流程耦合严重",
                   "generate_tech_plan", chk_any))

# Java 代码 → 期望 unit_tests
results.append(run("V-07-B", None,
                   "public interface OrderService { Order create(OrderRequest req); }",
                   "generate_unit_tests", chk_any))

# diff → 期望 review
results.append(run("V-07-C", None,
                   "+ String token = getSecret();\n- if (user.password == null) {",
                   "review_code", chk_any))

print()
print("=" * 80)
passed = sum(1 for r in results if r)
total = len(results)
print(f"总计: {passed}/{total} 通过")
print("=" * 80)
