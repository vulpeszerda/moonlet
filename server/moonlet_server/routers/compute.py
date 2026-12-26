"""범용 작업 프로토콜의 파일 길(compute.py, docs/compute-jobs.md 6절).

기기가 job_offer로 받은 토큰(X-Job-Token)으로 입력을 받고 결과를 올린다. 토큰은 그 작업의 지금 임대에만 맞고,
회수·끝나면 바로 안 맞는다. 로그인 토큰을 쓰지 않는 까닭: 임대를 쥔 기기만 그 작업 파일을 다루게 하려고.
"""

from typing import Annotated

from fastapi import APIRouter, Header, Request
from fastapi.responses import FileResponse, JSONResponse

from ..compute import JobError

router = APIRouter()


def _error(e: JobError) -> JSONResponse:
    status = {"forbidden": 403, "too_large": 413}.get(e.code, 400)
    return JSONResponse({"error": e.code, "detail": e.detail}, status_code=status)


@router.get("/api/compute/jobs/{job_id}/input")
def job_input(job_id: str, request: Request, x_job_token: Annotated[str, Header()] = ""):
    try:
        path = request.app.state.compute.input_file(job_id, x_job_token)
    except JobError as e:
        return _error(e)
    return FileResponse(path, media_type="application/octet-stream")


@router.put("/api/compute/jobs/{job_id}/output")
async def job_output(job_id: str, request: Request, x_job_token: Annotated[str, Header()] = ""):
    try:
        size = await request.app.state.compute.save_output(job_id, x_job_token, request.stream())
    except JobError as e:
        return _error(e)
    return {"ok": True, "size": size}
