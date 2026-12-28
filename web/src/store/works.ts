import { ApiError, follow, getJSON, isActive, request, sendJSON } from '../api/client.ts'
import type { AudioItem, Engine, Job, ModelVersion, Work, WorkLine, WorkLineIn, WorkList } from '../api/types.ts'
import { submitPlanned } from '../planner.ts'
import { engineList, preferredEngine } from './engines.ts'
import { cancelJob, consumeProgress, recordLocalJob, triggerBlobDownload } from './jobsAndMedia.ts'
import { get, navigate, perform, save, set, setStatus } from './state.ts'
import type { SortPref, State } from './types.ts'

export function lineInput(l: WorkLine): WorkLineIn {
  const { candidates: _c, picked: _p, id, ...rest } = l
  return { ...rest, id: id.startsWith('draft-') ? null : id }
}
/** 候选是否按这一行当前的台词和声音设置生成。 */
export function lineMatches(line: WorkLine, audio: AudioItem) {
  return audio.text === line.text && audio.character === line.character && audio.engine === line.engine
    && audio.text_lang === line.lang && (!line.ref_id || audio.ref_id === line.ref_id)
}
export function synthesisKey(l: WorkLine): string {
  const v = { ...lineInput(l), id: null, pause_after: 0 } as Record<string, unknown>
  return JSON.stringify(Object.keys(v).sort().map((k) => [k, v[k]]))
}

function persistWorkState() {
  save('obsoleteWorkCandidates', get().obsoleteCandidates)
  save('staleWorkLines', get().staleLines)
  save('dirtyWorkRenders', get().dirtyRenders)
}
export function invalidateRender(workId?: string) {
  const id = workId ?? get().work?.id
  if (!id) return
  set((s) => ({
    dirtyRenders: s.dirtyRenders.includes(id) ? s.dirtyRenders : [...s.dirtyRenders, id],
    work: s.work?.id === id ? { ...s.work, render: null } : s.work,
  }))
  persistWorkState()
}
function clearStale(workId: string, lineIds: string[]) {
  set((s) => ({ staleLines: { ...s.staleLines, [workId]: (s.staleLines[workId] ?? []).filter((id) => !lineIds.includes(id)) } }))
  persistWorkState()
}
export function needsRegeneration(s: State, line: WorkLine) {
  return (s.staleLines[s.work?.id ?? ''] ?? []).includes(line.id) || !line.picked
}
export function canPick(s: State, audio: AudioItem, line: WorkLine) {
  return lineMatches(line, audio) && !(s.obsoleteCandidates[s.work?.id ?? '']?.[line.id] ?? []).includes(audio.id)
}

export function changeLine(value: WorkLine) {
  const w = get().workSaving ? null : get().work
  if (!w) return
  const old = w.lines.find((l) => l.id === value.id)
  if (!old) return
  if (synthesisKey(old) !== synthesisKey(value)) {
    set((s) => {
      const rows = s.obsoleteCandidates[w.id] ?? {}
      const oldIds = old.candidates.map((c) => c.id)
      return {
        staleLines: { ...s.staleLines, [w.id]: [...new Set([...(s.staleLines[w.id] ?? []), value.id])] },
        obsoleteCandidates: oldIds.length
          ? { ...s.obsoleteCandidates, [w.id]: { ...rows, [value.id]: [...new Set([...(rows[value.id] ?? []), ...oldIds])] } }
          : s.obsoleteCandidates,
      }
    })
  }
  set({ work: { ...w, lines: w.lines.map((l) => (l.id === value.id ? value : l)) }, workDirty: true })
  invalidateRender()
}
export function setWorkTitle(title: string) {
  const w = get().workSaving ? null : get().work
  if (w) set({ work: { ...w, title }, workDirty: true })
}
export function setLines(lines: WorkLine[]) {
  const w = get().workSaving ? null : get().work
  if (!w) return
  set({ work: { ...w, lines }, workDirty: true })
  invalidateRender()
}
export function removeLine(id: string) {
  const w = get().workSaving ? null : get().work
  if (!w) return
  set((s) => ({ selectedLines: s.selectedLines.filter((x) => x !== id) }))
  setLines(w.lines.filter((l) => l.id !== id))
}
export function addLine(defaultVersion?: ModelVersion | null) {
  const w = get().workSaving ? null : get().work
  if (!w) return
  const s = get()
  const character = s.params.character
  const v = defaultVersion !== undefined ? defaultVersion : (s.composerVersions.character === character
    ? s.composerVersions.rows.find((r) => r.recommended) ?? s.composerVersions.rows[0]
    : null)
  const fallbackEngine = preferredEngine(s.commonModels, engineList(s))
  const line: WorkLine = {
    id: `draft-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`,
    character,
    text: '',
    engine: (v?.engine ?? fallbackEngine) as Engine,
    ref_id: null,
    emotion: null,
    gpt: v?.gpt ?? null,
    sovits: v?.sovits ?? null,
    version: v?.id ?? null,
    top_k: 15,
    top_p: 1,
    temperature: 1,
    repetition_penalty: 1.35,
    seed: -1,
    speed: 1,
    fragment_interval: 0.3,
    aux_ref_ids: [],
    text_split_method: 'cut5',
    sample_steps: null,
    lang: 'ja',
    pause_after: 0.5,
    candidates: [],
    picked: null,
  }
  setLines([...w.lines, line])
}
export function toggleLineSelected(id: string, on: boolean) {
  set((s) => ({ selectedLines: on ? [...new Set([...s.selectedLines, id])] : s.selectedLines.filter((x) => x !== id) }))
}

export function setWorksSort(worksSort: SortPref) {
  save('sort:works', worksSort)
  set({ worksSort })
  return loadWorks()
}
let worksSeq = 0
export async function loadWorks(signal?: AbortSignal) {
  const n = ++worksSeq
  const { sort, order } = get().worksSort
  const list = await getJSON<WorkList>('/works', { signal, query: { sort, order } })
  if (n === worksSeq) set({ works: list.works })
}
let openSeq = 0
export async function openWork(id: string, signal?: AbortSignal) {
  const n = ++openSeq
  const work = await getJSON<Work>(`/works/${encodeURIComponent(id)}`, { signal })
  if (n !== openSeq) return
  set({ work: get().dirtyRenders.includes(id) ? { ...work, render: null } : work, workDirty: false })
}
export async function switchWork(id: string) {
  const n = ++openSeq
  if (get().workDirty) await saveWork()
  if (n !== openSeq) return
  await openWork(id)
  set({ selectedLines: [] })
}
export async function createWork(title: string) {
  if (get().workDirty) await saveWork()
  const work = await sendJSON<Work>('/works', { title, lines: [] })
  set({ work, workDirty: false, selectedLines: [] })
  await loadWorks()
  return work
}
let saveInFlight: Promise<void> | null = null
let saveAbort: AbortController | null = null
export function saveWork(signal?: AbortSignal): Promise<void> {
  saveInFlight ??= doSave(signal).finally(() => { saveInFlight = null })
  return saveInFlight
}
async function doSave(outer?: AbortSignal) {
  const w = get().work
  if (!w) return
  const ctrl = new AbortController()
  if (outer?.aborted) ctrl.abort(outer.reason)
  outer?.addEventListener('abort', () => ctrl.abort(outer.reason), { once: true })
  const signal = ctrl.signal
  saveAbort = ctrl
  set({ workSaving: true })
  try {
    const saved = await sendJSON<Work>(`/works/${encodeURIComponent(w.id)}`, { title: w.title, lines: w.lines.map(lineInput) }, { method: 'PATCH', signal })
    const ids = new Map(w.lines.map((l, i) => [l.id, saved.lines[i]?.id]))
    set((s) => ({
      selectedLines: s.selectedLines.map((id) => ids.get(id)).filter((x): x is string => !!x),
      staleLines: { ...s.staleLines, [w.id]: (s.staleLines[w.id] ?? []).map((id) => ids.get(id)).filter((x): x is string => !!x) },
      obsoleteCandidates: {
        ...s.obsoleteCandidates,
        [w.id]: Object.fromEntries(Object.entries(s.obsoleteCandidates[w.id] ?? {}).flatMap(([old, audio]) => {
          const id = ids.get(old)
          return id ? [[id, audio]] : []
        })),
      },
      work: s.dirtyRenders.includes(saved.id) ? { ...saved, render: null } : saved,
      workDirty: false,
    }))
    persistWorkState()
    await loadWorks(signal)
  } finally { set({ workSaving: false }); saveAbort = null }
}
export async function deleteWork() {
  const w = get().work
  if (!w) return
  await request(`/works/${encodeURIComponent(w.id)}`, { method: 'DELETE' })
  set((s) => {
    const { [w.id]: _, ...staleLines } = s.staleLines
    const { [w.id]: __, ...obsoleteCandidates } = s.obsoleteCandidates
    return { work: null, workDirty: false, staleLines, obsoleteCandidates, dirtyRenders: s.dirtyRenders.filter((x) => x !== w.id) }
  })
  persistWorkState()
  await loadWorks()
  setStatus('作品已删除')
}

export async function addCandidateToWork(item: AudioItem, workId: string | null, lineId: string | null, newTitle: string) {
  const s = get()
  const draftPosition = s.work?.id === workId && lineId ? s.work.lines.findIndex((l) => l.id === lineId) : -1
  if (s.workDirty) await saveWork()
  const targetId = workId ?? (await createWork(newTitle || '新作品')).id
  let updated: Work
  if (lineId) {
    const resolved = draftPosition >= 0 ? get().work!.lines[draftPosition].id : lineId
    updated = await sendJSON<Work>(`/works/${encodeURIComponent(targetId)}/lines/${encodeURIComponent(resolved)}/candidates`, { audio_id: item.id, pick: true })
    clearStale(targetId, [resolved])
    set((st) => {
      const rows = st.obsoleteCandidates[targetId]
      if (!rows?.[resolved]) return {}
      return { obsoleteCandidates: { ...st.obsoleteCandidates, [targetId]: { ...rows, [resolved]: rows[resolved].filter((id) => id !== item.id) } } }
    })
    persistWorkState()
  } else {
    updated = await sendJSON<Work>(`/works/${encodeURIComponent(targetId)}/lines`, { audio_id: item.id })
  }
  set({ work: updated, workDirty: false, selectedLines: [] })
  invalidateRender(targetId)
  await loadWorks()
  navigate('works')
  setStatus(lineId ? '已挂到该行并选用此音频' : '已加入新行并选用此音频')
}

let workAbort: AbortController | null = null
async function runWork(action: (signal: AbortSignal) => Promise<void>) {
  workAbort = new AbortController()
  set({ workBusy: true })
  try { await action(workAbort.signal) } finally { set({ workBusy: false }); workAbort = null }
}
export function stopWork() {
  workAbort?.abort()
  saveAbort?.abort()
  const id = get().work?.id
  for (const job of get().jobs.filter((j) => isActive(j) && j.target === id)) void perform(() => cancelJob(job))
  setStatus('已停止等待')
}

export function generateWork(lineIds: string[] | null) {
  return perform(() => runWork(async (signal) => {
    const before = get().work
    const positions = lineIds && before ? before.lines.flatMap((l, i) => (lineIds.includes(l.id) ? [i] : [])) : null
    await saveWork(signal)
    const w = get().work
    if (!w) return
    const resolved = positions ? positions.map((i) => w.lines[i].id) : w.lines.map((l) => l.id)
    invalidateRender(w.id)
    const job = await submitPlanned<Job>('work', `/works/${encodeURIComponent(w.id)}/generate`, { line_ids: resolved, n: 3 },
      { signal, task: `生成作品「${w.title}」的候选（${resolved.length} 行）`, retry503: true })
    recordLocalJob(job.id)
    await follow(job, (j) => consumeProgress(j, signal), signal)
    clearStale(w.id, resolved)
    if (get().work?.id === w.id) await openWork(w.id, signal)
    await loadWorks(signal)
    setStatus('作品候选已生成')
  }))
}
export function regenerateLine(line: WorkLine) {
  return perform(() => runWork(async (signal) => {
    await saveWork(signal)
    const w = get().work
    if (!w) return
    invalidateRender(w.id)
    const row = w.lines.findIndex((l) => l.id === line.id) + 1
    const job = await submitPlanned<Job>('work', `/works/${encodeURIComponent(w.id)}/lines/${encodeURIComponent(line.id)}/regenerate`, { n: 3 },
      { signal, task: `重新生成作品「${w.title}」第 ${row} 行`, retry503: true })
    recordLocalJob(job.id)
    await follow(job, (j) => consumeProgress(j, signal), signal)
    clearStale(w.id, [line.id])
    if (get().work?.id === w.id) await openWork(w.id, signal)
    setStatus('该行已重新生成')
  }))
}
export async function pick(audio: AudioItem, line: WorkLine) {
  const w = get().work
  const current = w?.lines.find((l) => l.id === line.id)
  if (!w || !current) return
  if (!canPick(get(), audio, current)) throw new ApiError(0, '这条候选来自旧台词或声音设置，只可试听；请选用当前设置的候选。')
  const updated = await sendJSON<Work>(`/works/${encodeURIComponent(w.id)}/lines/${encodeURIComponent(line.id)}/pick`, { audio_id: audio.id }, { method: 'PUT' })
  set({ work: updated })
  invalidateRender(w.id)
  setStatus('已选用')
}
export function renderWork() {
  return perform(() => runWork(async (signal) => {
    await saveWork(signal)
    const w = get().work
    if (!w) return
    if (w.lines.some((l) => needsRegeneration(get(), l))) throw new ApiError(0, '请先为修改过的台词重新生成候选。')
    const job = await request(`/works/${encodeURIComponent(w.id)}/render`, { method: 'POST', signal }).then((r) => r.json() as Promise<Job>)
    recordLocalJob(job.id)
    await follow(job, (j) => consumeProgress(j, signal), signal)
    set((s) => ({ dirtyRenders: s.dirtyRenders.filter((x) => x !== w.id) }))
    persistWorkState()
    if (get().work?.id === w.id) await openWork(w.id, signal)
    await loadWorks(signal)
    setStatus('渲染完成')
  }))
}

export async function exportFile(path: string, ext: string) {
  const res = await request(path)
  const blob = await res.blob()
  const name = `${get().work?.title ?? '作品'}.${ext}`
  triggerBlobDownload(blob, name)
}
