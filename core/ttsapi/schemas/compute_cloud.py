"""Compute device, pairing/invite, planning, benchmark, and cloud account schemas."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from ttsapi.schemas.common_gen import Engine, EvalSetName
from ttsapi.schemas.train_weights import SweepTrain, TrainEpochs


# ---------------------------------------------------------------- 算力和调度

SpeedSource = Literal["measured", "reference", "untested"]
DeviceType = Literal["local", "lan", "cloud"]
DeviceStatus = Literal["idle", "busy", "training", "offline", "paused", "unavailable", "waking"]


class EngineSpeed(BaseModel):
    sec_per_item: Optional[float] = Field(None, description="每句秒数（hard 难句）；scorer 是每条打分秒数，train 是训练每句秒数")
    source: SpeedSource = Field(..., description="measured 已实测；reference 参考值；untested 未测")


class Hardware(BaseModel):
    cpu: Optional[str] = None
    cores: Optional[int] = None
    ram_gb: Optional[float] = None
    accel: Optional[str] = Field(None, description="cuda / mps / cpu")
    gpu: Optional[str] = None
    os: Optional[str] = None
    torch: Optional[str] = None


class ComputeDevice(BaseModel):
    id: str = Field(..., description="local（本机）、lan-xxxxxx（局域网设备）、colab-<卡型>（云端 GPU）")
    name: str
    type: DeviceType
    status: DeviceStatus = Field(..., description="idle 空闲；busy 忙；training 正在训练；offline 离线（配了唤醒的睡着时也是 "
                                                  "offline，wakeable=true）；paused 已暂停；waking 唤醒中；"
                                                  "unavailable 暂时不能用（云端：没有账号能开、没装组件，原因在 status_reason）")
    status_reason: Optional[str] = None
    activity: Optional[str] = Field(None, description="忙的时候在做什么：正在生成 / 正在评测 / 正在训练")
    address: Optional[str] = Field(None, description="局域网设备的地址（只在添加、编辑时显示）")
    machine: Optional[str] = Field(None, description="机器名（测速结果按它存）")
    hw: Optional[Hardware] = None
    engines: list[str] = Field(..., description="能跑的引擎（本机和局域网设备是装好的引擎）")
    loaded: list[str] = Field([], description="已经加载的引擎和 scorer（加载过的不用再等约 15 秒准备）")
    speeds: dict[str, EngineSpeed] = Field(..., description="引擎 -> 速度；另有 scorer、train")
    gpu: Optional[str] = Field(None, description="云端：卡型 T4 / L4 / A100 / G4 / H100")
    rate: Optional[float] = Field(None, description="云端：每小时单元")
    premium: bool = Field(False, description="云端：高费率卡，开之前总要确认")
    accounts: Optional[int] = Field(None, description="云端：能开这张卡的账号数")
    hours: Optional[float] = Field(None, description="云端：按账号池余额大约还能用几小时")
    wake: Optional["WakeConfig"] = Field(None, description="局域网设备：唤醒（Wake-on-LAN），没配是 null")
    wakeable: bool = Field(False, description="局域网设备：离线但配了唤醒、可以唤醒（派任务时 core 先唤醒它）；"
                                              "唤醒超时后一段时间内为 false")
    last_seen: Optional[str] = Field(None, description="局域网设备最近一次心跳的时间（用安装命令自动连回的设备每 30 秒报一次，"
                                                       "超过 90 秒没来算离线）；手动填地址配对的、本机、云端是 null")
    caps: list[str] = Field(default_factory=list, description="Reported worker capabilities (e.g. aux_refs, fragment_interval)")
    warm: int = Field(0, description="Number of warm idle cloud VMs kept ready for reuse")
    disk_free_bytes: Optional[int] = Field(None, description="Available disk space in bytes on this device")
    disk_total_bytes: Optional[int] = Field(None, description="Total disk capacity in bytes on this device")
    cache_bytes: Optional[int] = Field(None, description="Cached blob directory size in bytes (BLOB_DIR)")


class WakeConfig(BaseModel):
    mac: str = Field(..., pattern=r"^[0-9A-Fa-f]{2}([:-][0-9A-Fa-f]{2}){5}$", description="有线网卡的 MAC，如 aa:bb:cc:dd:ee:ff")
    broadcast: Optional[str] = Field(None, description="魔术包发到的广播地址，如 192.168.1.255；null = 255.255.255.255")


class AutoSettings(BaseModel):
    mode: Literal["auto", "fixed"] = Field("auto", description="auto 按推荐；fixed 固定一台（device）")
    device: Optional[str] = None
    ask_over: float = Field(2.0, ge=0, description="一次花费超过这么多单元先问；0 = 每次都问")
    ask_month: float = Field(500.0, ge=0, description="本月合计超过这么多单元先问；0 = 每次都问")


class AutoPatch(BaseModel):
    mode: Optional[Literal["auto", "fixed"]] = None
    device: Optional[str] = Field(None, description="mode=fixed 时固定的设备 id")
    ask_over: Optional[float] = Field(None, ge=0)
    ask_month: Optional[float] = Field(None, ge=0)


class ComputeList(BaseModel):
    devices: list[ComputeDevice]
    auto: AutoSettings
    engines: list[str] = Field(..., description="主控装好的引擎（设备 × 引擎表的行）")
    month_used: float = Field(..., description="账号池本月合计已用单元（本机账本记的）")


class DeviceAdd(BaseModel):
    name: Optional[str] = Field(None, description="别名；不给时用它报的机器名（同一台已经在列表里时保留原来的名字）")
    address: str = Field(..., description="worker 终端里显示的连接地址，如 http://gpu-worker.local:9880")
    pair_code: str = Field(..., description="worker 终端里显示的配对码 XXX-XXX（10 分钟有效、用一次作废；"
                                            "过期在那台机器上运行 python -m ttsapi.pair 重新生成）")
    wake: Optional[WakeConfig] = Field(None, description="唤醒（可选）")


class DevicePatch(BaseModel):
    name: Optional[str] = Field(None, description="改名。本机也可以改（空字符串回到机器名）")
    address: Optional[str] = None
    pair_code: Optional[str] = Field(None, description="重新配对（那台 worker 重装、换了令牌时）：用新配对码换令牌，"
                                                       "同时给 address 时按新地址配对")
    paused: Optional[bool] = Field(None, description="暂停使用（本机、局域网设备、云端卡都可以）")
    wake: Optional[WakeConfig] = Field(None, description="局域网设备的唤醒：给了就设，显式给 null 去掉，不给不动")


Network = Literal["lan", "tailscale"]


class InviteCreate(BaseModel):
    network: Network = Field("lan", description="lan 家里的局域网（命令里是主控的 mDNS 名）；tailscale 不在家里的电脑"
                                                "（MagicDNS 名，没有时 Tailscale IP）")


class InviteCommands(BaseModel):
    unix: str = Field(..., description="macOS / Linux 终端里跑的一行命令：curl -fsSL http://studio-host.local/install | sh -s -- --pair 7Q4-K9M"
                                       "（主控 80 端口绑不上时带 core 端口）")
    windows: Optional[str] = Field(None, description="Windows（还没做，null）")


class ComputeInvite(BaseModel):
    id: str
    code: str = Field(..., description="配对码 XXX-XXX：10 分钟有效、只核销一次（自动连回或手动填）；再生成一个时没核销的旧码马上作废")
    network: Network
    host: str = Field(..., description="命令里主控的名字")
    expires_at: str = Field(..., description="过期时间，带时区（ISO 8601 带 offset）")
    expires_in: int = Field(..., description="还剩几秒（向上取整）")
    commands: InviteCommands


class InviteStatus(BaseModel):
    id: str
    state: Literal["waiting", "connected", "expired"] = Field(..., description="waiting 等那台电脑装好、连回来（连回来后到它的服务"
                                                                               "起来、报第一次心跳前也是 waiting）；connected 连上了；"
                                                                               "expired 过期、被重新生成作废、配对码输错太多次、"
                                                                               "取消了或主控重启过（查不到的都是 expired）")
    expires_at: Optional[str] = Field(None, description="过期时间，带时区；查不到的邀请是 null")
    expires_in: int = Field(..., description="还剩几秒能用，向上取整：没核销、没过期时至少 1（手动配对进行中也是）；"
                                             "只有核销了、过期了是 0")
    redeemed: bool = Field(..., description="配对码已核销：那台电脑已经用它连回来，或者手动填配上了。"
                                            "waiting + redeemed 是在等它装好、服务起来报第一次心跳（「正在安装」），不会过期")
    device: Optional[ComputeDevice] = Field(None, description="connected 时连上的设备（名字是它报的机器名，可以 PATCH 改）")


class InviteManual(BaseModel):
    address: str = Field(..., description="那台电脑终端里显示的连接地址，如 http://gpu-worker.local:9880")


class DevicePair(BaseModel):
    """局域网设备连回主控（安装脚本里的 python -m ttsapi.pair join 发）。"""
    code: str = Field(..., description="配对码（POST /compute/invites 生成的）")
    address: str = Field(..., description="主控连这台用的地址：http://<这台连主控时走的那块网卡的 IPv4>:<端口>"
                                         "（主控是 Tailscale 地址时是这台的 Tailscale IP）")
    machine: str = Field(..., description="机器名（设备的默认名字）")
    machine_id: str = Field(..., description="设备上 core 的本机 id：同一台重装、重新配对时更新原来那一项，不另加")
    hardware: Hardware
    engines: list[str] = Field(..., description="装好的引擎")


class DevicePaired(BaseModel):
    device_id: str
    token: str = Field(..., description="长期令牌：主控调设备时带它，设备报心跳也带它（Authorization: Bearer）")
    heartbeat_sec: int = Field(..., description="多少秒报一次心跳")


class DeviceHeartbeat(BaseModel):
    address: str = Field(..., description="这台设备现在的地址（变了主控跟着改）")


TaskKind = Literal["gen", "eval", "train"]


class PlanPart(BaseModel):
    engine: Engine
    items: int = Field(..., ge=0, description="这个引擎的句数")


class PlanRequest(TrainEpochs):
    """训练（kind=train）时轮数和保存间隔同 POST /train，估时和提交时一样含轮数和训后逐组评测。
    引擎三选一：engine（单个引擎 × items）、engines（每个引擎各 items 句，可重复：盲听两边同引擎时给两次）、
    parts（每个引擎各自的句数）。多个引擎时按各引擎的速度分别算再累加。多引擎只用于生成类（kind=gen：生成、候选、
    对比、盲听出题）；评测、训练每次提交只有一个引擎，只收 engine（一起预览会少算几次开机准备）。"""
    kind: TaskKind = Field(..., description="gen：生成、候选、对比、作品、盲听出题；eval：评测；train：训练")
    engine: Optional[Engine] = None
    engines: Optional[list[Engine]] = Field(None, min_length=1, description="混合引擎（对比、盲听）：每个引擎各 items 句")
    parts: Optional[list[PlanPart]] = Field(None, min_length=1, description="混合引擎、各自句数不同时用")
    items: int = Field(1, ge=0, description="句数（生成：条数；评测：句数 × 每句候选数）")
    lines: int = Field(0, ge=0, description="训练：训练数据句数")
    compute: Optional[str] = Field(None, description="想用的设备；给了时 chosen 是它，confirm 按它算")
    character: Optional[str] = Field(None, description="Optional character slug for cloud upload size estimation")
    version: Optional[str] = Field(None, description="Optional model version id for cloud upload size estimation")
    gpt: Optional[str] = Field(None, description="Optional GPT weight filename for cloud upload size estimation")
    sovits: Optional[str] = Field(None, description="Optional SoVITS weight filename for cloud upload size estimation")
    ref_id: Optional[str] = Field(None, description="Optional primary reference ID for cloud upload size estimation")
    aux_ref_ids: list[str] = Field(default_factory=list, description="Optional auxiliary reference IDs to check LAN worker capability and cloud upload size")
    fragment_interval: Optional[float] = Field(None, ge=0.01, le=2.0, description="Optional fragment interval to check LAN worker capability")
    cloud_capable: bool = Field(True, description="Whether cloud GPUs are allowed for this preview (false for sync/works/blind)")

    @model_validator(mode="after")
    def _one_engine_form(self):
        if sum(x is not None for x in (self.engine, self.engines, self.parts)) != 1:
            raise ValueError("engine、engines、parts 给且只给一个")
        if self.kind != "gen" and self.engine is None:
            raise ValueError("多引擎估时只用于生成类（kind=gen）；评测、训练每次提交一个引擎，只收 engine")
        return self

    def task_parts(self) -> list:
        """[(引擎, 句数)]"""
        if self.parts is not None:
            return [(p.engine, p.items) for p in self.parts]
        return [(e, self.items) for e in (self.engines or [self.engine])]


class PlanCandidate(BaseModel):
    device: str
    name: str
    type: DeviceType
    gpu: Optional[str] = None
    seconds: Optional[int] = Field(None, description="预计耗时（排队 + 准备 + 句数 × 每句秒数）；算不出时 null（本机没测过、参考表也没有时照样可用）")
    units: Optional[float] = Field(None, description="云端：预计单元 max(0.25, 小时 × 每小时单元)")
    speed_source: Optional[SpeedSource] = Field(None, description="估时用的速度来源（几个里最差的；有一项没有速度时 untested）")
    available: bool
    reason_code: Optional[str] = Field(None, description="不能用的原因代码：offline、paused、training、unavailable、"
                                                         "kind_unsupported、cloud_only（扫参只在云端跑）、no_rate（云端卡没有报价）、"
                                                         "insufficient_balance（账号池合计余额不够这次的单元）、"
                                                         "cloud_inputs_missing（训练要上传到云端的输入本机缺）、engine_missing、"
                                                         "not_enough_memory、untested（局域网设备没测过也没有参考值；本机不挡）、"
                                                         "over_max_minutes（云端：预计超过设置里的「最长用多久」）")
    reason: Optional[str] = None
    idle: bool
    premium: bool = False
    wake: bool = Field(False, description="局域网设备睡着、配了唤醒：派任务前 core 先唤醒（任务阶段显示「唤醒 X 中」）；"
                                          "seconds 已含唤醒约 30 秒")
    vms: Optional[int] = Field(None, description="扫参在云端：按账号余额分几台 VM 跑（seconds、units 已含每台的开机准备）")
    prep_sec: Optional[int] = Field(None, description="云端：开始干活前准备环境的秒数（开卡、装环境、上传输入；接手做完先别关的 VM 时"
                                                      "只是清目录、核对环境；扫参是第一台的），已含在 seconds 里。"
                                                      "本机、局域网设备，和估不出时间的卡是 null")


class Plan(BaseModel):
    recommended: Optional[str] = Field(None, description="推荐的设备 id；没有能用的设备时 null")
    reason_code: str = Field(..., description="train_needs_gpu（规则 1）、local_fast_enough（2）、lan_faster（3）、"
                                              "cloud_halves（4）、fastest（5）、local_untested（本机估不出时间，照样用本机）、only_cloud、pinned（已固定）、"
                                              "no_device")
    reason: str
    chosen: Optional[str] = Field(None, description="请求里的 compute，没给时同 recommended")
    candidates: list[PlanCandidate]
    confirm: list[str] = Field(..., description="用 chosen 开始前要不要先问：over_task（一次超过 ask_over）、"
                                                "over_month（本月合计超过 ask_month）、premium_gpu；空 = 不用问")
    month_used: float
    ask_over: float
    ask_month: float


class BenchList(BaseModel):
    results: list[dict] = Field(..., description="资料库 compute/bench/ 里的测速结果，新的在前。每项："
                                                "machine、alias、at、bench_version、quick、hw、engines（引擎 -> device、threads、"
                                                "sec_per_item、rtf、load_sec、peak_gb、rough、tried[]）、scorer、path（资料库里的相对路径）")


class BenchRequest(BaseModel):
    device: str = Field("local", description="在哪台设备上测（local 或局域网设备 id）")
    engines: Optional[list[Engine]] = Field(None, description="只测这些引擎（「测这一个」）；不填测这台设备装好的全部")
    quick: bool = Field(False, description="快速测速：常用模型，约 2 分钟")


# ---------------------------------------------------------------- 云端 GPU（账号池）

GpuPref = Literal["auto", "T4", "L4", "A100", "G4"]


class CloudAccount(BaseModel):
    id: str = Field(..., description="账号 id（邮箱的 SHA-256；本机 colab CLI 原有的登录是 default）")
    label: str = Field(..., description="显示名，默认是邮箱")
    email: Optional[str] = Field(None, description="登录时核对出的邮箱；default 账号没有")
    balance: Optional[float] = Field(None, description="剩余单元；查不到时 null（原因在 error）")
    month_used_estimate: float = Field(..., description="本月已用（估计）：本机账本按自然月累计的，Colab 不提供本月累计")
    gpus: list[str] = Field(..., description="能开的卡（T4 / L4 / A100 / G4 / H100；开失败的卡暂缓 10 分钟时不在里面）")
    disabled: bool = Field(..., description="已停用：不参与调度，授权和账本保留；POST /cloud/accounts/{id}/enable 或重新登录恢复")
    error: Optional[str] = None


class CloudGpu(BaseModel):
    gpu: str = Field(..., description="T4 / L4 / A100 / G4 / H100（设备 id 是 colab-<gpu>）")
    label: str = Field(..., description="显示名：G4 是 RTX PRO 6000")
    account_count: int = Field(..., description="能开这张卡的账号数")
    units_per_hour: Optional[float] = Field(None, description="每小时单元；H100 没有报价是 null")
    hours_left: Optional[float] = Field(None, description="按这些账号的余额合计大约还能用几小时")
    available: bool
    reason: Optional[str] = Field(None, description="不能用的原因：没有可用账号、费率未测、没有装云端 GPU 组件、已暂停")
    premium: bool = Field(False, description="高费率卡，开之前总要确认")
    speeds: dict[str, EngineSpeed] = Field(..., description="引擎 -> 速度（同 GET /compute 里这张卡的 speeds）")


class CloudUsageMonth(BaseModel):
    month: str = Field(..., description="2026-11")
    by_account: dict[str, float] = Field(..., description="账号 id -> 这个月的单元（本机账本，估计值）")


class CloudSettings(BaseModel):
    gpu_pref: GpuPref = Field("auto", description="开哪张卡：auto 按推荐（训练、云端更快时用 L4）；给了卡型就用它代替 L4")
    max_minutes: Optional[int] = Field(None, ge=30, le=1440, description="最长用多久（分钟，一台 VM 的时限）；"
                                                                        "null = 自动（预计时间的 2 倍，30 分钟到 24 小时）。"
                                                                        "预计超过它的云端卡不可用（over_max_minutes）")
    keep_minutes: int = Field(0, ge=0, le=120, description="做完先别关：VM 留这么多分钟，同型号的下一个任务直接接手"
                                                           "（不用重新开卡、装环境），没人接手就关；0 = 做完马上关")


class CloudSettingsPatch(BaseModel):
    gpu_pref: Optional[GpuPref] = None
    max_minutes: Optional[int] = Field(None, ge=30, le=1440, description="显式给 null = 自动")
    keep_minutes: Optional[int] = Field(None, ge=0, le=120)


class CloudInfo(BaseModel):
    installed: bool = Field(..., description="本机装了云端 GPU 组件（colab CLI）；没装时 accounts 为空，"
                                             "第一次 POST /cloud/accounts/login 会先装")
    accounts: list[CloudAccount]
    gpus: list[CloudGpu]
    total_balance: float = Field(..., description="启用的账号的剩余合计（查不到的不算）")
    month_used_estimate: float = Field(..., description="本月已用合计（估计，含停用、移除了的账号），提醒线按它算")
    usage_monthly: list[CloudUsageMonth] = Field(..., description="每月用量图：按月、按账号（本机账本，估计值）")
    account_labels: dict[str, str] = Field(..., description="账本里所有账号（含移除了的）的显示名：账号 id -> 显示名，"
                                                            "每月用量图的图例用")
    settings: CloudSettings


class CloudLoginRequest(BaseModel):
    label: Optional[str] = Field(None, description="显示名；不给时用邮箱（重新登录已有账号时沿用原来的）")


class CloudLoginStart(BaseModel):
    login_id: str
    auth_url: str = Field(..., description="在浏览器里打开，同意后 Google 的页面会显示授权码")
    needs_code: bool = Field(..., description="true：把页面上的授权码 POST /cloud/accounts/login/{login_id} 交回来"
                                              "（colab CLI 0.8.0 只有这一种流程）")


class CloudLoginCode(BaseModel):
    code: str = Field(..., min_length=1)


class CloudLoginStatus(BaseModel):
    state: Literal["waiting", "done", "failed"] = Field(..., description="waiting：等授权码或正在核对；"
                                                                          "done：账号已加进池；failed：见 error")
    account: Optional[CloudAccount] = None
    added: bool = Field(False, description="这次登录是否把这个账号新加进池子（重新登录已有账号或未完成时为 false）")
    error: Optional[str] = None
