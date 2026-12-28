"""tts-api 对外服务：0.0.0.0:9880。本进程不碰 GPU，推理、打分、训练都在子进程里。

python -m ttsapi.gateway
"""
import asyncio
import io
import ipaddress
import itertools
import json
import logging
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional, Union

import httpx
import soundfile as sf
import uvicorn
from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from ttsapi import (blind, datasets, db, importer, jobs, library, pair, power, reviews, settings, storage, synth,
                    training, version, works, workers)
from ttsapi.catalog import _UNSET, Catalog, VersionUnavailable, delete_run_dirs, engine_infos, half, rank, versions
from ttsapi.compute import dispatch, enroll, registry, scheduler, speeds
from ttsapi.compute.scheduler import Task
from ttsapi.bench import bench_ref, run_bench
from ttsapi.compute.remote import Remote
from ttsapi.models import (AddLineRequest, AttachRequest, AudioFormat, AudioItem, AudioPage, AutoPatch, AutoSettings,
                           BenchList, BenchRequest, BlindCreate, BlindGenerateRequest, BlindList, BlindQuestion,
                           BlindResult, BlindTest, BlindVote, CandidatesParams, CharacterPrefs, CharacterPrefsPatch,
                           CharacterSynthParams, CloudAccount, CloudGpu, CloudInfo, CloudLoginCode, CloudLoginRequest,
                           CloudLoginStart, CloudLoginStatus, CloudSettings, CloudSettingsPatch, CloudUsageMonth,
                           SystemInfo, SystemVersions, CandidatesResult, CompareParams, CompareResult, ComputeDevice,
                           ComputeInvite, ComputeList, DatasetList, DatasetPreview, DefaultChange, DeletedCharacter,
                           DeletedWeight, DeviceAdd, DeviceHeartbeat, DevicePair, DevicePaired, DevicePatch,
                           InviteCommands, InviteCreate, InviteManual, InviteStatus, Engine, ErrorResponse, EvalRequest,
                           EvalSet, EvalSetList, EvalSetName, GenerateRequest, Health, Job, JobKind, JobList, JobStatus,
                           LibraryCounts, LibraryInfo, LibraryScan, LibrarySelect, MachineRef, ModelsResponse,
                           ModelVersion, Order, PickRequest, Plan, PlanRequest, Ref, RefList, RegenerateRequest, Review,
                           ReviewIn, ReviewStats, RunImportRequest, RunImportResult, StorageOverview, SweepPlan,
                           SweepRequest, SweepResult, SystemVersion, TagsBody, TrainEval, TrainRequest, TTSParams,
                           UpdateRequest, UpdateResult, WeightEntry, WeightList, WeightPatch, WeightSort, WeightSource,
                           Work, WorkCreate, WorkerNames, WorkList, WorkPatch)
from ttsapi.osutil import IS_WINDOWS
from ttsapi.refs import RefLibrary

log = logging.getLogger("tts-api")
# When invoked as `python -m ttsapi.gateway`, register __main__ under ttsapi.gateway
# before importing routes so `from ttsapi import gateway as gw` binds to this module instance.
if __name__ == "__main__":
    sys.modules["ttsapi.gateway"] = sys.modules[__name__]
# 路径里的 id 只允许这些字符，防止 ..%5C 之类的路径穿越
from ttsapi.routes._deps import AudioId, BlindId, ERRORS, OWNED, WorkId, owned
warmups = set()
ALLOWED = [ipaddress.ip_network(n) for n in settings.ALLOWED_NETS]

catalog = synth.catalog = Catalog()
refs = synth.refs = RefLibrary(catalog)  # 资料库在 lifespan 里打开后 reload


async def housekeeping():
    while True:
        synth.cleanup_audio(log)
        for w in workers.ALL:
            idle = time.time() - w.last_used
            if settings.IDLE_UNLOAD_MIN and w.running and not w.busy and idle > settings.IDLE_UNLOAD_MIN * 60:
                w.stop()
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app):
    synth.import_legacy_meta()
    if library.open_configured():
        refs.reload()
    # 上次退出时还在跑的训练：训练进程是独立的，重新接管；其他任务标记为中断
    for job, created in jobs.recover(training.resumable):
        log.info("resuming train job %s (%s)", job.id, job.train_result.run_name)
        spec = json.loads((settings.TRAIN_DIR / job.train_result.run_name / "runner_spec.json").read_text(
            encoding="utf-8"))
        jobs.resume(job, created, lambda run: training.resume_train_job(run, catalog, refs),
                    train_involves(job.target, spec["req"].get("ref_id")))
    # 数据集时长第一次要读几千个音频头，后台先算好
    if library.selected():
        threading.Thread(target=lambda: [datasets.rows(p) for p, _ in datasets.scan().values()], daemon=True).start()
    task = asyncio.create_task(housekeeping())
    global _stack
    async with AsyncExitStack() as stack:
        _stack = stack
        # 装了 colab CLI（python -m ttsapi.compute.colab.install）才有云端 GPU：账号池在主控上定期回收、刷新余额。
        # 没装时第一次「添加云端 GPU」（POST /cloud/accounts/login）先装
        if colab_installed():
            await start_pool()
        yield
        _stack = None
    task.cancel()
    for w in workers.ALL:
        w.stop()


_stack = None  # lifespan 的 AsyncExitStack：后装的账号池也挂在上面，服务退出时一起收尾
_pool_lock = asyncio.Lock()


def colab_installed() -> bool:
    from ttsapi.compute.colab.install import ready
    return ready(settings.COLAB_ROOT)


def make_pool():
    from ttsapi.compute.colab import ColabPool
    return ColabPool(settings.COLAB_ROOT)


def install_colab():
    """装 colab CLI 的环境（uv、Python 3.12，按锁文件），约 1 分钟。"""
    r = subprocess.run([sys.executable, "-m", "ttsapi.compute.colab.install", "--root", str(settings.COLAB_ROOT)],
                       cwd=settings.ROOT, capture_output=True, text=True)
    if r.returncode:
        raise HTTPException(500, f"装云端 GPU 组件失败：{(r.stderr or r.stdout).strip()[-500:]}")


async def start_pool():
    registry.pool = make_pool()
    await _stack.enter_async_context(registry.pool.lifespan())


async def ensure_pool():
    """账号池；没装 colab CLI 时先装（第一次添加云端 GPU 时）。"""
    async with _pool_lock:
        if registry.pool is None:
            if not colab_installed():
                await asyncio.to_thread(install_colab)
            await start_pool()
    return registry.pool


app = FastAPI(
    title="tts-api",
    description="GPT-SoVITS（v1–V5）的常驻 HTTP 接口：合成、候选打分、review、作品、训练、评测、盲听。"
                "角色、权重、评测、盲听和作品存于资料库（GET /library）。",
    version=version.VERSION,
    lifespan=lifespan,
)
api = APIRouter(responses=ERRORS)
# 另外绑上、只提供安装脚本和代码包的端口（settings.INSTALL_PORT，一般是 80）；绑不上时 None，安装命令带 core 端口
install_port = None
INSTALL_PATHS = ("/install", "/install/code.tar")
HOSTNAME = re.compile(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?")  # 安装脚本里认的主控名：DNS 名、IPv4（Host 头已经转成小写）


@app.middleware("http")
async def guard(request: Request, call_next):
    try:
        ip = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return JSONResponse(status_code=403, content=dict(detail="forbidden"))
    if not any(ip in net for net in ALLOWED):
        return JSONResponse(status_code=403, content=dict(detail="forbidden"))
    if install_port and request.scope["server"][1] == install_port and request.url.path not in INSTALL_PATHS:
        return JSONResponse(status_code=404, content=dict(detail="这个端口只提供 /install"))
    power.hold()  # 有请求在处理时阻止系统睡眠
    t = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        power.release()
    log.info("%s %s %s %s %.2fs", request.client.host, request.method, request.url.path,
             response.status_code, time.perf_counter() - t)
    return response




@app.exception_handler(KeyError)
async def not_found(request: Request, exc: KeyError):
    return JSONResponse(status_code=404, content=dict(detail=f"not found: {exc.args[0]}"))


@app.exception_handler(VersionUnavailable)
async def version_unavailable(request: Request, exc: VersionUnavailable):
    """给了 version，但这个角色已经没有版本里的权重了：409 version_unavailable，重新取 GET /characters/{id}/versions。"""
    return JSONResponse(status_code=409, content=dict(detail=str(exc), code="version_unavailable"))


@app.exception_handler(dispatch.PlanError)
async def plan_error(request: Request, exc: dispatch.PlanError):
    """提交任务时：云端花费超过提醒线（confirm_required）、指定的设备不能用（compute_unavailable）。plan 给弹窗用。"""
    return JSONResponse(status_code=exc.status, content=dict(detail=exc.detail, code=exc.code, plan=exc.plan))


@app.exception_handler(library.LibraryError)
async def library_error(request: Request, exc: library.LibraryError):
    """未选资料库、资料库由别的控制端管理（409）、选的文件夹不是资料库（400）：detail 是说明，code 给客户端分辨。"""
    return JSONResponse(status_code=exc.status, content=dict(detail=exc.detail, code=exc.code))


@app.exception_handler(synth.AudioElsewhere)
async def audio_elsewhere(request: Request, exc: synth.AudioElsewhere):
    """盲听的音频在出题的主控上、这台没有（资料库还没同步过来，或者是音频进资料库之前出的题）：
    404 {code: "audio_elsewhere", machine}，界面说「音频在 <machine> 上」。"""
    return JSONResponse(status_code=404, content=dict(detail=str(exc), code="audio_elsewhere", machine=exc.machine))


@app.exception_handler(synth.AuxRefsUnsupported)
async def aux_refs_unsupported(request: Request, exc: synth.AuxRefsUnsupported):
    """Reject non-empty aux_ref_ids on engines that do not support multi-reference blending."""
    return JSONResponse(status_code=422, content=dict(detail=str(exc)))


@app.exception_handler(synth.AuxRefUnavailable)
async def aux_ref_unavailable(request: Request, exc: synth.AuxRefUnavailable):
    """Reject aux_ref_ids whose metadata exists in the library but backing audio file is missing locally."""
    return JSONResponse(status_code=409, content=dict(detail=str(exc), code="aux_ref_unavailable"))



# ---------------------------------------------------------------- Domain routers

from ttsapi.routes import (  # noqa: E402
    compute_cloud_jobs as _compute_cloud_jobs,
    refs_synth as _refs_synth,
    reviews_works as _reviews_works,
    system_library as _system_library,
    train_weights_blind as _train_weights_blind,
)

for _r in (
    _system_library.router,
    _refs_synth.router,
    _reviews_works.router,
    _train_weights_blind.router,
    _compute_cloud_jobs.router,
):
    api.include_router(_r)

# Re-export route-domain helpers and handlers used directly by callers/tests (including monkeypatch targets).
MEDIA = _refs_synth.MEDIA
library_info = _system_library.library_info
delete_character = _system_library.delete_character
gen_caps = _refs_synth.gen_caps
audio_bytes = _refs_synth.audio_bytes
ready = _refs_synth.ready
check_version = _refs_synth.check_version
on_device = _refs_synth.on_device
start_on = _refs_synth.start_on
tts = _refs_synth.tts
candidates_job = _refs_synth.candidates_job
compare_job = _refs_synth.compare_job
generate_work = _reviews_works.generate_work
train = _train_weights_blind.train
train_sweep_plan = _train_weights_blind.train_sweep_plan
train_sweep = _train_weights_blind.train_sweep
on_cloud = _train_weights_blind.on_cloud
sweep_groups = _train_weights_blind.sweep_groups
train_involves = _train_weights_blind.train_involves
blind_start = _train_weights_blind.blind_start
blind_generate = _train_weights_blind.blind_generate
device_model = _compute_cloud_jobs.device_model
invite_status = _compute_cloud_jobs.invite_status
cloud_account = _compute_cloud_jobs.cloud_account
plan = _compute_cloud_jobs.plan

app.include_router(api)


class WebUI(StaticFiles):
    """Web 界面（单页应用）：/ui/ 下找不到的路径里不带扩展名的是前端的路由，回 index.html；找不到的资源文件照样 404。"""

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code != 404 or "." in path.rsplit("/", 1)[-1]:
                raise
            return await super().get_response("index.html", scope)


def mount_web(directory: Path) -> bool:
    """directory（web/ 构建出来的 dist）在就挂到 /ui/，不在不挂（GET /system/info 的 web_available 跟着）。"""
    if not directory.is_dir():
        return False
    app.mount("/ui", WebUI(directory=directory, html=True), name="ui")
    return True


mount_web(settings.WEB_DIR)


def listen(port: int):
    """绑好 HOST:port 的监听 socket（给 uvicorn 用）。SO_REUSEADDR 同 asyncio 自己绑时：只在 POSIX 上设（Windows 上它让第二个
    进程也能绑上同一个端口）。"""
    sock = socket.socket(socket.AF_INET6 if ":" in settings.HOST else socket.AF_INET)
    if os.name == "posix":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((settings.HOST, port))
    return sock


# SSE 连接不会自己结束，退出时最多等 3 秒
if settings.ROLE == "worker":
    from ttsapi.compute.worker_api import app as worker_app
server = uvicorn.Server(uvicorn.Config(worker_app if settings.ROLE == "worker" else app, host=settings.HOST,
                                       port=settings.PORT, log_level="warning", timeout_graceful_shutdown=3))
restarting = False


if __name__ == "__main__":
    for d in (settings.AUDIO_DIR, settings.LOG_DIR, settings.RUNTIME, settings.JOBS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # 每次调 worker 一行，太吵
    if IS_WINDOWS:  # 「关闭即杀」Job Object；Linux 上 worker 自己轮询 gateway 是否还在（osutil.exit_with_parent）
        from ttsapi.jobobject import kill_children_on_exit
        kill_children_on_exit()
    (settings.RUNTIME / "gateway.pid").write_text(str(os.getpid()))
    sockets = [listen(settings.PORT)]
    # 主控另外在 80 端口（INSTALL_PORT）只提供 /install，局域网设备的安装命令不用带端口；被占、没权限时不开，命令带 core 端口
    if settings.ROLE == "control" and settings.INSTALL_PORT:
        try:
            sockets.append(listen(settings.INSTALL_PORT))
            install_port = settings.INSTALL_PORT
        except OSError as e:
            log.info("install port %s not available (%s): install commands carry port %s", settings.INSTALL_PORT, e,
                     settings.PORT)
    server.run(sockets=sockets)
    raise SystemExit(version.RESTART_EXIT_CODE if restarting else 0)
