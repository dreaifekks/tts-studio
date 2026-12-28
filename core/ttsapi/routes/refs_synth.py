"""Reference audio, TTS synthesis, candidate scoring, and compare routes."""
import asyncio
import io
import itertools
import mimetypes
import os
import time
from pathlib import Path
from typing import Literal, Optional

import soundfile as sf
from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response

from ttsapi import gateway as gw, jobs, library, settings, synth
from ttsapi.compute.scheduler import Task
from ttsapi.models import (AudioFormat, AudioItem, CandidatesParams, CandidatesResult, CompareParams, CompareResult,
                           Job, Order, Ref, RefList, TagsBody, TTSParams)
from ttsapi.routes._deps import ERRORS, OWNED

router = APIRouter(responses=ERRORS)


# ---------------------------------------------------------------- 参考音频

@router.get("/refs", tags=["参考音频"], response_model=RefList)
async def list_refs(character: Optional[str] = None, emotion: Optional[str] = None,
                    sort: Optional[Literal["id", "duration", "text", "character"]] = Query(
                        None, description="不填按索引顺序（角色、数据集顺序）"),
                    order: Order = "asc"):
    """参考：资料库里的参考（上传的、打过标签的、默认参考）和数据集里 3–10 秒的句子（候选）。可按角色、情绪标签过滤。"""
    library.current()
    items = gw.refs.list(character, emotion, sort, order)
    return RefList(count=len(items), refs=[Ref(**r) for r in items])


@router.put("/refs/{ref_id}", dependencies=OWNED, tags=["参考音频"], response_model=Ref)
async def tag_ref(ref_id: str, body: TagsBody):
    """设置参考的情绪标签（整体替换，传空列表即清除）。数据集里的候选第一次打标签时连音频登记进资料库。"""
    return Ref(**gw.refs.set_tags(ref_id, body.tags))


@router.get("/refs/{ref_id}/audio", tags=["参考音频"], response_class=FileResponse,
         responses={200: {"content": {"audio/ogg": {}, "audio/wav": {}, "audio/mpeg": {}, "audio/flac": {}}}})
async def ref_audio(ref_id: str, format: Optional[AudioFormat] = Query(
        None, description="不填返回原始文件（数据集里的参考是 ogg）；wav/mp3/flac 时转码")):
    """参考的原始音频（数据集里的和上传的都可以），用来试听。"""
    path = Path(gw.refs.index[ref_id]["path"])
    if format is None:
        return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream")
    return Response(gw.audio_bytes(path, format), media_type=MEDIA[format])


@router.post("/refs/upload", dependencies=OWNED, tags=["参考音频"], response_model=Ref)
async def upload_ref(audio: UploadFile = File(...), text: str = Form(..., description="参考音频的原文"),
                     lang: str = Form("ja"), character: str = Form("custom")):
    """上传一段 3–10 秒参考音频和原文，返回 ref_id（up-xxxx）。同一文件重复上传得到同一个 id。"""
    suffix = os.path.splitext(audio.filename)[1] or ".wav"
    return Ref(**gw.refs.add_upload(await audio.read(), suffix, text, lang, character))


# ---------------------------------------------------------------- 合成

MEDIA = {"wav": "audio/wav", "mp3": "audio/mpeg", "flac": "audio/flac"}
HI_BIT_SUBTYPES = {"PCM_24", "PCM_32", "FLOAT", "DOUBLE"}


def gen_caps(aux_ref_ids=None, fragment_interval=None) -> tuple[str, ...]:
    """LAN worker capabilities required for a synthesis task."""
    caps = []
    if any(aux_ref_ids or ()):
        caps.append("aux_refs")
    if fragment_interval is not None and abs(float(fragment_interval) - 0.3) > 1e-9:
        caps.append("fragment_interval")
    return tuple(caps)


def audio_bytes(path: Path, fmt: str):
    """Return raw wav/flac when suffix matches, otherwise transcode to wav/mp3/flac.
    Preserves 24-bit depth when exporting high-bit-depth sources to FLAC."""
    if fmt == "wav" and path.suffix.lower() == ".wav":
        return path.read_bytes()
    if fmt == "flac" and path.suffix.lower() == ".flac":
        return path.read_bytes()
    info = sf.info(str(path))
    data, sr = sf.read(str(path))
    buf = io.BytesIO()
    if fmt == "flac":
        subtype = "PCM_24" if info.subtype in HI_BIT_SUBTYPES else "PCM_16"
        sf.write(buf, data, sr, format="FLAC", subtype=subtype)
    else:
        sf.write(buf, data, sr, format=fmt.upper())
    return buf.getvalue()


@router.post("/tts", tags=["合成"], response_model=AudioItem,
          responses={200: {"content": {"audio/wav": {}, "audio/mpeg": {}, "audio/flac": {}}}})
async def tts(p: TTSParams):
    """合成一条（同步，热状态 2–5 秒，冷启动 20–40 秒）。默认直接返回音频，元数据在 X-* 响应头里；
    debug=true 或 return_json=true 时返回 AudioItem JSON。"""
    ref = gw.refs.pick(p.character, p.ref_id, p.emotion)
    aux_ids, _ = synth.validate_aux_refs([p.engine], p.aux_ref_ids, ref["id"])
    task = Task("gen", [(p.engine, 1)], required_caps=gw.gen_caps(aux_ids, p.fragment_interval), cloud_capable=False)
    token = synth.EXEC.set(gw.dispatch.executor(await gw.ready(task, p)))
    try:
        # 先定设备再解析权重：派到局域网设备时底模用那台的，本机没装这个引擎的底模也能跑
        weights = synth.resolve(p.engine, p.character, p.gpt, p.sovits, version=p.version)
        finish = await synth.synth(p, p.engine, ref, weights, synth.pick_seed(p.seed), score=False)
        item = await finish()
    finally:
        synth.EXEC.reset(token)
    if p.debug or p.return_json:
        return item
    headers = {"X-Audio-Id": item.id, "X-Seed": str(item.seed), "X-Ref-Id": item.ref_id,
               "X-Duration": str(item.duration), "X-Infer-Sec": str(item.infer_sec)}
    return Response(gw.audio_bytes(settings.AUDIO_DIR / f"{item.id}.wav", p.format), media_type=MEDIA[p.format],
                    headers=headers)


async def ready(task: Task, choice) -> dict:
    """同步接口：选设备，睡着的局域网设备先唤醒（gw.dispatch.prepare）。"""
    chosen = await gw.dispatch.choose(task, choice)
    await gw.dispatch.prepare(chosen)
    gw.dispatch.ensure_not_paused(chosen)
    return chosen


def check_version(chosen: dict, p):
    """任务版提交时就核对版本（p.version，p 是生成参数或作品行）绑定的权重还在（缺了 409 version_unavailable），
    不等任务跑起来才失败。"""
    p = p if isinstance(p, dict) else p.model_dump()
    if p.get("version") is not None:
        gw.catalog.resolve(p["engine"], p["character"], p["gpt"], p["sovits"], remote=chosen["type"] != "local",
                        version=p["version"])


def on_device(chosen: dict, fn):
    """任务函数包一层：在选中的设备上跑（本机或局域网设备），睡着的局域网设备先唤醒。synth.EXEC 只在这个任务里生效。"""
    async def run_there(run):
        await gw.dispatch.prepare(chosen, run.stage)
        synth.EXEC.set(gw.dispatch.executor(chosen))
        await fn(run)
    return run_there


def start_on(chosen: dict, kind: str, target: str, fn, involves=()) -> Job:
    gw.dispatch.ensure_not_paused(chosen)
    job = jobs.start(kind, target, gw.on_device(chosen, fn), involves)
    gw.dispatch.assign(job, chosen)
    return job


async def _candidates(p: CandidatesParams, on_item=None, ref: dict = None):
    ref = ref or gw.refs.pick(p.character, p.ref_id, p.emotion)
    return await synth.run_candidates(p, p.engine, p.n, ref, synth.pick_seed(p.seed), on_item=on_item)


async def _compare(p: CompareParams, on_item=None, ref: dict = None):
    ref = ref or gw.refs.pick(p.character, p.ref_id, p.emotion)
    seed = synth.pick_seed(p.seed)
    t = time.perf_counter()
    # 指定的 gpt/sovits 只对 engine 参数那个引擎有效，其他引擎用各自的默认权重
    results = [await synth.run_candidates(p if e == p.engine else p.model_copy(update=dict(gpt=None, sovits=None,
                                                                                            version=None)),
                                          e, p.n, ref, seed, on_item=on_item) for e in p.engines]
    return CompareResult(text=p.text, ref_id=ref["id"], ref_text=ref["text"], base_seed=seed,
                         elapsed_sec=round(time.perf_counter() - t, 2), results=results)


@router.post("/tts/candidates", tags=["合成"], response_model=CandidatesResult)
async def candidates(p: CandidatesParams):
    """同步版：同一句话按不同 seed 生成 n 条，whisper 转写算 CER、和参考算说话人相似度，按 score 排序。
    6 条约 20–30 秒，经网关调用建议用 /tts/candidates/jobs。"""
    ref = gw.refs.pick(p.character, p.ref_id, p.emotion)
    aux_ids, _ = synth.validate_aux_refs([p.engine], p.aux_ref_ids, ref["id"])
    task = Task("gen", [(p.engine, p.n)], required_caps=gw.gen_caps(aux_ids, p.fragment_interval), cloud_capable=False)
    token = synth.EXEC.set(gw.dispatch.executor(await gw.ready(task, p)))
    try:
        return await _candidates(p, ref=ref)
    finally:
        synth.EXEC.reset(token)


async def _attach_gen_cloud_inputs(task: Task, kind: str, p, ref_id: str, aux_ids: list):
    """Estimate upload_mb for cloud synthesis/compare jobs; record cloud_error if local input files are missing."""
    if library.selected() is None:
        return
    from ttsapi.compute import colab_jobs
    try:
        task.upload_mb = await asyncio.to_thread(
            colab_jobs.upload_mb, kind, [p], gw.catalog, gw.refs,
            character=p.character, ref_id=ref_id, aux_ref_ids=aux_ids,
        )
    except (OSError, gw.datasets.DatasetUnavailable) as e:
        task.cloud_error = f"要上传到云端的输入本机缺：{e}"


@router.post("/tts/candidates/jobs", tags=["合成"], response_model=Job)
async def candidates_job(p: CandidatesParams):
    """任务版：立即返回 job，结果在 job.candidates_result。每条候选打完分推一次进度（job.latest / job.completed）。"""
    ref = gw.refs.pick(p.character, p.ref_id, p.emotion)
    aux_ids, _ = synth.validate_aux_refs([p.engine], p.aux_ref_ids, ref["id"])

    async def fn(run):
        run.stage(f"生成 {p.n} 个候选")
        done = itertools.count(1)
        run.job.candidates_result = await _candidates(p, lambda item: run.item_done(item, next(done), p.n), ref=ref)

    task = Task("gen", [(p.engine, p.n)], required_caps=gw.gen_caps(aux_ids, p.fragment_interval))
    await _attach_gen_cloud_inputs(task, "candidates", p, ref["id"], aux_ids)
    chosen = await gw.dispatch.choose(task, p)
    gw.check_version(chosen, p)
    if chosen["type"] == "cloud":
        gw.dispatch.ensure_not_paused(chosen)
        job = jobs.start("candidates", p.character,
                         gw.on_cloud(chosen, "candidates", p, task, character=p.character, ref_id=ref["id"],
                                  aux_ref_ids=aux_ids))
        gw.dispatch.assign(job, chosen)
        return job
    return gw.start_on(chosen, "candidates", p.character, fn)


@router.post("/compare", tags=["合成"], response_model=CompareResult)
async def compare(p: CompareParams):
    """同步版：同一句话、同一参考、同一组 seed，各引擎各出 n 条候选。经网关调用建议用 /compare/jobs。"""
    ref = gw.refs.pick(p.character, p.ref_id, p.emotion)
    aux_ids, _ = synth.validate_aux_refs(p.engines, p.aux_ref_ids, ref["id"])
    task = Task("gen", [(e, p.n) for e in p.engines], required_caps=gw.gen_caps(aux_ids, p.fragment_interval),
                cloud_capable=False)
    token = synth.EXEC.set(gw.dispatch.executor(await gw.ready(task, p)))
    try:
        return await _compare(p, ref=ref)
    finally:
        synth.EXEC.reset(token)


@router.post("/compare/jobs", tags=["合成"], response_model=Job)
async def compare_job(p: CompareParams):
    """任务版：立即返回 job，结果在 job.compare_result。每条候选打完分推一次进度（job.latest / job.completed）。"""
    ref = gw.refs.pick(p.character, p.ref_id, p.emotion)
    aux_ids, _ = synth.validate_aux_refs(p.engines, p.aux_ref_ids, ref["id"])

    async def fn(run):
        run.stage(f"对比 {', '.join(p.engines)}")
        done, total = itertools.count(1), p.n * len(p.engines)
        run.job.compare_result = await _compare(p, lambda item: run.item_done(item, next(done), total), ref=ref)

    task = Task("gen", [(e, p.n) for e in p.engines], required_caps=gw.gen_caps(aux_ids, p.fragment_interval))
    await _attach_gen_cloud_inputs(task, "compare", p, ref["id"], aux_ids)
    chosen = await gw.dispatch.choose(task, p)
    gw.check_version(chosen, p)
    if chosen["type"] == "cloud":
        gw.dispatch.ensure_not_paused(chosen)
        job = jobs.start("compare", p.character,
                         gw.on_cloud(chosen, "compare", p, task, character=p.character, ref_id=ref["id"],
                                  aux_ref_ids=aux_ids))
        gw.dispatch.assign(job, chosen)
        return job
    return gw.start_on(chosen, "compare", p.character, fn)


