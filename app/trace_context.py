"""RAG 服务请求关联 ID。

Support 调用 /search、/prepare、/query 时可透传 X-Request-ID；
缺失时由本服务生成，并通过响应头返回，便于和 Support/Portal 日志对齐。
"""

from __future__ import annotations

import json
import os
import re
import uuid
import contextvars
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "rag_request_id", default=None
)


def generate_request_id() -> str:
    return f"rag-{datetime.now().strftime('%Y%m%d%H%M%S%f')}-{uuid.uuid4().hex[:12]}"


def normalize_request_id(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    return value if REQUEST_ID_PATTERN.fullmatch(value) else None


def get_request_id() -> str | None:
    return request_id_var.get()


def _write_trace_log(record: dict[str, Any]) -> None:
    log_file = os.getenv("RAG_TRACE_LOG")
    if not log_file:
        return
    path = Path(log_file)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    except OSError:
        # 追踪日志失败不能影响检索主链路。
        pass


def instrument_fastapi(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next: Any):
        request_id = (
            normalize_request_id(request.headers.get(REQUEST_ID_HEADER))
            or generate_request_id()
        )
        token = request_id_var.set(request_id)
        started = datetime.now()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            duration_ms = (datetime.now() - started).total_seconds() * 1000
            request_id_var.reset(token)
            _write_trace_log({
                "ts": datetime.now(timezone.utc).isoformat(),
                "service": "rag-qa-system",
                "event": "http_request",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": status_code,
                "duration_ms": round(duration_ms, 2),
            })
