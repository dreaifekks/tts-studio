import { getJSON, sendJSON } from '../api/client.ts'
import type {
  CandidatesParams,
  CharacterPrefs,
  CharacterPrefsPatch,
  CharacterSynthParams,
  SplitMethod,
  TextLang,
} from '../api/types.ts'
import { characterName } from './engines.ts'
import { get, set, setStatus, showError } from './state.ts'
import { DEFAULT_SYNTH_PARAMS } from './types.ts'

// ───────── 角色偏好（prefs）

let prefsSeq = 0
/** 每次用户修改合成参数、切角色、复用或重置时递增；用于丢弃过期的重置响应。 */
let composerParamsEpoch = 0
/** 仅复用历史参数（reuseAudioParams）时阻止下一次自动 prefs 覆盖表单。 */
let suppressPrefsForSlug: string | null = null
/** 自上次切换角色以来用户在表单里明确编辑过的字段；prefs GET 返回时只跳过这些字段，未编辑字段仍应用目标角色 prefs。 */
export const editedKeysSinceCharSwitch = new Set<keyof CandidatesParams>()
let editedRefModeSinceCharSwitch = false

export function bumpComposerParamsEpoch() { composerParamsEpoch += 1 }
export function getComposerParamsEpoch() { return composerParamsEpoch }
export function setSuppressPrefsForSlug(slug: string | null) { suppressPrefsForSlug = slug }
export function setEditedRefModeSinceCharSwitch(value: boolean) { editedRefModeSinceCharSwitch = value }
export function resetComposerEditTracking(suppressSlug: string | null = null) {
  composerParamsEpoch += 1
  suppressPrefsForSlug = suppressSlug
  editedKeysSinceCharSwitch.clear()
  editedRefModeSinceCharSwitch = false
}

export const SYNTH_PARAM_KEYS: (keyof CandidatesParams)[] = [
  'speed', 'fragment_interval', 'top_k', 'top_p', 'temperature', 'repetition_penalty',
  'text_split_method', 'sample_steps', 'text_lang',
]
export const SYNTH_OR_REF_KEYS = new Set<keyof CandidatesParams>([
  ...SYNTH_PARAM_KEYS, 'ref_id', 'aux_ref_ids',
])

const refPatchSeq = new Map<string, number>()
const pendingRefPatches = new Map<string, { patch: CharacterPrefsPatch; timer: ReturnType<typeof setTimeout> }>()
const inFlightPrefsPatch = new Map<string, Promise<unknown>>()

/** 按角色 slug 串行化 prefs PATCH 写入，并让同角色的 GET 能在途 PATCH 完成后再读。 */
function enqueuePrefsWrite<T>(slug: string, run: () => Promise<T>): Promise<T> {
  const prev = inFlightPrefsPatch.get(slug) ?? Promise.resolve()
  const next = prev.catch(() => {}).then(run)
  const tracked = next.finally(() => {
    if (inFlightPrefsPatch.get(slug) === tracked) inFlightPrefsPatch.delete(slug)
  })
  inFlightPrefsPatch.set(slug, tracked)
  return next
}

function dispatchRefPrefsPatch(slug: string, patch: CharacterPrefsPatch) {
  const seq = (refPatchSeq.get(slug) ?? 0) + 1
  refPatchSeq.set(slug, seq)
  return enqueuePrefsWrite(slug, () =>
    sendJSON<CharacterPrefs>(`/characters/${encodeURIComponent(slug)}/prefs`, patch, { method: 'PATCH' })
      .then((prefs) => {
        if (refPatchSeq.get(slug) !== seq) return prefs
        set((s) => ({
          characterPrefs: { ...s.characterPrefs, [slug]: prefs },
          models: s.models.map((m) => (m.slug === slug ? { ...m, default_ref: prefs.default_ref ?? null, prefs } : m)),
        }))
        return prefs
      })
      .catch((e) => {
        showError(e)
        return null
      }),
  )
}

/** 切角色或保存/重置前，立即发出待写入的参考 prefs 变更。 */
export function flushRefPrefsPatch(slug?: string) {
  const targets = slug ? (pendingRefPatches.has(slug) ? [slug] : []) : [...pendingRefPatches.keys()]
  const promises: Promise<unknown>[] = []
  for (const key of targets) {
    const entry = pendingRefPatches.get(key)
    if (!entry) continue
    clearTimeout(entry.timer)
    pendingRefPatches.delete(key)
    promises.push(dispatchRefPrefsPatch(key, entry.patch))
  }
  return Promise.all(promises)
}

/** 参考/辅参选择防抖写入（200ms 合并、带序号保护、失败进错误条）。 */
export function queueRefPrefsPatch(slug: string, patch: Pick<CharacterPrefsPatch, 'last_ref_id' | 'aux_ref_ids'>) {
  if (!slug) return
  const existing = pendingRefPatches.get(slug)
  if (existing) clearTimeout(existing.timer)
  const merged: CharacterPrefsPatch = { ...(existing?.patch ?? {}), ...patch }
  const timer = setTimeout(() => {
    const cur = pendingRefPatches.get(slug)
    if (!cur) return
    pendingRefPatches.delete(slug)
    void dispatchRefPrefsPatch(slug, cur.patch)
  }, 200)
  pendingRefPatches.set(slug, { patch: merged, timer })
}

export function synthParamsFromPrefs(prefs?: CharacterPrefs | null) {
  const sp = prefs?.synth_params ?? {}
  return {
    speed: sp.speed ?? DEFAULT_SYNTH_PARAMS.speed,
    fragment_interval: sp.fragment_interval ?? DEFAULT_SYNTH_PARAMS.fragment_interval,
    top_k: sp.top_k ?? DEFAULT_SYNTH_PARAMS.top_k,
    top_p: sp.top_p ?? DEFAULT_SYNTH_PARAMS.top_p,
    temperature: sp.temperature ?? DEFAULT_SYNTH_PARAMS.temperature,
    repetition_penalty: sp.repetition_penalty ?? DEFAULT_SYNTH_PARAMS.repetition_penalty,
    text_split_method: (sp.text_split_method ?? DEFAULT_SYNTH_PARAMS.text_split_method) as SplitMethod,
    sample_steps: sp.sample_steps ?? DEFAULT_SYNTH_PARAMS.sample_steps,
    text_lang: (sp.text_lang ?? DEFAULT_SYNTH_PARAMS.text_lang) as TextLang,
  }
}

export function applyPrefsToParams(
  current: CandidatesParams,
  prefs: CharacterPrefs,
  skipKeys?: ReadonlySet<keyof CandidatesParams>,
): CandidatesParams {
  const sp = synthParamsFromPrefs(prefs)
  const skip = (k: keyof CandidatesParams) => !!skipKeys?.has(k)
  // 无显式 last_ref_id 时保留 ref_id=null（跟随角色默认参考），避免更换默认参考后提交旧默认 ID
  const nextRefId = skip('ref_id') ? current.ref_id : (prefs.last_ref_id ?? null)
  const rawAux = skip('aux_ref_ids') ? (current.aux_ref_ids ?? []) : (prefs.aux_ref_ids ?? [])
  const effectivePrimary = nextRefId ?? prefs.default_ref ?? null
  const nextAux = rawAux.filter((id) => id && id !== effectivePrimary)
  return {
    ...current,
    speed: skip('speed') ? current.speed : sp.speed,
    fragment_interval: skip('fragment_interval') ? current.fragment_interval : sp.fragment_interval,
    top_k: skip('top_k') ? current.top_k : sp.top_k,
    top_p: skip('top_p') ? current.top_p : sp.top_p,
    temperature: skip('temperature') ? current.temperature : sp.temperature,
    repetition_penalty: skip('repetition_penalty') ? current.repetition_penalty : sp.repetition_penalty,
    text_split_method: skip('text_split_method') ? current.text_split_method : sp.text_split_method,
    sample_steps: skip('sample_steps') ? current.sample_steps : sp.sample_steps,
    text_lang: skip('text_lang') ? current.text_lang : sp.text_lang,
    ref_id: nextRefId,
    aux_ref_ids: nextAux,
  }
}

export async function loadCharacterPrefs(slug: string, { applyToComposer = true }: { applyToComposer?: boolean } = {}) {
  if (!slug) return null
  const n = ++prefsSeq
  // 等待同角色任何待写或在途的 PATCH 完成后再 GET，防止快速 A→B→A 读回旧主参考
  await flushRefPrefsPatch(slug)
  while (inFlightPrefsPatch.has(slug)) {
    await inFlightPrefsPatch.get(slug)!.catch(() => {})
  }
  if (applyToComposer && (n !== prefsSeq || get().params.character !== slug)) return null
  const patchSeqBeforeGet = refPatchSeq.get(slug) ?? 0
  const prefs = await getJSON<CharacterPrefs>(`/characters/${encodeURIComponent(slug)}/prefs`)
  const cacheFresh = (refPatchSeq.get(slug) ?? 0) === patchSeqBeforeGet
  set((s) => {
    const models = cacheFresh
      ? s.models.map((m) => (m.slug === slug ? { ...m, default_ref: prefs.default_ref ?? m.default_ref, prefs } : m))
      : s.models
    const nextPrefs = cacheFresh ? { ...s.characterPrefs, [slug]: prefs } : s.characterPrefs
    if (!applyToComposer || n !== prefsSeq || s.params.character !== slug) {
      return { models, characterPrefs: nextPrefs }
    }
    if (suppressPrefsForSlug === slug) {
      suppressPrefsForSlug = null
      return { models, characterPrefs: nextPrefs, prefsLoadedFor: slug }
    }
    const keepRefMode = editedRefModeSinceCharSwitch || editedKeysSinceCharSwitch.has('ref_id')
    return {
      models,
      characterPrefs: nextPrefs,
      prefsLoadedFor: slug,
      ...(keepRefMode ? {} : { referenceMode: prefs.last_ref_id ? '参考库' : '默认', emotion: '' }),
      params: applyPrefsToParams(s.params, prefs, editedKeysSinceCharSwitch),
    }
  })
  return prefs
}

export async function patchCharacterPrefs(slug: string, body: CharacterPrefsPatch) {
  await flushRefPrefsPatch(slug)
  const seq = (refPatchSeq.get(slug) ?? 0) + 1
  refPatchSeq.set(slug, seq)
  const prefs = await enqueuePrefsWrite(slug, () =>
    sendJSON<CharacterPrefs>(`/characters/${encodeURIComponent(slug)}/prefs`, body, { method: 'PATCH' }),
  )
  if (refPatchSeq.get(slug) === seq) {
    set((s) => {
      const syncDefaultRef = 'default_ref' in body
        && s.params.character === slug
        && !prefs.last_ref_id
        && s.referenceMode === '默认'
      return {
        characterPrefs: { ...s.characterPrefs, [slug]: prefs },
        models: s.models.map((m) => (m.slug === slug ? { ...m, default_ref: prefs.default_ref ?? null, prefs } : m)),
        ...(syncDefaultRef
          ? {
            params: {
              ...s.params,
              ref_id: null,
              aux_ref_ids: (s.params.aux_ref_ids ?? []).filter((id) => id && id !== prefs.default_ref),
            },
          }
          : {}),
      }
    })
  }
  return prefs
}

export async function saveComposerParamsAsDefault() {
  const { params } = get()
  const targetSlug = params.character
  const synth_params: CharacterSynthParams = {
    speed: params.speed,
    fragment_interval: params.fragment_interval,
    top_k: params.top_k,
    top_p: params.top_p,
    temperature: params.temperature,
    repetition_penalty: params.repetition_penalty,
    text_split_method: params.text_split_method as SplitMethod,
    sample_steps: params.sample_steps ?? null,
    text_lang: params.text_lang as TextLang,
  }
  await patchCharacterPrefs(targetSlug, { synth_params })
  setStatus(`已将当前参数存为 ${characterName(targetSlug)} 的默认设置`)
}

export async function resetComposerParamsToDefault() {
  const targetSlug = get().params.character
  const startEpoch = ++composerParamsEpoch
  for (const k of SYNTH_PARAM_KEYS) editedKeysSinceCharSwitch.add(k)
  await patchCharacterPrefs(targetSlug, { reset_synth_params: true })
  // 响应返回前核对当前活跃角色未改变且未发生新的本地修改
  if (get().params.character === targetSlug && composerParamsEpoch === startEpoch) {
    set((s) => ({
      params: {
        ...s.params,
        ...DEFAULT_SYNTH_PARAMS,
      },
    }))
  }
  setStatus(`已恢复 ${characterName(targetSlug)} 的默认合成参数`)
}
