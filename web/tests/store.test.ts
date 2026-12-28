import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  allKnownEngines,
  engineLabel,
  engineList,
  engineSupportsAuxRefs,
  engineSupportsSampleSteps,
  installedComputeEngines,
  isValidPrimaryRefDuration,
  preferredEngine,
  trainableComputeEngines,
} from '../src/store/engines.ts'
import { applyPrefsToParams, synthParamsFromPrefs } from '../src/store/prefs.ts'
import { lineInput, lineMatches, synthesisKey } from '../src/store/works.ts'
import { DEFAULT_SYNTH_PARAMS, emptyVersions } from '../src/store/types.ts'
import type { AudioItem, CandidatesParams, CharacterPrefs, ComputeDevice, EngineInfo, WorkLine } from '../src/api/types.ts'

const engineFixtures: EngineInfo[] = [
  {
    id: 'v4',
    version: 'v4',
    code: 'fork',
    code_path: 'gsv',
    zero_shot: true,
    trainable: true,
    train_method: 'lora',
    pretrained_gpt: 'g.ckpt',
    pretrained_sovits: 's.pth',
    has_july_weights: false,
    supports_aux_refs: false,
  },
  {
    id: 'v2proplus',
    version: 'v2ProPlus',
    code: 'fork',
    code_path: 'gsv',
    zero_shot: false,
    trainable: true,
    train_method: 'full',
    pretrained_gpt: 'g.ckpt',
    pretrained_sovits: 's.pth',
    has_july_weights: false,
    supports_aux_refs: true,
  },
]

const device = (id: string, type: 'local' | 'lan' | 'cloud', engines: string[]): ComputeDevice => ({
  id,
  name: id,
  type,
  status: 'idle',
  engines,
  loaded: [],
  premium: false,
  wakeable: false,
  warm: 0,
  speeds: {},
})

test('preferredEngine chooses single, prefers v2proplus on multi, respects available pool', () => {
  assert.equal(preferredEngine(['v4']), 'v4')
  assert.equal(preferredEngine(['v4', 'v2proplus']), 'v2proplus')
  assert.equal(preferredEngine(['v4', 'v2pro'], ['v4']), 'v4')
  assert.equal(preferredEngine(['v5turbo'], ['v2pro', 'v2proplus']), 'v2proplus')
  assert.equal(preferredEngine([]), 'v2proplus')
})

test('engineList, engineLabel, aux_refs, sample_steps, and duration gates', () => {
  assert.deepEqual(engineList({ engineInfos: engineFixtures }), ['v2proplus', 'v4'])
  assert.equal(engineLabel({ engineInfos: engineFixtures }, 'v4'), 'v4 · 零样本 · 可训练')
  assert.equal(engineSupportsAuxRefs({ engineInfos: engineFixtures }, 'v2proplus'), true)
  assert.equal(engineSupportsAuxRefs({ engineInfos: engineFixtures }, 'v4'), false)
  assert.equal(engineSupportsSampleSteps('v4'), true)
  assert.equal(engineSupportsSampleSteps('v2proplus'), false)
  assert.equal(isValidPrimaryRefDuration(3), true)
  assert.equal(isValidPrimaryRefDuration(10), true)
  assert.equal(isValidPrimaryRefDuration(2.9), false)
  assert.equal(isValidPrimaryRefDuration(10.1), false)
})

test('compute engine sets exclude train/scorer and lan from trainable set', () => {
  const s = {
    devices: [
      device('local', 'local', ['v2proplus', 'train']),
      device('lan-1', 'lan', ['v4', 'scorer']),
      device('cloud-1', 'cloud', ['v2pro']),
    ],
    computeEngines: ['v2'],
    engineInfos: engineFixtures,
  }
  assert.deepEqual([...installedComputeEngines(s)].sort(), ['scorer', 'train', 'v2pro', 'v2proplus', 'v4'])
  assert.deepEqual([...trainableComputeEngines(s)].sort(), ['train', 'v2pro', 'v2proplus'])
  assert.equal(allKnownEngines(s).includes('train'), false)
  assert.equal(allKnownEngines(s).includes('scorer'), false)
  assert.equal(allKnownEngines(s).includes('v2'), true)
})

test('synthParamsFromPrefs and applyPrefsToParams merge cleanly and honor skipKeys', () => {
  const base: CandidatesParams = {
    text: 'hello',
    character: 'alice',
    engine: 'v2proplus',
    gpt: null,
    sovits: null,
    ref_id: 'old-ref',
    version: null,
    emotion: null,
    ...DEFAULT_SYNTH_PARAMS,
    seed: -1,
    aux_ref_ids: ['keep-aux'],
    approved: false,
    format: 'wav',
    debug: false,
    return_json: true,
    n: 4,
  }
  const prefs: CharacterPrefs = {
    slug: 'alice',
    default_ref: 'def-ref',
    last_ref_id: null,
    aux_ref_ids: ['def-ref', 'aux-1'],
    synth_params: { speed: 1.15, temperature: 0.8 },
  }
  assert.equal(synthParamsFromPrefs(prefs).speed, 1.15)
  assert.equal(synthParamsFromPrefs(null).speed, DEFAULT_SYNTH_PARAMS.speed)

  const applied = applyPrefsToParams(base, prefs)
  assert.equal(applied.speed, 1.15)
  assert.equal(applied.temperature, 0.8)
  assert.equal(applied.ref_id, null)
  assert.deepEqual(applied.aux_ref_ids, ['aux-1'])

  const skipped = applyPrefsToParams(base, prefs, new Set(['speed', 'ref_id', 'aux_ref_ids']))
  assert.equal(skipped.speed, 1)
  assert.equal(skipped.ref_id, 'old-ref')
  assert.deepEqual(skipped.aux_ref_ids, ['keep-aux'])
})

test('works helpers lineInput, lineMatches, synthesisKey, and emptyVersions', () => {
  const line: WorkLine = {
    id: 'draft-123',
    character: 'alice',
    text: 'こんにちは',
    engine: 'v2proplus',
    ref_id: 'ref-1',
    emotion: null,
    gpt: 'a.ckpt',
    sovits: 'a.pth',
    version: 'v1',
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
  assert.equal(lineInput(line).id, null)
  assert.equal(lineInput({ ...line, id: 'line-9' }).id, 'line-9')

  const audio: AudioItem = {
    id: 'a1',
    created: '2026-11-01T00:00:00Z',
    audio_url: '/audio/a1',
    text: 'こんにちは',
    text_lang: 'ja',
    character: 'alice',
    engine: 'v2proplus',
    gpt: 'a.ckpt',
    sovits: 'a.pth',
    ref_id: 'ref-1',
    seed: 1,
    duration: 2,
    infer_sec: 0.5,
    synth_wall_sec: 0.6,
    semantic_tokens: 100,
    vram_peak_mb: 1000,
    ratio_vs_ref: [0.5],
    review: null,
  }
  assert.equal(lineMatches(line, audio), true)
  assert.equal(lineMatches({ ...line, text: '別' }, audio), false)
  assert.equal(synthesisKey(line), synthesisKey({ ...line, pause_after: 2.0, id: 'line-9' }))
  assert.notEqual(synthesisKey(line), synthesisKey({ ...line, speed: 1.2 }))
  assert.deepEqual(emptyVersions(), { character: '', rows: [], selectedID: null, loading: false, message: null })
})
