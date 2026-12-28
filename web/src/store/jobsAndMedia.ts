import { follow, getJSON, isActive, jobKindLabel, request, sendJSON } from '../api/client.ts'
import type { AudioFormat, AudioItem, Job, Ref, Review, ReviewIn } from '../api/types.ts'
import { player } from '../audio.ts'
import { loadComposerVersions } from './composer.ts'
import { refreshDevices, scheduleDevicesRefresh } from './connection.ts'
import { byScore, characterName } from './engines.ts'
import { get, perform, save, set, setStatus, showError } from './state.ts'
import { refreshTrainingCatalog } from './trainingAndBlind.ts'
import type { ReviewPatch, State } from './types.ts'

// ───────── 任务进度与监控

export async function consumeProgress(job: Job, signal?: AbortSignal) {
  updateJob(job)
  const s = get()
  if (job.id === s.generationJobId) {
    for (const item of job.completed) {
      if (get().candidates.some((c) => c.id === item.audio_id)) continue
      const audio = await getJSON<AudioItem>(`/audio/${encodeURIComponent(item.audio_id)}/meta`, { signal })
      if (get().generationJobId !== job.id || get().candidates.some((c) => c.id === audio.id)) continue
      const list = [...get().candidates, audio].sort(byScore)
      set((st) => ({ candidates: list, selectedCandidate: st.selectedCandidate ?? list[0].id }))
    }
  } else if (s.work?.id === job.target) {
    for (const item of job.completed) {
      const lineId = item.line_id
      const line = get().work?.lines.find((l) => l.id === lineId)
      if (!lineId || !line || line.candidates.some((c) => c.id === item.audio_id)) continue
      const audio = await getJSON<AudioItem>(`/audio/${encodeURIComponent(item.audio_id)}/meta`, { signal })
      const w = get().work
      if (w?.id !== job.target) continue
      set({
        work: {
          ...w,
          lines: w.lines.map((l) => (l.id === lineId && !l.candidates.some((c) => c.id === audio.id)
            ? { ...l, candidates: [...l.candidates, audio].sort(byScore) }
            : l)),
        },
      })
    }
  }
}

export function recordLocalJob(id: string) {
  const ids = [...new Set([...get().localJobIds, id])]
  save('localJobIds', ids)
  set({ localJobIds: ids })
}

export function updateJob(job: Job) {
  let shouldRefreshDevices = false
  set((s) => {
    const prev = s.jobs.find((j) => j.id === job.id)
    const active = isActive(job)
    const wasActive = prev ? isActive(prev) : false
    if ((!wasActive && active) || (wasActive && !active) || (wasActive && active && prev?.status !== job.status)) {
      shouldRefreshDevices = true
    }
    const jobs = prev ? s.jobs.map((j) => (j.id === job.id ? job : j)) : [job, ...s.jobs]
    return active && s.localJobIds.includes(job.id) ? { jobs, status: job.stage || s.status } : { jobs }
  })
  if (shouldRefreshDevices) scheduleDevicesRefresh()
}

const monitors = new Set<string>()
export function monitor(job: Job) {
  if (monitors.has(job.id)) return
  monitors.add(job.id)
  follow(job, (j) => consumeProgress(j))
    .then(async (result) => {
      if (get().localJobIds.includes(job.id)) setStatus(`${jobKindLabel[result.kind] ?? result.kind}完成`)
      if (result.kind === 'train' || result.kind === 'sweep') await refreshTrainingCatalog()
      if (['train', 'sweep', 'eval'].includes(result.kind) && get().models.some((m) => m.slug === get().params.character)) await loadComposerVersions()
      if (result.kind === 'bench') await refreshDevices()
    })
    .catch((error) => { if (get().localJobIds.includes(job.id)) showError(error) })
    .finally(() => monitors.delete(job.id))
}

/** 训练、扫参、评测结束的次数：页面据此刷新模型版本。 */
export const modelCompletionKey = (s: State) =>
  s.jobs.filter((j) => !isActive(j) && ['train', 'sweep', 'eval'].includes(j.kind)).map((j) => j.id + j.status).join('|')

export async function cancelJob(job: Job) {
  const cancelled = await sendJSON<Job>(`/jobs/${encodeURIComponent(job.id)}/cancel`, undefined)
  updateJob(cancelled)
}

export async function trackJob(id: string) {
  const job = await getJSON<Job>(`/jobs/${encodeURIComponent(id)}`)
  updateJob(job)
  if (isActive(job)) monitor(job)
}

export function selectCandidate(offset: number) {
  const { candidates, selectedCandidate } = get()
  if (!candidates.length) return
  const cur = Math.max(0, candidates.findIndex((c) => c.id === selectedCandidate))
  set({ selectedCandidate: candidates[Math.min(Math.max(0, cur + offset), candidates.length - 1)].id })
}

// ───────── 播放 & 下载

export function triggerBlobDownload(blob: Blob, name: string) {
  const href = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = href
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(href), 10_000)
  setStatus(`已导出：${name}`)
}

export function playAudio(id: string, path: string, label = '正在播放') {
  if (player.currentId === id) { player.toggle(); return }
  player.play(id, path)
  setStatus(label)
}
export const playItem = (item: AudioItem) => playAudio(item.id, item.audio_url)

export function playReference(ref: Ref, restart = true) {
  const id = 'ref-' + ref.id
  if (!restart && player.currentId === id) { player.toggle(); return }
  player.play(id, `${ref.audio_url}?format=mp3`, true)
  setStatus(`正在试听参考：${ref.id}`)
}

export async function exportAudioItem(item: AudioItem, format?: AudioFormat) {
  const fmtExt = format ?? get().defaultExportFormat
  const res = await request(`${item.audio_url}`, { query: { format: fmtExt } })
  const blob = await res.blob()
  const name = `${characterName(item.character)}-${item.id.slice(0, 8)}.${fmtExt}`
  triggerBlobDownload(blob, name)
}

// ───────── review

const reviewQueues = new Map<string, Promise<unknown>>()
const savedReviews = new Map<string, Review>()
const applyReview = (id: string, r: Review | null) => {
  const apply = (a: AudioItem) => (a.id === id ? { ...a, review: r } : a)
  set((s) => ({
    candidates: s.candidates.map(apply),
    history: { ...s.history, items: s.history.items.map(apply) },
    work: s.work && { ...s.work, lines: s.work.lines.map((l) => ({ ...l, candidates: l.candidates.map(apply) })) },
  }))
}
function listedReviews(id: string): Review[] {
  const s = get()
  const all = [...s.candidates, ...s.history.items, ...(s.work?.lines.flatMap((l) => l.candidates) ?? [])]
  return all.flatMap((a) => (a.id === id && a.review ? [a.review] : []))
}
export function clearReview(item: AudioItem) {
  const next = (reviewQueues.get(item.id) ?? Promise.resolve()).then(() => perform(async () => {
    const newest = [savedReviews.get(item.id), ...listedReviews(item.id), item.review]
      .filter((r): r is Review => !!r).map((r) => r.updated).sort().at(-1) ?? ''
    await request(`/audio/${encodeURIComponent(item.id)}/review`, { method: 'DELETE' })
    savedReviews.set(item.id, { audio_id: item.id, updated: newest + '~', rating: null, verdict: null, tags: [], note: '' })
    applyReview(item.id, null)
    setStatus('评价已清除')
  }))
  reviewQueues.set(item.id, next)
  return next
}
export function review(item: AudioItem, patch: ReviewPatch) {
  const next = (reviewQueues.get(item.id) ?? Promise.resolve()).then(() => perform(async () => {
    const candidatesForBase = [savedReviews.get(item.id), ...listedReviews(item.id), item.review].filter((r): r is Review => !!r)
    const cur = candidatesForBase.sort((a, b) => b.updated.localeCompare(a.updated))[0]
    const tags = cur?.tags ?? []
    const body: ReviewIn = {
      rating: 'rating' in patch ? patch.rating : cur?.rating ?? null,
      verdict: cur?.verdict ?? null,
      tags: 'toggleTag' in patch
        ? (tags.includes(patch.toggleTag) ? tags.filter((t) => t !== patch.toggleTag) : [...tags, patch.toggleTag])
        : tags,
      note: cur?.note ?? '',
    }
    const r = await sendJSON<Review>(`/audio/${encodeURIComponent(item.id)}/review`, body)
    savedReviews.set(item.id, r)
    applyReview(item.id, r)
    setStatus('评价已保存')
  }))
  reviewQueues.set(item.id, next)
  return next
}

export function rateSelected(rating: number) {
  const { candidates, selectedCandidate } = get()
  const item = candidates.find((c) => c.id === selectedCandidate)
  if (item) void review(item, { rating })
}

// ───────── 参考库

let tagQueue: Promise<unknown> = Promise.resolve()
const writtenTags = new Map<string, string[]>()
export function queueTag(refs: () => Ref[], setRef: (r: Ref) => void, ref: Ref, tag: string, remove = false) {
  tagQueue = tagQueue.then(() => perform(async () => {
    const base = refs().find((r) => r.id === ref.id)?.tags ?? writtenTags.get(ref.id) ?? ref.tags
    const tags = remove ? base.filter((t) => t !== tag) : [...new Set([...base, tag])].sort()
    const updated = await sendJSON<Ref>(`/refs/${encodeURIComponent(ref.id)}`, { tags }, { method: 'PUT' })
    writtenTags.set(ref.id, updated.tags)
    setRef(updated)
    setStatus(`标签已保存：${tags.join('、')}`)
  }))
  return tagQueue
}
