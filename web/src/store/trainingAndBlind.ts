import { getJSON, isActive } from '../api/client.ts'
import type { BlindSide, ComboEval, Engine, EvalSetList, Job, JobList, TrainEval, TrainRequest } from '../api/types.ts'
import { displayEngine } from '../display.ts'
import { submitPlanned } from '../planner.ts'
import { goToGenerate, setActiveCharacter } from './composer.ts'
import { reloadModels } from './connection.ts'
import { monitor, recordLocalJob, updateJob } from './jobsAndMedia.ts'
import { get, navigate, set, setStatus } from './state.ts'
import type { BlindView, SortPref, State } from './types.ts'

// ───────── 训练

export async function refreshTrainingCatalog() {
  set({ trainingCatalogLoaded: false })
  await reloadModels(false)
  set({ trainingCatalogLoaded: true })
}
export function isDeletedTrainingCharacter(s: State, job: Job) {
  return job.kind === 'train' && job.status === 'succeeded' && s.trainingCatalogLoaded && !s.models.some((m) => m.slug === job.target)
}
let trainSeq = 0
export async function loadTrainingJobs(sort: SortPref) {
  const n = ++trainSeq
  await refreshTrainingCatalog()
  const query = { limit: 500, sort: sort.sort === 'kind' ? 'created' : sort.sort, order: sort.order }
  const [train, sweep] = await Promise.all([
    getJSON<JobList>('/jobs', { query: { ...query, kind: 'train' } }),
    getJSON<JobList>('/jobs', { query: { ...query, kind: 'sweep' } }),
  ])
  if (n !== trainSeq) return
  const all = [...train.jobs, ...sweep.jobs.filter((j) => !train.jobs.some((t) => t.id === j.id))]
  const value = (j: Job) => (sort.sort === 'progress' ? j.progress : String({ started: j.started, finished: j.finished, kind: j.kind, status: j.status }[sort.sort] ?? j.created ?? ''))
  all.sort((a, b) => {
    const x = value(a), y = value(b)
    const c = x < y ? -1 : x > y ? 1 : 0
    return sort.order === 'asc' ? c : -c
  })
  set({ trainOrder: all.map((j) => j.id) })
  for (const job of all) { updateJob(job); if (isActive(job)) monitor(job) }
}
export async function submitTraining(body: TrainRequest, lines: number) {
  const job = await submitPlanned<Job>('train', '/train', body, { task: `训练 ${body.slug} · ${displayEngine(body.engine)}（${lines} 句）` })
  recordLocalJob(job.id)
  updateJob(job)
  monitor(job)
  setStatus(`训练已提交：${body.slug}（${lines} 句）`)
}
export async function loadEvaluation(job: Job) {
  await refreshTrainingCatalog()
  if (isDeletedTrainingCharacter(get(), job)) { setStatus('角色已删除'); return }
  set({ evaluation: await getJSON<TrainEval>(`/train/${encodeURIComponent(job.id)}/eval`) })
}
/** 训练评测里「试用」：在合成页用这个组合（手动组合，不是模型版本）。 */
export async function tryCombination(combo: ComboEval, ev: TrainEval) {
  await reloadModels(false)
  if (!get().models.some((m) => m.slug === ev.character)) { setStatus('角色已删除'); return }
  await goToGenerate({
    character: ev.character,
    refId: ev.ref_id,
    manual: { engine: ev.engine as Engine, gpt: combo.gpt, sovits: combo.sovits },
  })
}

export async function loadEvalSets() {
  if (get().evalSets.length) return
  set({ evalSets: (await getJSON<EvalSetList>('/eval-sets')).sets })
}

// ───────── 盲听

export function openBlind(view: BlindView) { set({ blindView: view }) }
export function clearBlindPrefill() { set({ blindPrefill: null }) }
export function startBlindWithSides(character: string, a: BlindSide, b: BlindSide, title?: string) {
  setActiveCharacter(character)
  set({ blindPrefill: { character, a, b, title }, blindView: { kind: 'new' } })
  navigate('characters', 'blind')
}
