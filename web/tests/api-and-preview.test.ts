import { test } from 'node:test'
import assert from 'node:assert/strict'
import { isPreviewMode as clientIsPreviewMode, retryDelay, SSEParser, url } from '../src/api/client.ts'
import { createPreviewRuntime, isPreviewMode } from '../src/preview/index.ts'
import { createSilentWavBytes } from '../src/preview/wav.ts'
import { deferred, setupStudioFixture } from '../e2e/support/studio-fixture.mjs'
import type {
  AudioPage,
  BlindQuestion,
  BlindResult,
  BlindTest,
  CharacterPrefs,
  DatasetPreview,
  DeletedWeight,
  Job,
  ModelsResponse,
  ReviewStats,
  SweepPlan,
  SystemVersions,
  WeightList,
  Work,
} from '../src/api/types.ts'

test('url() encodes defined query parameters and skips empty ones', () => {
  assert.equal(url('/weights', { character: 'alice', hidden: false, empty: '', nil: null, undef: undefined }), '/weights?character=alice&hidden=false')
  assert.equal(url('/models?a=1', { b: 2 }), '/models?a=1&b=2')
  assert.equal(url('/health'), '/health')
})

test('retryDelay() parses numeric seconds, HTTP dates, and falls back to 5s', () => {
  assert.equal(retryDelay('12'), 12)
  assert.equal(retryDelay('0'), 1)
  const future = new Date(Date.now() + 9000).toUTCString()
  assert.ok(retryDelay(future) >= 7)
  assert.equal(retryDelay('not-a-date'), 5)
  assert.equal(retryDelay(null), 5)
})

test('SSEParser handles chunk boundaries, CRLF, comments, and multiline data', () => {
  const parser = new SSEParser()
  assert.deepEqual(parser.push(': keepalive\r\n'), [])
  assert.deepEqual(parser.push('data: {"a":1}\r'), [])
  assert.deepEqual(parser.push('\n\r\n'), ['{"a":1}'])
  assert.deepEqual(parser.push('data: line1\ndata: line2\n\n'), ['line1\nline2'])
})

test('silent WAV generator emits valid RIFF/WAVE PCM header', () => {
  const bytes = createSilentWavBytes(0.25, 16000)
  const ascii = (start: number, len: number) => String.fromCharCode(...bytes.slice(start, start + len))
  assert.equal(ascii(0, 4), 'RIFF')
  assert.equal(ascii(8, 4), 'WAVE')
  assert.equal(ascii(12, 4), 'fmt ')
  assert.equal(ascii(36, 4), 'data')
  assert.ok(bytes.length > 44)
})

test('isPreviewMode is strictly false outside browser ?preview=1', () => {
  assert.equal(isPreviewMode(), false)
  assert.equal(clientIsPreviewMode(), false)
})

test('createPreviewRuntime serves exact SPA endpoints and schemas offline', async () => {
  const rt = createPreviewRuntime()

  // System versions (must include studio + core)
  const versionsRes = await rt.handleRequest('/system/versions')
  assert.equal(versionsRes.status, 200)
  const versions = await versionsRes.json() as SystemVersions
  assert.equal(typeof versions.studio.current, 'string')
  assert.equal(typeof versions.core.current, 'string')
  assert.equal(typeof versions.checked_at, 'string')

  // Models
  const models = await (await rt.handleRequest('/models')).json() as ModelsResponse
  assert.ok(models.characters.length >= 2)
  assert.ok((models.engines ?? []).length >= 2)

  // Prefs PATCH persists in memory
  const patchedPrefs = await (await rt.handleRequest('/characters/alice/prefs', {
    method: 'PATCH',
    json: { synth_params: { speed: 1.25 } },
  })).json() as CharacterPrefs
  assert.equal(patchedPrefs.synth_params.speed, 1.25)

  // History, reviews, and stats
  const historyRes = await rt.handleRequest('/history?character=alice&limit=10&offset=0')
  assert.equal(historyRes.status, 200)
  const history = await historyRes.json() as AudioPage
  assert.ok(history.total >= 1)
  assert.ok(history.items.every((a) => a.character === 'alice'))

  const statsRes = await rt.handleRequest('/reviews/stats?character=alice')
  assert.equal(statsRes.status, 200)
  const stats = await statsRes.json() as ReviewStats
  assert.equal(typeof stats.overall.n, 'number')
  assert.ok(Array.isArray(stats.dimensions))

  assert.equal((await rt.handleRequest('/reviews/aud-preview-002', { method: 'PUT', json: { rating: 5, verdict: 'good', tags: [] } })).status, 200)
  assert.equal((await rt.handleRequest('/reviews?min_rating=5')).status, 200)
  assert.equal((await rt.handleRequest('/reviews/aud-preview-002', { method: 'DELETE' })).status, 200)

  // Dataset preview
  const dsPrevRes = await rt.handleRequest('/datasets/ds-alice/preview?min_sec=3&max_sec=10&exclude_interjections=true', { method: 'POST' })
  assert.equal(dsPrevRes.status, 200)
  const dsPrev = await dsPrevRes.json() as DatasetPreview
  assert.equal(dsPrev.id, 'ds-alice')
  assert.ok(dsPrev.lines_kept > 0 && dsPrev.lines_kept <= dsPrev.lines_total)

  // Simulated candidates job & followJob lifecycle
  const initialJob = await (await rt.handleRequest('/tts/candidates/jobs', {
    method: 'POST',
    json: { character: 'alice', text: 'テスト', engine: 'v2proplus', n: 2 },
  })).json() as Job
  const updates: string[] = []
  const finished = await rt.followJob(initialJob, (j) => { updates.push(j.status) })
  assert.equal(finished.status, 'succeeded')
  assert.equal(finished.progress, 1)
  assert.deepEqual(updates, ['running', 'succeeded'])

  // Works CRUD + add line + render + SRT export
  const createdWork = await (await rt.handleRequest('/works', {
    method: 'POST',
    json: { title: '离线预览作品' },
  })).json() as Work
  assert.equal(createdWork.title, '离线预览作品')
  const withLineRes = await rt.handleRequest(`/works/${createdWork.id}/lines`, {
    method: 'POST',
    json: { audio_id: 'aud-preview-001' },
  })
  assert.equal(withLineRes.status, 200)
  const withLine = await withLineRes.json() as Work
  assert.equal(withLine.lines.length, 1)
  const renderRes = await rt.handleRequest(`/works/${createdWork.id}/render`, { method: 'POST' })
  assert.equal(renderRes.status, 200)
  const renderJob = await renderRes.json() as Job
  assert.equal(renderJob.kind, 'work_render')
  assert.equal((await rt.handleRequest(`/works/${createdWork.id}`, { method: 'DELETE' })).status, 200)

  // Blind vote (exact SPA URL: PUT /blind/{id}/questions/{qid}/vote) + reveal
  const voteRes = await rt.handleRequest('/blind/blind-demo-01/questions/q-0/vote', {
    method: 'PUT',
    json: { choice: 'left', note: 'clearer' },
  })
  assert.equal(voteRes.status, 200)
  const votedQ = await voteRes.json() as BlindQuestion
  assert.equal(votedQ.vote, 'left')
  const blindDetail = await (await rt.handleRequest('/blind/blind-demo-01')).json() as BlindTest
  assert.equal(blindDetail.n_voted, 1)
  const revealRes = await rt.handleRequest('/blind/blind-demo-01/reveal', { method: 'POST' })
  assert.equal(revealRes.status, 200)
  const result = await revealRes.json() as BlindResult
  assert.equal(result.id, 'blind-demo-01')
  assert.equal(result.n_voted, 1)

  // Sweep plan returns nested { plan, groups } with usable cloud candidate
  const sweepPlanRes = await rt.handleRequest('/train/sweep/plan', {
    method: 'POST',
    json: {
      characters: ['rin'],
      engines: ['v4'],
      trains: [{ sovits_epochs: 8, sovits_save_every: 4, sovits_batch: 2, gpt_epochs: 12, gpt_save_every: 4, gpt_batch: 4, lora_rank: 32 }],
    },
  })
  assert.equal(sweepPlanRes.status, 200)
  const sweepPlan = await sweepPlanRes.json() as SweepPlan
  assert.ok(sweepPlan.plan && sweepPlan.plan.chosen)
  assert.equal(sweepPlan.groups.length, 1)
  assert.equal(sweepPlan.groups[0].character, 'rin')
  const chosenCand = sweepPlan.plan.candidates.find((c) => c.device === sweepPlan.plan?.chosen)
  assert.ok(chosenCand && chosenCand.type === 'cloud' && chosenCand.available)

  // DELETE /weights/{id} returns full DeletedWeight schema with was_default_for & new_defaults
  const weightsBefore = (await (await rt.handleRequest('/weights?character=alice')).json() as WeightList).weights
  const defaultAliceGpt = weightsBefore.find((w) => w.type === 'gpt' && w.is_default)!
  const deletedWeight = await (await rt.handleRequest(`/weights/${encodeURIComponent(defaultAliceGpt.id)}`, {
    method: 'DELETE',
  })).json() as DeletedWeight
  assert.equal(deletedWeight.id, defaultAliceGpt.id)
  assert.deepEqual(deletedWeight.was_default_for, ['alice'])
  assert.ok(Array.isArray(deletedWeight.new_defaults))

  // Work line edit + regenerate/generate always selects newly generated candidate
  const work2 = await (await rt.handleRequest('/works', { method: 'POST', json: { title: '台词重生成校验' } })).json() as Work
  const work2WithLine = await (await rt.handleRequest(`/works/${work2.id}/lines`, {
    method: 'POST',
    json: { audio_id: 'aud-preview-001' },
  })).json() as Work
  const line0 = work2WithLine.lines[0]
  const oldPicked = line0.picked
  await rt.handleRequest(`/works/${work2.id}`, {
    method: 'PATCH',
    json: { title: work2.title, lines: [{ ...line0, text: '编辑后的新台词' }] },
  })
  await rt.handleRequest(`/works/${work2.id}/generate`, {
    method: 'POST',
    json: { line_ids: [line0.id], n: 1 },
  })
  const afterWorkGen = await (await rt.handleRequest(`/works/${work2.id}`)).json() as Work
  assert.notEqual(afterWorkGen.lines[0].picked, oldPicked)
  assert.equal(afterWorkGen.lines[0].candidates[0].text, '编辑后的新台词')
  assert.equal(afterWorkGen.lines[0].picked, afterWorkGen.lines[0].candidates[0].id)
  const prevPicked = afterWorkGen.lines[0].picked
  await rt.handleRequest(`/works/${work2.id}/lines/${line0.id}/regenerate`, { method: 'POST' })
  const afterLineRegen = await (await rt.handleRequest(`/works/${work2.id}`)).json() as Work
  assert.notEqual(afterLineRegen.lines[0].picked, prevPicked)
  assert.equal(afterLineRegen.lines[0].picked, afterLineRegen.lines[0].candidates[0].id)

  // Blind creation hides submitted a/b combos before reveal, registers job in /jobs/{id}, and reveals exact submitted combos
  const rinBlind = await (await rt.handleRequest('/blind', {
    method: 'POST',
    json: {
      character: 'rin',
      eval_set: 'mini',
      repeats: 2,
      a: { engine: 'v2proplus', gpt: 'rin_v2pp-e15.ckpt', sovits: 'rin_v2pp_e12_s280.pth' },
      b: { engine: 'v4', gpt: 'rin_v4-e12.ckpt', sovits: 'rin_v4_e8_s180_l32.pth' },
    },
  })).json() as BlindTest
  assert.equal(rinBlind.a, null)
  assert.equal(rinBlind.b, null)
  assert.ok(rinBlind.questions.length >= 2)
  const blindJobRes = await rt.handleRequest(`/jobs/${rinBlind.job_id}`)
  assert.equal(blindJobRes.status, 200)
  const blindJob = await blindJobRes.json() as Job
  assert.equal((await rt.followJob(blindJob, () => {})).status, 'succeeded')
  const rinReveal = await (await rt.handleRequest(`/blind/${rinBlind.id}/reveal`, { method: 'POST' })).json() as BlindResult
  assert.equal(rinReveal.character, 'rin')
  assert.deepEqual(rinReveal.a.combo, { engine: 'v2proplus', gpt: 'rin_v2pp-e15.ckpt', sovits: 'rin_v2pp_e12_s280.pth' })
  assert.deepEqual(rinReveal.b.combo, { engine: 'v4', gpt: 'rin_v4-e12.ckpt', sovits: 'rin_v4_e8_s180_l32.pth' })
  const rinDetailAfterReveal = await (await rt.handleRequest(`/blind/${rinBlind.id}`)).json() as BlindTest
  assert.deepEqual(rinDetailAfterReveal.a, rinReveal.a.combo)
  assert.deepEqual(rinDetailAfterReveal.b, rinReveal.b.combo)

  // Audio URL resolves to playable data:audio/wav URL
  assert.ok(rt.resolveAudioUrl('/audio/aud-preview-001').startsWith('data:audio/wav;base64,'))
  const wavRes = await rt.handleRequest('/preview-audio/aud-preview-001.wav')
  assert.equal(wavRes.headers.get('Content-Type'), 'audio/wav')
})

test('studio-fixture mock route handlers execute cleanly without ReferenceError', async () => {
  let handler: ((route: { request: () => { method: () => string; url: () => string; postDataJSON: () => unknown }; fulfill: (res: unknown) => Promise<void> }) => Promise<void>) | null = null
  const fakePage = {
    async route(_pattern: string | RegExp, fn: typeof handler) {
      handler = fn
    },
  }
  const { fx } = await setupStudioFixture(fakePage)
  assert.ok(handler, 'expected studio-fixture to register a route handler')

  const callRoute = async (method: string, path: string, body: unknown = null) => {
    let fulfilled: { status?: number; body?: string; contentType?: string } | null = null
    await handler!({
      request: () => ({
        method: () => method,
        url: () => `http://127.0.0.1:5173${path}`,
        postData: () => (body ? JSON.stringify(body) : null),
        postDataJSON: () => body,
      }),
      async fulfill(res: unknown) {
        fulfilled = res as { status?: number; body?: string; contentType?: string }
      },
    })
    return fulfilled!
  }

  // Exercise every fx-gated branch
  fx.failModelsOnce = true
  assert.equal((await callRoute('GET', '/models')).status, 500)
  assert.equal(fx.failModelsOnce, false)
  assert.equal((await callRoute('GET', '/models')).status, 200)

  const stGate = deferred()
  fx.holdStorageRefresh = stGate
  const stPromise = callRoute('GET', '/system/storage?refresh=true')
  stGate.resolve()
  assert.equal((await stPromise).status, 200)

  const slowGate = deferred()
  fx.holdSlowComputeOnce = { gate: slowGate, snapshot: { devices: [], engines: [], auto: {}, month_used: 0 } }
  const slowPromise = callRoute('GET', '/compute')
  slowGate.resolve()
  assert.equal((await slowPromise).status, 200)

  fx.holdComputeGet = deferred()
  const compPromise = callRoute('GET', '/compute')
  fx.holdComputeGet.resolve()
  fx.holdComputeGet = null
  assert.equal((await compPromise).status, 200)

  fx.holdMioVersionsGet = deferred()
  const mioP = callRoute('GET', '/characters/carol/versions')
  fx.holdMioVersionsGet.resolve()
  fx.holdMioVersionsGet = null
  assert.equal((await mioP).status, 200)

  fx.holdAliceVersionsGet = deferred()
  const aliceVP = callRoute('GET', '/characters/alice/versions')
  fx.holdAliceVersionsGet.resolve()
  fx.holdAliceVersionsGet = null
  assert.equal((await aliceVP).status, 200)

  fx.cloudConfirmGen = true
  fx.cloudLiveStatus = true
  fx.cloudRequeueStage = true
  assert.equal((await callRoute('POST', '/tts/candidates/jobs', { compute: 'colab-L4', approved: false, engine: 'v2proplus', n: 1 })).status, 409)
  assert.equal((await callRoute('POST', '/tts/candidates/jobs', { compute: 'colab-L4', approved: true, engine: 'v2proplus', n: 1 })).status, 200)

  fx.holdCloudGenJob = deferred()
  const ev1 = callRoute('GET', '/jobs/j-gen-cloud/events')
  fx.holdCloudGenJob.resolve()
  fx.holdCloudGenJob = null
  assert.equal((await ev1).status, 200)
  assert.equal((await callRoute('GET', '/jobs/j-gen-cloud-live/events')).status, 200)
  assert.equal(fx.cloudRequeueStage, false)

  fx.holdAllStatsGet = deferred()
  const statsP = callRoute('GET', '/reviews/stats')
  fx.holdAllStatsGet.resolve()
  fx.holdAllStatsGet = null
  assert.equal((await statsP).status, 200)

  fx.holdBobPrefsGet = deferred()
  const bobP = callRoute('GET', '/characters/bob/prefs')
  fx.holdBobPrefsGet.resolve()
  fx.holdBobPrefsGet = null
  assert.equal((await bobP).status, 200)

  assert.equal(fx.alicePrefsGetCount, 0)
  assert.equal((await callRoute('GET', '/characters/alice/prefs')).status, 200)
  assert.equal(fx.alicePrefsGetCount, 1)

  fx.holdAlicePrefsPatch = deferred()
  const patchP = callRoute('PATCH', '/characters/alice/prefs', { synth_params: { speed: 1.1 } })
  fx.holdAlicePrefsPatch.resolve()
  fx.holdAlicePrefsPatch = null
  assert.equal((await patchP).status, 200)
})
