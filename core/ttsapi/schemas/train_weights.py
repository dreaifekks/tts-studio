"""Dataset, training, evaluation, weight library, and sweep schemas."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ttsapi import settings
from ttsapi.schemas.common_gen import ComputeChoice, Engine, EvalSetName, LoraRank, WeightSource, parse_version


# ---------------------------------------------------------------- 数据集和训练

class DatasetInfo(BaseModel):
    id: str = Field(..., description="如 SAMPLE_DS.sp0001")
    name: str
    path: str
    character: Optional[str] = Field(None, description="对应的内置角色 slug")
    lines: int
    total_minutes: float


class DatasetList(BaseModel):
    datasets: list[DatasetInfo]


class DatasetPreview(BaseModel):
    id: str
    lines_total: int
    lines_kept: int
    minutes_kept: float
    excluded_short: int
    excluded_long: int
    excluded_interjection: int
    interjection_examples: list[str]


class TrainEpochs(BaseModel):
    """训练轮数和保存间隔：训练请求和 POST /plan（kind=train）共用，估时（训练量、训后评测的组合数）按它算。"""
    sovits_epochs: int = Field(8, ge=1)
    sovits_save_every: int = Field(4, ge=1)
    gpt_epochs: int = Field(15, ge=1)
    gpt_save_every: int = Field(5, ge=1)

    @model_validator(mode="after")
    def _saves_something(self):
        if self.sovits_epochs < self.sovits_save_every or self.gpt_epochs < self.gpt_save_every:
            raise ValueError("轮数不能小于保存间隔（否则训完没有导出的权重）")
        return self


class TrainRequest(ComputeChoice, TrainEpochs):
    slug: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]{1,40}$", description="角色 slug（英文小写、数字、连字符）")
    dataset_id: str
    min_sec: float = 1.0
    max_sec: float = 12.0
    exclude_interjections: bool = True
    max_lines: Optional[int] = Field(None, ge=10, description="过滤后最多用多少句（均匀抽取），不填用全部")
    engine: Engine = Field("v2pro", description="v1/v2/v2pro/v2proplus 全量微调 SoVITS；v3/v4/v5turbo/v5dev 训 SoVITS LoRA，"
                                                "显存占用大，sovits_batch 建议 2–4")
    sovits_batch: int = Field(8, ge=1)
    gpt_batch: int = Field(8, ge=1)
    lora_rank: Optional[LoraRank] = Field(None, description="LoRA rank for LoRA engines (16/32/64/128); defaults to 32")
    ref_id: Optional[str] = Field(None, description="训后自动评测用的参考音频 id（GET /refs）；不填用这个角色的默认参考。"
                                                    "新角色可以填它训练列表里的句子（id 为「slug-文件名」，训练完才建索引）")


class SentenceEval(BaseModel):
    index: int = Field(..., description="评测集里第几句（从 0 开始）")
    text: str
    n: int
    cer_median: float
    cer_max: float
    spk_sim_median: float
    spk_sim_min: float
    score_median: float
    score_min: float


class ComboEval(BaseModel):
    gpt: str
    sovits: str
    n: int
    cer_median: float = Field(..., description="日语用读音 CER（cer_kana）")
    spk_sim_median: float
    score_median: float
    cer_mean: Optional[float] = Field(None, description="均值；这一轮之前的评测记录没有")
    cer_max: Optional[float] = Field(None, description="最差的一条（CER 最大）")
    spk_sim_mean: Optional[float] = None
    spk_sim_min: Optional[float] = Field(None, description="最差的一条（相似度最小）")
    score_mean: Optional[float] = None
    score_min: Optional[float] = None
    per_sentence: Optional[list[SentenceEval]] = Field(None, description="逐句统计（只在评测任务的结果里有，/weights 里没有）")


class ModelVersion(BaseModel):
    id: str = Field(..., description="版本 id，生成、候选、对比、作品、盲听等接口的 version 参数用它。格式「引擎/GPT/SoVITS」，"
                                     "底模那一半写 pretrained；当作不透明字符串用，文件名看 gpt、sovits")
    label: str = Field(..., description="显示名：「11 月训练」（同月多个加序号，不是今年的带年份）、「我设的默认」、「底模（零样本）」")
    engine: str
    gpt: str = Field(..., description="GPT 权重文件名")
    sovits: str = Field(..., description="SoVITS 权重文件名")
    score: Optional[float] = Field(None, description="评测分（score 中位数，先看默认评测集）；没评测过 null")
    score_set: Optional[EvalSetName] = Field(None, description="score 是哪个评测集上的（不同集的分数不能放在一起比）")
    recommended: bool = Field(..., description="推荐的那个（只有一个）：手动设了默认的；没设时在这个角色有成绩的最优先的"
                                               "评测集里排名最高的；都没评测过时最新的。没有版本时列表为空")
    source_run: Optional[str] = Field(None, description="来自哪次训练（run 名）；历史导入权重和底模为 null")
    created: str = Field(..., description="训练时间（label 按它）：run 名里的启动时间（没有时 run 的 created）；历史导入权重保留原训练月份；"
                                          "我设的默认跟它 GPT 的 run；底模零样本是角色登记的时间。不是进资料库的时间")


class ComboScore(ComboEval):
    eval_set: EvalSetName = Field(..., description="用的评测集；不同集的分数不能放在一起比")
    character: str = Field(..., description="评测时用的角色（决定默认参考）")
    ref_id: str
    job_id: str = Field(..., description="做这次评测的任务（train 或 eval）")
    evaluated_at: str


class TrainFilter(BaseModel):
    min_sec: float
    max_sec: float
    exclude_interjections: bool
    max_lines: Optional[int] = None


WeightSort = Literal["created_at", "score", "epoch", "engine", "character", "size", "name", "type", "source"]


class WeightEntry(BaseModel):
    id: str = Field(..., description="引擎:文件名，例如 v2pro:alice-e15.ckpt")
    name: str = Field(..., description="文件名，/tts 等接口的 gpt / sovits 参数用它")
    engine: str
    type: Literal["gpt", "sovits"]
    character: Optional[str] = Field(None, description="属于哪个角色；底模为 null（所有角色共用）")
    source: WeightSource
    epoch: Optional[int] = None
    step: Optional[int] = Field(None, description="SoVITS 文件名里的训练步数；GPT 没有")
    job_id: Optional[str] = Field(None, description="训练任务 id（只有 user 来源有）")
    run_name: Optional[str] = None
    dataset_id: Optional[str] = Field(None, description="训练数据集；历史导入权重使用对应内置角色的数据集")
    filter: Optional[TrainFilter] = Field(None, description="训练数据的过滤条件（这一轮之后训练的才有记录）")
    lines_used: Optional[int] = None
    minutes_used: Optional[float] = None
    created_at: str = Field(..., description="文件修改时间")
    size_bytes: int
    path: str = Field(..., description="控制端上的绝对路径（资料库里的权重是 weights/<角色>/<引擎>/<id>/gpt.ckpt 或 sovits.pth）")
    sha256: Optional[str] = Field(None, description="资料库里的权重才有；底模为 null")
    display_name: Optional[str] = None
    note: str = ""
    hidden: bool = False
    default_for: list[str] = Field(..., description="以它为默认的角色（在这个引擎下）；底模可能是多个角色的默认")
    is_default: bool = Field(..., description="default_for 不为空")
    evals: list[ComboScore] = Field(..., description="包含这个权重的、评测过的组合（每个组合在每个评测集上取最新一次），"
                                                     "先按评测集（hard 在前）再按分数从高到低")
    best_eval: Optional[ComboScore] = Field(None, description="请求参数 eval_set 那个评测集里分数最高的（默认 hard）；"
                                                              "sort=score 按它排。没在这个集上评测过时为 null")
    deletable: bool = Field(..., description="只有 user 来源可以删除")


class WeightList(BaseModel):
    total: int
    weights: list[WeightEntry]


class WeightPatch(BaseModel):
    display_name: Optional[str] = Field(None, description="显示名；传空字符串清除")
    note: Optional[str] = None
    hidden: Optional[bool] = None
    is_default: Optional[bool] = Field(None, description="true=设为 character 在这个引擎下默认的 GPT（或 SoVITS）；"
                                                         "false=取消手动设置，回到自动默认")
    character: Optional[str] = Field(None, description="设默认时针对哪个角色；不填用权重所属角色（底模必须填）")


class DefaultChange(BaseModel):
    character: str
    gpt: str
    sovits: str


class DeletedWeight(BaseModel):
    id: str
    path: str
    was_default_for: list[str] = Field(..., description="删之前以它为默认的角色")
    new_defaults: list[DefaultChange] = Field(..., description="这些角色现在的默认组合（自动换成评测分最高的另一组）")


class RunImportRequest(BaseModel):
    path: str = Field(..., description="控制端上的目录或 .tar，里面有另一台机器（Colab VM 等）的资料库（含 library.json 的那层）"
                                       "和可选的 data/tts.db（训练任务记录）、data/jobs/*.log，比如 Colab 作业的 results.tar")
    runs: Optional[list[str]] = Field(None, description="只导入这些训练 run（run_name）；不填导入全部")
    into_builtin: bool = Field(False, description="用内置角色数据集训练的角色（如 Colab 扫参的 alice-v2proplus-s16g20）"
                                                  "并到内置角色名下（如 alice），与历史导入权重归在同一个角色下；"
                                                  "run 名、权重文件名不变。已按原名导入过的 run 照样跳过")


class RunImportResult(BaseModel):
    imported: list[dict] = Field(..., description="导入的 run：character、run、engine、gpt、sovits、"
                                                  "evals（评测记录条数）、missing（来源里没有、没导入的权重）、"
                                                  "source_character（并到内置角色时的原角色名）")
    skipped: list[dict] = Field(..., description="跳过的 run 和原因（资料库里已有、缺权重文件、角色数据集不一致）")
    evals: int = Field(..., description="新增的评测记录条数")
    jobs: list[str] = Field(..., description="导入的训练任务记录")
    filled: list[str] = Field([], description="补上结果的原任务（Colab 作业写库失败、训练 run 被跳过或写库时取消后，"
                                              "用结果 tar 重试）")


class EvalRequest(ComputeChoice):
    engine: Optional[Engine] = Field(None, description="不给 version 时必填")
    gpt: Optional[str] = Field(None, description="GPT 权重文件名；不给 version 时必填")
    sovits: Optional[str] = Field(None, description="SoVITS 权重文件名；不给 version 时必填")
    version: Optional[str] = Field(None, description="模型版本 id（GET /characters/{id}/versions 的 id）：评测这个版本绑定的权重"
                                                     "（同生成的 version；绑定的权重已经没有了时 409 version_unavailable）。"
                                                     "给了它就忽略 engine / gpt / sovits，并且要给 character")
    character: Optional[str] = Field(None, description="用哪个角色的默认参考；不填用 GPT 权重所属角色（底模必须填）；"
                                                       "给 version 时必填，是版本所属的角色")
    ref_id: Optional[str] = Field(None, description="指定参考；不填用角色的默认参考")
    eval_set: EvalSetName = Field("hard", description="评测集，见 GET /eval-sets")
    candidates: Optional[int] = Field(None, ge=1, le=8, description="每句候选数；不填用这个集的默认（mini 3、hard 3）")

    @model_validator(mode="after")
    def _version(self):
        """给了 version：engine、gpt、sovits 换成它拆出来的（忽略请求里的）；没给：三个都要有。"""
        if self.version is not None:
            if self.character is None:
                raise ValueError("给 version 时要给 character（版本所属的角色）")
            self.engine, self.gpt, self.sovits = parse_version(self.version)
        elif None in (self.engine, self.gpt, self.sovits):
            raise ValueError("不给 version 时要给 engine、gpt、sovits")
        return self


class EvalSentence(BaseModel):
    text: str
    tests: list[str] = Field(..., description="这句考什么")


class EvalSet(BaseModel):
    name: EvalSetName
    description: str
    default: bool = Field(..., description="评测和盲听不指定时用它")
    candidates: int = Field(..., description="手动评测的默认每句候选数（训练后自动评测按时间预算另算，见 README）")
    sentences: list[EvalSentence]


class EvalSetList(BaseModel):
    sets: list[EvalSet]


class TrainEval(BaseModel):
    job_id: str
    engine: str
    character: str
    ref_id: str
    eval_set: EvalSetName = Field("mini", description="用的评测集（这一轮之前的结果都是 mini）")
    sentences: list[str]
    candidates_per_sentence: int
    combos: list[ComboEval] = Field(..., description="按 score_median 从高到低")
    best: ComboEval


class TrainResult(BaseModel):
    slug: str
    engine: str
    run_name: str
    lines_used: int
    minutes_used: float
    gpt_weights: list[str]
    sovits_weights: list[str]
    eval: Optional[TrainEval] = None


# ---------------------------------------------------------------- 扫参（Colab）

class SweepTrain(TrainEpochs):
    """扫参的一组训练参数。"""
    engine: Optional[Engine] = Field(None, description="只用于这个引擎（比如 v4 的 batch 要小）；不填用于每个引擎")
    sovits_batch: int = Field(8, ge=1)
    gpt_batch: int = Field(8, ge=1)
    lora_rank: Optional[LoraRank] = Field(None, description="LoRA rank for LoRA engines (16/32/64/128); defaults to 32")


class SweepRequest(ComputeChoice):
    """角色 × 引擎 × 训练参数，在同一台云端 VM 上依次训练、训后评测。每组训完就把它前 keep 个组合的权重带回资料库，
    VM 中途被回收时已带回的组不重跑，剩下的换一台接着跑；资料库里已有同样参数的 run 的组跳过（重复提交同一批）。"""
    characters: list[str] = Field(..., min_length=1, description="资料库里有数据集的角色（内置角色等）")
    engines: list[Engine] = Field(..., min_length=1, description="云端能训的引擎（GET /compute 里云端卡的 engines）")
    trains: list[SweepTrain] = Field(..., min_length=1, description="几组轮数、保存间隔、batch")
    min_sec: float = 1.0
    max_sec: float = 12.0
    exclude_interjections: bool = True
    max_lines: Optional[int] = Field(None, ge=10, description="每组最多用多少句（均匀抽取），不填用全部；扫参 A 用 800")
    ref_ids: dict[str, str] = Field({}, description="角色 → 训后评测用的参考（同一角色各组用同一条，分数才能比）；"
                                                    "不填用角色的默认参考")
    keep: int = Field(3, ge=1, description="每组只带回训后评测前 keep 个组合用到的权重")
    samples: int = Field(2, ge=0, description="每组给训后评测前 samples 个组合各生成几句样本（盲听素材，hard 集里的 5 句，"
                                              "同一参考、同一 seed），放进资料库 runs/<run>/samples/；0 不生成")
    into_builtin: bool = Field(True, description="训出的角色（alice-v2proplus-s16g20 这种）并到内置角色名下，"
                                                 "同 POST /runs/import 的 into_builtin")

    @model_validator(mode="after")
    def _samples_kept(self):
        if self.samples > self.keep:
            raise ValueError("samples 不能大于 keep（样本只给带回的组合生成）")
        return self


class SweepGroup(TrainEpochs):
    slug: str = Field(..., description="这一组训练的角色名：<角色>-<引擎>-s<SoVITS 轮数>g<GPT 轮数>-<其余参数的 6 位哈希>"
                                       "（保存间隔、batch、数据集、过滤条件不同时也不同）")
    character: str = Field(..., description="请求里的角色")
    engine: str
    sovits_batch: int
    gpt_batch: int
    lora_rank: Optional[LoraRank] = None
    status: Literal["pending", "skipped", "succeeded", "failed"] = Field(
        ..., description="pending：还没跑（或 VM 被回收时正在跑）；skipped：资料库里已有同样参数的 run，不再训练")
    run_name: Optional[str] = None
    job_id: Optional[str] = Field(None, description="这一组的训练任务记录（GET /train/{job_id}/eval 看训后评测）")
    best: Optional[ComboEval] = None
    kept: list[str] = Field([], description="带回资料库的权重")
    samples: Optional[str] = Field(None, description="资料库里的样本目录（runs/<run>/samples，items.json 是清单）")
    error: Optional[str] = None


class SweepResult(BaseModel):
    groups: list[SweepGroup]
    vms: int = Field(0, description="用了几台 VM（中途被回收、换一台接着跑时大于 1）")
    confirm_required: bool = Field(False, description="执行时剩下的组要花的超过了确认过的还没花的（前几台实际花得比估的多、"
                                                      "或余额变了要多分一台），没开下一台就停了：已完成的组留在资料库里，"
                                                      "重新提交同一批再确认（已完成的组跳过）")


class SweepPlan(BaseModel):
    plan: Optional["Plan"] = Field(..., description="整批（只算要跑的组）的推荐设备、预计耗时、单元、要不要先问；"
                                                 "组都在资料库里（全部 skipped，提交时不开 VM、不花钱）时 null")
    groups: list[SweepGroup] = Field(..., description="展开的组：pending 是要跑的，skipped 是资料库里已有的")
