import { ApiError, getJSON, isActive, request, sendJSON } from '../api/client.ts'
import type {
  AutoSettings,
  CloudInfo,
  ComputeDevice,
  ComputeList,
  Health,
  Job,
  JobList,
  LibraryInfo,
  ModelsResponse,
  StorageOverview,
  SystemInfo,
} from '../api/types.ts'
import { cloudStatusSummary, deviceStatus } from '../display.ts'
import { checkVersions } from '../versions.ts'
import { applyDefaults } from './composer.ts'
import { errMessage } from './engines.ts'
import { monitor, recordLocalJob, updateJob } from './jobsAndMedia.ts'
import { get, save, set, setStatus, showError } from './state.ts'
import type { State } from './types.ts'

// ───────── 连接

let healthFailures = 0
/** 每 15 秒查一次 /health；连续两次失败算主控不在线。连上后第一次加载数据，之后刷新设备和资料库状态。 */
export async function refreshConnection() {
  let health: Health
  try {
    health = await getJSON<Health>('/health', { retry503: false, signal: AbortSignal.timeout(8000) })
  } catch {
    healthFailures += 1
    if (healthFailures >= 2 || get().connected === null) set({ connected: false })
    return
  }
  healthFailures = 0
  set({ connected: health.status === 'ok', trainingJob: health.training_job ?? null })
  if (health.training_job) setStatus(`正在训练：${health.training_job}`)
  if (!get().connected) return
  if (!get().started) { await loadInitial(); return }
  try {
    await refreshDevices()
    set({ library: await getJSON<LibraryInfo>('/library', { retry503: false }) })
  } catch (e) { set({ computeError: errMessage(e) }) }
}

async function loadInitial() {
  if (get().started) return
  set({ started: true })
  try {
    await reloadModels()
    const list = await getJSON<JobList>('/jobs')
    // 合并而不是替换：训练页可能已经先载入了训练任务
    for (const job of list.jobs) updateJob(job)
    for (const job of list.jobs.filter(isActive)) monitor(job)
  } catch (e) { set({ started: false }); showError(e) }
  void refreshCompute()
  void checkVersions()
}

export async function reloadModels(resetSelection = true) {
  const result = await getJSON<ModelsResponse>('/models')
  set((s) => {
    const nextPrefs = { ...s.characterPrefs }
    for (const c of result.characters) {
      if (c.prefs) nextPrefs[c.slug] = c.prefs
    }
    return { models: result.characters, engineInfos: result.engines ?? [], characterPrefs: nextPrefs }
  })
  if (resetSelection) applyDefaults()
}

// ───────── 算力、资料库、云端 GPU

let devicesSeq = 0
export async function refreshDevices() {
  const seq = ++devicesSeq
  const value = await getJSON<ComputeList>('/compute', { retry503: false })
  if (seq !== devicesSeq) return
  set({ devices: value.devices, computeEngines: value.engines, auto: value.auto, monthUsed: value.month_used })
}
let devicesRefreshQueued = false
export function scheduleDevicesRefresh() {
  if (devicesRefreshQueued) return
  devicesRefreshQueued = true
  queueMicrotask(() => {
    devicesRefreshQueued = false
    if (!get().connected) return
    void refreshDevices().catch(() => {})
  })
}
let storageSeq = 0
/** 读取资料库与主控本机存储占用；老主控返回 404 时静默降级不报错。 */
export async function refreshStorage(refresh = false) {
  const n = ++storageSeq
  set({ storageLoading: true })
  try {
    const storage = await getJSON<StorageOverview>('/system/storage', {
      query: { refresh: refresh || undefined },
      retry503: false,
    })
    if (n !== storageSeq) return storage
    set({ storage })
    return storage
  } catch (e) {
    if (n !== storageSeq) return null
    if (e instanceof ApiError && e.status === 404) {
      set({ storage: null })
      return null
    }
    if (refresh) showError(e)
    return null
  } finally {
    if (n === storageSeq) set({ storageLoading: false })
  }
}
/** 云端 GPU 信息：按发出顺序写入，晚回来的旧请求不覆盖已经显示的新结果。signal 中止时什么都不写。 */
let cloudSent = 0
let cloudShown = 0
export async function refreshCloud(refresh = false, signal?: AbortSignal) {
  const n = ++cloudSent
  const timeout = AbortSignal.timeout(200_000)
  try {
    const cloud = await getJSON<CloudInfo>('/cloud', { query: { refresh: refresh || undefined }, retry503: false, signal: signal ? AbortSignal.any([signal, timeout]) : timeout })
    if (signal?.aborted || n < cloudShown) return
    cloudShown = n
    set({ cloud, cloudError: null })
  } catch {
    if (signal?.aborted || n < cloudShown) return
    set({ cloudError: '云端 GPU 信息暂时取不到' })
  }
}
/** Cancel the active add-cloud login: terminates it before commit, or removes a newly added account after probe release. */
export async function cancelCloudLogin(loginId: string) {
  await request(`/cloud/accounts/login/${encodeURIComponent(loginId)}`, { method: 'DELETE', retry503: false }).catch(showError)
  await refreshCloud()
}
/** 打开设置时：设备、资料库、云端 GPU、本机信息都刷新一遍。 */
export async function refreshCompute(refreshAccounts = false) {
  set({ computeLoading: true, computeError: null })
  try {
    await Promise.all([
      refreshDevices().catch((e) => set({ computeError: errMessage(e) })),
      getJSON<LibraryInfo>('/library', { retry503: false }).then((library) => set({ library })).catch((e) => set({ computeError: errMessage(e) })),
      refreshCloud(refreshAccounts),
      getJSON<SystemInfo>('/system/info', { retry503: false }).then((systemInfo) => set({ systemInfo })).catch(() => {}),
    ])
  } finally { set({ computeLoading: false }) }
}
export async function rescanLibrary() {
  set({ libraryChecking: true })
  try { set({ library: await sendJSON<LibraryInfo>('/library/rescan', undefined) }) } finally { set({ libraryChecking: false }) }
}
export async function selectLibrary(path: string) {
  set({ library: await sendJSON<LibraryInfo>('/library', { path }), storage: null })
  void refreshStorage(true)
  await reloadModels()
}
export async function claimLibrary() { set({ library: await sendJSON<LibraryInfo>('/library/claim', undefined) }) }
export async function saveAuto(value: AutoSettings) {
  set({ auto: await sendJSON<AutoSettings>('/compute/auto', value, { method: 'PUT' }) })
}
export async function patchDevice(id: string, fields: Record<string, unknown>) {
  await sendJSON<ComputeDevice>(`/compute/devices/${encodeURIComponent(id)}`, fields, { method: 'PATCH' })
  await refreshDevices()
}
export async function removeDevice(id: string) {
  await request(`/compute/devices/${encodeURIComponent(id)}`, { method: 'DELETE', retry503: false })
  await refreshDevices()
}
export async function benchmark(device: string, engine?: string) {
  const job = await sendJSON<Job>('/bench', { device, quick: false, ...(engine ? { engines: [engine] } : {}) })
  recordLocalJob(job.id)
  updateJob(job)
  monitor(job)
}
export function setCommonModels(list: string[]) {
  save('commonModels', list)
  set({ commonModels: list })
}
/** 状态栏：「资料库已同步 · mini 空闲 · 云端 GPU 未开」（活跃时显示具体云端卡状态，热机时显示保留中）。 */
export function computeSummary(s: State) {
  if (!s.connected) return '主控不在线'
  const items: string[] = []
  if (s.library?.selected) items.push(s.libraryChecking ? '资料库正在同步' : '资料库已同步')
  for (const d of s.devices.filter((x) => x.type !== 'cloud')) items.push(`${d.name} ${deviceStatus(d)}`)
  items.push(cloudStatusSummary(s.devices).barText)
  return items.join(' · ')
}
