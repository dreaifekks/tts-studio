"""Works, blind test, job queue, and review stats schemas."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from ttsapi.schemas.common_gen import (
    AudioFormat,
    AudioItem,
    CandidatesResult,
    CompareResult,
    ComputeChoice,
    Engine,
    EvalSetName,
    GenParams,
    JobKind,
    JobStatus,
    SplitMethod,
    TextLang,
    VERSION_DESC,
    apply_version,
)
from ttsapi.schemas.train_weights import SweepResult, TrainEval, TrainResult


# ---------------------------------------------------------------- 作品

class WorkLineIn(GenParams):
    id: Optional[str] = Field(None, description="已有行的 id；PATCH 时带上 id 的行会保留候选和选择")
    character: str = "demo"
    text: str
    lang: str = "ja"
    pause_after: float = Field(0.5, ge=0, description="这一行后面停顿几秒")


class WorkLine(WorkLineIn):
    id: str
    candidates: list[AudioItem] = []
    picked: Optional[str] = Field(None, description="选中的候选 audio id")


class RenderTiming(BaseModel):
    line_id: str
    character: str
    text: str
    start: float
    end: float


class RenderResult(BaseModel):
    work_id: str
    rendered_at: str
    duration: float
    wav_url: str
    mp3_url: str
    srt_url: str
    lrc_url: str
    lines: list[RenderTiming]


class Work(BaseModel):
    id: str
    title: str
    created: str
    updated: str
    lines: list[WorkLine]
    render: Optional[RenderResult] = None


class WorkSummary(BaseModel):
    id: str
    title: str
    created: str
    updated: str
    n_lines: int
    n_picked: int
    rendered_at: Optional[str]


class WorkList(BaseModel):
    works: list[WorkSummary]


class WorkCreate(BaseModel):
    title: str
    lines: list[WorkLineIn] = []


class WorkPatch(BaseModel):
    title: Optional[str] = None
    lines: Optional[list[WorkLineIn]] = Field(None, description="整体替换行列表；带 id 的行保留候选和选择，不带 id 的是新行")


class GenerateRequest(ComputeChoice):
    line_ids: Optional[list[str]] = Field(None, description="只生成这几行；不填生成所有还没有候选的行")
    n: int = Field(3, ge=1, le=16, description="每行候选数")


class RegenerateRequest(ComputeChoice):
    n: int = Field(3, ge=1, le=16)


class PickRequest(BaseModel):
    audio_id: str


class AttachRequest(BaseModel):
    audio_id: str = Field(..., description="已有的生成音频（比如候选接口里挑中的那条）")
    pick: bool = Field(True, description="挂上去的同时选中它")


class AddLineRequest(BaseModel):
    line: Optional[WorkLineIn] = Field(None, description="新行的内容；不填时按 audio_id 那条音频的文本、角色、引擎和参数生成")
    audio_id: Optional[str] = Field(None, description="作为这一行的候选并直接选中的已有音频")
    position: Optional[int] = Field(None, ge=0, description="插到第几行（从 0 开始），不填追加到末尾")


class LineGenResult(BaseModel):
    line_id: str
    picked: str
    best_score: float
    candidates: list[str]


class GenerateResult(BaseModel):
    work_id: str
    lines: list[LineGenResult]


# ---------------------------------------------------------------- 盲听 A/B

BlindChoice = Literal["left", "right", "tie"]


class BlindSide(BaseModel):
    engine: Engine = "v2pro"
    gpt: Optional[str] = Field(None, description="GPT 权重文件名；不填用角色在这个引擎下的默认")
    sovits: Optional[str] = Field(None, description="SoVITS 权重文件名；不填用角色在这个引擎下的默认")
    version: Optional[str] = Field(None, description=VERSION_DESC)

    _version = model_validator(mode="after")(apply_version)


class BlindCombo(BaseModel):
    engine: str
    gpt: str
    sovits: str


class BlindCreate(ComputeChoice):
    character: str = Field(..., description="角色 slug；两边都用这个角色的参考音频")
    a: BlindSide = Field(..., description="组合 A")
    b: BlindSide = Field(..., description="组合 B（可以是不同引擎）")
    eval_set: EvalSetName = Field("hard", description="用哪个评测集的句子，见 GET /eval-sets")
    repeats: int = Field(1, ge=1, le=5, description="每句生成几次；每次是单独一道题（A、B 用同一个新 seed）")
    ref_id: Optional[str] = Field(None, description="参考音频；不填用角色的默认参考")
    title: Optional[str] = Field(None, max_length=100,
                                 description="显示名；不填自动生成「角色 · 评测集 · 创建时间」，不含模型信息")


class BlindGenerateRequest(ComputeChoice):
    """POST /blind/{id}/generate（补生成）的请求体，可以不带（自动选设备）。"""


class BlindQuestion(BaseModel):
    """一道题：同一句话的左右两段音频。不含任何模型信息。"""
    id: str = Field(..., description="题目 id，如 q03")
    index: int = Field(..., description="第几题（从 0 开始）")
    text: str
    tests: list[str] = Field(..., description="这句考什么（来自评测集）")
    ready: bool = Field(..., description="两段音频都生成好了才能听和投票")
    left_url: Optional[str] = Field(None, description="左边的音频，相对路径；可加 ?format=mp3")
    right_url: Optional[str] = None
    vote: Optional[BlindChoice] = Field(None, description="left / right / tie（差不多）；没投为 null")
    note: str = ""
    voted_at: Optional[str] = None


BlindStatus = Literal["generating", "ready", "failed"]


class BlindSummary(BaseModel):
    id: str
    title: str
    created: str
    character: str
    eval_set: EvalSetName
    repeats: int
    ref_id: str
    a: Optional[BlindCombo] = Field(..., description="组合 A；揭晓前（revealed=false）为 null，揭晓后是实际用的权重")
    b: Optional[BlindCombo] = Field(..., description="组合 B；揭晓前为 null")
    status: BlindStatus = Field(..., description="generating=生成任务排队或进行中；ready=全部生成完；"
                                                 "failed=生成任务失败、被取消或服务重启中断（已生成的题照样能投，"
                                                 "POST /blind/{id}/generate 补齐剩下的）")
    job_id: str = Field(..., description="最近一次生成任务，进度看 GET /jobs/{job_id}")
    n_questions: int
    n_ready: int
    n_voted: int
    revealed: bool = Field(..., description="全部投完或调用过 reveal 后为 true，之后可以 GET /blind/{id}/result")


class BlindTest(BlindSummary):
    questions: list[BlindQuestion]


class BlindList(BaseModel):
    total: int
    tests: list[BlindSummary]


class BlindVote(BaseModel):
    choice: BlindChoice = Field(..., description="left=左边好；right=右边好；tie=差不多")
    note: str = Field("", max_length=200, description="可选的短备注")


class BlindComboResult(BaseModel):
    label: Literal["A", "B"]
    combo: BlindCombo
    wins: int
    losses: int
    ties: int
    win_rate: Optional[float] = Field(None, description="(胜 + 0.5 × 平) / 已投题数；一题没投为 null")
    auto_score_mean: Optional[float] = Field(None, description="这一边全部音频的自动打分（同 /tts/candidates 的 score）均值，"
                                                               "用来和人耳结果对照")


class BlindRevealQuestion(BaseModel):
    id: str
    index: int
    text: str
    tests: list[str]
    vote: Optional[BlindChoice]
    note: str
    left: Optional[Literal["A", "B"]] = Field(None, description="左边是哪个组合；没生成好为 null")
    winner: Optional[Literal["A", "B", "tie"]] = Field(None, description="按投票换算；没投为 null")
    a_audio_url: Optional[str] = None
    b_audio_url: Optional[str] = None
    a_score: Optional[float] = Field(None, description="自动打分")
    b_score: Optional[float] = None


class BlindResult(BaseModel):
    id: str
    title: str
    character: str
    eval_set: EvalSetName
    n_questions: int
    n_voted: int
    revealed_at: str
    a: BlindComboResult
    b: BlindComboResult
    questions: list[BlindRevealQuestion]


# ---------------------------------------------------------------- 任务

class JobItemDone(BaseModel):
    audio_id: str
    audio_url: str
    score: Optional[float]
    seed: int
    line_id: Optional[str] = Field(None, description="作品生成时是哪一行")
    done: int = Field(..., description="这个任务里已完成的候选数")
    total: int


class JobCompute(BaseModel):
    device: str = Field(..., description="设备 id")
    name: str = Field(..., description="设备显示名，如 studio-host、gpu-worker、云端 L4")
    type: Literal["local", "lan", "cloud"]
    estimated_sec: Optional[int] = Field(None, description="提交时的预计耗时（秒）")
    units: Optional[float] = Field(None, description="云端：预计单元")
    reason_code: str = Field(..., description="为什么选它：见 Plan.reason_code；picked = 提交时手动指定")
    reason: str


class Job(BaseModel):
    id: str
    kind: JobKind
    target: str = Field(..., description="训练时是角色 slug，作品任务是 work id")
    status: JobStatus
    progress: float = Field(..., description="0–1")
    stage: str
    created: str
    started: Optional[str] = None
    finished: Optional[str] = None
    error: Optional[str] = None
    log_tail: list[str] = []
    train_result: Optional[TrainResult] = None
    generate_result: Optional[GenerateResult] = None
    render_result: Optional[RenderResult] = None
    candidates_result: Optional[CandidatesResult] = None
    compare_result: Optional[CompareResult] = None
    eval_result: Optional[TrainEval] = Field(None, description="手动评测任务（POST /weights/eval）的结果，combos 只有一项")
    latest: Optional[JobItemDone] = Field(None, description="候选、对比、作品生成任务：刚完成的那条候选")
    completed: list[JobItemDone] = Field([], description="这个任务里已完成的全部候选，按完成顺序")
    compute: Optional[JobCompute] = Field(None, description="派到了哪台设备（生成、评测、盲听出题、训练）")
    bench_result: Optional[dict] = Field(None, description="测速任务（POST /bench）的结果，格式同 GET /bench 的每一项")
    sweep_result: Optional[SweepResult] = Field(None, description="扫参任务（POST /train/sweep）每一组的状态和结果")


class JobList(BaseModel):
    jobs: list[Job]
    total: Optional[int] = Field(None, description="符合过滤条件的任务总数（分页前）")


# ---------------------------------------------------------------- review 统计

class StatsGroup(BaseModel):
    key: str
    n: int
    avg_rating: Optional[float] = Field(None, description="只算打了 1–5 分的")
    good_ratio: float = Field(..., description="good 或 ≥4 分的占比")
    bad_ratio: float = Field(..., description="bad 或 ≤2 分的占比")
    avg_score: Optional[float] = Field(None, description="自动打分（候选接口的 score）的平均")
    tag_ratios: dict[str, float] = Field(..., description="问题标签 -> 占比")


class StatsDimension(BaseModel):
    dimension: str
    groups: list[StatsGroup]


class ReviewStats(BaseModel):
    overall: StatsGroup
    dimensions: list[StatsDimension]
