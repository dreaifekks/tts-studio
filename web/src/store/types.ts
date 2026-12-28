import type {
  AudioFormat,
  AudioItem,
  AudioPage,
  AutoSettings,
  BlindSide,
  CandidatesParams,
  CharacterInfo,
  CharacterPrefs,
  CloudInfo,
  ComputeDevice,
  EngineInfo,
  EvalSet,
  Job,
  LibraryInfo,
  ModelVersion,
  Ref,
  SplitMethod,
  StorageOverview,
  SystemInfo,
  TextLang,
  TrainEval,
  WeightEntry,
  Work,
  WorkSummary,
} from '../api/types.ts'

export const pages = [
  { key: 'generate', title: '合成', icon: '♫' },
  { key: 'works', title: '作品', icon: '▤' },
  { key: 'characters', title: '角色', icon: '◈' },
  { key: 'training', title: '训练', icon: '⚙' },
  { key: 'settings', title: '设置', icon: '⚙' },
] as const
export type PageKey = (typeof pages)[number]['key']

export const characterTabs = [
  { key: 'versions', title: '模型版本' },
  { key: 'refs', title: '参考音频' },
  { key: 'blind', title: '盲听' },
  { key: 'stats', title: '评价统计' },
] as const
export type CharacterTab = (typeof characterTabs)[number]['key']

export const settingsTabs = [
  { key: 'general', title: '通用', icon: '⚙︎' },
  { key: 'library', title: '资料库', icon: '▤' },
  { key: 'compute', title: '算力', icon: '▦' },
  { key: 'cloud', title: '云端 GPU', icon: '☁︎' },
] as const
export type SettingsTab = (typeof settingsTabs)[number]['key']

export type GenerateMode = 'candidates' | 'compare'
export type GenerateRightTab = 'candidates' | 'history'

export const problemTags = ['吞字', '多字', '电音', '声调怪', '情绪不对', '节奏怪']

export const DEFAULT_TAG_KEYS = 'q,w,e,r,t'
export const DEFAULT_TAG_NAMES = '开心,生气,害羞,低落,平静'

export const DEFAULT_SYNTH_PARAMS: {
  speed: number
  fragment_interval: number
  top_k: number
  top_p: number
  temperature: number
  repetition_penalty: number
  text_split_method: SplitMethod
  sample_steps: number | null
  text_lang: TextLang
} = {
  speed: 1,
  fragment_interval: 0.3,
  top_k: 15,
  top_p: 1,
  temperature: 1,
  repetition_penalty: 1.35,
  text_split_method: 'cut5',
  sample_steps: null,
  text_lang: 'ja',
}

export type RefMode = '默认' | '情绪' | '参考库'
/** 盲听页当前视图；放在 store 里，离开页面再回来仍停在原来那次盲听。 */
export type BlindView = { kind: 'list' } | { kind: 'new' } | { kind: 'test'; id: string }
export interface BlindPrefill { character: string; a: BlindSide; b: BlindSide; title?: string }
export type SortPref = { sort: string; order: 'asc' | 'desc' }
/** 一组模型版本（生成页、模型页的评测、盲听两边各一组）。 */
export interface VersionList { character: string; rows: ModelVersion[]; selectedID: string | null; loading: boolean; message: string | null }
export const emptyVersions = (): VersionList => ({ character: '', rows: [], selectedID: null, loading: false, message: null })
export const VERSION_GONE = '这个模型版本已不可用，请重新选择。'

export type ReviewPatch = { rating: number } | { toggleTag: string }

export interface State {
  page: PageKey
  characterTab: CharacterTab
  settingsTab: SettingsTab
  generateMode: GenerateMode
  generateRightTab: GenerateRightTab
  // 连接
  /** null：还没查过 */
  connected: boolean | null
  trainingJob: string | null
  started: boolean
  status: string
  errorMessage: string | null
  playingId: string | null
  playing: boolean
  // 数据
  models: CharacterInfo[]
  engineInfos: EngineInfo[]
  characterPrefs: Record<string, CharacterPrefs>
  /** 已将 prefs 同步进合成页的角色 slug；同角色切页再回合成页时不重刷覆盖未保存修改 */
  prefsLoadedFor: string | null
  /** 正在执行「设为默认」互斥锁的角色列表 */
  settingDefaultChars: string[]
  jobs: Job[]
  localJobIds: string[]
  // 算力、资料库、云端 GPU（主控上的设置）
  devices: ComputeDevice[]
  computeEngines: string[]
  auto: AutoSettings
  monthUsed: number
  library: LibraryInfo | null
  libraryChecking: boolean
  cloud: CloudInfo | null
  cloudError: string | null
  systemInfo: SystemInfo | null
  storage: StorageOverview | null
  storageLoading: boolean
  computeError: string | null
  computeLoading: boolean
  /** 列表收起时显示速度的模型（本浏览器记住） */
  commonModels: string[]
  // 用户偏好（localStorage）
  defaultCandidates: number
  defaultExportFormat: AudioFormat
  tagKeys: string
  tagNames: string
  // 合成
  params: CandidatesParams
  fixedSeed: boolean
  referenceMode: RefMode
  emotion: string
  genRefs: Ref[]
  composerVersions: VersionList
  /** 在「进阶设置」里自己挑了引擎或 GPT / SoVITS */
  composerManual: boolean
  /** 合成页当前角色 + 引擎下可选的模型（不含隐藏的，含这个引擎的底模） */
  composerWeights: WeightEntry[]
  candidates: AudioItem[]
  selectedCandidate: string | null
  generationBusy: boolean
  generationJobId: string | null
  // 历史
  history: AudioPage
  // 作品
  works: WorkSummary[]
  worksSort: SortPref
  work: Work | null
  workDirty: boolean
  selectedLines: string[]
  staleLines: Record<string, string[]>
  /** 作品 → 行 → 合成参数改动前就已存在的候选（只可试听，不可选用） */
  obsoleteCandidates: Record<string, Record<string, string[]>>
  dirtyRenders: string[]
  workBusy: boolean
  workSaving: boolean
  // 训练
  evaluation: TrainEval | null
  trainingCatalogLoaded: boolean
  trainOrder: string[]
  evalSets: EvalSet[]
  // 盲听
  blindView: BlindView
  blindPrefill: BlindPrefill | null
}
