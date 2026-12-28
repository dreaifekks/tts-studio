import type {
  AudioItem,
  AutoSettings,
  BlindCombo,
  BlindCreate,
  BlindQuestion,
  BlindResult,
  BlindSide,
  BlindTest,
  BlindVote,
  CharacterPrefs,
  CharacterPrefsPatch,
  DeletedWeight,
  DatasetPreview,
  Job,
  Plan,
  Review,
  ReviewIn,
  SweepGroup,
  SweepPlan,
  SweepRequest,
  SystemVersions,
  Work,
  WorkLine,
  WorkLineIn,
  WorkSummary,
} from '../api/types.ts'
import { createInitialPreviewData, type PreviewData } from './fixtures.ts'
import { createSilentWavBlob, getSilentWavDataUrl } from './wav.ts'

export interface PreviewRequestOptions {
  method?: string
  query?: Record<string, string | number | boolean | undefined | null>
  json?: unknown
  form?: FormData
  signal?: AbortSignal
}

export function isPreviewMode(): boolean {
  if (typeof window === 'undefined') return false
  return new URLSearchParams(window.location.search).get('preview') === '1'
}

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function notFound(detail = '预览模式中未找到该资源'): Response {
  return jsonResponse({ detail }, 404)
}

function workSummary(w: Work): WorkSummary {
  return {
    id: w.id,
    title: w.title,
    created: w.created,
    updated: w.updated,
    n_lines: w.lines.length,
    n_picked: w.lines.filter((l) => !!l.picked).length,
    rendered_at: w.render?.rendered_at ?? null,
  }
}

export interface PreviewRuntime {
  readonly data: PreviewData
  handleRequest(path: string, opts?: PreviewRequestOptions): Promise<Response>
  followJob(initial: Job, update: (job: Job) => Promise<void> | void, signal?: AbortSignal): Promise<Job>
  resolveAudioUrl(src: string): string
}

export function createPreviewRuntime(): PreviewRuntime {
  const data = createInitialPreviewData()
  let seq = 100
  const nextId = (prefix: string) => `${prefix}-${++seq}`
  const blindCombos = new Map<string, { a: BlindCombo; b: BlindCombo }>()
  for (const existing of data.blinds) {
    blindCombos.set(existing.id, {
      a: existing.a ?? { engine: 'v2proplus', gpt: 'alice_v2pp-e15.ckpt', sovits: 'alice_v2pp_e12_s360.pth' },
      b: existing.b ?? { engine: 'v2pro', gpt: 'alice_v2p-e15.ckpt', sovits: 'alice_v2p_e12_s300.pth' },
    })
    if (!existing.revealed) {
      existing.a = null
      existing.b = null
    }
  }

  function resolveBlindCombo(character: string, side: BlindSide | undefined, fallbackIdx: 0 | 1): BlindCombo {
    const vers = data.versions[character] ?? []
    if (side?.version) {
      const matched = vers.find((v) => v.id === side.version)
      if (matched) return { engine: matched.engine, gpt: matched.gpt, sovits: matched.sovits }
    }
    const ch = data.characters.find((c) => c.slug === character)
    const engine = side?.engine ?? Object.keys(ch?.engines ?? {})[fallbackIdx] ?? (fallbackIdx === 0 ? 'v2proplus' : 'v2pro')
    const ew = ch?.engines[engine]
    const gpt = side?.gpt || ew?.default_gpt || ew?.gpt[0]?.name || `${character}_${engine}.ckpt`
    const sovits = side?.sovits || ew?.default_sovits || ew?.sovits[0]?.name || `${character}_${engine}.pth`
    return { engine, gpt, sovits }
  }

  function makeAudioItem(partial: {
    character: string
    text: string
    text_lang?: AudioItem['text_lang']
    engine: string
    gpt?: string | null
    sovits?: string | null
    ref_id?: string | null
    seed?: number
    speed?: number
    fragment_interval?: number
    aux_ref_ids?: string[]
  }, idx: number): AudioItem {
    const id = nextId('aud-prev')
    return {
      id,
      character: partial.character,
      text: partial.text,
      text_lang: partial.text_lang ?? 'ja',
      engine: partial.engine,
      gpt: partial.gpt ?? `${partial.character}_${partial.engine}.ckpt`,
      sovits: partial.sovits ?? `${partial.character}_${partial.engine}.pth`,
      ref_id: partial.ref_id ?? data.prefs[partial.character]?.default_ref ?? 'ref-alice-calm',
      seed: partial.seed && partial.seed >= 0 ? partial.seed : 5000 + idx + seq,
      speed: partial.speed ?? 1,
      fragment_interval: partial.fragment_interval ?? 0.3,
      aux_ref_ids: partial.aux_ref_ids ?? [],
      top_k: 15,
      top_p: 1,
      temperature: 0.95,
      repetition_penalty: 1.35,
      text_split_method: 'cut5',
      sample_steps: null,
      infer_sec: 0.45,
      synth_wall_sec: 0.5,
      semantic_tokens: 120,
      vram_peak_mb: 1450,
      ratio_vs_ref: [0.52],
      duration: 2.6,
      score: Math.round((0.94 - idx * 0.03) * 100) / 100,
      audio_url: `/preview-audio/${id}.wav`,
      created: new Date().toISOString(),
      review: null,
    }
  }

  function makePlan(deviceId = 'local'): Plan {
    return {
      recommended: deviceId,
      reason_code: 'local_fast_enough',
      reason: '离线预览模式：使用本地模拟结果',
      chosen: deviceId,
      candidates: data.devices.map((d) => ({
        device: d.id,
        name: d.name,
        type: d.type,
        seconds: 6,
        units: d.type === 'cloud' ? 0.15 : 0,
        speed_source: 'measured' as const,
        available: d.status !== 'offline' && d.status !== 'unavailable',
        idle: d.status === 'idle',
        premium: false,
        wake: false,
      })),
      confirm: [],
      month_used: data.monthUsed,
      ask_over: data.auto.ask_over,
      ask_month: data.auto.ask_month,
    } as Plan
  }

  function createJob(kind: Job['kind'], target: string, extra: Partial<Job> = {}): Job {
    const job: Job = {
      id: nextId(`job-${kind}`),
      kind,
      status: 'running',
      target,
      progress: 0.1,
      stage: '离线预览：准备中',
      created: new Date().toISOString(),
      started: new Date().toISOString(),
      finished: null,
      error: null,
      completed: [],
      log_tail: [],
      ...extra,
    }
    data.jobs.unshift(job)
    return job
  }

  async function handleRequest(rawPath: string, opts: PreviewRequestOptions = {}): Promise<Response> {
    const method = (opts.method ?? 'GET').toUpperCase()
    const [pathname, rawQs] = rawPath.split('?')
    const query = new URLSearchParams(rawQs ?? '')
    for (const [k, v] of Object.entries(opts.query ?? {})) {
      if (v !== undefined && v !== null && v !== '') query.set(k, String(v))
    }

    // Audio binary download / preview
    if (
      pathname.startsWith('/preview-audio/')
      || (pathname.startsWith('/audio/') && !pathname.endsWith('/meta') && !pathname.endsWith('/review'))
      || /^\/refs\/[^/]+\/audio$/.test(pathname)
      || /^\/blind\/[^/]+\/questions\/[^/]+\/(left|right)\/audio$/.test(pathname)
      || /^\/works\/[^/]+\/export/.test(pathname)
    ) {
      if (pathname.endsWith('.srt') || query.get('format') === 'srt') {
        return new Response('1\n00:00:00,000 --> 00:00:02,000\n离线预览字幕\n', { status: 200, headers: { 'Content-Type': 'text/plain; charset=utf-8' } })
      }
      return new Response(createSilentWavBlob(0.6), { status: 200, headers: { 'Content-Type': 'audio/wav' } })
    }

    // Health & System
    if (pathname === '/health') {
      return jsonResponse({ status: 'ok', version: 'preview', training_job: null })
    }
    if (pathname === '/system/info') return jsonResponse(data.systemInfo)
    if (pathname === '/system/versions') {
      const versions: SystemVersions = {
        studio: { current: 'preview', latest: null, notes_url: null, error: null },
        core: { current: 'preview' },
        checked_at: new Date().toISOString(),
      }
      return jsonResponse(versions)
    }
    if (pathname === '/system/storage') return jsonResponse(data.storage)

    // Library / Compute / Cloud
    if (pathname === '/library' && method === 'GET') return jsonResponse(data.library)
    if (pathname === '/library/rescan' || pathname === '/library/claim') return jsonResponse(data.library)
    if (pathname === '/library' && method === 'POST') {
      const body = opts.json as { path?: string } | undefined
      if (body?.path) data.library = { ...data.library, path: body.path, selected: true }
      return jsonResponse(data.library)
    }
    if (pathname === '/compute') {
      return jsonResponse({
        devices: data.devices,
        engines: data.engines.map((e) => e.id),
        auto: data.auto,
        month_used: data.monthUsed,
      })
    }
    if (pathname === '/compute/auto' && method === 'PUT') {
      data.auto = { ...data.auto, ...(opts.json as AutoSettings) }
      return jsonResponse(data.auto)
    }
    if (pathname === '/cloud') return jsonResponse(data.cloud)
    if (pathname.startsWith('/cloud/accounts/login/') && method === 'DELETE') return jsonResponse({ ok: true })
    if (pathname === '/plan') return jsonResponse(makePlan())
    if (pathname === '/bench') {
      const job = createJob('bench', 'local', { status: 'succeeded', progress: 1, stage: '测速完成', finished: new Date().toISOString() })
      return jsonResponse(job)
    }

    // Models & Characters
    if (pathname === '/models') return jsonResponse({ characters: data.characters, engines: data.engines })
    const charMatch = pathname.match(/^\/characters\/([^/]+)\/(prefs|versions)$/)
    if (charMatch) {
      const slug = decodeURIComponent(charMatch[1])
      const sub = charMatch[2]
      if (sub === 'versions') return jsonResponse(data.versions[slug] ?? [])
      if (sub === 'prefs') {
        const cur: CharacterPrefs = data.prefs[slug] ?? { slug, synth_params: {}, aux_ref_ids: [] }
        if (method === 'GET') return jsonResponse(cur)
        if (method === 'PATCH') {
          const patch = (opts.json ?? {}) as CharacterPrefsPatch
          const next: CharacterPrefs = {
            ...cur,
            ...(patch.default_ref !== undefined ? { default_ref: patch.default_ref } : {}),
            ...(patch.last_ref_id !== undefined ? { last_ref_id: patch.last_ref_id } : {}),
            ...(patch.aux_ref_ids !== undefined ? { aux_ref_ids: patch.aux_ref_ids ?? [] } : {}),
            synth_params: patch.reset_synth_params ? {} : { ...cur.synth_params, ...(patch.synth_params ?? {}) },
          }
          data.prefs[slug] = next
          const ch = data.characters.find((c) => c.slug === slug)
          if (ch) { ch.prefs = next; ch.default_ref = next.default_ref ?? null }
          return jsonResponse(next)
        }
      }
    }

    // Weights
    if (pathname === '/weights' && method === 'GET') {
      const character = query.get('character')
      const engine = query.get('engine')
      const source = query.get('source')
      const rows = data.weights.filter((w) => {
        if (character && w.character !== character) return false
        if (engine && w.engine !== engine) return false
        if (source && w.source !== source) return false
        return true
      })
      return jsonResponse({ weights: rows })
    }
    if (pathname === '/weights/eval' && method === 'POST') {
      const body = (opts.json ?? {}) as { character?: string }
      const job = createJob('eval', body.character ?? 'alice', {
        status: 'succeeded',
        progress: 1,
        stage: '预览评测完成',
        finished: new Date().toISOString(),
      })
      return jsonResponse(job)
    }
    const weightMatch = pathname.match(/^\/weights\/([^/]+)$/)
    if (weightMatch && (method === 'PATCH' || method === 'DELETE')) {
      const id = decodeURIComponent(weightMatch[1])
      const idx = data.weights.findIndex((x) => x.id === id)
      if (idx < 0) return notFound()
      if (method === 'DELETE') {
        const [removed] = data.weights.splice(idx, 1)
        const wasDefaultFor: string[] = []
        const newDefaults: DeletedWeight['new_defaults'] = []
        if (removed.character) {
          const ch = data.characters.find((c) => c.slug === removed.character)
          const ew = ch?.engines[removed.engine]
          if (ch && ew) {
            ew.gpt = ew.gpt.filter((x) => x.name !== removed.name)
            ew.sovits = ew.sovits.filter((x) => x.name !== removed.name)
          }
          if (removed.is_default) {
            wasDefaultFor.push(removed.character)
            const replacement = data.weights.find(
              (x) => x.character === removed.character && x.engine === removed.engine && x.type === removed.type,
            )
            if (replacement) replacement.is_default = true
            if (ew) {
              if (removed.type === 'gpt' && replacement) ew.default_gpt = replacement.name
              if (removed.type === 'sovits' && replacement) ew.default_sovits = replacement.name
              if (ew.default_gpt && ew.default_sovits) {
                newDefaults.push({
                  character: removed.character,
                  gpt: ew.default_gpt,
                  sovits: ew.default_sovits,
                })
              }
            }
          }
        }
        const deleted: DeletedWeight = {
          id: removed.id,
          path: removed.path,
          was_default_for: wasDefaultFor,
          new_defaults: newDefaults,
        }
        return jsonResponse(deleted)
      }
      const w = data.weights[idx]
      const body = (opts.json ?? {}) as { is_default?: boolean; hidden?: boolean }
      if (body.is_default !== undefined) {
        for (const other of data.weights) {
          if (other.character === w.character && other.engine === w.engine && other.type === w.type) {
            other.is_default = other.id === w.id ? body.is_default : false
          }
        }
      }
      if (body.hidden !== undefined) w.hidden = body.hidden
      return jsonResponse(w)
    }

    // References
    if (pathname === '/refs' && method === 'GET') {
      const character = query.get('character')
      const rows = character ? data.refs.filter((r) => r.character === character) : data.refs
      return jsonResponse({ refs: rows })
    }
    const refMatch = pathname.match(/^\/refs\/([^/]+)$/)
    if (refMatch && method === 'PUT') {
      const id = decodeURIComponent(refMatch[1])
      const ref = data.refs.find((r) => r.id === id)
      if (!ref) return notFound()
      const body = (opts.json ?? {}) as { tags?: string[] }
      if (body.tags) ref.tags = body.tags
      return jsonResponse(ref)
    }

    // Audio history, reviews & stats
    const filterAudios = (onlyReviewed: boolean) => {
      const character = query.get('character')
      const engine = query.get('engine')
      const q = (query.get('q') ?? '').trim().toLowerCase()
      const reviewed = query.get('reviewed')
      const minRating = Number(query.get('min_rating') ?? 0)
      const limit = Number(query.get('limit') ?? 30)
      const offset = Number(query.get('offset') ?? 0)
      const filtered = data.audios.filter((a) => {
        if (character && a.character !== character) return false
        if (engine && a.engine !== engine) return false
        if (q && !a.text.toLowerCase().includes(q)) return false
        if (onlyReviewed && !a.review) return false
        if (reviewed === 'true' && !a.review) return false
        if (reviewed === 'false' && a.review) return false
        if (minRating > 0 && (a.review?.rating ?? 0) < minRating) return false
        return true
      })
      return { total: filtered.length, items: filtered.slice(offset, offset + Math.max(1, limit)) }
    }
    if ((pathname === '/audio' || pathname === '/history') && method === 'GET') {
      return jsonResponse(filterAudios(false))
    }
    if (pathname === '/reviews' && method === 'GET') {
      return jsonResponse(filterAudios(true))
    }
    if (pathname === '/reviews/stats' || pathname === '/stats') {
      const character = query.get('character')
      const scoped = character ? data.audios.filter((a) => a.character === character) : data.audios
      const reviewed = scoped.filter((a) => a.review)
      const ratings = reviewed.map((a) => a.review?.rating).filter((r): r is number => typeof r === 'number')
      const scores = reviewed.map((a) => a.score).filter((s): s is number => typeof s === 'number')
      const tagCounts: Record<string, number> = {}
      for (const a of reviewed) for (const t of a.review?.tags ?? []) tagCounts[t] = (tagCounts[t] ?? 0) + 1
      const tag_ratios = Object.fromEntries(Object.entries(tagCounts).map(([k, v]) => [k, reviewed.length ? v / reviewed.length : 0]))
      return jsonResponse({
        ...data.stats,
        overall: {
          key: character || 'overall',
          n: reviewed.length,
          avg_rating: ratings.length ? ratings.reduce((a, b) => a + b, 0) / ratings.length : null,
          good_ratio: reviewed.length ? reviewed.filter((a) => a.review?.verdict === 'good').length / reviewed.length : 0,
          bad_ratio: reviewed.length ? reviewed.filter((a) => a.review?.verdict === 'bad').length / reviewed.length : 0,
          avg_score: scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : null,
          tag_ratios,
        },
      })
    }
    const audioMetaMatch = pathname.match(/^\/audio\/([^/]+)\/meta$/)
    if (audioMetaMatch) {
      const item = data.audios.find((a) => a.id === decodeURIComponent(audioMetaMatch[1]))
      return item ? jsonResponse(item) : notFound()
    }
    const reviewMatch = pathname.match(/^\/(?:audio\/([^/]+)\/review|reviews\/([^/]+))$/)
    if (reviewMatch) {
      const id = decodeURIComponent(reviewMatch[1] ?? reviewMatch[2])
      const item = data.audios.find((a) => a.id === id)
      if (!item) return notFound()
      if (method === 'DELETE') {
        item.review = null
        return jsonResponse({ ok: true })
      }
      const body = (opts.json ?? {}) as ReviewIn
      const saved: Review = {
        audio_id: id,
        updated: new Date().toISOString(),
        rating: body.rating ?? null,
        verdict: body.verdict ?? null,
        tags: body.tags ?? [],
        note: body.note ?? '',
      }
      item.review = saved
      return jsonResponse(saved)
    }

    // Jobs & Composer generation
    if (pathname === '/jobs' && method === 'GET') {
      const kind = query.get('kind')
      const rows = kind ? data.jobs.filter((j) => j.kind === kind) : data.jobs
      return jsonResponse({ jobs: rows })
    }
    const jobCancelMatch = pathname.match(/^\/jobs\/([^/]+)\/cancel$/)
    if (jobCancelMatch && method === 'POST') {
      const id = decodeURIComponent(jobCancelMatch[1])
      const job = data.jobs.find((j) => j.id === id)
      if (!job) return notFound()
      job.status = 'cancelled'
      job.finished = new Date().toISOString()
      return jsonResponse(job)
    }
    const jobGetMatch = pathname.match(/^\/jobs\/([^/]+)$/)
    if (jobGetMatch && method === 'GET') {
      const job = data.jobs.find((j) => j.id === decodeURIComponent(jobGetMatch[1]))
      return job ? jsonResponse(job) : notFound()
    }

    if (pathname === '/tts/candidates/jobs' && method === 'POST') {
      const body = (opts.json ?? {}) as { character: string; text: string; engine: string; n?: number; ref_id?: string | null; speed?: number }
      const n = Math.min(6, Math.max(1, body.n ?? 3))
      const created = Array.from({ length: n }, (_, i) => makeAudioItem(body, i))
      data.audios.unshift(...created)
      const job = createJob('candidates', body.character, {
        stage: '预览生成候选',
        completed: created.map((a, i) => ({
          audio_id: a.id,
          audio_url: a.audio_url,
          score: a.score ?? null,
          seed: a.seed,
          done: i + 1,
          total: n,
        })),
        candidates_result: {
          engine: body.engine,
          ref_id: created[0]?.ref_id ?? 'ref-alice-calm',
          ref_text: '离线预览参考音频',
          elapsed_sec: 1.2,
          candidates: created,
        },
      })
      return jsonResponse(job)
    }
    if (pathname === '/compare/jobs' && method === 'POST') {
      const body = (opts.json ?? {}) as { character: string; text: string; engines: string[]; n?: number }
      const n = Math.min(3, Math.max(1, body.n ?? 2))
      const engines = body.engines ?? ['v2proplus', 'v2pro']
      const results = engines.map((engine) => {
        const candidates = Array.from({ length: n }, (_, i) => makeAudioItem({ ...body, engine }, i))
        data.audios.unshift(...candidates)
        return {
          engine,
          ref_id: candidates[0]?.ref_id ?? 'ref-alice-calm',
          ref_text: '离线预览参考音频',
          elapsed_sec: 0.9,
          candidates,
        }
      })
      const flat = results.flatMap((r) => r.candidates)
      const job = createJob('compare', body.character, {
        stage: '预览引擎对比',
        completed: flat.map((a, i) => ({
          audio_id: a.id,
          audio_url: a.audio_url,
          score: a.score ?? null,
          seed: a.seed,
          done: i + 1,
          total: flat.length,
        })),
        compare_result: { text: body.text, ref_id: flat[0]?.ref_id ?? 'ref-alice-calm', ref_text: '离线预览参考音频', base_seed: 5000, elapsed_sec: 1.8, results },
      })
      return jsonResponse(job)
    }

    // Works
    if (pathname === '/works' && method === 'GET') {
      return jsonResponse({ works: data.works.map(workSummary) })
    }
    if (pathname === '/works' && method === 'POST') {
      const body = (opts.json ?? {}) as { title?: string; lines?: WorkLineIn[] }
      const now = new Date().toISOString()
      const work: Work = {
        id: nextId('work'),
        title: body.title?.trim() || '新作品',
        created: now,
        updated: now,
        render: null,
        lines: [],
      }
      data.works.unshift(work)
      return jsonResponse(work)
    }
    const workMatch = pathname.match(/^\/works\/([^/]+)$/)
    if (workMatch) {
      const id = decodeURIComponent(workMatch[1])
      const idx = data.works.findIndex((w) => w.id === id)
      if (idx < 0) return notFound()
      const work = data.works[idx]
      if (method === 'GET') return jsonResponse(work)
      if (method === 'DELETE') {
        data.works.splice(idx, 1)
        return jsonResponse({ ok: true })
      }
      if (method === 'PATCH') {
        const body = (opts.json ?? {}) as { title?: string; lines?: WorkLineIn[] }
        if (body.title !== undefined) work.title = body.title
        if (body.lines) {
          work.lines = body.lines.map((line) => {
            const existing = work.lines.find((l) => l.id === line.id)
            return {
              ...line,
              id: line.id ?? nextId('line'),
              candidates: existing?.candidates ?? [],
              picked: existing?.picked ?? null,
            } as WorkLine
          })
        }
        work.updated = new Date().toISOString()
        return jsonResponse(work)
      }
    }
    const workAddLineMatch = pathname.match(/^\/works\/([^/]+)\/lines$/)
    if (workAddLineMatch && method === 'POST') {
      const work = data.works.find((w) => w.id === decodeURIComponent(workAddLineMatch[1]))
      if (!work) return notFound()
      const body = (opts.json ?? {}) as { audio_id?: string }
      const audio = data.audios.find((a) => a.id === body.audio_id) ?? data.audios[0]
      if (!audio) return notFound('预览音频不存在')
      const line: WorkLine = {
        id: nextId('line'),
        character: audio.character,
        text: audio.text,
        engine: audio.engine as WorkLine['engine'],
        ref_id: audio.ref_id ?? null,
        emotion: null,
        gpt: audio.gpt ?? null,
        sovits: audio.sovits ?? null,
        version: null,
        top_k: audio.top_k ?? 15,
        top_p: audio.top_p ?? 1,
        temperature: audio.temperature ?? 1,
        repetition_penalty: audio.repetition_penalty ?? 1.35,
        seed: audio.seed ?? -1,
        speed: audio.speed ?? 1,
        fragment_interval: audio.fragment_interval ?? 0.3,
        aux_ref_ids: audio.aux_ref_ids ?? [],
        text_split_method: (audio.text_split_method ?? 'cut5') as WorkLine['text_split_method'],
        sample_steps: audio.sample_steps ?? null,
        lang: audio.text_lang ?? 'ja',
        pause_after: 0.4,
        candidates: [audio],
        picked: audio.id,
      }
      work.lines.push(line)
      work.render = null
      work.updated = new Date().toISOString()
      return jsonResponse(work)
    }
    const workAddCandMatch = pathname.match(/^\/works\/([^/]+)\/lines\/([^/]+)\/candidates$/)
    if (workAddCandMatch && method === 'POST') {
      const work = data.works.find((w) => w.id === decodeURIComponent(workAddCandMatch[1]))
      const line = work?.lines.find((l) => l.id === decodeURIComponent(workAddCandMatch[2]))
      if (!work || !line) return notFound()
      const body = (opts.json ?? {}) as { audio_id?: string; pick?: boolean }
      const audio = data.audios.find((a) => a.id === body.audio_id)
      if (!audio) return notFound('预览音频不存在')
      if (!line.candidates.some((c) => c.id === audio.id)) line.candidates.unshift(audio)
      if (body.pick) line.picked = audio.id
      work.render = null
      work.updated = new Date().toISOString()
      return jsonResponse(work)
    }
    const workRegenLineMatch = pathname.match(/^\/works\/([^/]+)\/lines\/([^/]+)\/regenerate$/)
    if (workRegenLineMatch && method === 'POST') {
      const work = data.works.find((w) => w.id === decodeURIComponent(workRegenLineMatch[1]))
      const line = work?.lines.find((l) => l.id === decodeURIComponent(workRegenLineMatch[2]))
      if (!work || !line) return notFound()
      const item = makeAudioItem({ character: line.character, text: line.text, text_lang: line.lang, engine: line.engine, ref_id: line.ref_id }, 0)
      data.audios.unshift(item)
      line.candidates.unshift(item)
      line.picked = item.id
      work.render = null
      work.updated = new Date().toISOString()
      return jsonResponse(createJob('work_generate', work.id, {
        completed: [{ audio_id: item.id, audio_url: item.audio_url, score: item.score ?? null, seed: item.seed, line_id: line.id, done: 1, total: 1 }],
      }))
    }
    const workPickMatch = pathname.match(/^\/works\/([^/]+)\/lines\/([^/]+)\/pick$/)
    if (workPickMatch && method === 'PUT') {
      const work = data.works.find((w) => w.id === decodeURIComponent(workPickMatch[1]))
      const line = work?.lines.find((l) => l.id === decodeURIComponent(workPickMatch[2]))
      if (!work || !line) return notFound()
      line.picked = ((opts.json ?? {}) as { audio_id: string }).audio_id
      work.render = null
      return jsonResponse(work)
    }
    const workGenMatch = pathname.match(/^\/works\/([^/]+)\/generate$/)
    if (workGenMatch && method === 'POST') {
      const work = data.works.find((w) => w.id === decodeURIComponent(workGenMatch[1]))
      if (!work) return notFound()
      const body = (opts.json ?? {}) as { line_ids?: string[]; n?: number }
      const ids = body.line_ids ?? work.lines.map((l) => l.id)
      const targets = work.lines.filter((l) => ids.includes(l.id))
      const completed: Job['completed'] = []
      targets.forEach((line, i) => {
        const item = makeAudioItem({ character: line.character, text: line.text, text_lang: line.lang, engine: line.engine, ref_id: line.ref_id }, 0)
        data.audios.unshift(item)
        line.candidates.unshift(item)
        line.picked = item.id
        completed.push({
          audio_id: item.id,
          audio_url: item.audio_url,
          score: item.score ?? null,
          seed: item.seed,
          line_id: line.id,
          done: i + 1,
          total: targets.length,
        })
      })
      return jsonResponse(createJob('work_generate', work.id, { completed }))
    }
    const workRenderMatch = pathname.match(/^\/works\/([^/]+)\/render$/)
    if (workRenderMatch && method === 'POST') {
      const work = data.works.find((w) => w.id === decodeURIComponent(workRenderMatch[1]))
      if (!work) return notFound()
      const now = new Date().toISOString()
      let cursor = 0
      const renderLines = work.lines.map((l) => {
        const start = cursor
        const dur = 2.5
        cursor += dur + (l.pause_after ?? 0.4)
        return { line_id: l.id, character: l.character, text: l.text, start, end: start + dur }
      })
      work.render = {
        work_id: work.id,
        rendered_at: now,
        duration: Math.max(2, cursor),
        wav_url: `/works/${encodeURIComponent(work.id)}/export.wav`,
        mp3_url: `/works/${encodeURIComponent(work.id)}/export.mp3`,
        srt_url: `/works/${encodeURIComponent(work.id)}/export.srt`,
        lrc_url: `/works/${encodeURIComponent(work.id)}/export.lrc`,
        lines: renderLines,
      }
      work.updated = now
      return jsonResponse(createJob('work_render', work.id, { status: 'succeeded', progress: 1, stage: '预览渲染完成', finished: now }))
    }

    // Training & Eval sets
    if (pathname === '/datasets') return jsonResponse({ datasets: data.datasets })
    const datasetPreviewMatch = pathname.match(/^\/datasets\/([^/]+)\/preview$/)
    if (datasetPreviewMatch && method === 'POST') {
      const id = decodeURIComponent(datasetPreviewMatch[1])
      const ds = data.datasets.find((d) => d.id === id)
      const total = ds?.lines ?? 120
      const excludedShort = Math.round(total * 0.08)
      const excludedLong = Math.round(total * 0.03)
      const excludeInterj = query.get('exclude_interjections') !== 'false'
      const excludedInterjection = excludeInterj ? Math.round(total * 0.05) : 0
      const linesKept = Math.max(1, total - excludedShort - excludedLong - excludedInterjection)
      const preview: DatasetPreview = {
        id,
        lines_total: total,
        lines_kept: linesKept,
        minutes_kept: Math.round(((ds?.total_minutes ?? 12) * (linesKept / Math.max(1, total))) * 10) / 10,
        excluded_short: excludedShort,
        excluded_long: excludedLong,
        excluded_interjection: excludedInterjection,
        interjection_examples: excludeInterj ? ['えっ', 'うん'] : [],
      }
      return jsonResponse(preview)
    }
    if (pathname === '/eval-sets') return jsonResponse({ sets: data.evalSets })
    const evalMatch = pathname.match(/^\/train\/([^/]+)\/eval$/)
    if (evalMatch) {
      const ev = data.evals[decodeURIComponent(evalMatch[1])]
      return ev ? jsonResponse(ev) : notFound()
    }
    if (pathname === '/train' && method === 'POST') {
      const body = (opts.json ?? {}) as { slug: string }
      const job = createJob('train', body.slug, { status: 'succeeded', progress: 1, stage: '预览训练完成', finished: new Date().toISOString() })
      return jsonResponse(job)
    }
    if (pathname === '/train/sweep/plan' && method === 'POST') {
      const body = (opts.json ?? {}) as Partial<SweepRequest>
      const chars = body.characters?.length ? body.characters : ['alice']
      const engs = body.engines?.length ? body.engines : ['v2proplus']
      const trains = body.trains?.length
        ? body.trains
        : [{ sovits_epochs: 12, sovits_save_every: 4, sovits_batch: 4, gpt_epochs: 15, gpt_save_every: 5, gpt_batch: 4, lora_rank: null }]
      const groups: SweepGroup[] = []
      for (const ch of chars) {
        for (const eng of engs) {
          trains.forEach((tr, idx) => {
            groups.push({
              slug: `${ch}-${eng}-s${tr.sovits_epochs}g${tr.gpt_epochs}-prev0${idx + 1}`,
              character: ch,
              engine: eng,
              sovits_epochs: tr.sovits_epochs ?? 12,
              sovits_save_every: tr.sovits_save_every ?? 4,
              sovits_batch: tr.sovits_batch ?? 4,
              gpt_epochs: tr.gpt_epochs ?? 15,
              gpt_save_every: tr.gpt_save_every ?? 5,
              gpt_batch: tr.gpt_batch ?? 4,
              lora_rank: tr.lora_rank ?? null,
              status: 'pending',
              kept: [],
            })
          })
        }
      }
      const cloudDevice = body.compute ?? data.devices.find((d) => d.type === 'cloud')?.id ?? 'colab-t4'
      const sweepPlan: SweepPlan = {
        plan: groups.some((g) => g.status === 'pending') ? makePlan(cloudDevice) : null,
        groups,
      }
      return jsonResponse(sweepPlan)
    }
    if (pathname === '/train/sweep' && method === 'POST') {
      const body = (opts.json ?? {}) as { slug?: string }
      const job = createJob('sweep', body.slug ?? 'alice', { status: 'succeeded', progress: 1, stage: '预览扫参完成', finished: new Date().toISOString() })
      return jsonResponse(job)
    }

    // Blind tests
    const buildBlindResult = (t: BlindTest): BlindResult => {
      let aWins = 0
      let bWins = 0
      let ties = 0
      const questions = t.questions.map((q) => {
        const left: 'A' | 'B' = q.index % 2 === 0 ? 'A' : 'B'
        const winner = q.vote === 'tie' ? 'tie' : q.vote === 'left' ? left : q.vote === 'right' ? (left === 'A' ? 'B' : 'A') : null
        if (winner === 'A') aWins += 1
        else if (winner === 'B') bWins += 1
        else if (winner === 'tie') ties += 1
        return {
          id: q.id,
          index: q.index,
          text: q.text,
          tests: q.tests,
          vote: q.vote ?? null,
          note: q.note ?? '',
          left,
          winner: winner as 'A' | 'B' | 'tie' | null,
        }
      })
      const voted = aWins + bWins + ties
      const saved = blindCombos.get(t.id)
      const comboA = saved?.a ?? t.a ?? resolveBlindCombo(t.character, undefined, 0)
      const comboB = saved?.b ?? t.b ?? resolveBlindCombo(t.character, undefined, 1)
      return {
        id: t.id,
        title: t.title,
        character: t.character,
        eval_set: t.eval_set,
        n_questions: t.n_questions,
        n_voted: voted,
        revealed_at: new Date().toISOString(),
        a: { label: 'A', combo: comboA, wins: aWins, losses: bWins, ties, win_rate: voted ? (aWins + 0.5 * ties) / voted : null, auto_score_mean: 0.91 },
        b: { label: 'B', combo: comboB, wins: bWins, losses: aWins, ties, win_rate: voted ? (bWins + 0.5 * ties) / voted : null, auto_score_mean: 0.87 },
        questions,
      }
    }
    if (pathname === '/blind' && method === 'GET') {
      return jsonResponse({ total: data.blinds.length, tests: data.blinds.map(({ questions: _q, ...s }) => s) })
    }
    if (pathname === '/blind' && method === 'POST') {
      const body = (opts.json ?? {}) as Partial<BlindCreate>
      const id = nextId('blind')
      const now = new Date().toISOString()
      const character = body.character ?? 'alice'
      const evalSetName = body.eval_set ?? 'mini'
      const repeats = Math.min(5, Math.max(1, body.repeats ?? 1))
      const comboA = resolveBlindCombo(character, body.a, 0)
      const comboB = resolveBlindCombo(character, body.b, 1)
      blindCombos.set(id, { a: comboA, b: comboB })
      const evalSet = data.evalSets.find((s) => s.name === evalSetName) ?? data.evalSets[0]
      const baseSentences = evalSet?.sentences.length
        ? evalSet.sentences
        : [{ id: 's-0', text: 'おはよう。今日はいい天気だね。', tests: ['daily'] }]
      const questions: BlindQuestion[] = []
      for (const s of baseSentences) {
        for (let r = 0; r < repeats; r += 1) {
          const idx = questions.length
          const qid = `q-${idx}`
          questions.push({
            id: qid,
            index: idx,
            text: s.text,
            tests: s.tests ?? [],
            ready: true,
            left_url: `/blind/${id}/questions/${qid}/left/audio`,
            right_url: `/blind/${id}/questions/${qid}/right/audio`,
            vote: null,
            note: '',
          })
        }
      }
      const job = createJob('blind', id, {
        status: 'succeeded',
        progress: 1,
        stage: '预览盲听生成完成',
        finished: now,
      })
      const created: BlindTest = {
        id,
        title: body.title?.trim() || `${character} · ${evalSetName}`,
        created: now,
        character,
        eval_set: evalSetName,
        repeats,
        ref_id: body.ref_id ?? data.prefs[character]?.default_ref ?? 'ref-alice-calm',
        a: null,
        b: null,
        status: 'ready',
        job_id: job.id,
        n_questions: questions.length,
        n_ready: questions.length,
        n_voted: 0,
        revealed: false,
        questions,
      }
      data.blinds.unshift(created)
      return jsonResponse(created)
    }
    const blindMatch = pathname.match(/^\/blind\/([^/]+)$/)
    if (blindMatch) {
      const id = decodeURIComponent(blindMatch[1])
      const idx = data.blinds.findIndex((b) => b.id === id)
      if (idx < 0) return notFound()
      if (method === 'DELETE') {
        data.blinds.splice(idx, 1)
        blindCombos.delete(id)
        return jsonResponse({ ok: true })
      }
      if (method === 'GET') return jsonResponse(data.blinds[idx])
    }
    const blindGenMatch = pathname.match(/^\/blind\/([^/]+)\/generate$/)
    if (blindGenMatch && method === 'POST') {
      const t = data.blinds.find((b) => b.id === decodeURIComponent(blindGenMatch[1]))
      if (!t) return notFound()
      const now = new Date().toISOString()
      for (const q of t.questions) {
        q.ready = true
        q.left_url = q.left_url ?? `/blind/${t.id}/questions/${q.id}/left/audio`
        q.right_url = q.right_url ?? `/blind/${t.id}/questions/${q.id}/right/audio`
      }
      const job = createJob('blind', t.id, {
        status: 'succeeded',
        progress: 1,
        stage: '预览盲听补生成完成',
        finished: now,
      })
      t.job_id = job.id
      t.status = 'ready'
      t.n_ready = t.questions.length
      return jsonResponse(t)
    }
    const blindVoteMatch = pathname.match(/^\/blind\/([^/]+)\/questions\/([^/]+)\/vote$/)
    if (blindVoteMatch && method === 'PUT') {
      const t = data.blinds.find((b) => b.id === decodeURIComponent(blindVoteMatch[1]))
      if (!t) return notFound()
      const qid = decodeURIComponent(blindVoteMatch[2])
      const body = (opts.json ?? {}) as BlindVote
      const q = t.questions.find((x) => x.id === qid || String(x.index) === qid)
      if (!q) return notFound()
      q.vote = body.choice
      q.note = body.note ?? ''
      q.voted_at = new Date().toISOString()
      t.n_voted = t.questions.filter((x) => x.vote !== null && x.vote !== undefined).length
      return jsonResponse(q satisfies BlindQuestion)
    }
    const blindRevealMatch = pathname.match(/^\/blind\/([^/]+)\/reveal$/)
    if (blindRevealMatch && method === 'POST') {
      const t = data.blinds.find((b) => b.id === decodeURIComponent(blindRevealMatch[1]))
      if (!t) return notFound()
      const saved = blindCombos.get(t.id)
      t.a = saved?.a ?? t.a ?? resolveBlindCombo(t.character, undefined, 0)
      t.b = saved?.b ?? t.b ?? resolveBlindCombo(t.character, undefined, 1)
      t.revealed = true
      return jsonResponse(buildBlindResult(t))
    }
    const blindResultMatch = pathname.match(/^\/blind\/([^/]+)\/result$/)
    if (blindResultMatch && method === 'GET') {
      const t = data.blinds.find((b) => b.id === decodeURIComponent(blindResultMatch[1]))
      if (!t) return notFound()
      return jsonResponse(buildBlindResult(t))
    }

    return jsonResponse({ detail: `预览模式暂未模拟接口：${method} ${pathname}` }, 404)
  }

  async function followJob(
    initial: Job,
    update: (job: Job) => Promise<void> | void,
    signal?: AbortSignal,
  ): Promise<Job> {
    if (signal?.aborted) throw signal.reason ?? new DOMException('Aborted', 'AbortError')
    const job: Job = { ...initial }
    await update({ ...job, status: 'running', progress: Math.max(0.25, job.progress || 0.25) })
    if (signal?.aborted) throw signal.reason ?? new DOMException('Aborted', 'AbortError')
    const finished: Job = {
      ...job,
      status: 'succeeded',
      progress: 1,
      stage: '已完成（离线预览）',
      finished: new Date().toISOString(),
    }
    const idx = data.jobs.findIndex((j) => j.id === job.id)
    if (idx >= 0) data.jobs[idx] = finished
    await update(finished)
    return finished
  }

  return {
    data,
    handleRequest,
    followJob,
    resolveAudioUrl: () => getSilentWavDataUrl(),
  }
}

let singleton: PreviewRuntime | null = null

export function getPreviewRuntime(): PreviewRuntime {
  if (!singleton) singleton = createPreviewRuntime()
  return singleton
}
