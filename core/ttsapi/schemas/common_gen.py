"""Common literals, error envelope, compute choice, and generation parameter schemas."""
from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Optional, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ttsapi import settings

if TYPE_CHECKING:
    from ttsapi.schemas.compute_cloud import Plan

Engine = Literal["v1", "v2", "v2pro", "v2proplus", "v3", "v4", "v5turbo", "v5dev"]
SplitMethod = Literal["cut0", "cut1", "cut2", "cut3", "cut4", "cut5"]
AudioFormat = Literal["wav", "mp3", "flac"]
TextLang = Literal[
    "ja", "zh", "en", "ko", "yue", "auto", "auto_yue",
    "all_ja", "all_zh", "all_ko", "all_yue",
]
LoraRank = Literal[16, 32, 64, 128]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled", "interrupted"]
JobKind = Literal["train", "sweep", "work_generate", "work_render", "candidates", "compare", "eval", "blind", "bench"]
EvalSetName = Literal["mini", "hard"]
Order = Literal["asc", "desc"]
WeightSource = Literal["july", "user", "pretrained"]


class ErrorResponse(BaseModel):
    detail: str = Field(..., description="错误说明（中文）。参数校验失败（422）时是 FastAPI 的默认结构")
    code: Optional[str] = Field(None, description="资料库相关：library_not_selected（未选资料库）、"
                                                 "library_not_owned（资料库由别的控制端管理）、not_a_library；"
                                                 "算力相关（409）：confirm_required（云端花费超过提醒线，带 approved=true、"
                                                 "approved_device、approved_units 再提交）、"
                                                 "compute_unavailable（指定的设备现在不能用）；"
                                                 "添加设备（409）：invite_used（邀请已经核销）、invite_expired、"
                                                 "tailscale_unavailable；音频（404）：audio_elsewhere（在 machine 上）")
    plan: Optional["Plan"] = Field(None, description="confirm_required / compute_unavailable 时附上 POST /plan 的结果，给弹窗用")
    machine: Optional[str] = Field(None, description="audio_elsewhere：音频在哪台主控上（它在设备列表里的名字）")


# ---------------------------------------------------------------- 在哪跑（提交任务时可带）

class ComputeChoice(BaseModel):
    compute: Optional[str] = Field(None, description="在哪台设备跑（GET /compute 的设备 id，如 local、lan-1a2b3c、colab-L4）；"
                                                     "不填自动选（POST /plan 的推荐项）")
    approved: bool = Field(False, description="云端花费超过提醒线时，用户在弹窗里确认过：带 true 再提交一次，"
                                              "同时带上弹窗里的 approved_device、approved_units")
    approved_device: Optional[str] = Field(None, description="确认时弹窗里的设备（plan 的 chosen，如 colab-L4）")
    approved_units: Optional[float] = Field(None, description="确认时弹窗里的单元（chosen 候选的 units）：提交时重算的设备不同"
                                                              "或单元超过它，再返回 409 confirm_required（附新 plan）；"
                                                              "扫参执行时把它当确认过的预算")


# ---------------------------------------------------------------- 合成参数

VERSION_DESC = ("模型版本 id（GET /characters/{id}/versions 的 id）：引擎和一对 GPT + SoVITS。给了它就不用给 engine / gpt / "
                "sovits（「更多设置」里手动选权重时才用那几个；同时给了且不一致时 422）。版本绑定这个角色训练出的权重或底模，"
                "绑定的权重已经没有了时 409 version_unavailable")
# 版本 id 里底模那一半写成它（训练出的权重文件名都带后缀，不会叫这个）；其余每一半都是这个角色训练出的权重
VERSION_PRETRAINED = "pretrained"


def parse_version(vid: str) -> tuple:
    """版本 id（「引擎/GPT/SoVITS」，每一半是文件名或 pretrained = 这个引擎的底模）-> (engine, gpt 文件名, sovits 文件名)。"""
    parts = vid.split("/")
    if len(parts) != 3 or parts[0] not in get_args(Engine) or not all(parts):
        raise ValueError(f"version 格式不对：{vid}")
    engine = parts[0]
    return engine, *(settings.ENGINES[engine][f"pretrained_{k}"].name if n == VERSION_PRETRAINED else n
                     for k, n in zip(("gpt", "sovits"), parts[1:], strict=True))


def apply_version(m):
    """version 拆成 engine、gpt、sovits 填进去。"""
    if m.version is None:
        return m
    engine, gpt, sovits = parse_version(m.version)
    if m.gpt not in (None, gpt) or m.sovits not in (None, sovits) or \
            ("engine" in m.model_fields_set and m.engine != engine):
        raise ValueError("version 和 engine / gpt / sovits 不一致：只给 version，或只给 engine / gpt / sovits")
    m.engine, m.gpt, m.sovits = engine, gpt, sovits
    return m


class GenParams(BaseModel):
    engine: Engine = Field("v2pro", description="GPT-SoVITS 版本。每个引擎都能用底模零样本，也能用训练出的权重；"
                                             "角色可配置默认权重。引擎说明见 GET /models 的 engines")
    ref_id: Optional[str] = Field(None, description="参考音频 id（GET /refs 或 POST /refs/upload 得到）")
    emotion: Optional[str] = Field(None, description="不给 ref_id 时，从带这个标签的参考里随机挑一条")
    gpt: Optional[str] = Field(None, description="GPT 权重文件名，可选值见 GET /models；默认用角色的默认组合")
    sovits: Optional[str] = Field(None, description="SoVITS 权重文件名，可选值见 GET /models")
    top_k: int = 15
    top_p: float = 1.0
    temperature: float = 1.0
    repetition_penalty: float = 1.35
    seed: int = Field(-1, description="-1 随机；实际用的 seed 会在结果里返回")
    speed: float = 1.0
    fragment_interval: float = Field(0.3, ge=0.01, le=2.0, description="Pause duration in seconds between split text fragments")
    text_split_method: SplitMethod = Field(
        "cut5", description="cut0 不切；cut1 四句一切；cut2 50 字一切；cut3 按中文句号；cut4 按英文句号；cut5 按标点")
    sample_steps: Optional[int] = Field(None, description="仅 V5：扩散采样步数，默认 v5turbo=4、v5dev=32")
    aux_ref_ids: list[str] = Field(default_factory=list, description="Auxiliary reference audio IDs for multi-reference timbre blending")
    version: Optional[str] = Field(None, description=VERSION_DESC)

    _version = model_validator(mode="after")(apply_version)


class TTSParams(GenParams, ComputeChoice):
    text: str = Field(..., description="要合成的文本")
    character: str = Field("demo", description="角色 slug，见 GET /models")
    text_lang: str = Field("ja", description="文本语言：ja/zh/en/ko/yue/auto，或 all_ja 等")
    format: AudioFormat = "wav"
    debug: bool = Field(False, description="返回 GPT 逐步采样信息和频谱图（响应变成 JSON）")
    return_json: bool = Field(False, description="返回 JSON（含音频 URL）而不是音频本身")


class CandidatesParams(TTSParams):
    n: int = Field(6, ge=1, le=16, description="候选数，seed 依次 +1")


class CompareParams(TTSParams):
    engines: list[Engine] = Field(["v2pro", "v5turbo"], description="参与对比的引擎。给了 version 时：不给 engines 就是"
                                                                    "版本的引擎加上默认的 v2pro、v5turbo；给了但不含版本的引擎 422")
    n: int = Field(1, ge=1, le=16, description="每个引擎出几条候选")

    @model_validator(mode="after")
    def _version_engine(self):
        """version 只用在它自己的引擎上（别的引擎用各自的默认），所以对比里要有这个引擎。"""
        if self.version is None:
            return self
        engine = self.version.split("/")[0]
        if "engines" not in self.model_fields_set:
            self.engines = [engine, *(e for e in self.engines if e != engine)]
        elif engine not in self.engines:
            raise ValueError(f"engines 里没有 version 的引擎 {engine}")
        return self


# ---------------------------------------------------------------- 音频和 debug

class TokenProb(BaseModel):
    token: int
    p: float


class Step(BaseModel):
    step: int
    token: int = Field(..., description="采到的语义 token，1024 是 EOS")
    p: float = Field(..., description="在实际采样分布（重复惩罚、top-p、温度、top-k 之后）里的概率")
    p_raw: float = Field(..., description="在模型原始分布 softmax(logits) 里的概率")
    entropy: float = Field(..., description="原始分布的熵（bit）")
    top5: list[TokenProb]


class Segment(BaseModel):
    n_tokens: int
    text_phones: int
    phones: list[str]
    tokens_per_phone: float
    ref_tokens_per_phone: float
    ratio_vs_ref: float
    hit_max_len: bool
    eos_step: Optional[int] = None
    eos_by: Optional[Literal["sampled", "argmax"]] = None
    steps: Optional[list[Step]] = None


class ReviewIn(BaseModel):
    rating: Optional[int] = Field(None, ge=1, le=5, description="1–5 分，和 verdict 二选一或都填")
    verdict: Optional[Literal["good", "bad"]] = None
    tags: list[str] = Field([], description="问题标签：吞字、多字、电音、声调怪、情绪不对、节奏怪，或自定义")
    note: str = ""


class Review(ReviewIn):
    audio_id: str
    updated: str


class AudioItem(BaseModel):
    id: str
    created: str
    audio_url: str = Field(..., description="相对路径，如 /audio/<id>")
    mel_url: Optional[str] = Field(None, description="debug 时才有的频谱图，相对路径")
    text: str
    text_lang: Optional[str] = None
    character: str
    engine: str
    gpt: str
    sovits: str
    ref_id: str
    seed: int
    top_k: Optional[int] = None
    top_p: Optional[float] = None
    temperature: Optional[float] = None
    repetition_penalty: Optional[float] = None
    speed: Optional[float] = None
    fragment_interval: Optional[float] = None
    text_split_method: Optional[str] = None
    sample_steps: Optional[int] = None
    aux_ref_ids: list[str] = Field(default_factory=list)
    duration: float
    infer_sec: float
    synth_wall_sec: float
    semantic_tokens: int
    vram_peak_mb: int
    ratio_vs_ref: list[float]
    asr_text: Optional[str] = None
    cer: Optional[float] = None
    cer_kana: Optional[float] = None
    spk_sim: Optional[float] = None
    score: Optional[float] = None
    segments: Optional[list[Segment]] = None
    work_id: Optional[str] = None
    compute: Optional[str] = Field(None, description="在哪台设备上合成的（设备 id）")
    review: Optional[Review] = None


class AudioPage(BaseModel):
    total: int
    items: list[AudioItem]


class CandidatesResult(BaseModel):
    engine: str
    ref_id: str
    ref_text: str
    elapsed_sec: float
    candidates: list[AudioItem] = Field(..., description="按 score 从高到低")


class CompareResult(BaseModel):
    text: str
    ref_id: str
    ref_text: str
    base_seed: int
    elapsed_sec: float
    results: list[CandidatesResult]
