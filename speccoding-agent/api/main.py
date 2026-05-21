"""SpecCoding FastAPI 入口。

启动：uvicorn api.main:app --port 8000 --reload
"""
import os

from dotenv import load_dotenv

# 在 import agent 之前加载 .env
load_dotenv()

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from agent.agent import process_with_meta  # noqa: E402

app = FastAPI(title="SpecCoding Agent API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ProcessRequest(BaseModel):
    input: str
    mode: str | None = None


_TOOL_TO_MODE = {
    "generate_prd": "prd",
    "generate_tech_plan": "techplan",
    "generate_java_code": "code",
    "design_qa_tests": "qa",
    "generate_unit_tests": "unittest",
    "review_code": "review",
}


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "model": os.getenv("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-6"),
        "region": os.getenv("AWS_DEFAULT_REGION", "us-east-1"),
        "auth_configured": bool(
            os.getenv("AWS_BEARER_TOKEN_BEDROCK")
            or os.getenv("AWS_ACCESS_KEY_ID")
            or os.getenv("AWS_PROFILE")
        ),
    }


@app.post("/api/process")
def process_request(req: ProcessRequest):
    try:
        out = process_with_meta(req.input, req.mode)
        # 把 LLM 实际选中的 tool 反推回 mode（FR-07：mode=None 时由 LLM 决定）
        effective_mode = _TOOL_TO_MODE.get(out["tool"], req.mode or "prd")
        return {
            "success": True,
            "mode": effective_mode,
            "tool": out["tool"],
            "result": out["result"],
        }
    except ValueError as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        return {"success": False, "error": f"处理失败: {type(e).__name__}: {e}"}
