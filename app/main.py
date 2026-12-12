from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.adapters.publisher import publish_to_platforms
from app.config import OUTPUT_DIR, STATIC_DIR
from app.schemas import JobSnapshot, WorkflowRunRequest
from app.workflow import execute_job

JOBS: dict[str, JobSnapshot] = {}
SUBSCRIBERS: dict[str, list[asyncio.Queue]] = {}


def _seed_demo_job_if_empty() -> None:
    """云端首次启动时，自动将预置的真 AI 演示成品复制到 outputs/，保证面试官打开即看成片。"""
    import shutil
    from app.config import BASE_DIR

    seed_dir = BASE_DIR / "demo_seed"
    if not seed_dir.exists():
        return
    for job_folder in seed_dir.iterdir():
        if not job_folder.is_dir():
            continue
        target = OUTPUT_DIR / job_folder.name
        if not target.exists():
            shutil.copytree(job_folder, target)


def _load_existing_jobs() -> None:
    _seed_demo_job_if_empty()
    if not OUTPUT_DIR.exists():
        return
    for snap_file in sorted(OUTPUT_DIR.glob("*/snapshot.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            job = JobSnapshot.model_validate_json(snap_file.read_text(encoding="utf-8"))
            JOBS[job.job_id] = job
            SUBSCRIBERS.setdefault(job.job_id, [])
        except Exception:
            continue


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _load_existing_jobs()
    yield


app = FastAPI(
    title="AI 短剧生产与多平台分发工作流 Studio",
    description="基于 LangGraph + FastAPI + 多模态适配器 + Playwright 的端到端短剧内容生产与分发 Demo",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/outputs", StaticFiles(directory=str(OUTPUT_DIR)), name="outputs")


@app.get("/")
async def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
async def health():
    from app.config import settings
    return {
        "status": "ok",
        "jobs_count": len(JOBS),
        "zhipu_configured": bool(settings.zhipu_api_key),
    }


@app.get("/api/jobs")
async def list_jobs():
    return [
        {
            "job_id": j.job_id,
            "status": j.status,
            "progress": j.progress,
            "topic": j.request.topic,
            "title": j.script.title if j.script else j.request.topic[:14],
            "final_video_url": j.final_video_url,
            "final_duration_sec": j.final_duration_sec,
        }
        for j in JOBS.values()
    ]


@app.post("/api/jobs")
async def create_job(req: WorkflowRunRequest):
    job_id = dt.datetime.now().strftime("%m%d_%H%M%S_") + uuid.uuid4().hex[:5]
    job = JobSnapshot(
        job_id=job_id,
        status="running",
        current_node="queued",
        progress=5,
        request=req,
        logs=[
            {
                "time": dt.datetime.now().strftime("%H:%M:%S"),
                "node": "queued",
                "message": "任务已创建，正在启动 LangGraph 两段式工作流...",
            }
        ],
    )
    JOBS[job_id] = job
    SUBSCRIBERS[job_id] = []
    asyncio.create_task(execute_job(job, SUBSCRIBERS[job_id]))
    return job


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


@app.get("/api/jobs/{job_id}/events")
async def stream_job_events(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")

    queue: asyncio.Queue = asyncio.Queue()
    SUBSCRIBERS.setdefault(job_id, []).append(queue)

    async def event_generator():
        try:
            yield f"data: {job.model_dump_json()}\n\n"
            while True:
                if job.status in ("completed", "failed") and queue.empty():
                    break
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {data}\n\n"
                    if job.status in ("completed", "failed"):
                        break
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            if queue in SUBSCRIBERS.get(job_id, []):
                SUBSCRIBERS[job_id].remove(queue)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


class RepublishRequest(BaseModel):
    platforms: list[str]
    mode: str = "dry_run"


@app.post("/api/jobs/{job_id}/republish")
async def republish_job(job_id: str, req: RepublishRequest):
    job = JOBS.get(job_id)
    if not job or not job.distribution:
        raise HTTPException(status_code=400, detail="任务尚未生成分发素材包")
    records = await publish_to_platforms(
        platforms=req.platforms,
        bundle=job.distribution,
        mode=req.mode,
    )
    job.publish_records = records
    snap_path = Path(OUTPUT_DIR) / job_id / "snapshot.json"
    snap_path.write_text(job.model_dump_json(indent=2), encoding="utf-8")
    return job
