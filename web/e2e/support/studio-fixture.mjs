// Shared offline mock-core fixture for Playwright studio regression suites.
import { ALICE_PP, ALICE_V4, candidate, job, makeWorld, mockCore, planFor, weight } from '../mock-core.mjs'

export const KANA_PP = 'v2proplus/bob-e15.ckpt/bob-e8.pth'

export const deferred = () => {
  let resolve
  const promise = new Promise((r) => { resolve = r })
  return { promise, resolve }
}

export const step = async (name, fn) => {
  await fn()
  console.log('PASS', name)
}

export async function setupStudioFixture(page) {
  const fx = {
    holdBobPrefsGet: null,
    holdAlicePrefsPatch: null,
    holdAllStatsGet: null,
    holdCloudGenJob: null,
    holdComputeGet: null,
    holdSlowComputeOnce: null,
    holdStorageRefresh: null,
    failModelsOnce: false,
    holdMioVersionsGet: null,
    holdAliceVersionsGet: null,
    cloudConfirmGen: false,
    cloudLiveStatus: false,
    cloudRequeueStage: false,
    alicePrefsGetCount: 0,
  }

  const world = makeWorld()
  world.refs = [
    { id: 'alice-ref-1', label: '', audio_url: '/refs/alice-ref-1/audio', character: 'alice', text: 'おはよう。今日はいい天気だね。', lang: 'ja', duration: 4.2, tags: ['平静'] },
    { id: 'alice-ref-2', label: '', audio_url: '/refs/alice-ref-2/audio', character: 'alice', text: 'やった！すごく嬉しいよ！', lang: 'ja', duration: 5.5, tags: ['开心'] },
    { id: 'alice-ref-short', label: '', audio_url: '/refs/alice-ref-short/audio', character: 'alice', text: 'えっ？', lang: 'ja', duration: 1.4, tags: ['惊讶'] },
    { id: 'bob-ref-1', label: '', audio_url: '/refs/bob-ref-1/audio', character: 'bob', text: 'bobのデフォルト音声です。', lang: 'ja', duration: 4.8, tags: ['平静'] },
  ]
  world.versions.bob = [
    { id: KANA_PP, label: 'bob 11 月', engine: 'v2proplus', gpt: 'bob-e15.ckpt', sovits: 'bob-e8.pth', score: 91.2, score_set: 'hard', recommended: true, source_run: 'bob-v2pp', created: '2026-11-12T09:00:00' },
  ]
  // 模拟另一引擎在 /models 里有自动默认，但当前推荐默认仍是 ALICE_V4
  world.models.characters[0].engines.v2proplus.default_gpt = 'alice-pp-e15.ckpt'
  world.models.characters[0].engines.v2proplus.default_sovits = 'alice-pp-e8.pth'
  world.weights = [
    weight('alice-v4-e15', 'gpt'),
    weight('alice-v4-e8', 'sovits'),
    weight('alice-pp-e15', 'gpt', { engine: 'v2proplus', is_default: false, default_for: [] }),
    weight('alice-pp-e8', 'sovits', { engine: 'v2proplus', is_default: false, default_for: [] }),
  ]

  const histItem = candidate('h1', 93.4, '歴史から再利用するセリフ', {
    text: '歴史から再利用するセリフ',
    seed: 778899,
    speed: 1.25,
    fragment_interval: 0.55,
    temperature: 0.85,
    ref_id: 'alice-ref-2',
    aux_ref_ids: ['alice-ref-1'],
    engine: 'v2proplus',
    gpt: 'alice-pp-e15.ckpt',
    sovits: 'alice-pp-e8.pth',
  })

  const revealedBlind = {
    id: 'b-win', title: 'alice PK', created: '2026-11-20T12:00:00', character: 'alice', eval_set: 'hard', repeats: 1,
    ref_id: 'alice-ref-1', a: null, b: null, status: 'ready', job_id: 'j-bw', n_questions: 2, n_ready: 2, n_voted: 2, revealed: true,
    questions: [],
  }
  const revealedResult = {
    id: 'b-win', character: 'alice', eval_set: 'hard', revealed_at: '2026-11-20T12:30:00', n_questions: 2, n_voted: 2,
    a: { label: 'A', combo: { engine: 'v2proplus', gpt: 'alice-pp-e15.ckpt', sovits: 'alice-pp-e8.pth' }, wins: 2, losses: 0, ties: 0, win_rate: 1, auto_score_mean: 92.1 },
    b: { label: 'B', combo: { engine: 'v4', gpt: 'alice-v4-e15.ckpt', sovits: 'alice-v4-e8.pth' }, wins: 0, losses: 2, ties: 0, win_rate: 0, auto_score_mean: 94.6 },
    questions: [],
  }

  const workDoc = {
    id: 'w-s4', title: '第四阶段测试作品', created: '2026-11-20T09:00:00', updated: '2026-11-20T09:00:00', render: null,
    lines: [{
      id: 'l-1', text: '最初のセリフ', character: 'alice', engine: 'v2proplus', version: ALICE_PP,
      gpt: 'alice-pp-e15.ckpt', sovits: 'alice-pp-e8.pth', ref_id: 'alice-ref-1', emotion: null,
      top_k: 15, top_p: 1, temperature: 1, repetition_penalty: 1.35, seed: -1, speed: 1,
      fragment_interval: 0.3, aux_ref_ids: ['alice-ref-2'], text_split_method: 'cut5', sample_steps: null,
      lang: 'ja', pause_after: 0.5, candidates: [], picked: null,
    }],
  }

  const statsQueries = []
  const downloadUrls = []
  const storageQueries = []















  const core = await mockCore(page, {
    world,
    overrides: {
      'GET /models': (req, w) => {
        if (fx.failModelsOnce) {
          fx.failModelsOnce = false
          return { status: 500, body: { detail: '模拟加载模型失败' } }
        }
        return { body: w.models }
      },
      'POST /library': (req, w) => {
        const body = req.postDataJSON() ?? {}
        w.library = { ...w.library, selected: true, kind: 'local', path: body.path ?? '/tmp/lib-new' }
        w.storage = {
          ...w.storage,
          measured_at: new Date().toISOString(),
          library: {
            selected: true,
            kind: 'local',
            path: w.library.path,
            total_bytes: Math.round(3.2 * 1024 ** 3),
            local_bytes: Math.round(3.2 * 1024 ** 3),
            categories: [
              { key: 'weights', label: '模型权重', bytes: Math.round(2.0 * 1024 ** 3), files: 4 },
              { key: 'refs', label: '参考音频', bytes: Math.round(1.2 * 1024 ** 3), files: 120 },
            ],
          },
        }
        return { body: w.library }
      },
      'GET /system/storage': async (req, w, u) => {
        const ref = u.searchParams.get('refresh') ?? ''
        storageQueries.push(ref)
        if (ref === 'true' && fx.holdStorageRefresh) {
          const gate = fx.holdStorageRefresh
          fx.holdStorageRefresh = null
          await gate.promise
        }
        if (w.storage === null) return { status: 404, body: { detail: 'Not Found' } }
        if (ref === 'true' && w.storage.library?.kind === 'drive') {
          w.storage = {
            ...w.storage,
            measured_at: new Date().toISOString(),
            library: { ...w.storage.library, local_bytes: Math.round(4.5 * 1024 ** 3) },
          }
        }
        return { body: w.storage }
      },
      'GET /compute': async (req, w) => {
        if (fx.holdSlowComputeOnce) {
          const { gate, snapshot } = fx.holdSlowComputeOnce
          fx.holdSlowComputeOnce = null
          await gate.promise
          return { body: snapshot }
        }
        if (fx.holdComputeGet) await fx.holdComputeGet.promise
        return { body: w.compute }
      },
      'GET /characters/carol/versions': async (req, w) => {
        if (fx.holdMioVersionsGet) await fx.holdMioVersionsGet.promise
        return { body: w.versions.carol ?? [] }
      },
      'GET /characters/alice/versions': async (req, w) => {
        if (fx.holdAliceVersionsGet) await fx.holdAliceVersionsGet.promise
        return { body: w.versions.alice ?? [] }
      },
      'GET /history': () => ({ body: { total: 1, items: [histItem] } }),
      'POST /tts/candidates/jobs': (req, w) => {
        const body = req.postDataJSON() ?? {}
        if (fx.cloudConfirmGen && body.compute === 'colab-L4' && !body.approved) {
          return { status: 409, body: { detail: '需要确认', code: 'confirm_required', plan: planFor({ kind: 'gen', engine: body.engine, items: body.n, compute: 'colab-L4' }, w) } }
        }
        if (fx.cloudConfirmGen && body.compute === 'colab-L4' && body.approved) {
          const jid = fx.cloudLiveStatus ? 'j-gen-cloud-live' : 'j-gen-cloud'
          if (fx.cloudLiveStatus) {
            const l4 = w.compute.devices.find((d) => d.id === 'colab-L4')
            if (l4) { l4.status = 'busy'; l4.activity = '正在生成'; l4.warm = 0 }
          }
          const running = job(jid, 'candidates', 'running', {
            progress: 0.35, stage: '正在上传模型与参考音频…',
            compute: { device: 'colab-L4', name: '云端 L4', type: 'cloud', reason_code: 'pinned', reason: '' },
          })
          w.jobs = [...w.jobs.filter((x) => x.id !== jid), running]
          return { body: running }
        }
        return { body: job('j-gen-s4', 'candidates', 'succeeded', { candidates_result: { candidates: [candidate('c-s4', 95.2, 'テスト候補')] } }) }
      },
      'GET /jobs/j-gen-cloud/events': async (req, w) => {
        const running = job('j-gen-cloud', 'candidates', 'running', {
          progress: 0.35, stage: '正在上传模型与参考音频…',
          compute: { device: 'colab-L4', name: '云端 L4', type: 'cloud', reason_code: 'pinned', reason: '' },
        })
        if (fx.holdCloudGenJob) await fx.holdCloudGenJob.promise
        const done = job('j-gen-cloud', 'candidates', 'succeeded', {
          progress: 1, stage: '已完成',
          compute: { device: 'colab-L4', name: '云端 L4', type: 'cloud', reason_code: 'pinned', reason: '' },
          candidates_result: { candidates: [candidate('c-cloud', 96.1, 'クラウド生成候補', { compute: 'colab-L4' })] },
        })
        w.jobs = w.jobs.map((x) => (x.id === done.id ? done : x))
        return { sse: `data: ${JSON.stringify(running)}\n\ndata: ${JSON.stringify(done)}\n\n` }
      },
      'GET /jobs/j-gen-cloud-live/events': async (req, w) => {
        const running = job('j-gen-cloud-live', 'candidates', 'running', {
          progress: 0.35, stage: '正在上传模型与参考音频…',
          compute: { device: 'colab-L4', name: '云端 L4', type: 'cloud', reason_code: 'pinned', reason: '' },
        })
        if (fx.cloudRequeueStage) {
          fx.cloudRequeueStage = false
          const l4 = w.compute.devices.find((d) => d.id === 'colab-L4')
          if (l4) { l4.status = 'waking'; l4.activity = null; l4.warm = 0 }
          const requeued = job('j-gen-cloud-live', 'candidates', 'queued', {
            progress: 0.35, stage: '等待云端 GPU 重新分配…',
            compute: { device: 'colab-L4', name: '云端 L4', type: 'cloud', reason_code: 'pinned', reason: '' },
          })
          w.jobs = w.jobs.map((x) => (x.id === requeued.id ? requeued : x))
          return { sse: `data: ${JSON.stringify(running)}\n\ndata: ${JSON.stringify(requeued)}\n\n` }
        }
        if (fx.holdCloudGenJob) await fx.holdCloudGenJob.promise
        const l4 = w.compute.devices.find((d) => d.id === 'colab-L4')
        if (l4) { l4.status = 'idle'; l4.activity = null; l4.warm = 1 }
        const done = job('j-gen-cloud-live', 'candidates', 'succeeded', {
          progress: 1, stage: '已完成',
          compute: { device: 'colab-L4', name: '云端 L4', type: 'cloud', reason_code: 'pinned', reason: '' },
          candidates_result: { candidates: [candidate('c-cloud-live', 96.1, 'クラウド生成候補', { compute: 'colab-L4' })] },
        })
        w.jobs = w.jobs.map((x) => (x.id === done.id ? done : x))
        return { sse: `data: ${JSON.stringify(running)}\n\ndata: ${JSON.stringify(done)}\n\n` }
      },
      'GET /blind': () => ({ body: { total: 1, tests: [revealedBlind] } }),
      'GET /blind/b-win': () => ({ body: revealedBlind }),
      'GET /blind/b-win/result': () => ({ body: revealedResult }),
      'GET /reviews/stats': async (req, w, u) => {
        const ch = u.searchParams.get('character') ?? ''
        statsQueries.push(ch)
        if (ch === '' && fx.holdAllStatsGet) await fx.holdAllStatsGet.promise
        return { body: { overall: { n: ch ? 3 : 9, avg_rating: 4.5, good_ratio: 0.8, avg_score: 93, tag_ratios: {} }, dimensions: [] } }
      },
      'GET /characters/bob/prefs': async (req, w) => {
        if (fx.holdBobPrefsGet) await fx.holdBobPrefsGet.promise
        return { body: w.prefs.bob }
      },
      'GET /characters/alice/prefs': (req, w) => {
        fx.alicePrefsGetCount += 1
        return { body: w.prefs.alice }
      },
      'PATCH /characters/alice/prefs': async (req, w) => {
        if (fx.holdAlicePrefsPatch) await fx.holdAlicePrefsPatch.promise
        const body = req.postDataJSON() ?? {}
        const cur = w.prefs.alice
        const next = { ...cur, synth_params: { ...(cur.synth_params ?? {}) }, aux_ref_ids: [...(cur.aux_ref_ids ?? [])] }
        if ('default_ref' in body) next.default_ref = body.default_ref || null
        if ('last_ref_id' in body) next.last_ref_id = body.last_ref_id || null
        if ('aux_ref_ids' in body) next.aux_ref_ids = Array.isArray(body.aux_ref_ids) ? [...new Set(body.aux_ref_ids.filter(Boolean))] : []
        if (body.reset_synth_params) next.synth_params = {}
        if ('synth_params' in body) {
          if (body.synth_params === null) next.synth_params = {}
          else for (const [k, v] of Object.entries(body.synth_params ?? {})) {
            if (v === null) delete next.synth_params[k]
            else next.synth_params[k] = v
          }
        }
        w.prefs.alice = next
        const ch = w.models.characters.find((c) => c.slug === 'alice')
        if (ch) { ch.default_ref = next.default_ref; ch.prefs = next }
        return { body: next }
      },
      'POST /datasets/ds-alice/preview': () => ({ body: { id: 'ds-alice', lines_total: 800, lines_kept: 640, minutes_kept: 52, excluded_short: 60, excluded_long: 20, excluded_interjection: 80, interjection_examples: ['えっ'] } }),
      'POST /train': (req) => {
        const j = job('j-train-s4', 'train', 'succeeded', { target: req.postDataJSON().slug })
        world.jobs.push(j)
        return { body: j }
      },
      'GET /train/j-train-s4/eval': () => ({
        body: {
          job_id: 'j-train-s4', character: 'alice', engine: 'v4', eval_set: 'hard', ref_id: 'alice-ref-1',
          best: { gpt: 'alice-v4-e15.ckpt', sovits: 'alice-v4-e8.pth', score_median: 94.6, cer_median: 0.01, spk_sim_median: 0.84, n: 36 },
          combos: [
            { gpt: 'alice-v4-e15.ckpt', sovits: 'alice-v4-e8.pth', score_median: 94.6, cer_median: 0.01, spk_sim_median: 0.84, n: 36 },
            { gpt: 'v4-base.ckpt', sovits: 'v4-base.pth', score_median: 88.1, cer_median: 0.03, spk_sim_median: 0.78, n: 36 },
          ],
        },
      }),
      'GET /works': () => ({ body: { works: [{ id: 'w-s4', title: workDoc.title, created: workDoc.created, updated: workDoc.updated, n_lines: 1, n_picked: 0, rendered_at: null }] } }),
      'GET /works/w-s4': () => ({ body: workDoc }),
      'PATCH /works/w-s4': (req) => ({ body: { ...workDoc, ...req.postDataJSON() } }),
      'GET /audio/c-s4': (req, w, u) => {
        downloadUrls.push(u.pathname + u.search)
        return { binary: Buffer.from('fLaCmock'), contentType: 'audio/flac' }
      },
    },
  })

  return {
    world, histItem, revealedBlind, revealedResult, workDoc, statsQueries, downloadUrls, storageQueries, core, fx,
  }
}
