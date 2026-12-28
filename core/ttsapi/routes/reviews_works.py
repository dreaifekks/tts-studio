"""Audio playback, review, history, and multi-line work routes."""
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse, Response

from ttsapi import gateway as gw, jobs, library, reviews, settings, synth, works
from ttsapi.compute.scheduler import Task
from ttsapi.models import (AddLineRequest, AttachRequest, AudioFormat, AudioItem, AudioPage, GenerateRequest, Job,
                           Order, PickRequest, RegenerateRequest, Review, ReviewIn, ReviewStats, Work, WorkCreate,
                           WorkList, WorkPatch)
from ttsapi.routes._deps import AudioId, ERRORS, OWNED, WorkId

router = APIRouter(responses=ERRORS)

# ---------------------------------------------------------------- 音频、review、历史

@router.get("/audio/{audio_id}", tags=["音频和 review"], response_class=FileResponse,
         responses={200: {"content": {"audio/wav": {}, "audio/mpeg": {}, "audio/flac": {}}}})
async def get_audio(audio_id: str = AudioId, format: AudioFormat = "wav"):
    wav = synth.audio_file(audio_id)  # 本机生成的，或资料库里盲听、作品的副本（换了控制端时）
    if format == "wav":
        return FileResponse(wav, media_type="audio/wav")
    return Response(gw.audio_bytes(wav, format), media_type=gw.MEDIA[format])


@router.get("/audio/{audio_id}/mel.png", tags=["音频和 review"], response_class=FileResponse,
         responses={200: {"content": {"image/png": {}}}})
async def get_mel(audio_id: str = AudioId):
    png = settings.AUDIO_DIR / f"{audio_id}.png"
    if not png.is_file():
        raise KeyError(audio_id)
    return FileResponse(png, media_type="image/png")


@router.get("/audio/{audio_id}/meta", tags=["音频和 review"], response_model=AudioItem)
async def get_meta(audio_id: str):
    """生成时的参数、分数、debug 数据和 review。"""
    return synth.get_audio(audio_id)


@router.post("/audio/{audio_id}/review", tags=["音频和 review"], response_model=Review)
async def review_audio(audio_id: str, body: ReviewIn):
    """打分（1–5 或 good/bad）、问题标签、备注。同一条音频重复提交会覆盖。打过 review 的音频不会被自动清理。"""
    return reviews.upsert(audio_id, body)


@router.delete("/audio/{audio_id}/review", tags=["音频和 review"], status_code=204)
async def delete_review(audio_id: str):
    """删除这条音频的 review。音频如果不在作品里，之后会按 7 天规则被自动清理。"""
    reviews.delete(audio_id)


AudioSort = Literal["created", "score", "duration", "character", "engine", "rating", "reviewed_at"]


def _filters(character, engine, ref_id, gpt, sovits, work_id, q, temperature_min, temperature_max):
    return dict(character=character, engine=engine, ref_id=ref_id, gpt=gpt, sovits=sovits, work_id=work_id, q=q,
                temperature_min=temperature_min, temperature_max=temperature_max)


@router.get("/history", tags=["音频和 review"], response_model=AudioPage)
async def history(character: Optional[str] = None, engine: Optional[str] = None, ref_id: Optional[str] = None,
                  gpt: Optional[str] = None, sovits: Optional[str] = None, work_id: Optional[str] = None,
                  q: Optional[str] = Query(None, description="文本包含"), temperature_min: Optional[float] = None,
                  temperature_max: Optional[float] = None, reviewed: Optional[bool] = None,
                  limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                  sort: AudioSort = Query("created", description="reviewed_at 是 review 的更新时间"),
                  order: Order = "desc"):
    """所有生成过的音频（含 meta 和 review），默认新的在前。未 review 且不在作品里的音频 7 天后会被清理。"""
    return reviews.page(limit, offset, sort, order, reviewed=reviewed,
                        **_filters(character, engine, ref_id, gpt, sovits, work_id, q, temperature_min, temperature_max))


@router.get("/reviews", tags=["音频和 review"], response_model=AudioPage)
async def list_reviews(character: Optional[str] = None, engine: Optional[str] = None, ref_id: Optional[str] = None,
                       gpt: Optional[str] = None, sovits: Optional[str] = None, work_id: Optional[str] = None,
                       q: Optional[str] = None, temperature_min: Optional[float] = None,
                       temperature_max: Optional[float] = None, tag: Optional[str] = None,
                       verdict: Optional[Literal["good", "bad"]] = None, min_rating: Optional[int] = None,
                       limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                       sort: AudioSort = Query("created", description="created 是音频生成时间，reviewed_at 是 review 的更新时间"),
                       order: Order = "desc"):
    """打过 review 的音频，按角色、引擎、参考、权重、参数、标签过滤。"""
    return reviews.page(limit, offset, sort, order, reviewed=True, tag=tag, verdict=verdict, min_rating=min_rating,
                        **_filters(character, engine, ref_id, gpt, sovits, work_id, q, temperature_min, temperature_max))


@router.get("/reviews/stats", tags=["音频和 review"], response_model=ReviewStats)
async def review_stats(character: Optional[str] = None, engine: Optional[str] = None):
    """按引擎、角色、参考、权重组合、温度区间（0.2 一档）、top_k 汇总：平均分、好/坏占比、各问题标签占比、平均自动分。"""
    return reviews.stats(character=character, engine=engine)


# ---------------------------------------------------------------- 作品

@router.post("/works", dependencies=OWNED, tags=["作品"], response_model=Work)
async def create_work(body: WorkCreate):
    return works.create(body)


@router.get("/works", tags=["作品"], response_model=WorkList)
async def list_works(sort: Literal["created", "updated", "title", "n_lines"] = "created", order: Order = "desc"):
    return WorkList(works=works.list_works(sort, order))


@router.get("/works/{work_id}", tags=["作品"], response_model=Work)
async def get_work(work_id: str):
    """作品详情：每行的参数、全部候选（含分数和 review）、选中的候选、最近一次渲染结果。"""
    return works.to_model(works.load(work_id))


@router.patch("/works/{work_id}", dependencies=OWNED, tags=["作品"], response_model=Work)
async def patch_work(work_id: str, body: WorkPatch):
    """改标题，或整体替换行列表（增删改、调顺序）。带 id 的行保留候选和选择。"""
    return works.patch(work_id, body)


@router.delete("/works/{work_id}", dependencies=OWNED, tags=["作品"], status_code=204)
async def delete_work(work_id: str):
    works.delete(work_id)


@router.post("/works/{work_id}/generate", dependencies=OWNED, tags=["作品"], response_model=Job)
async def generate_work(work_id: str, body: GenerateRequest):
    """任务：每行出 n 个候选并自动选最高分。不指定 line_ids 时只生成还没有候选的行。结果在 job.generate_result。"""
    works.check_lines(work_id, body.line_ids)
    lines = works.targets(works.load(work_id), body.line_ids)
    if not lines:  # 每行都有候选了：不选设备，任务直接以空结果完成（generate_result.lines 为空）
        return jobs.start("work_generate", work_id, lambda run: works.generate_job(run, work_id, body))
    caps = check_work_lines_aux(lines)
    chosen = await gw.dispatch.choose(work_task(lines, body.n, caps), body)
    for line in lines:
        gw.check_version(chosen, line)
    return gw.start_on(chosen, "work_generate", work_id, lambda run: works.generate_job(run, work_id, body))


def check_work_lines_aux(lines: list) -> tuple[str, ...]:
    """Validate aux_ref_ids on target work lines before enqueueing and collect required LAN worker caps."""
    caps = []
    for line in lines:
        aux = line.get("aux_ref_ids") or []
        aux_ids = []
        if aux:
            main_ref = line.get("ref_id") or ("" if line.get("emotion") else gw.refs.default_or_none(line["character"]) or "")
            aux_ids, _ = synth.validate_aux_refs([line["engine"]], aux, main_ref)
        for c in gw.gen_caps(aux_ids, line.get("fragment_interval", 0.3)):
            if c not in caps:
                caps.append(c)
    return tuple(caps)


def work_task(lines: list, n: int, required_caps: tuple = ()) -> Task:
    per = {}
    for line in lines:
        per[line["engine"]] = per.get(line["engine"], 0) + n
    return Task("gen", list(per.items()), required_caps=required_caps, cloud_capable=False)


@router.post("/works/{work_id}/lines", dependencies=OWNED, tags=["作品"], response_model=Work)
async def add_work_line(work_id: str, body: AddLineRequest):
    """新增一行。带 audio_id 时，这条已有音频（比如「生成」页挑中的候选）直接成为这一行的候选并被选中；
    不填 line 时按这条音频的角色、文本、参考、引擎、权重和采样参数建行。"""
    return works.add_line(work_id, body)


@router.post("/works/{work_id}/lines/{line_id}/candidates", dependencies=OWNED, tags=["作品"], response_model=Work)
async def attach_candidate(work_id: str, line_id: str, body: AttachRequest):
    """把已有的生成音频挂到这一行上作为候选（默认同时选中）。挂上去的音频不会被自动清理。"""
    return works.attach(work_id, line_id, body.audio_id, body.pick)


@router.put("/works/{work_id}/lines/{line_id}/pick", dependencies=OWNED, tags=["作品"], response_model=Work)
async def pick_line(work_id: str, line_id: str, body: PickRequest):
    """手动换这一行选中的候选。"""
    return works.pick(work_id, line_id, body.audio_id)


@router.post("/works/{work_id}/lines/{line_id}/regenerate", dependencies=OWNED, tags=["作品"], response_model=Job)
async def regenerate_line(work_id: str, line_id: str, body: RegenerateRequest):
    """任务：给这一行再出 n 个候选（追加，旧候选保留），自动选新候选里的最高分。"""
    req = GenerateRequest(line_ids=[line_id], n=body.n)
    works.check_lines(work_id, req.line_ids)
    lines = works.targets(works.load(work_id), req.line_ids)
    caps = check_work_lines_aux(lines)
    chosen = await gw.dispatch.choose(work_task(lines, body.n, caps), body)
    for line in lines:
        gw.check_version(chosen, line)
    return gw.start_on(chosen, "work_generate", work_id, lambda run: works.generate_job(run, work_id, req))


@router.post("/works/{work_id}/render", dependencies=OWNED, tags=["作品"], response_model=Job)
async def render_work(work_id: str):
    """任务：按行后停顿把选中的候选拼成整轨，响度归一，输出 wav/mp3/srt/lrc。结果在 job.render_result。"""
    return jobs.start("work_render", work_id, works.render_task(work_id))


@router.get("/works/{work_id}/files/{name}", tags=["作品"], response_class=FileResponse,
         responses={200: {"content": {"audio/wav": {}, "audio/mpeg": {}, "text/plain": {}}}})
async def work_file(name: str, work_id: str = WorkId):
    """渲染产物（render_result 里的 URL 指向这里）。"""
    path = library.current().path(f"works/{work_id}/{name}")
    if Path(name).name != name or not path.is_file():
        raise KeyError(name)
    media = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".srt": "text/plain; charset=utf-8",
             ".lrc": "text/plain; charset=utf-8"}[path.suffix]
    return FileResponse(path, media_type=media, filename=name)


