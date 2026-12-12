from __future__ import annotations

import asyncio
import datetime as dt
import time
from pathlib import Path
from typing import Any, Callable, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.adapters.assets import generate_batch_covers
from app.adapters.image import generate_shot_image
from app.adapters.llm import generate_drama_script, generate_platform_copies
from app.adapters.publisher import publish_to_platforms
from app.adapters.tts_ffmpeg import (
    concat_video_clips,
    create_video_variants,
    resolve_voice_for_shot,
    run_in_thread,
    synthesize_voice,
)
from app.adapters.video import generate_shot_video_async
from app.config import OUTPUT_DIR
from app.schemas import (
    DistributionBundle,
    DramaScript,
    JobSnapshot,
    PublishRecord,
    VideoVariant,
    WorkflowRunRequest,
)


class DramaGraphState(TypedDict, total=False):
    job_id: str
    job_dir: str
    request: dict[str, Any]
    script: dict[str, Any]
    final_video_path: str
    final_video_url: str
    final_duration_sec: float
    distribution: dict[str, Any]
    publish_records: list[dict[str, Any]]
    node_timings: dict[str, float]


def build_drama_workflow(
    on_event: Callable[[str, int, str, dict[str, Any] | None], None],
):
    """
    核心自研 LangGraph 状态机：
    第一段（内容生产）：script_storyboard -> generate_images -> voice_and_video -> assemble_film
    第二段（内容分发）：batch_assets -> publish_platforms
    """

    async def node_script_storyboard(state: DramaGraphState) -> DramaGraphState:
        t0 = time.perf_counter()
        req = WorkflowRunRequest.model_validate(state["request"])
        on_event("script_storyboard", 10, "正在生成短剧剧本、角色一致性卡与分镜 JSON...", None)

        script = await generate_drama_script(
            topic=req.topic,
            genre=req.genre,
            style=req.style,
            shot_count=req.shot_count,
            api_key=req.llm_api_key,
            base_url=req.llm_base_url,
            model=req.llm_model,
            zhipu_api_key=req.zhipu_api_key,
        )
        timings = dict(state.get("node_timings", {}))
        timings["script_storyboard"] = round(time.perf_counter() - t0, 2)

        on_event(
            "script_storyboard",
            20,
            f"剧本与 {len(script.shots)} 个分镜生成完成（引擎：{script.llm_engine}）",
            {"script": script.model_dump(), "node_timings": timings},
        )
        return {"script": script.model_dump(), "node_timings": timings}

    async def node_generate_images(state: DramaGraphState) -> DramaGraphState:
        t0 = time.perf_counter()
        req = WorkflowRunRequest.model_validate(state["request"])
        script = DramaScript.model_validate(state["script"])
        job_id = state["job_id"]
        img_dir = Path(state["job_dir"]) / "images"

        from app.config import settings
        has_zhipu = bool(req.zhipu_api_key or settings.zhipu_api_key)
        img_provider = "zhipu" if (has_zhipu and req.image_provider != "local") else req.image_provider
        on_event(
            "generate_images",
            26,
            f"正在生成 {len(script.shots)} 张 9:16 电影级分镜剧照（引擎：{img_provider}，防限流错峰调度）...",
            None,
        )

        updated_shots = []
        for idx, shot in enumerate(script.shots, start=1):
            out_path = img_dir / f"shot_{shot.shot_id:02d}.jpg"
            path, engine = await generate_shot_image(
                shot=shot,
                output_path=out_path,
                provider=img_provider,
                seed=abs(hash(job_id)) % 10000,
                zhipu_api_key=req.zhipu_api_key,
            )
            shot.image_path = str(path)
            shot.image_url = f"/outputs/{job_id}/images/{path.name}"
            shot.image_engine = engine
            updated_shots.append(shot)
            pct = 26 + int(22 * idx / len(script.shots))
            on_event(
                "generate_images",
                pct,
                f"分镜 {idx}/{len(script.shots)} 出图完成（{engine}）",
                {"script": script.model_dump()},
            )
            if img_provider == "pollinations" and idx < len(script.shots):
                await asyncio.sleep(1.5)

        script.shots = updated_shots
        timings = dict(state.get("node_timings", {}))
        timings["generate_images"] = round(time.perf_counter() - t0, 2)
        engines = sorted({s.image_engine or "" for s in script.shots})
        on_event(
            "generate_images",
            48,
            f"全部 {len(script.shots)} 张分镜剧照生成完成（{', '.join(engines)}）",
            {"script": script.model_dump(), "node_timings": timings},
        )
        return {"script": script.model_dump(), "node_timings": timings}

    async def node_voice_and_video(state: DramaGraphState) -> DramaGraphState:
        t0 = time.perf_counter()
        req = WorkflowRunRequest.model_validate(state["request"])
        script = DramaScript.model_validate(state["script"])
        job_id = state["job_id"]
        job_dir = Path(state["job_dir"])
        audio_dir = job_dir / "audio"
        clip_dir = job_dir / "clips"

        from app.config import settings
        has_zhipu = bool(req.zhipu_api_key or settings.zhipu_api_key)
        vid_provider = "zhipu" if (has_zhipu and req.video_provider == "zhipu") else req.video_provider
        on_event(
            "voice_and_video",
            54,
            f"正在合成多角色配音（Edge-TTS）与分镜视频（引擎：{vid_provider}）...",
            None,
        )

        for idx, shot in enumerate(script.shots, start=1):
            voice = resolve_voice_for_shot(shot, script)
            audio_path = audio_dir / f"shot_{shot.shot_id:02d}.mp3"
            a_path, real_dur = await synthesize_voice(
                text=shot.dialogue,
                voice=voice,
                output_path=audio_path,
            )
            shot.audio_path = str(a_path)
            shot.duration_sec = round(max(real_dur, 2.6), 2)

            clip_path = clip_dir / f"shot_{shot.shot_id:02d}.mp4"
            v_path, v_engine = await generate_shot_video_async(
                shot=shot,
                image_path=Path(shot.image_path),
                audio_path=a_path,
                duration_sec=shot.duration_sec,
                output_path=clip_path,
                provider=vid_provider,
                drama_title=script.title,
                zhipu_api_key=req.zhipu_api_key,
            )
            shot.video_path = str(v_path)
            shot.video_url = f"/outputs/{job_id}/clips/{v_path.name}"
            shot.video_engine = v_engine
            pct = 54 + int(20 * idx / len(script.shots))
            on_event(
                "voice_and_video",
                pct,
                f"镜头 {shot.shot_id}/{len(script.shots)} 完成（{shot.duration_sec}s · {v_engine}）",
                {"script": script.model_dump()},
            )

        timings = dict(state.get("node_timings", {}))
        timings["voice_and_video"] = round(time.perf_counter() - t0, 2)
        return {"script": script.model_dump(), "node_timings": timings}

    async def node_assemble_film(state: DramaGraphState) -> DramaGraphState:
        t0 = time.perf_counter()
        script = DramaScript.model_validate(state["script"])
        job_id = state["job_id"]
        final_path = Path(state["job_dir"]) / "final_drama_9x16.mp4"

        on_event(
            "assemble_film",
            78,
            "正在合成电影片头/片尾、xfade 丝滑转场与氛围 BGM 混音...",
            None,
        )
        clip_paths = [Path(s.video_path) for s in script.shots if s.video_path]
        first_img = Path(script.shots[0].image_path) if script.shots and script.shots[0].image_path else None
        last_img = Path(script.shots[-1].image_path) if script.shots and script.shots[-1].image_path else None

        out_path, total_dur = await run_in_thread(
            concat_video_clips,
            clip_paths,
            final_path,
            script,
            first_img,
            last_img,
        )
        final_url = f"/outputs/{job_id}/{out_path.name}"

        timings = dict(state.get("node_timings", {}))
        timings["assemble_film"] = round(time.perf_counter() - t0, 2)
        on_event(
            "assemble_film",
            85,
            f"第一段短剧成片合成完成（含片头片尾 + xfade转场 + BGM 混音，总时长 {total_dur:.1f}s）！",
            {
                "final_video_path": str(out_path),
                "final_video_url": final_url,
                "final_duration_sec": total_dur,
                "node_timings": timings,
            },
        )
        return {
            "final_video_path": str(out_path),
            "final_video_url": final_url,
            "final_duration_sec": total_dur,
            "node_timings": timings,
        }

    async def node_batch_assets(state: DramaGraphState) -> DramaGraphState:
        t0 = time.perf_counter()
        req = WorkflowRunRequest.model_validate(state["request"])
        script = DramaScript.model_validate(state["script"])
        job_id = state["job_id"]
        job_dir = Path(state["job_dir"])
        dist_dir = job_dir / "distribution"

        on_event(
            "batch_assets",
            89,
            "进入第二段：批量生成 3 套平台专属封面、多规格视频变体与 4 平台差异化文案...",
            None,
        )

        key_shot = script.shots[1] if len(script.shots) > 1 else script.shots[0]
        covers = await run_in_thread(
            generate_batch_covers,
            script,
            Path(key_shot.image_path),
            dist_dir,
            f"/outputs/{job_id}/distribution",
        )

        raw_variants = await run_in_thread(
            create_video_variants,
            Path(state["final_video_path"]),
            dist_dir,
        )
        variants = []
        for item in raw_variants:
            p = Path(item["path"])
            rel = p.relative_to(job_dir).as_posix()
            variants.append(
                VideoVariant(
                    variant_name=item["variant_name"],
                    aspect_ratio=item["aspect_ratio"],
                    target_platforms=item["target_platforms"],
                    duration_sec=item["duration_sec"],
                    video_url=f"/outputs/{job_id}/{rel}",
                    video_path=str(p),
                )
            )

        copies = await generate_platform_copies(
            script=script,
            platforms=req.platforms,
            api_key=req.llm_api_key,
            base_url=req.llm_base_url,
            model=req.llm_model,
            zhipu_api_key=req.zhipu_api_key,
        )

        bundle = DistributionBundle(
            covers=covers,
            video_variants=variants,
            platform_copies=copies,
        )
        timings = dict(state.get("node_timings", {}))
        timings["batch_assets"] = round(time.perf_counter() - t0, 2)
        on_event(
            "batch_assets",
            95,
            f"素材批量裂变完成：{len(covers)} 套封面 / {len(variants)} 种视频规格 / {len(copies)} 平台文案包。",
            {"distribution": bundle.model_dump(), "node_timings": timings},
        )
        return {"distribution": bundle.model_dump(), "node_timings": timings}

    async def node_publish_platforms(state: DramaGraphState) -> DramaGraphState:
        t0 = time.perf_counter()
        req = WorkflowRunRequest.model_validate(state["request"])
        bundle = DistributionBundle.model_validate(state["distribution"])

        on_event(
            "publish_platforms",
            97,
            f"正在执行多平台自动分发（目标：{', '.join(req.platforms)}，模式：{req.publish_mode}）...",
            None,
        )
        records: list[PublishRecord] = await publish_to_platforms(
            platforms=req.platforms,
            bundle=bundle,
            mode=req.publish_mode,
        )
        timings = dict(state.get("node_timings", {}))
        timings["publish_platforms"] = round(time.perf_counter() - t0, 2)

        on_event(
            "completed",
            100,
            f"全链路执行完成！已生成高质感成片并完成 {len(records)} 个平台分发任务。",
            {
                "publish_records": [r.model_dump() for r in records],
                "node_timings": timings,
            },
        )
        return {
            "publish_records": [r.model_dump() for r in records],
            "node_timings": timings,
        }

    graph = StateGraph(DramaGraphState)
    graph.add_node("script_storyboard", node_script_storyboard)
    graph.add_node("generate_images", node_generate_images)
    graph.add_node("voice_and_video", node_voice_and_video)
    graph.add_node("assemble_film", node_assemble_film)
    graph.add_node("batch_assets", node_batch_assets)
    graph.add_node("publish_platforms", node_publish_platforms)

    graph.add_edge(START, "script_storyboard")
    graph.add_edge("script_storyboard", "generate_images")
    graph.add_edge("generate_images", "voice_and_video")
    graph.add_edge("voice_and_video", "assemble_film")
    graph.add_edge("assemble_film", "batch_assets")
    graph.add_edge("batch_assets", "publish_platforms")
    graph.add_edge("publish_platforms", END)

    return graph.compile(checkpointer=MemorySaver())


async def execute_job(
    job: JobSnapshot,
    subscribers: list[asyncio.Queue],
) -> None:
    """运行单个端到端任务，同步更新内存快照、落盘 snapshot.json 并向 SSE 推送增量事件。"""
    job_dir = OUTPUT_DIR / job.job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    def _emit(node: str, progress: int, message: str, patch: dict[str, Any] | None) -> None:
        job.current_node = node
        job.progress = progress
        entry = {
            "time": dt.datetime.now().strftime("%H:%M:%S"),
            "node": node,
            "message": message,
        }
        job.logs.append(entry)

        if patch:
            if "script" in patch:
                job.script = DramaScript.model_validate(patch["script"])
            if "final_video_path" in patch:
                job.final_video_path = patch["final_video_path"]
            if "final_video_url" in patch:
                job.final_video_url = patch["final_video_url"]
            if "final_duration_sec" in patch:
                job.final_duration_sec = patch["final_duration_sec"]
            if "distribution" in patch:
                job.distribution = DistributionBundle.model_validate(patch["distribution"])
            if "publish_records" in patch:
                job.publish_records = [PublishRecord.model_validate(x) for x in patch["publish_records"]]
            if "node_timings" in patch:
                job.node_timings = patch["node_timings"]

        if node == "completed":
            job.status = "completed"

        (job_dir / "snapshot.json").write_text(
            job.model_dump_json(indent=2), encoding="utf-8"
        )
        payload = job.model_dump_json()
        for q in list(subscribers):
            q.put_nowait(payload)

    try:
        compiled = build_drama_workflow(_emit)
        initial_state: DramaGraphState = {
            "job_id": job.job_id,
            "job_dir": str(job_dir),
            "request": job.request.model_dump(),
            "node_timings": {},
        }
        await compiled.ainvoke(
            initial_state,
            config={"configurable": {"thread_id": job.job_id}},
        )
    except Exception as exc:
        job.status = "failed"
        job.error = str(exc)
        job.logs.append(
            {
                "time": dt.datetime.now().strftime("%H:%M:%S"),
                "node": "error",
                "message": f"执行失败：{exc}",
            }
        )
        (job_dir / "snapshot.json").write_text(
            job.model_dump_json(indent=2), encoding="utf-8"
        )
        payload = job.model_dump_json()
        for q in list(subscribers):
            q.put_nowait(payload)
