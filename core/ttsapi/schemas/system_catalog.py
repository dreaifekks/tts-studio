"""Health, system info/version/storage, library, character, and ref schemas."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ttsapi.schemas.common_gen import Engine, GenParams, LoraRank, SplitMethod, TextLang, WeightSource
from ttsapi.schemas.train_weights import ModelVersion


# ---------------------------------------------------------------- 服务状态、模型、参考

class WorkerStatus(BaseModel):
    running: bool
    pid: Optional[int]
    busy: int
    idle_sec: int


class Health(BaseModel):
    status: str
    time: str
    training_job: Optional[str] = Field(None, description="正在训练的任务 id；不为空时推理接口返回 503")
    workers: dict[str, WorkerStatus]
    version: str = Field(..., description="正在运行的代码版本：在 tag 上是 0.1.0；不在 tag 上是 0.1.0-dev+<短 sha>"
                                          "（基于最近的 tag，没有 tag 时是 0.0.0）")
    commit: str = Field(..., description="正在运行的代码的短 sha")


class SystemVersion(BaseModel):
    version: str = Field(..., description="同 /health 的 version（服务启动时的代码）")
    commit: str
    dirty: bool = Field(..., description="工作区里有没提交的改动（不算未跟踪文件）；为 true 时 /system/update 返回 409")
    branch: str


class UpdateRequest(BaseModel):
    tag: str = Field(..., pattern=r"^v\d+\.\d+\.\d+$", description="要更新到的版本 tag，如 v0.1.1")


class UpdateResult(BaseModel):
    from_: str = Field(..., alias="from", description="更新前的版本（同 /health 的 version）")
    to: str = Field(..., description="更新后的版本（不带 v）。服务重启后 /health 的 version 等于它")


class WeightFile(BaseModel):
    name: str
    source: WeightSource = Field(..., description="july=历史导入权重；user=通过 /train 训练；pretrained=底模")
    epoch: Optional[int] = None
    job_id: Optional[str] = None
    id: Optional[str] = Field(None, description="权重 id（引擎:文件名），GET/PATCH/DELETE /weights/{id} 用")
    display_name: Optional[str] = Field(None, description="用户起的显示名，没起就是 null")
    hidden: bool = Field(False, description="是否被隐藏；隐藏的权重默认不出现在 /models 里（当前默认的除外）")


class EngineWeights(BaseModel):
    gpt: list[WeightFile]
    sovits: list[WeightFile]
    default_gpt: str
    default_sovits: str


class CharacterSynthParams(BaseModel):
    """Per-character default synthesis parameter overrides."""
    model_config = ConfigDict(extra="forbid")

    speed: Optional[float] = Field(None, ge=0.5, le=2.0)
    fragment_interval: Optional[float] = Field(None, ge=0.01, le=2.0)
    top_k: Optional[int] = Field(None, ge=1, le=100)
    top_p: Optional[float] = Field(None, gt=0.0, le=1.0)
    temperature: Optional[float] = Field(None, gt=0.0, le=2.0)
    repetition_penalty: Optional[float] = Field(None, ge=1.0, le=2.5)
    text_split_method: Optional[SplitMethod] = None
    sample_steps: Optional[int] = Field(None, ge=1, le=128)
    text_lang: Optional[TextLang] = None


class CharacterPrefs(BaseModel):
    """Character-level synthesis preferences and default reference settings."""
    slug: str
    default_ref: Optional[str] = None
    synth_params: CharacterSynthParams = Field(default_factory=CharacterSynthParams)
    last_ref_id: Optional[str] = None
    aux_ref_ids: list[str] = Field(default_factory=list)


class CharacterPrefsPatch(BaseModel):
    """Partial update payload for PATCH /characters/{slug}/prefs."""
    default_ref: Optional[str] = Field(None, description="Explicit default reference ID; null or empty string restores automatic default")
    synth_params: Optional[CharacterSynthParams] = Field(None, description="Synthesis parameter overrides to merge; null clears overrides")
    reset_synth_params: bool = Field(False, description="Clear stored synth_params before applying synth_params if also given")
    last_ref_id: Optional[str] = Field(None, description="Last used primary reference ID for this character; null clears it")
    aux_ref_ids: Optional[list[str]] = Field(None, description="Last used auxiliary reference IDs for this character")


class CharacterInfo(BaseModel):
    slug: str
    source: Literal["builtin", "user"]
    dataset_id: Optional[str]
    default_ref: Optional[str] = None
    prefs: Optional[CharacterPrefs] = None
    engines: dict[str, EngineWeights] = Field(..., description="引擎 -> 可用权重（底模 + 历史导入权重 + 训练出的权重）和默认组合")


class TrainDefaults(BaseModel):
    """Recommended training hyperparameters for an engine."""
    sovits_epochs: int
    sovits_save_every: int
    sovits_batch: int
    gpt_epochs: int
    gpt_save_every: int
    gpt_batch: int
    lora: bool
    lora_rank: Optional[LoraRank] = None
    lora_ranks: list[int] = Field(default_factory=list)


class EngineInfo(BaseModel):
    id: str = Field(..., description="引擎 id，即 /tts 等接口的 engine 参数")
    version: str = Field(..., description="GPT-SoVITS 里的版本名")
    code: Literal["fork", "v5"] = Field(..., description="fork=固定上游提交加补丁；v5=GPT-SoVITS 上游 V5")
    code_path: str
    zero_shot: bool = Field(..., description="能否用底模 + 参考音频零样本推理")
    trainable: bool = Field(..., description="能否通过 /train 训练")
    train_method: str
    pretrained_gpt: str = Field(..., description="GPT 底模文件名")
    pretrained_sovits: str = Field(..., description="SoVITS 底模文件名")
    has_july_weights: bool = Field(..., description="是否有历史导入的内置角色权重（source=july，仅 v2pro）")
    supports_aux_refs: bool = Field(False, description="Whether this engine supports multi-reference aux_ref_ids blending")
    train_defaults: Optional[TrainDefaults] = Field(None, description="Recommended training defaults for trainable engines")


class ModelsResponse(BaseModel):
    characters: list[CharacterInfo]
    engines: list[EngineInfo] = Field([], description="所有引擎：能否零样本、能否训练、用哪套代码")


class DeletedCharacter(BaseModel):
    slug: str
    runs: list[str] = Field(..., description="删掉的训练 run（weights/<engine>/<run> 和 training/<run>）")
    audio_deleted: int = Field(..., description="删掉的、不在作品里的生成音频条数")


class Ref(BaseModel):
    id: str
    label: str = Field(..., description="显示名：角色的默认参考是「默认参考音频 · 3.2 秒」，其余是文本前几个字 + 时长"
                                        "（「夜になっても、お母… · 6.1 秒」），没有文本时「参考音频 · 1.0 秒」")
    audio_url: str = Field(..., description="参考原始音频，相对路径 /refs/<id>/audio，可加 ?format=mp3")
    character: str
    text: str
    lang: str
    duration: float
    tags: list[str]


class RefList(BaseModel):
    count: int
    refs: list[Ref]


class TagsBody(BaseModel):
    tags: list[str] = Field(..., description="情绪标签，自由字符串，整体替换")


class WorkerNames(BaseModel):
    workers: list[str]


# ---------------------------------------------------------------- 资料库

class MachineRef(BaseModel):
    machine_id: str
    name: str


class LibraryCounts(BaseModel):
    characters: int
    refs: int = Field(..., description="资料库里的参考（上传的、打过标签的、默认参考）；数据集派生的候选不算")
    datasets: int
    weights: int = Field(..., description="权重文件数（GPT 和 SoVITS 各算一个）")
    evals: int = Field(..., description="评测次数（一次评测任务一个文件）")
    blind: int
    works: int
    runs: int
    bench: int


class LibraryScan(BaseModel):
    files: int = Field(..., description="记录文件数")
    parsed: int = Field(..., description="这次重新读的（新增或改过的）")
    unchanged: int = Field(..., description="没变、直接用本地索引的")
    removed: int = Field(..., description="上次有、这次没了的")
    seconds: float


class LibraryInfo(BaseModel):
    selected: bool = Field(..., description="false：未选资料库，用 POST /library 选；error 里可能有原因（配置的路径打不开）")
    error: Optional[str] = None
    path: Optional[str] = None
    kind: Optional[Literal["drive", "local"]] = Field(None, description="drive：在 Google Drive 电脑版同步的文件夹里")
    id: Optional[str] = Field(None, description="资料库 id（library.json）")
    owner: Optional[MachineRef] = Field(None, description="管理这个资料库的控制端")
    owned: bool = Field(False, description="是不是本机管理；false 时只能读，写入 409（code=library_not_owned），"
                                           "POST /library/claim 改为本机管理")
    this_machine: MachineRef
    counts: Optional[LibraryCounts] = None
    conflicts: int = Field(0, description="Drive 同步冲突副本（「xxx (1).json」）的文件数，这些文件不当记录读")
    conflict_files: list[str] = Field([], description="冲突副本的相对路径（最多 100 个）")
    broken_files: list[str] = Field([], description="读不出 json 的记录文件（相对路径），不当记录读")
    scanned_at: Optional[str] = None
    scan: Optional[LibraryScan] = Field(None, description="上次扫描的统计")


class LibrarySelect(BaseModel):
    path: str = Field(..., description="控制端上的文件夹：已有资料库就打开；空文件夹或不存在就在那里新建（本机管理）")


# ---------------------------------------------------------------- 版本

class StudioVersion(BaseModel):
    current: str = Field(..., description="core 所在的 tts-studio 仓库现在的版本（同 /health 的 version）；"
                                          "Studio 自己的版本以 app 包里的为准")
    latest: Optional[str] = Field(None, description="仓库 origin 上最新的 v*.*.* tag（不带 v）；查不到时 null")
    notes_url: Optional[str] = Field(None, description="这个版本的 GitHub Release 页面")
    error: Optional[str] = Field(None, description="查最新版本失败的原因")


class CoreVersion(BaseModel):
    current: str = Field(..., description="同 /health 的 version")


class SystemVersions(BaseModel):
    studio: StudioVersion
    core: CoreVersion
    checked_at: str = Field(..., description="查 origin 的时间（结果缓存 10 分钟，?refresh=true 重新查）")


class SystemInfo(BaseModel):
    web_url: str = Field(..., description="本机在局域网里可访问的 Web 地址：http://<主机名>.local:<端口>/ui/（Studio 的「复制链接」用）")
    host: str = Field(..., description="本机的 mDNS 名（<主机名>.local）")
    port: int = Field(..., description="core 实际监听的端口")
    lan_reachable: bool = Field(..., description="core 监听在局域网地址上（TTSAPI_HOST 不是 127.0.0.1 / localhost）；"
                                                 "false 时别的设备打不开 web_url")
    web_available: bool = Field(..., description="core 实际挂了 /ui/（Web 界面）；false 时 web_url 打开是 404，"
                                                 "Studio 隐藏「复制链接」")
    machine: str = Field(..., description="机器名")


# ---------------------------------------------------------------- Storage overview

class DiskUsage(BaseModel):
    path: str = Field(..., description="Filesystem path queried for disk usage")
    total_bytes: int
    used_bytes: int
    free_bytes: int


class StorageCategory(BaseModel):
    key: str
    label: str
    bytes: int = Field(..., description="Logical size in bytes (sum of st_size)")
    local_bytes: int = Field(..., description="On-disk allocated size in bytes (POSIX st_blocks * 512; st_size on Windows)")
    files: int = Field(..., description="Number of regular files counted")


class LibraryStorage(BaseModel):
    selected: bool
    kind: Optional[Literal["drive", "local"]] = None
    path: Optional[str] = None
    total_bytes: int = 0
    local_bytes: int = 0
    categories: list[StorageCategory] = Field(default_factory=list)


class LocalStorage(BaseModel):
    machine: str
    total_bytes: int = 0
    categories: list[StorageCategory] = Field(default_factory=list)


class StorageOverview(BaseModel):
    measured_at: str = Field(..., description="ISO-8601 timestamp when storage usage was measured")
    disk: DiskUsage
    library: LibraryStorage
    local: LocalStorage

