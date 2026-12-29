import { create } from 'zustand'
import { ApiError, hooks, isAbort, isPreviewMode } from '../api/client.ts'
import type { AudioFormat, CandidatesParams } from '../api/types.ts'
import { player } from '../audio.ts'
import { errMessage, preferredEngine } from './engines.ts'
import {
  characterTabs,
  DEFAULT_TAG_KEYS,
  DEFAULT_TAG_NAMES,
  emptyVersions,
  pages,
  settingsTabs,
  type CharacterTab,
  type GenerateRightTab,
  type PageKey,
  type SettingsTab,
  type State,
} from './types.ts'

export const BASE = typeof import.meta !== 'undefined' && import.meta.env?.BASE_URL ? import.meta.env.BASE_URL : '/ui/'

export function locationState(): {
  page: PageKey
  characterTab: CharacterTab
  settingsTab: SettingsTab
  generateRightTab: GenerateRightTab
} {
  if (typeof location === 'undefined') {
    return { page: 'generate', characterTab: 'versions', settingsTab: 'compute', generateRightTab: 'candidates' }
  }
  const [seg, sub] = location.pathname.slice(BASE.length).split('/')
  if (seg === 'models') return { page: 'characters', characterTab: 'versions', settingsTab: 'compute', generateRightTab: 'candidates' }
  if (seg === 'refs' || seg === 'references') return { page: 'characters', characterTab: 'refs', settingsTab: 'compute', generateRightTab: 'candidates' }
  if (seg === 'blind') return { page: 'characters', characterTab: 'blind', settingsTab: 'compute', generateRightTab: 'candidates' }
  if (seg === 'stats') return { page: 'characters', characterTab: 'stats', settingsTab: 'compute', generateRightTab: 'candidates' }
  if (seg === 'history') return { page: 'generate', characterTab: 'versions', settingsTab: 'compute', generateRightTab: 'history' }
  if (seg === 'characters') {
    const characterTab = (characterTabs.find((t) => t.key === sub)?.key ?? 'versions') as CharacterTab
    return { page: 'characters', characterTab, settingsTab: 'compute', generateRightTab: 'candidates' }
  }
  if (seg === 'settings') {
    const settingsTab = (settingsTabs.find((t) => t.key === sub)?.key ?? 'compute') as SettingsTab
    return { page: 'settings', characterTab: 'versions', settingsTab, generateRightTab: 'candidates' }
  }
  const page = (pages.find((p) => p.key === seg)?.key ?? 'generate') as PageKey
  return { page, characterTab: 'versions', settingsTab: 'compute', generateRightTab: 'candidates' }
}

const hasStorage = () =>
  !isPreviewMode()
  && typeof localStorage !== 'undefined'
  && typeof localStorage.getItem === 'function'
  && typeof localStorage.setItem === 'function'

export const load = <T,>(key: string, fallback: T): T => {
  if (!hasStorage()) return fallback
  try {
    const raw = localStorage.getItem(key)
    if (raw === null) return fallback
    return JSON.parse(raw) as T
  } catch { return fallback }
}
export const loadString = (key: string, fallback: string) => (hasStorage() ? (localStorage.getItem(key) ?? fallback) : fallback)
export const save = (key: string, value: unknown) => {
  if (!hasStorage()) return
  localStorage.setItem(key, JSON.stringify(value))
}
export const saveString = (key: string, value: string) => {
  if (!hasStorage()) return
  localStorage.setItem(key, value)
}

const storedCandidates = Math.min(16, Math.max(1, Math.round(load<number>('pref:defaultCandidates', 6)) || 6))
const storedExportFormatRaw = load<string>('pref:defaultExportFormat', 'wav')
const storedExportFormat: AudioFormat = storedExportFormatRaw === 'flac' || storedExportFormatRaw === 'mp3' ? storedExportFormatRaw : 'wav'
const storedCommonModels = load<string[]>('commonModels', ['v2proplus'])

const initialParams: CandidatesParams = {
  text: 'おはよう。今日はいい天気だね。', character: '', engine: preferredEngine(storedCommonModels), gpt: null, sovits: null, ref_id: null, version: null,
  emotion: null, top_k: 15, top_p: 1, temperature: 1, repetition_penalty: 1.35, seed: -1, speed: 1, fragment_interval: 0.3,
  aux_ref_ids: [], approved: false, text_split_method: 'cut5', sample_steps: null, text_lang: 'ja', format: 'wav', debug: false,
  return_json: true, n: storedCandidates,
}

export const useStore = create<State>(() => ({
  ...locationState(),
  generateMode: 'candidates',
  connected: null, trainingJob: null, started: false, status: '准备就绪', errorMessage: null, playingId: null, playing: false,
  models: [], engineInfos: [], characterPrefs: {}, prefsLoadedFor: null, settingDefaultChars: [], jobs: [], localJobIds: load<string[]>('localJobIds', []),
  devices: [], computeEngines: [], auto: { mode: 'auto', device: null, ask_over: 2, ask_month: 500 }, monthUsed: 0,
  library: null, libraryChecking: false, cloud: null, cloudError: null, systemInfo: null, storage: null, storageLoading: false, computeError: null, computeLoading: false,
  commonModels: storedCommonModels,
  defaultCandidates: storedCandidates,
  defaultExportFormat: storedExportFormat,
  tagKeys: loadString('tagKeys', DEFAULT_TAG_KEYS),
  tagNames: loadString('tagNames', DEFAULT_TAG_NAMES),
  params: initialParams, fixedSeed: false, referenceMode: '默认', emotion: '', genRefs: [], composerVersions: emptyVersions(), composerManual: false,
  composerWeights: [], candidates: [], selectedCandidate: null, generationBusy: false, generationJobId: null,
  history: { total: 0, items: [] },
  works: [], worksSort: load('sort:works', { sort: 'created', order: 'desc' }), work: null, workDirty: false, selectedLines: [],
  staleLines: load('staleWorkLines', {}), obsoleteCandidates: load('obsoleteWorkCandidates', {}), dirtyRenders: load('dirtyWorkRenders', []), workBusy: false, workSaving: false,
  evaluation: null, trainingCatalogLoaded: false, trainOrder: [], evalSets: [],
  blindView: { kind: 'list' }, blindPrefill: null,
}))

export const set = useStore.setState
export const get = useStore.getState

export function setStatus(status: string) { set({ status }) }
export function showError(e: unknown) {
  if (isAbort(e)) return
  const m = errMessage(e)
  set({ errorMessage: m, status: m })
  if (e instanceof ApiError && e.code === 'library_not_selected') navigate('settings', 'library')
}
/** 页面动作的统一入口：错误进错误条和状态栏。 */
export function perform(action: () => Promise<unknown>) {
  return action().catch(showError)
}

player.subscribe(() => set({ playingId: player.currentId, playing: player.playing }))
player.onError = (m) => showError(new Error(m))
hooks.status = setStatus

export function navigate(page: PageKey, subTab?: SettingsTab | CharacterTab) {
  const s = get()
  const nextSettings = page === 'settings' ? ((subTab as SettingsTab | undefined) ?? s.settingsTab) : s.settingsTab
  const nextCharacter = page === 'characters' ? ((subTab as CharacterTab | undefined) ?? s.characterTab) : s.characterTab
  if (s.page === page && nextSettings === s.settingsTab && nextCharacter === s.characterTab) return
  const path = page === 'generate' ? ''
    : page === 'settings' ? `settings/${nextSettings}`
      : page === 'characters' ? `characters/${nextCharacter}`
        : page
  if (typeof history !== 'undefined' && typeof location !== 'undefined') {
    history.pushState(null, '', BASE + path + location.search)
  }
  set({ page, settingsTab: nextSettings, characterTab: nextCharacter })
}
if (typeof window !== 'undefined') {
  window.addEventListener('popstate', () => set(locationState()))
}

export function setDefaultCandidates(n: number) {
  const clamped = Math.min(16, Math.max(1, Math.round(n) || 6))
  save('pref:defaultCandidates', clamped)
  set((s) => ({ defaultCandidates: clamped, params: { ...s.params, n: clamped } }))
}
export function setDefaultExportFormat(format: AudioFormat) {
  save('pref:defaultExportFormat', format)
  set({ defaultExportFormat: format })
}
export function setTagShortcuts(tagKeys: string, tagNames: string) {
  saveString('tagKeys', tagKeys)
  saveString('tagNames', tagNames)
  set({ tagKeys, tagNames })
}
