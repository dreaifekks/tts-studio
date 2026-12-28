"""Dataset, training, sweep, run import, weight library, eval set, and blind test routes."""
import asyncio
import time
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response

from ttsapi import blind, gateway as gw, importer, jobs, settings, training
from ttsapi.catalog import half, rank
from ttsapi.compute import registry, scheduler
from ttsapi.compute.scheduler import Task
from ttsapi.models import (AudioFormat, BlindCreate, BlindGenerateRequest, BlindList, BlindQuestion, BlindResult,
                           BlindTest, BlindVote, DatasetList, DatasetPreview, DefaultChange, DeletedWeight, Engine,
                           EvalRequest, EvalSet, EvalSetList, EvalSetName, Job, Order, RunImportRequest,
                           RunImportResult, SweepPlan, SweepRequest, SweepResult, TrainEval, TrainRequest, WeightEntry,
                           WeightList, WeightPatch, WeightSort, WeightSource)
from ttsapi.routes._deps import BlindId, ERRORS, OWNED

router = APIRouter(responses=ERRORS)

# ---------------------------------------------------------------- 训练

@router.get("/datasets", tags=["训练"], response_model=DatasetList)
async def list_datasets():
    """可用的训练数据（GPTSoVits\\datasets\\*\\characters\\*\\*.list），带句数和总时长。"""
    found = gw.datasets.scan()
    return DatasetList(datasets=await asyncio.to_thread(
        lambda: [gw.datasets.info(i, p, c) for i, (p, c) in found.items()]))


@router.post("/datasets/{dataset_id}/preview", tags=["训练"], response_model=DatasetPreview)
async def preview_dataset(dataset_id: str, min_sec: float = 1.0, max_sec: float = 12.0,
                          exclude_interjections: bool = True):
    """按时长和「纯语气词」过滤后还剩多少句、多少分钟。纯语气词：去掉标点后不超过 4 个字且全是
    あいうえおんっーはひふへほやゆよわ 及其小写/片假名，比如「ん？」「……ふう」「はぁ」。"""
    return await asyncio.to_thread(gw.datasets.preview, dataset_id, min_sec, max_sec, exclude_interjections)


@router.post("/train", dependencies=OWNED, tags=["训练"], response_model=Job)
async def train(req: TrainRequest):
    """任务：训练一个角色。训练期间所有推理 worker 卸载，推理接口返回 503；多个训练任务排队依次执行。
    结束后自动评测每个 checkpoint 组合，最好的组合成为这个角色的默认权重。
    训练在独立进程里跑：服务重启或崩溃不影响训练，服务起来后自动接管这个任务；只有 POST /jobs/{id}/cancel 会停掉训练。"""
    gw.datasets.get(req.dataset_id)  # 没登记 404；tar 还没同步到等本机用不了 409（code=dataset_unavailable）
    if req.ref_id and req.ref_id not in gw.refs.index and not req.ref_id.startswith(f"{req.slug}-"):
        raise KeyError(f"参考 {req.ref_id}")
    kept = (await asyncio.to_thread(gw.datasets.preview, req.dataset_id, req.min_sec, req.max_sec,
                                    req.exclude_interjections)).lines_kept
    lines = min(kept, req.max_lines or kept)
    task = training.train_task(req, lines)
    from ttsapi.compute import colab_jobs
    try:  # 云端的开机准备按上传量算
        task.upload_mb = await asyncio.to_thread(colab_jobs.upload_mb, "train", [req], gw.catalog, gw.refs)
    except OSError as e:  # 云端要带的输入本机缺（比如角色的 train.list 还没同步）：只是云端不能用，本机照样能训
        task.cloud_error = f"要上传到云端的输入本机缺：{e}"
    chosen = await gw.dispatch.choose(task, req)
    involves = gw.train_involves(req.slug, req.ref_id)
    if chosen["type"] == "cloud":
        gw.dispatch.ensure_not_paused(chosen)
        job = jobs.start("train", req.slug, gw.on_cloud(chosen, "train", req, task), involves)
        gw.dispatch.assign(job, chosen)
        return job
    return gw.start_on(chosen, "train", req.slug, lambda run: training.train_job(run, req, gw.catalog, gw.refs), involves)


def on_cloud(chosen: dict, kind: str, req, task: Task, **kw):
    """合成、对比、评测、训练派到云端 GPU：控制端准备输入、开 VM、取回结果（colab_jobs.run_colab）。
    开卡的预计时长和提交时的估算是同一个（chosen）。做完按实际耗时修正这张卡的速度。"""
    async def fn(run):
        from ttsapi.compute import colab_jobs
        t = time.time()
        cloud = registry.cloud_settings()
        await colab_jobs.run_colab(run, kind, req, gpu=chosen["gpu"], estimated_minutes=chosen["seconds"] / 60,
                                   approved=req.approved, pool=registry.pool,
                                   catalog=gw.catalog, refs=gw.refs, max_minutes=cloud["max_minutes"],
                                   keep_minutes=cloud["keep_minutes"], device_id=chosen["device"], **kw)
        if kind == "train" and task.lines:
            sec = training.train_seconds(run.job.train_result.run_name)
            gw.speeds.observe(chosen["device"], "train", sec / (task.lines * task.epochs))
        elif kind == "eval" and task.parts[0][1]:
            spent = time.time() - t - scheduler.PREP_CLOUD
            gw.speeds.observe(chosen["device"], req.engine, max(1.0, spent) / task.parts[0][1])
        elif kind == "candidates" and run.job.candidates_result:
            for item in run.job.candidates_result.candidates:
                if item.infer_sec > 0:
                    gw.speeds.observe(chosen["device"], item.engine, gw.speeds.per_hard(item.infer_sec, item.text))
        elif kind == "compare" and run.job.compare_result:
            for part in run.job.compare_result.results:
                for item in part.candidates:
                    if item.infer_sec > 0:
                        gw.speeds.observe(chosen["device"], item.engine, gw.speeds.per_hard(item.infer_sec, item.text))
    return fn


async def sweep_groups(req: SweepRequest):
    """扫参展开的组、要跑的组的估时任务（每组一个，云端按账号余额分段）。只对要跑的组查数据集和参考：
    已在资料库里的组（skipped）不用本机有它的数据集。"""
    from ttsapi.compute import colab_jobs, colab_sweep
    if bad := [e for e in req.engines if e not in settings.CLOUD_ENGINES]:
        raise HTTPException(422, f"云端不能训 {', '.join(bad)}（能训 {', '.join(settings.CLOUD_ENGINES)}）")
    groups = colab_sweep.groups(req, gw.catalog)
    pending = [x for x in groups if x[0].status == "pending"]
    for c in {g.character for g, _ in pending}:
        if c in req.ref_ids and req.ref_ids[c] not in gw.refs.index:
            raise KeyError(f"参考 {req.ref_ids[c]}")
    lines = {}
    for _, tr in pending:
        if tr.dataset_id not in lines:
            gw.datasets.get(tr.dataset_id)
            kept = (await asyncio.to_thread(gw.datasets.preview, tr.dataset_id, req.min_sec, req.max_sec,
                                            req.exclude_interjections)).lines_kept
            lines[tr.dataset_id] = min(kept, req.max_lines or kept)
    task = colab_sweep.task(pending, lines, req.samples)
    if pending:  # 每台 VM 都按整批的输入算上传
        task.upload_mb = await asyncio.to_thread(colab_jobs.upload_mb, "train", [tr for _, tr in pending], gw.catalog, gw.refs)
    return groups, task


def _sweep_running(pending: set):
    """pending：要跑的组的完整参数键（colab_sweep.key）。"""
    if running := [r.job.id for r in jobs.runs.values() if r.job.kind == "sweep" and r.sweep_keys & pending]:
        raise HTTPException(409, f"有扫参任务在跑同样的组（{', '.join(running)}），结束后再提交")


@router.post("/train/sweep/plan", tags=["训练"], response_model=SweepPlan)
async def train_sweep_plan(req: SweepRequest):
    """扫参的「在哪跑」：展开的组（资料库里已有同样参数的 run 的组是 skipped），要跑的组整批的推荐设备、预计耗时、单元、
    要不要先问（同 POST /plan）。云端按账号余额分几台 VM（vms），每台各算一次开机准备和花费；组都在资料库里时 plan 为 null
    （提交时不开 VM）。"""
    groups, task = await gw.sweep_groups(req)
    pending = any(g.status == "pending" for g, _ in groups)
    return SweepPlan(plan=await gw.dispatch.plan(task, req.compute) if pending else None, groups=[g for g, _ in groups])


@router.post("/train/sweep", dependencies=OWNED, tags=["训练"], response_model=Job)
async def train_sweep(req: SweepRequest):
    """任务（kind=sweep）：角色 × 引擎 × 训练参数（trains），在云端 VM 上依次训练、训后评测。每组训完就把训后评测
    前 keep 个组合的权重、评测、训练任务记录（<任务 id>-<组序号>）写进资料库，前 samples 个组合各生成几句样本放进
    runs/<run>/samples/。资料库里已有同样参数的 run 的组跳过（重复提交同一批只跑没完成的组）；VM 中途被回收时，
    已写进资料库的组不重跑，剩下的换一台 VM 接着跑。花费按分段计划（几台 VM）算，超过提醒线时 409 confirm_required。
    只在云端 GPU 上跑。每组的状态在 job.sweep_result。"""
    from ttsapi.compute import colab_sweep
    groups, task = await gw.sweep_groups(req)
    pending = {colab_sweep.key(tr) for g, tr in groups if g.status == "pending"}
    _sweep_running(pending)
    chosen = await gw.dispatch.choose(task, req) if pending else None  # 本机、局域网是 cloud_only
    # 等 choose 时别的请求可能已经登记了同样的组、或者有组写进了资料库：重查，查完到登记任务之间不再 await
    _sweep_running(pending)
    if {colab_sweep.key(tr) for g, tr in colab_sweep.groups(req, gw.catalog) if g.status == "pending"} != pending:
        raise HTTPException(409, "这一批里有组刚写进资料库，重新提交（会跳过这些组）")
    involves = set(req.characters) | {g.slug for g, _ in groups} | \
        {gw.refs.index[r]["character"] for r in req.ref_ids.values() if r in gw.refs.index}
    target = ",".join(req.characters)
    if not pending:  # 都在资料库里了：不开 VM，任务直接完成
        job = jobs.start("sweep", target, lambda run: asyncio.sleep(0))
    else:
        gw.dispatch.ensure_not_paused(chosen)
        cloud = registry.cloud_settings()
        job = jobs.start("sweep", target, lambda run: colab_sweep.run_sweep(
            run, groups, chosen, approved=req.approved, pool=registry.pool, catalog=gw.catalog, refs=gw.refs,
            keep=req.keep, samples=req.samples, into_builtin=req.into_builtin, max_minutes=cloud["max_minutes"],
            keep_minutes=cloud["keep_minutes"]), involves)
        jobs.runs[job.id].sweep_keys = pending
        gw.dispatch.assign(job, chosen)
    job.sweep_result = SweepResult(groups=[g for g, _ in groups])
    return job


def train_involves(slug: str, ref_id: Optional[str]) -> set:
    """训练任务占用的角色：训练的角色本身，加上 ref_id 指定的参考所属的角色（训后评测要读那条参考音频，
    那个角色在训练期间被删掉的话评测会失败）。ref_id 是这个角色自己训练列表里的句子（训完才建索引）时只有它自己。"""
    return {slug} | ({gw.refs.index[ref_id]["character"]} if ref_id in gw.refs.index else set())


@router.post("/runs/import", dependencies=OWNED, tags=["训练"], response_model=RunImportResult)
async def import_runs(body: RunImportRequest):
    """把别处（Colab 等）训练的结果写进资料库：训练 run、权重文件（带 sha256 核对）、训练的小文件、评测、新角色；
    训练任务记录进本机 tts.db。资料库里已有的 run 跳过，可以重复调用；本机已有、结果为空的原任务（Colab 作业写库失败后
    用结果 tar 重试）按任务 id 补上结果（filled）。规则见 ttsapi/importer.py。
    有训练、评测、盲听生成任务时返回 409。"""
    if busy := jobs.busy():
        raise HTTPException(409, f"有训练、评测或盲听生成任务在进行（{', '.join(busy)}），结束后再导入")
    if not Path(body.path).exists():
        raise HTTPException(404, f"{body.path} 不存在")
    return importer.import_runs(body.path, gw.catalog, gw.refs, body.runs, body.into_builtin)


@router.get("/train/{job_id}/eval", tags=["训练"], response_model=TrainEval)
async def train_eval(job_id: str):
    """训练后自动评测：每个 GPT×SoVITS 组合在评测集（这一轮起是 hard，之前是 mini）上的 CER、说话人相似度、score
    的中位数、均值、最差值和逐句结果。"""
    job = jobs.get(job_id)
    if job.train_result is None or job.train_result.eval is None:
        raise HTTPException(404, f"任务 {job_id} 没有评测结果（状态 {job.status}，阶段 {job.stage}）")
    return job.train_result.eval


# ---------------------------------------------------------------- 权重管理

def _weight(wid: str, eval_set: str = settings.EVAL_DEFAULT_SET) -> WeightEntry:
    for w in gw.catalog.weight_entries(eval_set):
        if w.id == wid:
            return w
    raise KeyError(f"权重 {wid}")


EvalSetQuery = Query(settings.EVAL_DEFAULT_SET, description="best_eval 和 sort=score 用哪个评测集的分数（不同集不混着比）")


@router.get("/weights", tags=["权重"], response_model=WeightList)
async def list_weights(character: Optional[str] = Query(None, description="只看属于这个角色的（底模不属于任何角色）"),
                       engine: Optional[Engine] = None, source: Optional[WeightSource] = None,
                       type: Optional[Literal["gpt", "sovits"]] = None,
                       hidden: Optional[bool] = Query(None, description="不填全部；true 只看隐藏的；false 只看没隐藏的"),
                       sort: WeightSort = Query("created_at", description="score 按 best_eval.score_median，没评测过的排最后"),
                       order: Order = "desc", eval_set: EvalSetName = EvalSetQuery):
    """权重级别的列表：底模、7 月的旧权重、训练出的权重，每个 GPT / SoVITS 文件一条。
    带来源、训练任务、数据集和过滤条件、评测分数、显示名、备注、是否默认、是否隐藏。
    evals 列出所有评测集的结果（每条带 eval_set）；best_eval 只在 eval_set 指定的集（默认 hard）里挑。"""
    items = [w for w in gw.catalog.weight_entries(eval_set)
             if (character is None or w.character == character) and (engine is None or w.engine == engine)
             and (source is None or w.source == source) and (type is None or w.type == type)
             and (hidden is None or w.hidden == hidden)]
    key = {"created_at": lambda w: w.created_at, "score": lambda w: w.best_eval and rank(w.best_eval),
           "epoch": lambda w: w.epoch, "engine": lambda w: w.engine, "character": lambda w: w.character,
           "size": lambda w: w.size_bytes, "name": lambda w: w.name, "type": lambda w: w.type,
           "source": lambda w: w.source}[sort]
    # 没有值的（没评测过、底模没有角色和 epoch）不管升序降序都排最后
    present = sorted((w for w in items if key(w) is not None), key=key, reverse=order == "desc")
    return WeightList(total=len(items), weights=present + [w for w in items if key(w) is None])


@router.get("/weights/{weight_id}", tags=["权重"], response_model=WeightEntry)
async def get_weight(weight_id: str, eval_set: EvalSetName = EvalSetQuery):
    return _weight(weight_id, eval_set)


@router.patch("/weights/{weight_id}", dependencies=OWNED, tags=["权重"], response_model=WeightEntry)
async def patch_weight(weight_id: str, body: WeightPatch):
    """改显示名、备注，隐藏或取消隐藏，设为（或取消）某个角色在这个引擎下默认的 GPT / SoVITS。所有来源都可以改。
    设默认只改这个权重对应的那一半：要换整个组合，对 GPT 和 SoVITS 各 PATCH 一次。"""
    x = gw.catalog.find(weight_id)
    # 先检查设默认的条件，出错时什么都不改
    if body.is_default is not None:
        char = body.character or x["character"]
        if char is None:
            raise HTTPException(400, "底模是所有角色共用的，设默认时要用 character 指定角色")
        if char not in gw.catalog.slugs():
            raise KeyError(f"角色 {char}")
        if x["character"] not in (None, char):
            raise HTTPException(400, f"这个权重属于 {x['character']}，不能设为 {char} 的默认")
    fields = {k: v for k, v in dict(display_name=body.display_name, note=body.note, hidden=body.hidden).items()
              if v is not None}
    if fields and x["meta"] is None:
        raise HTTPException(400, "底模不在资料库里，不能改显示名、备注、隐藏（设默认可以）")
    if "display_name" in fields:
        fields["display_name"] = fields["display_name"] or None
    if fields:
        gw.catalog.set_meta(weight_id, **fields)
    if body.is_default is not None:
        # 记下选的是底模还是训练出的权重（同名时分得开，推荐版本按它生成 id）
        if body.is_default:
            gw.catalog.set_default(x["engine"], char, x["kind"], half(x))
        elif gw.catalog.manual_default(x["engine"], char, x["kind"]) == half(x):
            gw.catalog.set_default(x["engine"], char, x["kind"], None)
    return _weight(weight_id)


@router.delete("/weights/{weight_id}", dependencies=OWNED, tags=["权重"], response_model=DeletedWeight)
async def delete_weight(weight_id: str):
    """删除一个训练出的权重文件（只允许 user 来源；7 月的旧权重和底模返回 403；有训练、评测或盲听生成任务在进行时返回 409）。
    如果它是某个角色的默认，这个角色自动换成剩下的权重里评测分最高的组合（没评测过就用最近一次训练的最后一个），
    在 new_defaults 里返回。"""
    w = _weight(weight_id)
    if not w.deletable:
        raise HTTPException(403, f"{weight_id} 是{'7 月训练的旧权重' if w.source == 'july' else '底模'}，不能删除")
    # 训练后评测、手动评测、盲听生成会按名字用权重，正在跑或排队时不删
    if busy := jobs.busy():
        raise HTTPException(409, f"有训练、评测或盲听生成任务在进行（{', '.join(busy)}），结束后再删")
    gw.catalog.delete_weight(gw.catalog.find(weight_id))
    gw.log.info("deleted weight %s (default for %s)", weight_id, w.default_for)
    return DeletedWeight(id=w.id, path=w.path, was_default_for=w.default_for, new_defaults=[
        DefaultChange(character=c, gpt=(d := gw.catalog.defaults(w.engine, c))[0], sovits=d[1]) for c in w.default_for])


@router.post("/weights/eval", dependencies=OWNED, tags=["权重"], response_model=Job)
async def eval_weights(body: EvalRequest):
    """任务：对任意一组 GPT + SoVITS 跑一次评测：评测集（eval_set，默认 hard，见 GET /eval-sets）每句各出
    candidates 个候选（seed 固定），统计 CER、说话人相似度和 score 的中位数、均值、最差值和逐句结果。结果在 job.eval_result，
    同时记进这两个权重的 evals（带 eval_set），参与「评测分最高」的默认选择。训练期间会排队等训练结束。
    给 version（和 character）时评测这个版本绑定的权重，同生成的 version：绑定的权重没有了 409 version_unavailable。"""
    # 按版本评测时，训练出的那一半都是 character 的（下面 involves 里有它），不按文件名找归属（同名的可能是别的角色的或底模）
    owners = set() if body.version else \
        {gw.catalog.owner(body.engine, body.gpt), gw.catalog.owner(body.engine, body.sovits)} - {None}
    char = body.character or gw.catalog.owner(body.engine, body.gpt) or gw.catalog.owner(body.engine, body.sovits)
    if char is None:
        raise HTTPException(400, "两个都是底模，要用 character 指定用哪个角色的参考")
    ref_id = body.ref_id or gw.refs.default_for(char)
    involves = owners | {char, gw.refs.index[ref_id]["character"]}
    per = body.candidates or settings.EVAL_CANDIDATES[body.eval_set]
    items = len(settings.EVAL_SETS[body.eval_set]["sentences"]) * per
    task = Task("eval", [(body.engine, items)])
    chosen = await gw.dispatch.choose(task, body)
    # 选完设备再核对权重名：不在本机跑时底模用那台的（本机没装也行）
    gw.catalog.resolve(body.engine, char, body.gpt, body.sovits, remote=chosen["type"] != "local", version=body.version)
    if chosen["type"] == "cloud":
        gw.dispatch.ensure_not_paused(chosen)
        job = jobs.start("eval", char, gw.on_cloud(chosen, "eval", body, task, character=char, ref_id=ref_id), involves)
        gw.dispatch.assign(job, chosen)
        return job
    return gw.start_on(chosen, "eval", char, lambda run: training.eval_job(run, body, char, ref_id, gw.catalog, gw.refs),
                    involves)


@router.get("/eval-sets", tags=["权重"], response_model=EvalSetList)
async def eval_sets():
    """评测集：每句的文本和考点。评测（POST /weights/eval、训练后自动评测）和盲听按 name 选；不同集的分数不能放在一起比。"""
    return EvalSetList(sets=[EvalSet(name=n, description=s["description"], default=n == settings.EVAL_DEFAULT_SET,
                                     candidates=settings.EVAL_CANDIDATES[n], sentences=s["sentences"])
                             for n, s in settings.EVAL_SETS.items()])


# ---------------------------------------------------------------- 盲听 A/B

@router.post("/blind", dependencies=OWNED, tags=["盲听"], response_model=BlindTest)
async def create_blind(body: BlindCreate):
    """创建一次盲听并开始生成（任务，kind=blind，进度看 GET /jobs/{job_id}）。评测集的每句、每次重复是一道题，
    A、B 各念一遍，左右顺序随机。训练期间生成任务排队。生成中途已经好的题就能听、能投。"""
    if body.character not in gw.catalog.slugs():
        raise KeyError(f"角色 {body.character}")
    jobs.check_open()  # 先查，免得更新期间建出一个没有生成任务的盲听
    n = len(settings.EVAL_SETS[body.eval_set]["sentences"]) * body.repeats
    chosen = await gw.dispatch.choose(Task("gen", [(body.a.engine, n), (body.b.engine, n)], cloud_capable=False), body)
    doc = blind.create(body, gw.catalog, gw.refs, remote=chosen["type"] != "local")
    gw.blind_start(doc, chosen)
    return blind.to_model(doc)


def blind_start(doc: dict, chosen: dict):
    gw.dispatch.ensure_not_paused(chosen)
    job = jobs.start("blind", doc["id"], gw.on_device(chosen, lambda run: blind.generate_job(run, doc["id"])),
                     blind.involves(doc, gw.catalog))
    gw.dispatch.assign(job, chosen)
    doc["job_id"] = job.id
    blind.save(doc)


@router.get("/blind", tags=["盲听"], response_model=BlindList)
async def list_blind(character: Optional[str] = None, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
    """盲听列表，新的在前。没揭晓的 a / b 为 null。"""
    total, items = blind.list_tests(character, limit, offset)
    return BlindList(total=total, tests=items)


@router.get("/blind/{test_id}", tags=["盲听"], response_model=BlindTest)
async def get_blind(test_id: str = BlindId):
    """盲听详情和题目。揭晓前 a / b 为 null；题目里只有左右两段音频的地址、投票和备注，没有模型信息。"""
    return blind.to_model(blind.load(test_id))


@router.get("/blind/{test_id}/questions/{qid}/{side}", tags=["盲听"], response_class=FileResponse,
         responses={200: {"content": {"audio/wav": {}, "audio/mpeg": {}, "audio/flac": {}}}})
async def blind_audio(side: Literal["left", "right"], qid: str, test_id: str = BlindId,
                      format: AudioFormat = "wav"):
    """一道题左边或右边的音频。"""
    wav = blind.audio_path(test_id, qid, side)
    if format == "wav":
        return FileResponse(wav, media_type="audio/wav")
    return Response(gw.audio_bytes(wav, format), media_type=gw.MEDIA[format])


@router.put("/blind/{test_id}/questions/{qid}/vote", dependencies=OWNED, tags=["盲听"], response_model=BlindQuestion)
async def blind_vote(qid: str, body: BlindVote, test_id: str = BlindId):
    """投票：left / right / tie（差不多），可带备注。重复提交即改票（揭晓后也能改，结果跟着变）。题目没生成好时 409。"""
    return blind.vote(test_id, qid, body.choice, body.note)


@router.post("/blind/{test_id}/reveal", dependencies=OWNED, tags=["盲听"], response_model=BlindResult)
async def blind_reveal(test_id: str = BlindId):
    """主动揭晓（没投完也可以），返回结果。全部投完时不用调，直接 GET /result。"""
    return blind.reveal(test_id)


@router.get("/blind/{test_id}/result", tags=["盲听"], response_model=BlindResult)
async def blind_result(test_id: str = BlindId):
    """揭晓后的结果：每个组合的胜 / 负 / 平、胜率，逐题揭晓左边是哪个组合、谁赢、两边的音频和自动打分。
    还没投完、也没调过 reveal 时 409。"""
    return blind.result(test_id)


@router.post("/blind/{test_id}/generate", dependencies=OWNED, tags=["盲听"], response_model=BlindTest)
async def blind_generate(test_id: str = BlindId, body: Optional[BlindGenerateRequest] = None):
    """补齐没生成好的题（生成任务失败、被取消或服务重启中断后用）。请求体可以不带（自动选设备）；compute、approved……同其他
    提交任务的接口：超过提醒线时 409 confirm_required 附 plan，确认后带 approved=true、approved_device、approved_units 再提交。
    已经在生成或全部生成好时 409；两边的版本绑定的权重没有了（删了、文件不在这台机器上）时 409 version_unavailable，不建任务。"""
    def check():
        doc = blind.load(test_id)
        if (status := blind.summary(doc).status) != "failed":
            raise HTTPException(409, f"盲听 {test_id} 不需要补生成（{status}）")
        return doc
    doc = check()
    left = sum(1 for q in doc["questions"] if not (q["audio"]["A"] and q["audio"]["B"]))
    chosen = await gw.dispatch.choose(Task("gen", [(c["engine"], left) for c in doc["combos"].values()],
                                        cloud_capable=False), body)
    # 选设备时让出过事件循环：重新读一遍再查状态，查、建任务、记 job_id 之间不再 await，两个并发请求只有一个能开始
    doc = check()
    for c in doc["combos"].values():
        gw.check_version(chosen, dict(c, character=doc["character"]))
    gw.blind_start(doc, chosen)
    return blind.to_model(doc)


@router.delete("/blind/{test_id}", dependencies=OWNED, tags=["盲听"], status_code=204)
async def delete_blind(test_id: str = BlindId):
    """删除盲听。生成任务还在跑就先取消。它的音频（不在作品里、没打 review 的）之后按 7 天规则清理。"""
    await blind.delete(test_id)

