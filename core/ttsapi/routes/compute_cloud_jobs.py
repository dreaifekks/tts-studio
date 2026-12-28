"""Compute devices, invites/pairing, /install, cloud accounts, planning, bench, and jobs routes."""
import asyncio
from datetime import datetime
from typing import Literal, Optional

import httpx
from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from ttsapi import gateway as gw, jobs, library, pair, settings, training
from ttsapi.bench import bench_ref
from ttsapi.catalog import VersionUnavailable
from ttsapi.compute import enroll, registry
from ttsapi.compute.remote import Remote
from ttsapi.compute.scheduler import Task
from ttsapi.models import (AutoPatch, AutoSettings, BenchList, BenchRequest, CloudAccount, CloudGpu, CloudInfo,
                           CloudLoginCode, CloudLoginRequest, CloudLoginStart, CloudLoginStatus, CloudSettings,
                           CloudSettingsPatch, CloudUsageMonth, ComputeDevice, ComputeInvite, ComputeList, DeviceAdd,
                           DeviceHeartbeat, DevicePair, DevicePaired, DevicePatch, ErrorResponse, InviteCommands,
                           InviteCreate, InviteManual, InviteStatus, Job, JobKind, JobList, JobStatus, Order, Plan,
                           PlanRequest)
from ttsapi.routes._deps import ERRORS, OWNED

router = APIRouter(responses=ERRORS)


# ---------------------------------------------------------------- 算力

def device_model(dev: dict) -> ComputeDevice:
    return ComputeDevice(**{k: v for k, v in dev.items() if k in ComputeDevice.model_fields and k != "speeds"},
                         speeds={k: dict(sec_per_item=v[0], source=v[1]) for k, v in dev["speeds"].items()})


@router.get("/compute", tags=["算力"], response_model=ComputeList)
async def list_compute():
    """设备列表：本机、局域网设备、云端 GPU（每种卡一项）。每项有状态、能跑的引擎、硬件、已加载的引擎，
    以及每个引擎（另有 scorer、train）的每句秒数和来源（已实测 / 参考值 / 未测）。局域网设备当场查一次状态（3 秒超时）。"""
    devices, auto = await registry.snapshot()
    return ComputeList(devices=[gw.device_model(d) for d in devices], auto=AutoSettings(**auto),
                       engines=settings.installed_engines(), month_used=round(registry.month_used(), 2))


@router.post("/compute/devices", tags=["算力"], response_model=ComputeDevice)
async def add_device(body: DeviceAdd):
    """手填连接地址和配对码加一台局域网设备（那台机器上直接运行 python -m ttsapi.gateway --role worker，没配对时终端里
    显示连接地址和配对码；「添加算力」里的手动填用 POST /compute/invites/{id}/manual）。core 用配对码换长期令牌，存在主控
    本地，界面看不到。name 不给时用它报的机器名；同一台（按它的本机 id）已经在列表里时更新那一项，不另加。
    连不上、配对码不对或过期时 400，不登记；换到令牌就登记，之后连不上只是显示离线。"""
    try:
        dev = await registry.add_device(body.address, body.pair_code, body.name, body.wake and body.wake.model_dump())
    except registry.PairError as e:
        raise HTTPException(400, str(e)) from None
    except (httpx.HTTPError, OSError) as e:  # 连不上：原因原样给界面
        raise HTTPException(400, f"连不上 {body.address}：{type(e).__name__}: {e}") from None
    return await _device(dev["id"])


@router.post("/compute/invites", tags=["算力"], response_model=ComputeInvite,
          responses={409: {"model": ErrorResponse, "description": "选了 Tailscale，主控没连 Tailscale（code=tailscale_unavailable）"}})
async def create_invite(body: InviteCreate):
    """「添加算力 → 局域网或远程电脑」：生成配对码（10 分钟有效、只核销一次）和一行安装命令，那台电脑跑完命令会自己连回来，
    轮询 GET /compute/invites/{id} 等它连上。再调一次就是「重新生成配对码」：没核销的旧码马上作废。
    命令里的主控名：局域网是 mDNS 名，Tailscale 是 MagicDNS 名（没有时 Tailscale IP）；主控在 80 端口提供 /install 时
    命令不带端口，80 绑不上时带 core 端口。URL 在单引号里。Windows 的命令还没做（null）。"""
    try:
        host = await asyncio.to_thread(enroll.host_for, body.network)
    except pair.TailscaleUnavailable as e:
        return JSONResponse(status_code=409, content=dict(detail=f"主控没连 Tailscale：{e}", code="tailscale_unavailable"))
    inv = enroll.create(body.network, host)
    port = "" if gw.install_port == 80 else f":{gw.install_port or settings.PORT}"
    return ComputeInvite(id=inv["id"], code=inv["code"], network=inv["network"], host=host,
                         expires_at=enroll.expires_at(inv), expires_in=enroll.expires_in(inv), commands=InviteCommands(
                             unix=f"curl -fsSL 'http://{host}{port}/install' | sh -s -- --pair {inv['code']}"))


async def invite_status(invite_id: str) -> InviteStatus:
    inv = enroll.get(invite_id)
    if inv is None:
        return InviteStatus(id=invite_id, state="expired", expires_in=0, redeemed=False)
    device = await _device(inv["device_id"]) if inv["state"] == "connected" else None
    return InviteStatus(id=inv["id"], state=inv["state"], expires_at=enroll.expires_at(inv),
                        expires_in=enroll.expires_in(inv), redeemed=inv["device_id"] is not None, device=device)


@router.get("/compute/invites/{invite_id}", tags=["算力"], response_model=InviteStatus)
async def get_invite(invite_id: str):
    """邀请的状态：waiting（等那台电脑装好、连回来；用配对码连回来后到它的服务起来、报第一次心跳之前也是 waiting）、
    connected（device 是连上的设备，可以改名）、expired（过了 10 分钟没核销、被重新生成作废、配对码输错太多次）。
    查不到（取消了、主控重启过）也是 200 expired，device 为 null。"""
    return await gw.invite_status(invite_id)


@router.delete("/compute/invites/{invite_id}", tags=["算力"], status_code=204)
async def cancel_invite(invite_id: str):
    """取消（关掉「添加算力」弹窗时）：配对码作废。重复调、查不到都是 204；已经连上的设备不受影响（不删设备）。"""
    enroll.cancel(invite_id)


@router.post("/compute/invites/{invite_id}/manual", tags=["算力"], response_model=InviteStatus,
          responses={409: {"model": ErrorResponse, "description": "邀请已经核销（自动连回或手动填先配上了）或正在手动配对（code=invite_used）、"
                                                                  "过期、查不到（code=invite_expired）"}})
async def invite_manual(invite_id: str, body: InviteManual):
    """「没有自动连上？手动填」：那台电脑连不上主控时终端里显示连接地址和同一个配对码，用户只填地址。主控拿这个邀请的配对码
    调那台的 POST /pair 换长期令牌，换到就存下、邀请 connected（之后连不上只是设备显示离线），返回值里有 device（名字是它报的
    机器名；同一台已经在列表里时更新那一项、不另加）。一个邀请只核销一次：自动连回和手动填谁先到算谁，后到的 409。
    POST /pair 连不上、那台不认配对码：400，邀请还能再用。"""
    try:
        inv = enroll.begin_manual(invite_id)
    except KeyError:
        return JSONResponse(status_code=409, content=dict(detail="配对码过期了：重新生成", code="invite_expired"))
    except enroll.Used:
        return JSONResponse(status_code=409, content=dict(detail="这个配对码已经用过了（那台电脑已经连上，或者正在手动配对）",
                                                          code="invite_used"))
    try:
        dev = await registry.add_device(body.address, inv["code"])
    except registry.PairError as e:
        raise HTTPException(400, str(e)) from None
    except (httpx.HTTPError, OSError) as e:
        raise HTTPException(400, f"连不上 {body.address}：{type(e).__name__}: {e}") from None
    finally:
        inv["busy"] = False
    inv.update(device_id=dev["id"], state="connected")
    return await gw.invite_status(invite_id)


@router.post("/devices/pair", tags=["算力（设备连回主控）"], response_model=DevicePaired)
async def device_pair(body: DevicePair):
    """局域网设备装好后自动连回主控（安装脚本里的 python -m ttsapi.pair join，Studio 不调）：核对配对码，登记设备，
    发长期令牌。之后主控派任务、设备报心跳都带这个令牌。同一台机器重装时更新原来那项，旧令牌用到新版本带新令牌报第一次
    心跳为止（重装失败、旧服务接着跑时照样能用；换回旧服务时它带旧令牌报心跳又换回来）。配对码不对、过期：403；这个邀请已经核销（用户先手动填配上了）或正在
    手动配对：409。"""
    try:
        inv = enroll.redeem(body.code)
    except enroll.Used:
        return JSONResponse(status_code=409, content=dict(detail="这个配对码已经用过了", code="invite_used"))
    if inv is None:
        raise HTTPException(403, "配对码不对或过期了：在 Studio 里重新生成")
    dev, token = registry.join(body.machine_id, body.address, body.machine, body.hardware.model_dump(), body.engines)
    inv.update(device_id=dev["id"], token=token)
    return DevicePaired(device_id=dev["id"], token=token, heartbeat_sec=30)


@router.post("/devices/{device_id}/heartbeat", tags=["算力（设备连回主控）"], status_code=204)
async def device_heartbeat(device_id: str, body: DeviceHeartbeat, authorization: str = Header("")):
    """设备每 30 秒报一次心跳（带配对时发的令牌）：记下时间（GET /compute 的 last_seen，超过 90 秒没来算离线），
    地址变了跟着改；带的是重装时发的新令牌时换上它（旧令牌留着，换回旧服务时用）；发这个令牌的邀请变成 connected。令牌不对 401；
    没有这台设备（被移除了）404。"""
    token = authorization.removeprefix("Bearer ")
    try:
        registry.heartbeat(device_id, token, body.address)
    except registry.BadToken:
        raise HTTPException(401, "令牌不对") from None
    enroll.connect(device_id, token)


@router.get("/install", tags=["算力（设备连回主控）"], response_class=Response,
         responses={200: {"content": {"text/x-shellscript": {}}}})
async def install_script(request: Request):
    """局域网设备的安装脚本（macOS / Linux，sh），写好了主控地址（请求里用的主机名 + core 端口）和取脚本的地址
    （同一个主机名 + 这次连的端口，代码包也从那里取）。主机名只认 DNS 名和 IPv4，别的（比如 Host 头里带了 shell 的字符）
    换成主控的 mDNS 名。主控另外绑上 80 端口时那里也提供（只有这个和 /install/code.tar）。用法见 POST /compute/invites
    的 commands.unix。"""
    raw_host = request.headers.get("host", "").strip().lower()
    candidate = raw_host.partition(":")[0] if raw_host.count(":") <= 1 else ""
    host = candidate if gw.HOSTNAME.fullmatch(candidate) else pair.mdns_host()
    port = request.scope["server"][1]
    return Response(enroll.script(f"http://{host}:{settings.PORT}", f"http://{host}" + ("" if port == 80 else f":{port}")),
                    media_type="text/x-shellscript; charset=utf-8")


@router.get("/install/code.tar", tags=["算力（设备连回主控）"], response_class=Response,
         responses={200: {"content": {"application/x-tar": {}}}})
async def install_code():
    """安装脚本取的代码：core（主控已提交的版本，带和主控同名的版本 tag）的 Git bundle、GPT-SoVITS 补丁及 install.env。
    80 端口上也提供（设备只连得上 80 时照样装好，等手动填）。"""
    return Response(await asyncio.to_thread(enroll.code_tar), media_type="application/x-tar")


async def _device(device_id: str) -> ComputeDevice:
    devices, _ = await registry.snapshot()
    dev = next((d for d in devices if d["id"] == device_id), None)
    if dev is None:
        raise KeyError(f"设备 {device_id}")
    return gw.device_model(dev)


@router.patch("/compute/devices/{device_id}", tags=["算力"], response_model=ComputeDevice)
async def patch_device(device_id: str, body: DevicePatch):
    """改名（局域网设备和本机；本机给空字符串回到机器名）、改地址、重新配对（pair_code）、设唤醒（局域网设备；
    wake 给 null 去掉唤醒），暂停使用 / 恢复（所有设备，包括本机和云端卡）。
    配了唤醒的设备离线时照样是候选，派任务前 core 先发唤醒包、等它上线（状态 waking），超时算离线。"""
    lan_only = body.address is not None or body.pair_code is not None or "wake" in body.model_fields_set
    if device_id.startswith("colab-") and (lan_only or body.name is not None):
        raise HTTPException(400, "云端卡只能暂停或恢复")
    if device_id == "local" and lan_only:
        raise HTTPException(400, "本机只能改名、暂停或恢复")
    await _device(device_id)
    fields = body.model_dump(exclude={"wake", "pair_code"})
    if "wake" in body.model_fields_set:
        fields["wake"] = body.wake and body.wake.model_dump()
    if body.pair_code is not None:
        address = body.address or registry.lan_device(device_id)["address"]
        try:
            fields["token"] = (await registry.pair(address, body.pair_code))["token"]
        except registry.PairError as e:
            raise HTTPException(400, str(e)) from None
        except (httpx.HTTPError, OSError) as e:
            raise HTTPException(400, f"连不上 {address}：{type(e).__name__}: {e}") from None
    registry.patch_device(device_id, **fields)
    return await _device(device_id)


@router.delete("/compute/devices/{device_id}", tags=["算力"], status_code=204)
async def delete_device(device_id: str):
    """移除一台局域网设备（它缓存的权重留在那台机器上，7 天没用自动删）。"""
    registry.remove_device(device_id)


# ---------------------------------------------------------------- 云端 GPU（账号池）

def cloud_account(a) -> CloudAccount:
    return CloudAccount(id=a.id, label=a.label, email=a.email, balance=a.balance,
                        month_used_estimate=round(a.recorded_month_used, 4), gpus=list(a.gpus), disabled=a.disabled,
                        error=a.error)


def _cloud_info(refresh: bool, activities: dict = None) -> CloudInfo:
    pool, data = registry.pool, registry.load()
    accounts = pool.accounts(refresh=refresh, include_disabled=True) if pool else []
    gpus = [CloudGpu(gpu=d["gpu"], label=registry.GPU_LABEL.get(d["gpu"], d["gpu"]), account_count=d["accounts"],
                     units_per_hour=d["rate"], hours_left=d["hours"] and round(d["hours"], 2),
                     available=not d.get("paused") and not d["status_reason"]
                     and d["status"] in ("idle", "busy", "training"),
                     reason="已暂停" if d.get("paused") or d["status"] == "paused" else d["status_reason"],
                     premium=d["premium"], speeds={k: dict(sec_per_item=v[0], source=v[1]) for k, v in d["speeds"].items()})
            for d in registry.cloud_states(data["paused"], data["cloud"], activities)]
    return CloudInfo(installed=pool is not None, accounts=[gw.cloud_account(a) for a in accounts], gpus=gpus,
                     total_balance=round(sum(a.balance or 0 for a in accounts if not a.disabled), 2),
                     month_used_estimate=round(pool.month_used() if pool else 0.0, 2),
                     usage_monthly=[CloudUsageMonth(**m) for m in (pool.usage_monthly() if pool else [])],
                     account_labels=pool.labels() if pool else {},
                     settings=CloudSettings(**data["cloud"]))


@router.get("/cloud", tags=["云端 GPU"], response_model=CloudInfo)
async def get_cloud(refresh: bool = False):
    """云端 GPU：账号（按账号视角：剩余、本月已用（估计）、能开的卡、是否停用）、卡（按 GPU 视角：速度、每小时单元、
    能开的账号数、按余额还能用几小时）、合计、每月用量（本机账本）、设置。refresh=true 时先查一遍每个账号的余额
    （打开设置页时用；每个账号约 1–2 秒），否则用缓存（超过 30 分钟的自动刷新）。"""
    activities = registry.cloud_activities()
    return await asyncio.to_thread(_cloud_info, refresh, activities)


@router.put("/cloud/settings", tags=["云端 GPU"], response_model=CloudSettings)
async def put_cloud_settings(body: CloudSettingsPatch):
    """开哪张卡（gpu_pref）、最长用多久（max_minutes，null = 自动）、做完先别关（keep_minutes）。只改给了的字段。
    gpu_pref 用在推荐（训练、云端更快时开这张卡）；max_minutes 是开卡时 VM 的时限，预计超过它的卡不可用；
    keep_minutes 是任务做完后 VM 留多久等同型号的下一个任务接手。"""
    fields = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k == "max_minutes"}
    return CloudSettings(**registry.set_cloud(**fields))


@router.post("/cloud/accounts/login", tags=["云端 GPU"], response_model=CloudLoginStart)
async def cloud_login(body: Optional[CloudLoginRequest] = None):
    """添加云端 GPU 账号（或重新登录已有账号）：后台起 colab CLI 的登录，返回授权链接。Studio 在浏览器里打开它，
    用户同意后 Google 的页面显示授权码，交给 POST /cloud/accounts/login/{login_id}；之后轮询
    GET /cloud/accounts/login/{login_id} 直到 done / failed。15 分钟没完成自动结束。
    没装云端 GPU 组件时先装（第一次约 1 分钟）。"""
    from ttsapi.compute.colab.cli import CliError
    pool = await gw.ensure_pool()
    try:
        login = await asyncio.to_thread(pool.begin_login, body.label if body else None)
    except CliError as e:
        raise HTTPException(500, str(e)) from None
    return CloudLoginStart(login_id=login.id, auth_url=login.auth_url, needs_code=True)


def _login_status(login) -> CloudLoginStatus:
    account = (
        gw.cloud_account(registry.pool.account(login.account, refresh=False))
        if login.state == "done" and not login.cleaned
        else None
    )
    return CloudLoginStatus(state=login.state, account=account, added=login.added, error=login.error)


@router.get("/cloud/accounts/login/{login_id}", tags=["云端 GPU"], response_model=CloudLoginStatus)
async def cloud_login_status(login_id: str):
    """登录进行到哪了：waiting（等授权码、正在核对）/ done（account 是加进池的账号，added 表示是否由这次登录新加）/ failed（error）。"""
    if registry.pool is None:
        raise KeyError(f"登录 {login_id}")
    return await asyncio.to_thread(_login_status, registry.pool.login_status(login_id))


@router.post("/cloud/accounts/login/{login_id}", tags=["云端 GPU"], response_model=CloudLoginStatus)
async def cloud_login_code(login_id: str, body: CloudLoginCode):
    """交授权码（needs_code=true 时）。之后照常轮询 GET。已经交过或登录已结束时 409。"""
    if registry.pool is None:
        raise KeyError(f"登录 {login_id}")
    try:
        registry.pool.submit_code(login_id, body.code)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    return _login_status(registry.pool.login_status(login_id))


@router.delete("/cloud/accounts/login/{login_id}", tags=["云端 GPU"], status_code=204)
async def cloud_login_cancel(login_id: str):
    """取消这次登录（204）：还没把账号加进池子时终止登录进程；已经加进池子且 added 为真时，按 DELETE /cloud/accounts/{id}
    的方式等试卡在账本里确认释放后删掉这个账号（最多等约 3 分钟，超时 409；删授权失败 502）；
    added 为假、已失败、已取消或查不到时什么都不删。"""
    if registry.pool is None:
        return
    from ttsapi.compute.colab.cli import CliError
    try:
        await asyncio.to_thread(registry.pool.cancel_login, login_id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    except CliError as e:
        raise HTTPException(502, f"删除授权失败，账号已停用、没有移除，可以再试一次：{e}") from None


@router.post("/cloud/accounts/{account_id}/refresh", tags=["云端 GPU"], response_model=CloudAccount)
async def cloud_refresh(account_id: str):
    """马上查一次这个账号的余额和能开的卡。"""
    if registry.pool is None:
        raise KeyError(f"账号 {account_id}")
    return gw.cloud_account(await asyncio.to_thread(registry.pool.account, account_id))


def _pool_call(fn, account_id):
    if registry.pool is None:
        raise KeyError(f"账号 {account_id}")
    registry.pool.account(account_id, refresh=False)  # 没有这个账号（或已移除）时 404
    fn(registry.pool, account_id)
    return registry.pool


@router.post("/cloud/accounts/{account_id}/disable", tags=["云端 GPU"], response_model=CloudAccount)
async def cloud_disable(account_id: str):
    """停用账号：不再参与调度，它做完先别关的 VM 马上释放；授权和账本保留，POST .../enable 恢复。"""
    pool = await asyncio.to_thread(_pool_call, lambda p, a: p.disable(a), account_id)
    return gw.cloud_account(await asyncio.to_thread(pool.account, account_id, refresh=False))


@router.post("/cloud/accounts/{account_id}/enable", tags=["云端 GPU"], response_model=CloudAccount)
async def cloud_enable(account_id: str):
    """重新启用停用的账号。"""
    pool = await asyncio.to_thread(_pool_call, lambda p, a: p.enable(a), account_id)
    return gw.cloud_account(await asyncio.to_thread(pool.account, account_id, refresh=False))


@router.delete("/cloud/accounts/{account_id}", tags=["云端 GPU"], status_code=204)
async def cloud_remove(account_id: str):
    """移除账号：删掉这个账号的配置目录和 core 为它存的授权（钥匙串条目），不再出现在列表里；账本保留
    （每月用量图里照算，名字见 GET /cloud 的 account_labels），重新登录这个账号就回来。
    default（本机 colab CLI 原有的登录）不删授权，只停用。它的 VM 还在跑任务时 409；删授权失败时 502（账号停用、没移除，可重试）。
    刚登录加进来、还在后台试开各种卡的账号（「添加云端 GPU」里「换一个」「取消」）：不再试下一张，等这次试卡在账本里确认释放（含回收器重试）后再删，
    整体最多等约 3 分钟。"""
    from ttsapi.compute.colab.cli import CliError
    try:
        await asyncio.to_thread(_pool_call, lambda p, a: p.remove(a), account_id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    except CliError as e:  # 删凭据失败（钥匙串拒绝等）：账号只是停用了，没标移除，可以再删一次
        raise HTTPException(502, f"删除授权失败，账号已停用、没有移除，可以再试一次：{e}") from None


@router.put("/compute/auto", tags=["算力"], response_model=AutoSettings)
async def set_auto(body: AutoPatch):
    """自动选择：在哪跑（auto 按推荐 / fixed 固定一台）、先问我的提醒线（一次超过 ask_over 单元、本月超过 ask_month
    单元，0 = 每次都问）。只改给了的字段。"""
    if body.mode == "fixed" and body.device is None:
        raise HTTPException(400, "固定一台要给 device")
    fields = body.model_dump(exclude_none=True)
    if body.mode == "auto":
        fields["device"] = None
    return AutoSettings(**registry.set_auto(**fields))


@router.post("/plan", tags=["算力"], response_model=Plan)
async def plan(body: PlanRequest):
    """「在哪跑」：给任务类型、引擎、句数（训练给训练句数），返回推荐的设备、理由代码，以及每台设备的预计耗时、
    单元、能不能用和原因。混合引擎（对比、盲听）给 engines 或 parts，按各引擎分别估时再累加。
    chosen 是 compute（没给时同推荐），confirm 不为空时提交前要先问（带 approved=true、
    approved_device=chosen、approved_units=那个候选的 units 提交）。"""
    if body.kind == "train":
        task = training.train_task(body, body.lines)
    else:
        caps = gw.gen_caps(body.aux_ref_ids, body.fragment_interval) if body.kind == "gen" else ()
        task = Task(body.kind, body.task_parts(), required_caps=caps, cloud_capable=body.cloud_capable)
        if body.kind in ("gen", "eval") and task.cloud_capable and library.selected() is not None and any(
            (body.character, body.version, body.gpt, body.sovits, body.ref_id, body.aux_ref_ids)
        ):
            from ttsapi.compute import colab_jobs
            try:
                task.upload_mb = await asyncio.to_thread(colab_jobs.plan_gen_upload_mb, body, gw.catalog, gw.refs)
            except VersionUnavailable as e:
                task.cloud_error = str(e)
            except (OSError, gw.datasets.DatasetUnavailable, KeyError, ValueError) as e:
                task.cloud_error = f"要上传到云端的输入本机缺：{e}"
    return await gw.dispatch.plan(task, body.compute)


@router.post("/bench", dependencies=OWNED, tags=["算力"], response_model=Job)
async def start_bench(body: BenchRequest):
    """任务（kind=bench）：在本机或一台局域网设备上测速（完整约 8–15 分钟，quick 约 2 分钟，engines 只测几个引擎）。
    固定 6 句 hard 日语、固定 seed、底模 + 资料库中首个可用的角色默认参考；CPU 试几档线程，MPS / CUDA 也试，挑最快的。
    结果写进资料库 compute/bench/<机器>/<时间>.json 和这台设备的实测速度，最佳设备和线程数写回那台机器、之后推理按它跑。
    结果在 job.bench_result。"""
    dev = None if body.device == "local" else registry.lan_device(body.device)
    ref = bench_ref(gw.refs)

    async def fn(run):
        if dev is None:
            result = await gw.run_bench(ref, body.engines, body.quick, lambda stage, f: run.stage(stage, f))
        else:
            run.stage(f"在 {dev['name']} 上测速", 0.0)
            result = await Remote(dev).bench(ref, body.engines, body.quick)
        library.current().put(f"compute/bench/{result['machine']}/{datetime.now():%Y-%m-%d-%H%M%S}.json", result)
        gw.speeds.set_bench(body.device, result)
        run.job.bench_result = result
    return jobs.start("bench", body.device, fn)


@router.get("/bench", tags=["算力"], response_model=BenchList)
async def list_bench(machine: Optional[str] = Query(None, description="只看这台机器的（机器名，GET /compute 的 machine）")):
    """资料库里的测速结果，新的在前。"""
    items = [dict(doc, path=rel) for rel, doc in library.current().items("bench").items()
             if machine is None or rel.split("/")[2] == machine]
    return BenchList(results=sorted(items, key=lambda d: d["at"], reverse=True))


# ---------------------------------------------------------------- 任务

@router.get("/jobs", tags=["任务"], response_model=JobList)
async def list_jobs(kind: Optional[JobKind] = Query(None, description="比如 kind=train 只看训练任务"),
                    status: Optional[JobStatus] = None, target: Optional[str] = Query(None, description="角色 slug 或作品 id"),
                    limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                    sort: Literal["created", "started", "finished", "kind", "status", "progress"] = "created",
                    order: Order = "desc"):
    """任务列表，默认新的在前。total 是过滤后的总数，用 offset 翻页。"""
    total, items = jobs.list_jobs(kind, status, target, limit, offset, sort, order)
    return JobList(jobs=items, total=total)


@router.get("/jobs/{job_id}", tags=["任务"], response_model=Job)
async def get_job(job_id: str):
    """状态、进度（0–1）、阶段、日志尾部、结果。建议每 1–2 秒轮询一次，或者用 /events。"""
    return jobs.get(job_id)


@router.post("/jobs/{job_id}/cancel", tags=["任务"], response_model=Job)
async def cancel_job(job_id: str):
    return await jobs.cancel(job_id)


@router.get("/jobs/{job_id}/events", tags=["任务"], response_class=StreamingResponse,
         responses={200: {"content": {"text/event-stream": {}}}})
async def job_events(job_id: str):
    """SSE：每次状态变化推一条 `event: job`，data 是 Job JSON；15 秒无变化推 `: keepalive`；任务结束后关闭连接。"""
    jobs.get(job_id)
    return StreamingResponse(jobs.events(job_id), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

