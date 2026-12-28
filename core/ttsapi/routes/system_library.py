"""Health, system info/update/storage, library, models, character prefs, and worker routes."""
import asyncio
from datetime import datetime
from pathlib import Path
from typing import Literal, Union

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from ttsapi import blind, db, gateway as gw, jobs, library, pair, settings, storage, version, workers
from ttsapi.catalog import _UNSET, delete_run_dirs, engine_infos, versions
from ttsapi.compute import registry
from ttsapi.models import (CharacterPrefs, CharacterPrefsPatch, CharacterSynthParams, DeletedCharacter, Engine, Health,
                           LibraryCounts, LibraryInfo, LibraryScan, LibrarySelect, MachineRef, ModelsResponse,
                           ModelVersion, StorageOverview, SystemInfo, SystemVersion, SystemVersions, UpdateRequest,
                           UpdateResult, WorkerNames)
from ttsapi.routes._deps import ERRORS, OWNED

router = APIRouter(responses=ERRORS)

# ---------------------------------------------------------------- 基础

@router.get("/health", tags=["基础"], response_model=Health)
async def health():
    return Health(status="ok", time=datetime.now().isoformat(timespec="seconds"), training_job=workers.training_job,
                  workers={w.name: w.status() for w in workers.ALL}, version=version.VERSION, commit=version.COMMIT)


@router.get("/system/version", tags=["基础"], response_model=SystemVersion)
async def system_version():
    """正在运行的版本（服务启动时的代码）、短 sha，以及工作区是否有没提交的改动、当前分支。"""
    return await asyncio.to_thread(version.current)


@router.get("/system/versions", tags=["基础"], response_model=SystemVersions)
async def system_versions(refresh: bool = False):
    """Studio 和 core 的版本：current 是正在运行的版本，studio.latest 是 core 所在仓库 origin 上最新的 v*.*.* tag
    （git ls-remote，用机器上已有的 git 凭据）。结果缓存 10 分钟（查失败缓存 1 分钟），refresh=true 重新查。"""
    return await asyncio.to_thread(version.versions, refresh)


@router.get("/system/info", tags=["基础"], response_model=SystemInfo)
async def system_info():
    """本机在局域网里可访问的 Web 地址（mDNS 名 <主机名>.local + 实际端口 + /ui/），Studio 的「复制链接」用它。
    web_available：core 挂了 /ui/（启动时 TTSAPI_WEB_DIR，默认仓库的 web/dist，在）才是 true，false 时 Studio 隐藏「复制链接」。"""
    host = pair.mdns_host()
    return SystemInfo(web_url=f"http://{host}:{settings.PORT}/ui/", host=host, port=settings.PORT,
                      lan_reachable=settings.HOST not in ("127.0.0.1", "localhost", "::1"),
                      web_available=any(getattr(r, "path", None) == "/ui" for r in gw.app.routes),
                      machine=settings.MACHINE_NAME)


@router.get("/system/storage", tags=["基础"], response_model=StorageOverview)
async def system_storage(refresh: bool = False):
    """Disk capacity and storage breakdown for the active library and local TTS Studio directories.
    Results are cached in memory for 60 seconds; pass refresh=true to force a rescan."""
    return await asyncio.to_thread(storage.overview, refresh)


@router.post("/system/update", tags=["基础"], response_model=UpdateResult, status_code=202,
          responses={200: {"model": UpdateResult, "description": "正在运行的就是这个版本，不更新也不重启"}})
async def system_update(body: UpdateRequest, response: Response):
    """一键更新：git fetch --tags 后把 master 快进到 tag，返回 202，随后服务自己重启（推理 worker 一起换新代码，
    冷启动照常按需加载）。客户端轮询 /health，直到 version 等于返回的 to。
    有任务在跑或排队时 409（重启会中断它们），更新期间提交的新任务也是 409；tag 不存在 404；不在 master、工作区有改动、不能快进时 409，
    detail 带 git 的原文；正在运行的就是这个 tag 时返回 200，什么都不做。"""
    if jobs.closed:
        raise HTTPException(409, "已经在更新")
    if active := list(jobs.runs):
        raise HTTPException(409, f"有任务在跑或排队（{', '.join(active)}），重启会中断它们，结束后再更新")
    # 检查和关门之间没有 await：从这里起新任务一律 409，不会在 git 操作期间或重启前混进来
    jobs.closed = f"服务正在更新到 {body.tag}，几秒后重启，之后再提交"
    changed = False
    try:
        changed = await asyncio.to_thread(version.fast_forward, body.tag)
    finally:
        if not changed:
            jobs.closed = None
    result = UpdateResult(**{"from": version.VERSION, "to": body.tag[1:]})
    if not changed:
        response.status_code = 200
        return result
    gw.log.info("updated to %s (from %s), restarting", body.tag, version.VERSION)
    # 先把 202 发出去再退出：uvicorn 正常关闭（关 worker、lifespan 收尾），然后以 RESTART_EXIT_CODE 退出，
    # start.ps1 立刻拉起新代码
    gw.restarting = True
    asyncio.get_running_loop().call_later(0.5, setattr, gw.server, "should_exit", True)
    return result


# ---------------------------------------------------------------- 资料库

def library_info() -> LibraryInfo:
    lib, me = library.selected(), library.machine()
    this = MachineRef(machine_id=me["id"], name=me["name"])
    if lib is None:
        return LibraryInfo(selected=False, error=library.error(), this_machine=this)
    return LibraryInfo(selected=True, path=str(lib.root), kind=lib.kind, id=lib.info["id"],
                       owner=MachineRef(**lib.info["owner"]), owned=lib.owned, this_machine=this,
                       counts=LibraryCounts(**lib.counts()), conflicts=len(lib.conflicts),
                       conflict_files=lib.conflicts[:100], broken_files=lib.broken, scanned_at=lib.scanned_at,
                       scan=LibraryScan(**lib.last_scan))


@router.get("/library", tags=["资料库"], response_model=LibraryInfo)
async def get_library():
    """当前资料库：路径、类型（drive / local）、管理它的控制端和是不是本机、各类记录数、Drive 同步冲突副本数、上次扫描。
    没选资料库时 selected=false（其余用到资料库的接口返回 409，code=library_not_selected）。"""
    return gw.library_info()


@router.post("/library", tags=["资料库"], response_model=LibraryInfo)
async def select_library(body: LibrarySelect):
    """选资料库：文件夹里有资料库就打开（由别的控制端管理时 owned=false，只能读，POST /library/claim 改归属）；
    空文件夹或不存在的路径就在那里新建一个由本机管理的资料库；有别的文件、不是资料库时 400（code=not_a_library）。
    有任务在跑或排队时 409。选好的路径记在本机，服务重启后直接打开。"""
    if active := list(jobs.runs):
        raise HTTPException(409, f"有任务在跑或排队（{', '.join(active)}），结束后再换资料库")
    library.select(Path(body.path))
    storage.invalidate_cache()
    gw.refs.reload()
    return gw.library_info()


@router.post("/library/rescan", tags=["资料库"], response_model=LibraryInfo)
async def rescan_library():
    """重新扫描资料库（没变的文件按 mtime + size 跳过），刷新冲突副本计数，重建参考库。"""
    library.current().scan()
    storage.invalidate_cache()
    gw.refs.reload()
    return gw.library_info()


@router.post("/library/claim", tags=["资料库"], response_model=LibraryInfo)
async def claim_library():
    """把资料库改为由本机管理（另一台控制端之后再写会被挡住）。"""
    library.current().claim()
    storage.invalidate_cache()
    return gw.library_info()


@router.get("/models", tags=["基础"], response_model=ModelsResponse)
async def models(include_hidden: bool = Query(False, description="是否包含被隐藏的权重（当前默认的总是包含）")):
    """所有角色（内置 + 训练出来的）、每个引擎可用的权重、默认组合和默认参考；以及所有引擎的说明
    （能否零样本、能否训练、用哪套代码）。权重的完整信息和管理见 /weights。"""
    ents, evals = gw.catalog.entries(), gw.catalog.latest_evals()
    return ModelsResponse(
        characters=[gw.catalog.info(s, ref, ents, evals, include_hidden) for s in gw.catalog.slugs()
                    if (ref := gw.refs.default_or_none(s))],
        engines=engine_infos())


@router.get("/characters/{slug}/versions", tags=["基础"], response_model=list[ModelVersion])
async def character_versions(slug: str):
    """角色的模型版本（一对 GPT + SoVITS，Studio 里一个角色只选一个版本），新的在前：每次训练的最佳组合、
    历史导入权重、手动设置的默认组合；一个自己的权重都没有时是底模零样本。两半都是底模的版本（零样本、手动设的底模默认）只从不指定设备
    提交生成任务时能派出去的引擎里出（固定了设备时只看那一台，自动时看本机、局域网设备，不含云端；都没有时没有这种版本）。
    recommended 的那个是推荐项。生成等接口直接收 version（id），「更多设置」里手动选权重仍用 gpt / sovits。"""
    return [ModelVersion(**v) for v in versions(gw.catalog, slug, await registry.gen_engines())]


@router.get("/characters/{slug}/prefs", tags=["基础"], response_model=CharacterPrefs)
async def get_character_prefs(slug: str):
    """Read character-level synthesis preferences and default reference settings."""
    return gw.catalog.prefs(slug)


@router.patch("/characters/{slug}/prefs", dependencies=OWNED, tags=["基础"], response_model=CharacterPrefs)
async def patch_character_prefs(slug: str, body: CharacterPrefsPatch):
    """Update character-level synthesis preferences and/or default primary reference."""
    doc = gw.catalog.character(slug)
    fields = body.model_fields_set
    new_default_ref = _UNSET
    new_last_ref = _UNSET
    new_aux_refs = _UNSET
    new_synth_params = _UNSET
    try:
        if "default_ref" in fields:
            if body.default_ref in (None, ""):
                new_default_ref = None
            else:
                gw.refs.validate_for_character(slug, body.default_ref, require_primary=True)
                new_default_ref = body.default_ref
        if "last_ref_id" in fields:
            if body.last_ref_id in (None, ""):
                new_last_ref = None
            else:
                gw.refs.validate_for_character(slug, body.last_ref_id)
                new_last_ref = body.last_ref_id
        if "aux_ref_ids" in fields:
            if body.aux_ref_ids is None:
                new_aux_refs = []
            else:
                deduped, seen = [], set()
                for rid in body.aux_ref_ids:
                    if not rid:
                        continue
                    gw.refs.validate_for_character(slug, rid)
                    if rid not in seen:
                        seen.add(rid)
                        deduped.append(rid)
                new_aux_refs = deduped
    except ValueError as e:
        raise HTTPException(422, str(e)) from None

    if body.reset_synth_params or "synth_params" in fields:
        stored = ((doc.get("prefs") or {}).get("synth_params") or {})
        sp = {} if body.reset_synth_params else {
            k: v for k, v in stored.items() if k in CharacterSynthParams.model_fields and v is not None
        }
        if "synth_params" in fields:
            if body.synth_params is None:
                sp = {}
            else:
                for k in body.synth_params.model_fields_set:
                    v = getattr(body.synth_params, k)
                    if v is None:
                        sp.pop(k, None)
                    else:
                        sp[k] = v
        new_synth_params = sp

    if new_default_ref is not _UNSET and new_default_ref:
        gw.refs.register(new_default_ref)
    return gw.catalog.update_prefs(
        slug,
        default_ref=new_default_ref,
        synth_params=new_synth_params,
        last_ref_id=new_last_ref,
        aux_ref_ids=new_aux_refs,
    )


@router.delete("/characters/{slug}", dependencies=OWNED, tags=["基础"], response_model=DeletedCharacter)
async def delete_character(slug: str):
    """删除通过 /train 训练出的角色：资料库里的角色记录、权重、训练 run、参考、这个角色的盲听，本机的训练中间产物
    （training/），以及它生成过的、不在作品里的音频。训练任务记录、评测记录保留。内置角色返回 403；
    有用到这个角色（训练它、评测或盲听它的权重、用它的参考）的训练、评测、盲听生成任务在跑或排队时返回 409。"""
    # 先查任务：第一次训练还没结束的新角色还没登记，也要返回 409 而不是 404
    if busy := jobs.busy(("train", "sweep", "eval", "blind"), character=slug):
        raise HTTPException(409, f"有用到 {slug} 的训练、评测或盲听生成任务在进行（{', '.join(busy)}），结束后再删")
    if gw.catalog.character(slug)["source"] == "builtin":
        raise HTTPException(403, f"{slug} 是内置角色，不能删除")
    for doc in [d for d in library.current().docs("blind") if d["character"] == slug]:
        await blind.delete(doc["id"])
    runs = gw.catalog.remove(slug)
    delete_run_dirs(runs)
    gw.refs.reload()
    rows = db.query("SELECT id FROM audio WHERE character=? AND (work_id IS NULL OR keep=0)", slug)
    for r in rows:
        for f in settings.AUDIO_DIR.glob(r["id"] + ".*"):
            f.unlink()
        db.run("DELETE FROM reviews WHERE audio_id=?", r["id"])
        db.run("DELETE FROM audio WHERE id=?", r["id"])
    gw.log.info("deleted character %s: %d runs, %d audio", slug, len(runs), len(rows))
    return DeletedCharacter(slug=slug, runs=[r["run_name"] for r in runs], audio_deleted=len(rows))


@router.post("/workers/unload", tags=["基础"], response_model=WorkerNames)
async def unload_workers():
    """立刻关掉所有空闲 worker，释放显存（比如要打游戏时）。下次请求会自动重新加载。"""
    return WorkerNames(workers=workers.unload_idle())


@router.post("/workers/warmup", tags=["基础"], response_model=WorkerNames, status_code=202)
async def warmup(engines: list[Union[Engine, Literal["scorer"]]] = Query(["v2pro", "scorer"])):
    """后台预加载 worker，立即返回。加载要 20–40 秒，完成后 /health 里 running=true。"""
    if workers.training_job:
        raise HTTPException(503, f"GPU 正在训练（任务 {workers.training_job}）", headers={"Retry-After": "120"})
    targets = [workers.SCORER if e == "scorer" else workers.ENGINES[e] for e in engines]
    for w in targets:
        task = asyncio.create_task(w.ensure())
        gw.warmups.add(task)
        task.add_done_callback(gw.warmups.discard)
    return WorkerNames(workers=[w.name for w in targets])

