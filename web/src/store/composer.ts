import { ApiError, follow, getJSON, isActive, sendJSON } from '../api/client.ts'
import type {
  AudioItem,
  CandidatesParams,
  Engine,
  Job,
  ModelVersion,
  RefList,
  SplitMethod,
  WeightEntry,
  WeightList,
} from '../api/types.ts'
import { displayEngine } from '../display.ts'
import { planReady, submitPlanned, usePlanners, type PlannerId } from '../planner.ts'
import { reloadModels } from './connection.ts'
import { byScore, characterName, engineList, engineSupportsAuxRefs, preferredEngine } from './engines.ts'
import { cancelJob, consumeProgress, recordLocalJob, updateJob } from './jobsAndMedia.ts'
import {
  bumpComposerParamsEpoch,
  editedKeysSinceCharSwitch,
  flushRefPrefsPatch,
  queueRefPrefsPatch,
  resetComposerEditTracking,
  setEditedRefModeSinceCharSwitch,
  SYNTH_OR_REF_KEYS,
  synthParamsFromPrefs,
} from './prefs.ts'
import { get, navigate, perform, set, setStatus } from './state.ts'
import { DEFAULT_SYNTH_PARAMS, emptyVersions, VERSION_GONE, type RefMode, type State, type VersionList } from './types.ts'

// ───────── 模型版本

export async function fetchVersions(character: string) {
  return getJSON<ModelVersion[]>(`/characters/${encodeURIComponent(character)}/versions`)
}
/** 读一个角色的模型版本；当前选的版本还在就保留，否则选推荐的（chooseDefault=false 时留空）。 */
export async function loadVersionList(current: VersionList, character: string, chooseDefault = true): Promise<VersionList> {
  const rows = await fetchVersions(character)
  const keep = current.character === character && rows.some((v) => v.id === current.selectedID)
  const selectedID = keep ? current.selectedID : chooseDefault ? (rows.find((v) => v.recommended) ?? rows[0])?.id ?? null : null
  return { character, rows, selectedID, loading: false, message: current.character === character ? current.message : null }
}

export const isSettingDefault = (s: Pick<State, 'settingDefaultChars'>, character: string) =>
  s.settingDefaultChars.includes(character)

/** 同一角色的「设为默认」串行互斥执行，防止连续点击触发双 PATCH 交错写出混搭半边。 */
export async function runWithDefaultLock<T>(character: string, fn: () => Promise<T>): Promise<T | null> {
  if (!character || get().settingDefaultChars.includes(character)) return null
  set((s) => ({ settingDefaultChars: [...s.settingDefaultChars, character] }))
  try {
    return await fn()
  } finally {
    set((s) => ({ settingDefaultChars: s.settingDefaultChars.filter((c) => c !== character) }))
  }
}

/** 按文件名把一对 GPT + SoVITS 设为角色的默认组合（模型版本、盲听胜出者、训练评测共用）。 */
export async function setDefaultComboByNames(character: string, engine: string, gptName: string, sovitsName: string) {
  const res = await runWithDefaultLock(character, async () => {
    const weights = await visibleWeights(character, engine)
    const gpt = weights.find((w) => w.type === 'gpt' && w.name === gptName)
    const sovits = weights.find((w) => w.type === 'sovits' && w.name === sovitsName)
    if (!gpt || !sovits) throw new ApiError(404, '找不到这个组合对应的模型文件，可能已被隐藏或删除。')
    const patch = (w: WeightEntry) => sendJSON<WeightEntry>(`/weights/${encodeURIComponent(w.id)}`, { is_default: true, character }, { method: 'PATCH' })
    await patch(gpt)
    try { await patch(sovits) } catch (e) {
      await reloadModels(false)
      throw new Error(`GPT 默认已更新，SoVITS 设置未完成：${e instanceof Error ? e.message : String(e)}`)
    }
    await reloadModels(false)
    if (get().params.character === character) await loadComposerVersions({ preferRecommended: true })
    const msg = `已设为 ${characterName(character)} / ${displayEngine(engine)} 的默认组合`
    setStatus(msg)
    return msg
  })
  return res ?? ''
}

// ───────── 合成 & 活跃角色

export function currentCharacter(s: State) { return s.models.find((m) => m.slug === s.params.character) }
export const composerReady = (s: State) => s.composerManual || !!s.composerVersions.rows.find((v) => v.id === s.composerVersions.selectedID)

/** 合成页是否手动锁定了一个非推荐版本；为 false 时，外部「设为默认」后自动跟随新推荐版本。 */
let composerVersionPinned = false

export function setActiveCharacter(slug: string) {
  const prev = get().params.character
  if (!slug || prev === slug) return
  void flushRefPrefsPatch(prev)
  resetComposerEditTracking(null)
  composerVersionPinned = false
  set((s) => {
    const cachedPrefs = s.characterPrefs[slug] ?? s.models.find((m) => m.slug === slug)?.prefs ?? null
    return {
      params: {
        ...s.params,
        ...synthParamsFromPrefs(cachedPrefs),
        character: slug,
        engine: preferredEngine(s.commonModels, engineList(s)),
        gpt: null,
        sovits: null,
        ref_id: cachedPrefs?.last_ref_id ?? null,
        aux_ref_ids: cachedPrefs?.aux_ref_ids ?? [],
        version: null,
      },
      genRefs: [],
      prefsLoadedFor: null,
      composerManual: false,
      composerVersions: emptyVersions(),
      referenceMode: cachedPrefs?.last_ref_id ? '参考库' : '默认',
      emotion: '',
      blindView: s.blindView.kind === 'test' ? { kind: 'list' } : s.blindView,
    }
  })
}

export function applyDefaults() {
  const s = get()
  let { character, engine } = s.params
  if (s.models.length && !s.models.some((m) => m.slug === character)) character = s.models[0].slug
  if (s.engineInfos.length && !s.engineInfos.some((e) => e.id === engine)) engine = preferredEngine(s.commonModels, s.engineInfos.map((e) => e.id))
  const changedChar = character !== s.params.character
  if (changedChar) {
    void flushRefPrefsPatch(s.params.character)
    resetComposerEditTracking(null)
    composerVersionPinned = false
  }
  const cachedPrefs = changedChar ? (s.characterPrefs[character] ?? s.models.find((m) => m.slug === character)?.prefs ?? null) : null
  set({
    params: {
      ...s.params,
      ...(changedChar ? synthParamsFromPrefs(cachedPrefs) : {}),
      character,
      engine,
      gpt: null,
      sovits: null,
      ref_id: changedChar ? (cachedPrefs?.last_ref_id ?? null) : s.params.ref_id,
      aux_ref_ids: changedChar ? (cachedPrefs?.aux_ref_ids ?? []) : s.params.aux_ref_ids,
      version: null,
    },
    ...(changedChar ? {
      genRefs: [],
      prefsLoadedFor: null,
      referenceMode: cachedPrefs?.last_ref_id ? '参考库' : '默认',
      emotion: '',
    } : {}),
    composerManual: false,
  })
  if (s.composerVersions.character === character) applyComposerVersion(s.composerVersions.selectedID, composerVersionPinned)
  else set({ composerVersions: emptyVersions() })
}

let versionsSeq = 0
export async function loadComposerVersions(
  opts?: string | null | { preferredVersionId?: string | null; preferRecommended?: boolean },
) {
  const preferredVersionId = typeof opts === 'string' || opts === null ? opts : opts?.preferredVersionId
  const preferRecommended = typeof opts === 'object' && opts !== null ? !!opts.preferRecommended : false
  const character = get().params.character
  const n = ++versionsSeq
  const before = get().composerVersions
  const prevRecommendedId = before.character === character
    ? (before.rows.find((v) => v.recommended)?.id ?? before.rows[0]?.id ?? null)
    : null
  const wasFollowingDefault = !get().composerManual
    && (!composerVersionPinned || !before.selectedID || before.selectedID === prevRecommendedId)
  set({ composerVersions: { ...before, loading: true } })
  try {
    const chooseDefault = !get().composerManual && (before.character !== character || before.message === null)
    const next = await loadVersionList(before, character, chooseDefault)
    if (n !== versionsSeq || get().params.character !== character) return
    const now = get().composerVersions
    const manual = get().composerManual
    const same = now.character === character
    const wantId = preferredVersionId && next.rows.some((v) => v.id === preferredVersionId) ? preferredVersionId : null
    const recommendedId = (next.rows.find((v) => v.recommended) ?? next.rows[0])?.id ?? null
    const followNewDefault = preferRecommended && wasFollowingDefault && (!same || now.selectedID === before.selectedID)
    const keep = !followNewDefault && same && next.rows.some((v) => v.id === now.selectedID)
    const selectedID = manual
      ? null
      : wantId ?? (followNewDefault ? recommendedId : (keep ? now.selectedID : same && now.selectedID !== before.selectedID ? null : next.selectedID))
    set({ composerVersions: { ...next, selectedID, message: same ? now.message : next.message } })
    if (!manual) {
      const nextPinned = wantId
        ? !(next.rows.find((v) => v.id === wantId)?.recommended)
        : (followNewDefault ? false : composerVersionPinned)
      applyComposerVersion(selectedID, nextPinned)
    }
  } finally {
    if (n === versionsSeq) set((s) => ({ composerVersions: { ...s.composerVersions, loading: false } }))
  }
}
function applyComposerVersion(id: string | null, pinned: boolean) {
  composerVersionPinned = pinned
  const versions = get().composerVersions
  const version = versions.rows.find((v) => v.id === id)
  if (!version) { set((s) => ({ composerVersions: { ...versions, selectedID: id }, params: { ...s.params, version: null } })); return }
  set((s) => ({
    composerVersions: { ...versions, selectedID: id, message: null }, composerManual: false,
    params: { ...s.params, engine: version.engine as Engine, gpt: version.gpt, sovits: version.sovits, version: version.id },
  }))
}
export function selectComposerVersion(id: string | null) {
  const version = get().composerVersions.rows.find((v) => v.id === id)
  applyComposerVersion(id, !!version && !version.recommended)
}
export function switchToManualComposer() {
  composerVersionPinned = true
  set((s) => ({ composerVersions: { ...s.composerVersions, selectedID: null, message: null }, composerManual: true, params: { ...s.params, version: null } }))
}
/** 409 version_unavailable 之后：重新读版本、不自动选，提示重新选择。 */
async function invalidateComposerVersions(character: string) {
  composerVersionPinned = false
  set((s) => ({ composerManual: false, params: { ...s.params, version: null }, composerVersions: { ...s.composerVersions, selectedID: null } }))
  const next = await loadVersionList(get().composerVersions, character, false)
  if (get().params.character === character) set({ composerVersions: { ...next, selectedID: null, message: VERSION_GONE } })
}

/** 跨页跳转至合成页（可带角色、版本、参考或手动组合）。 */
export async function goToGenerate(opts: {
  character?: string
  versionId?: string | null
  refId?: string | null
  manual?: { engine: Engine; gpt: string | null; sovits: string | null }
} = {}) {
  const s = get()
  const prevChar = s.params.character
  const character = opts.character ?? prevChar
  const changingChar = character !== prevChar
  if (changingChar) {
    void flushRefPrefsPatch(prevChar)
    resetComposerEditTracking(null)
    composerVersionPinned = false
  }
  if (opts.refId !== undefined) {
    editedKeysSinceCharSwitch.add('ref_id')
    setEditedRefModeSinceCharSwitch(true)
    bumpComposerParamsEpoch()
  }
  if (opts.manual && (changingChar || opts.refId !== undefined)) {
    editedKeysSinceCharSwitch.add('aux_ref_ids')
    bumpComposerParamsEpoch()
  }
  const cachedPrefs = changingChar ? (s.characterPrefs[character] ?? s.models.find((m) => m.slug === character)?.prefs ?? null) : null
  if (opts.manual) {
    // 试用组合（如训练评测）跨角色切入时立即重置 synth_params，并清理上一角色的 ref_id 和 aux_ref_ids，不跳过目标角色的 prefs 加载
    const nextRefId = opts.refId !== undefined ? opts.refId : null
    const nextAux = changingChar ? [] : (s.params.aux_ref_ids ?? []).filter((id) => id !== nextRefId)
    composerVersionPinned = true
    set((st) => ({
      composerManual: true,
      composerVersions: changingChar ? emptyVersions() : { ...st.composerVersions, selectedID: null, message: null },
      genRefs: changingChar ? [] : st.genRefs,
      prefsLoadedFor: changingChar ? null : st.prefsLoadedFor,
      referenceMode: nextRefId ? '参考库' : '默认',
      emotion: '',
      params: {
        ...st.params,
        ...(changingChar ? synthParamsFromPrefs(cachedPrefs) : {}),
        character,
        engine: opts.manual!.engine,
        gpt: opts.manual!.gpt,
        sovits: opts.manual!.sovits,
        version: null,
        ref_id: nextRefId,
        aux_ref_ids: nextAux,
      },
    }))
  } else {
    const nextRefId = opts.refId !== undefined ? opts.refId : (changingChar ? (cachedPrefs?.last_ref_id ?? null) : s.params.ref_id)
    const nextAux = changingChar ? (cachedPrefs?.aux_ref_ids ?? []).filter((id) => id !== nextRefId) : (s.params.aux_ref_ids ?? []).filter((id) => id !== nextRefId)
    set((st) => ({
      composerManual: false,
      composerVersions: changingChar ? emptyVersions() : st.composerVersions,
      genRefs: changingChar ? [] : st.genRefs,
      prefsLoadedFor: changingChar ? null : st.prefsLoadedFor,
      referenceMode: opts.refId !== undefined ? (opts.refId ? '参考库' : '默认') : (changingChar ? (cachedPrefs?.last_ref_id ? '参考库' : '默认') : st.referenceMode),
      emotion: opts.refId !== undefined || changingChar ? '' : st.emotion,
      params: {
        ...st.params,
        ...(changingChar ? synthParamsFromPrefs(cachedPrefs) : {}),
        character,
        ref_id: nextRefId,
        aux_ref_ids: nextAux,
        ...(changingChar ? { engine: preferredEngine(st.commonModels, engineList(st)), gpt: null, sovits: null, version: null } : {}),
      },
    }))
    if (opts.versionId) {
      await loadComposerVersions({ preferredVersionId: opts.versionId })
    }
  }
  if (opts.refId) {
    queueRefPrefsPatch(character, { last_ref_id: opts.refId })
  }
  navigate('generate')
}

/** 复用某条音频的参数与种子回填合成页。 */
export function reuseAudioParams(item: AudioItem) {
  const s = get()
  const prevChar = s.params.character
  const changingChar = item.character !== prevChar
  if (changingChar) void flushRefPrefsPatch(prevChar)
  resetComposerEditTracking(item.character)
  const matchedVersion = s.composerVersions.character === item.character
    ? s.composerVersions.rows.find((v) => v.engine === item.engine && v.gpt === item.gpt && v.sovits === item.sovits)
    : undefined
  composerVersionPinned = !matchedVersion || !matchedVersion.recommended
  set((st) => ({
    generateMode: 'candidates',
    fixedSeed: item.seed >= 0,
    referenceMode: item.ref_id ? '参考库' : '默认',
    emotion: '',
    genRefs: changingChar ? [] : st.genRefs,
    prefsLoadedFor: item.character,
    composerManual: !matchedVersion,
    composerVersions: changingChar
      ? emptyVersions()
      : matchedVersion
        ? { ...st.composerVersions, selectedID: matchedVersion.id, message: null }
        : { ...st.composerVersions, selectedID: null, message: null },
    params: {
      ...st.params,
      character: item.character,
      text: item.text,
      text_lang: item.text_lang || st.params.text_lang,
      engine: item.engine as Engine,
      gpt: item.gpt ?? null,
      sovits: item.sovits ?? null,
      version: matchedVersion?.id ?? null,
      ref_id: item.ref_id ?? null,
      aux_ref_ids: item.aux_ref_ids ?? [],
      speed: item.speed ?? st.params.speed,
      fragment_interval: item.fragment_interval ?? DEFAULT_SYNTH_PARAMS.fragment_interval,
      temperature: item.temperature ?? st.params.temperature,
      repetition_penalty: item.repetition_penalty ?? st.params.repetition_penalty,
      top_k: item.top_k ?? st.params.top_k,
      top_p: item.top_p ?? st.params.top_p,
      text_split_method: (item.text_split_method ?? st.params.text_split_method) as SplitMethod,
      sample_steps: item.sample_steps ?? null,
      seed: item.seed,
    },
  }))
  navigate('generate')
  setStatus(`已复用参数与种子（${item.seed}）`)
}

/** 这个角色在这个引擎下自己的模型和这个引擎的底模（不含隐藏的）。 */
export async function visibleWeights(character: string, engine: string, evalSet = 'hard') {
  const [own, base] = await Promise.all([
    getJSON<WeightList>('/weights', { query: { character, engine, hidden: false, eval_set: evalSet } }),
    getJSON<WeightList>('/weights', { query: { source: 'pretrained', engine, hidden: false, eval_set: evalSet } }),
  ])
  return [...own.weights, ...base.weights.filter((b) => !own.weights.some((o) => o.id === b.id))]
}
export async function loadComposerWeights() {
  const { character, engine } = get().params
  const list = await visibleWeights(character, engine)
  const p = get().params
  if (p.character !== character || p.engine !== engine) return
  set({ composerWeights: list })
  if (!p.version) {
    const has = (type: string, name: string | null | undefined) => !name || list.some((w) => w.type === type && w.name === name)
    if (!has('gpt', p.gpt)) updateParams({ gpt: null })
    if (!has('sovits', p.sovits)) updateParams({ sovits: null })
  }
}

export function setReferenceMode(referenceMode: RefMode, emotion = '') {
  setEditedRefModeSinceCharSwitch(true)
  editedKeysSinceCharSwitch.add('ref_id')
  bumpComposerParamsEpoch()
  set({ referenceMode, emotion })
}

export function updateParams(patch: Partial<CandidatesParams>) {
  let touched = false
  for (const k of Object.keys(patch) as (keyof CandidatesParams)[]) {
    if (SYNTH_OR_REF_KEYS.has(k)) {
      editedKeysSinceCharSwitch.add(k)
      touched = true
    }
  }
  if (touched) bumpComposerParamsEpoch()
  set((s) => ({ params: { ...s.params, ...patch } }))
}

let genRefsSeq = 0
export async function loadGenRefs(character: string) {
  const n = ++genRefsSeq
  const list = await getJSON<RefList>('/refs', { query: { character } })
  if (n === genRefsSeq && get().params.character === character) {
    set({ genRefs: list.refs.filter((r) => r.character === character) })
  }
}

let genAbort: AbortController | null = null

export function startGeneration() {
  const s = get()
  if (s.generationBusy || !s.params.text.trim() || !composerReady(s) || !planReady(usePlanners.getState().gen)) return
  void perform(generate)
}

function requestBody(targetEngines?: string[]) {
  const s = get()
  const engines = targetEngines ?? [s.params.engine]
  const canAux = engines.every((e) => engineSupportsAuxRefs(s, e))
  const ch = currentCharacter(s)
  const defaultRefId = s.characterPrefs[s.params.character]?.default_ref ?? ch?.prefs?.default_ref ?? ch?.default_ref ?? null
  const refId = s.referenceMode === '参考库' ? s.params.ref_id : null
  const effectivePrimary = refId ?? (s.referenceMode === '默认' ? defaultRefId : null)
  const auxIds = canAux ? (s.params.aux_ref_ids ?? []).filter((id) => id && id !== effectivePrimary) : []
  const body: CandidatesParams = {
    ...s.params,
    return_json: true,
    format: 'wav',
    seed: s.fixedSeed ? s.params.seed : -1,
    ref_id: refId,
    emotion: s.referenceMode === '情绪' ? (s.emotion || null) : null,
    aux_ref_ids: auxIds,
    fragment_interval: s.params.fragment_interval ?? 0.3,
  }
  return body
}
/** 提交生成或对比；版本失效（409 version_unavailable）时重新读版本、提示重选。 */
async function submitComposer(planner: PlannerId, path: string, body: object, character: string, signal: AbortSignal) {
  try {
    return await submitPlanned<Job>(planner, path, body, { signal })
  } catch (e) {
    if (e instanceof ApiError && e.code === 'version_unavailable') {
      await invalidateComposerVersions(character)
      throw new ApiError(409, VERSION_GONE, { code: e.code })
    }
    throw e
  }
}

async function generate() {
  const s = get()
  if (s.generationBusy) return
  if (s.composerVersions.message) throw new ApiError(409, s.composerVersions.message, { code: 'version_unavailable' })
  const body = requestBody([s.params.engine])
  genAbort = new AbortController()
  const signal = genAbort.signal
  set({ generationBusy: true, generateRightTab: 'candidates', candidates: [], selectedCandidate: null, generationJobId: null })
  try {
    const job = await submitComposer('gen', '/tts/candidates/jobs', body, body.character, signal)
    recordLocalJob(job.id)
    updateJob(job)
    set({ generationJobId: job.id })
    const result = await follow(job, (j) => consumeProgress(j, signal), signal)
    const prev = get().candidates
    const merged = (result.candidates_result?.candidates ?? prev)
      .map((item) => ({ ...item, review: prev.find((p) => p.id === item.id)?.review ?? item.review }))
      .sort(byScore)
    set((st) => ({ candidates: merged, selectedCandidate: st.selectedCandidate ?? merged[0]?.id ?? null }))
    setStatus(`已生成 ${merged.length} 个候选`)
  } finally {
    set({ generationBusy: false })
    genAbort = null
  }
}

/** 对比引擎：同一句台词、同样的参数，用几个引擎各出 n 个候选。 */
export function startComparison(engines: string[]) {
  const s = get()
  if (s.generationBusy || !s.params.text.trim() || !composerReady(s) || engines.length < 2 || !planReady(usePlanners.getState().compare)) return
  void perform(async () => {
    if (s.composerVersions.message) throw new ApiError(409, s.composerVersions.message, { code: 'version_unavailable' })
    const body = { ...requestBody(engines), engines }
    genAbort = new AbortController()
    const signal = genAbort.signal
    set({ generationBusy: true, generateRightTab: 'candidates', candidates: [], selectedCandidate: null, generationJobId: null })
    try {
      const job = await submitComposer('compare', '/compare/jobs', body, body.character, signal)
      recordLocalJob(job.id)
      updateJob(job)
      set({ generationJobId: job.id })
      const result = await follow(job, (j) => consumeProgress(j, signal), signal)
      const list = (result.compare_result?.results.flatMap((r) => r.candidates) ?? get().candidates).slice().sort(byScore)
      set({ candidates: list, selectedCandidate: list[0]?.id ?? null })
      setStatus('对比完成')
    } finally {
      set({ generationBusy: false })
      genAbort = null
    }
  })
}

export function stopGeneration() {
  genAbort?.abort()
  const job = get().jobs.find((j) => j.id === get().generationJobId && isActive(j))
  if (job) void perform(() => cancelJob(job))
  setStatus('已停止等待')
}
