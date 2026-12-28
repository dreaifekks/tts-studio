import type {
  AudioItem,
  AutoSettings,
  BlindTest,
  CharacterInfo,
  CharacterPrefs,
  CloudInfo,
  ComputeDevice,
  DatasetInfo,
  EngineInfo,
  EvalSet,
  Job,
  LibraryInfo,
  ModelVersion,
  Ref,
  ReviewStats,
  StorageOverview,
  SystemInfo,
  TrainEval,
  WeightEntry,
  Work,
} from '../api/types.ts'

export interface PreviewData {
  engines: EngineInfo[]
  characters: CharacterInfo[]
  prefs: Record<string, CharacterPrefs>
  versions: Record<string, ModelVersion[]>
  refs: Ref[]
  weights: WeightEntry[]
  audios: AudioItem[]
  works: Work[]
  jobs: Job[]
  datasets: DatasetInfo[]
  evalSets: EvalSet[]
  evals: Record<string, TrainEval>
  blinds: BlindTest[]
  devices: ComputeDevice[]
  auto: AutoSettings
  monthUsed: number
  library: LibraryInfo
  cloud: CloudInfo
  systemInfo: SystemInfo
  storage: StorageOverview
  stats: ReviewStats
}

const NOW = '2026-11-15T09:00:00Z'

const wRef = (name: string, engine: string, source: 'user' | 'july' | 'pretrained' = 'user', epoch: number | null = 15) => ({
  name,
  source,
  epoch,
  job_id: null,
  id: `${engine}:${name}`,
  display_name: name,
  hidden: false,
})

export function createInitialPreviewData(): PreviewData {
  const engines: EngineInfo[] = [
    {
      id: 'v2proplus',
      version: 'v2ProPlus',
      code: 'fork',
      code_path: 'engines/gsv',
      zero_shot: false,
      trainable: true,
      train_method: 'full',
      pretrained_gpt: 'pretrained/v2proplus_gpt.ckpt',
      pretrained_sovits: 'pretrained/v2proplus_sovits.pth',
      has_july_weights: false,
      supports_aux_refs: true,
      train_defaults: {
        sovits_epochs: 12,
        sovits_save_every: 4,
        sovits_batch: 4,
        gpt_epochs: 15,
        gpt_save_every: 5,
        gpt_batch: 4,
        lora: false,
        lora_rank: null,
        lora_ranks: [],
      },
    },
    {
      id: 'v2pro',
      version: 'v2Pro',
      code: 'fork',
      code_path: 'engines/gsv',
      zero_shot: false,
      trainable: true,
      train_method: 'full',
      pretrained_gpt: 'pretrained/v2pro_gpt.ckpt',
      pretrained_sovits: 'pretrained/v2pro_sovits.pth',
      has_july_weights: false,
      supports_aux_refs: true,
      train_defaults: {
        sovits_epochs: 12,
        sovits_save_every: 4,
        sovits_batch: 4,
        gpt_epochs: 15,
        gpt_save_every: 5,
        gpt_batch: 4,
        lora: false,
        lora_rank: null,
        lora_ranks: [],
      },
    },
    {
      id: 'v4',
      version: 'v4',
      code: 'fork',
      code_path: 'engines/gsv',
      zero_shot: false,
      trainable: true,
      train_method: 'lora',
      pretrained_gpt: 'pretrained/v4_gpt.ckpt',
      pretrained_sovits: 'pretrained/v4_sovits.pth',
      has_july_weights: false,
      supports_aux_refs: false,
      train_defaults: {
        sovits_epochs: 8,
        sovits_save_every: 4,
        sovits_batch: 2,
        gpt_epochs: 12,
        gpt_save_every: 4,
        gpt_batch: 4,
        lora: true,
        lora_rank: 32,
        lora_ranks: [16, 32, 64],
      },
    },
  ]

  const prefs: Record<string, CharacterPrefs> = {
    alice: {
      slug: 'alice',
      default_ref: 'ref-alice-calm',
      synth_params: {
        speed: 1.0,
        fragment_interval: 0.3,
        top_k: 15,
        top_p: 1.0,
        temperature: 0.95,
        repetition_penalty: 1.35,
        text_split_method: 'cut5',
        sample_steps: null,
        text_lang: 'ja',
      },
      last_ref_id: 'ref-alice-calm',
      aux_ref_ids: [],
    },
    rin: {
      slug: 'rin',
      default_ref: 'ref-rin-happy',
      synth_params: {
        speed: 1.02,
        fragment_interval: 0.28,
        top_k: 15,
        top_p: 0.98,
        temperature: 1.0,
        repetition_penalty: 1.35,
        text_split_method: 'cut5',
        sample_steps: 32,
        text_lang: 'ja',
      },
      last_ref_id: null,
      aux_ref_ids: [],
    },
  }

  const characters: CharacterInfo[] = [
    {
      slug: 'alice',
      source: 'user',
      dataset_id: 'ds-alice',
      default_ref: 'ref-alice-calm',
      prefs: prefs.alice,
      engines: {
        v2proplus: {
          gpt: [wRef('alice_v2pp-e15.ckpt', 'v2proplus', 'user', 15), wRef('alice_v2pp-e10.ckpt', 'v2proplus', 'user', 10)],
          sovits: [wRef('alice_v2pp_e12_s360.pth', 'v2proplus', 'user', 12), wRef('alice_v2pp_e8_s240.pth', 'v2proplus', 'user', 8)],
          default_gpt: 'alice_v2pp-e15.ckpt',
          default_sovits: 'alice_v2pp_e12_s360.pth',
        },
        v2pro: {
          gpt: [wRef('alice_v2p-e15.ckpt', 'v2pro', 'user', 15)],
          sovits: [wRef('alice_v2p_e12_s300.pth', 'v2pro', 'user', 12)],
          default_gpt: 'alice_v2p-e15.ckpt',
          default_sovits: 'alice_v2p_e12_s300.pth',
        },
      },
    },
    {
      slug: 'rin',
      source: 'user',
      dataset_id: 'ds-rin',
      default_ref: 'ref-rin-happy',
      prefs: prefs.rin,
      engines: {
        v2proplus: {
          gpt: [wRef('rin_v2pp-e15.ckpt', 'v2proplus', 'user', 15)],
          sovits: [wRef('rin_v2pp_e12_s280.pth', 'v2proplus', 'user', 12)],
          default_gpt: 'rin_v2pp-e15.ckpt',
          default_sovits: 'rin_v2pp_e12_s280.pth',
        },
        v4: {
          gpt: [wRef('rin_v4-e12.ckpt', 'v4', 'user', 12)],
          sovits: [wRef('rin_v4_e8_s180_l32.pth', 'v4', 'user', 8)],
          default_gpt: 'rin_v4-e12.ckpt',
          default_sovits: 'rin_v4_e8_s180_l32.pth',
        },
      },
    },
  ]

  const versions: Record<string, ModelVersion[]> = {
    alice: [
      {
        id: 'ver-alice-v2pp-e15',
        label: '11 月训练',
        engine: 'v2proplus',
        gpt: 'alice_v2pp-e15.ckpt',
        sovits: 'alice_v2pp_e12_s360.pth',
        score: 0.91,
        score_set: 'mini',
        recommended: true,
        source_run: 'job-train-alice',
        created: '2026-11-10T12:00:00Z',
      },
      {
        id: 'ver-alice-v2p-e15',
        label: '10 月训练',
        engine: 'v2pro',
        gpt: 'alice_v2p-e15.ckpt',
        sovits: 'alice_v2p_e12_s300.pth',
        score: 0.86,
        score_set: 'mini',
        recommended: false,
        source_run: null,
        created: '2026-10-28T08:30:00Z',
      },
    ],
    rin: [
      {
        id: 'ver-rin-v2pp-e15',
        label: '11 月训练',
        engine: 'v2proplus',
        gpt: 'rin_v2pp-e15.ckpt',
        sovits: 'rin_v2pp_e12_s280.pth',
        score: 0.89,
        score_set: 'mini',
        recommended: true,
        source_run: null,
        created: '2026-11-12T10:15:00Z',
      },
      {
        id: 'ver-rin-v4-e12',
        label: 'v4 LoRA 32',
        engine: 'v4',
        gpt: 'rin_v4-e12.ckpt',
        sovits: 'rin_v4_e8_s180_l32.pth',
        score: 0.87,
        score_set: 'mini',
        recommended: false,
        source_run: null,
        created: '2026-11-14T16:40:00Z',
      },
    ],
  }

  const refs: Ref[] = [
    {
      id: 'ref-alice-calm',
      label: '默认参考音频 · 5.4 秒',
      audio_url: '/preview-audio/ref-alice-calm.wav',
      character: 'alice',
      text: '今日はとても静かな午後ですね。ゆっくりお茶でも飲みましょう。',
      lang: 'ja',
      duration: 5.4,
      tags: ['平静', '推荐'],
    },
    {
      id: 'ref-alice-happy',
      label: 'わあ、本当にありがとう… · 4.1 秒',
      audio_url: '/preview-audio/ref-alice-happy.wav',
      character: 'alice',
      text: 'わあ、本当にありがとう！すごく嬉しいよ！',
      lang: 'ja',
      duration: 4.1,
      tags: ['开心'],
    },
    {
      id: 'ref-rin-happy',
      label: '默认参考音频 · 3.8 秒',
      audio_url: '/preview-audio/ref-rin-happy.wav',
      character: 'rin',
      text: 'おはよう！今日も元気にいこうね。',
      lang: 'ja',
      duration: 3.8,
      tags: ['开心', '推荐'],
    },
  ]

  const makeWeight = (
    engine: string,
    character: string,
    type: 'gpt' | 'sovits',
    name: string,
    epoch: number,
    is_default: boolean,
    size_bytes: number,
    step: number | null = null,
  ): WeightEntry => ({
    id: `${engine}:${name}`,
    name,
    engine,
    type,
    character,
    source: 'user',
    epoch,
    step,
    created_at: '2026-11-10T11:50:00Z',
    size_bytes,
    path: `/srv/tts-library/weights/${character}/${engine}/${name}`,
    note: '',
    hidden: false,
    default_for: is_default ? [character] : [],
    is_default,
    evals: [],
    deletable: true,
  })

  const weights: WeightEntry[] = [
    makeWeight('v2proplus', 'alice', 'gpt', 'alice_v2pp-e15.ckpt', 15, true, 155_000_000),
    makeWeight('v2proplus', 'alice', 'sovits', 'alice_v2pp_e12_s360.pth', 12, true, 108_000_000, 360),
    makeWeight('v2proplus', 'alice', 'gpt', 'alice_v2pp-e10.ckpt', 10, false, 155_000_000),
    makeWeight('v2proplus', 'alice', 'sovits', 'alice_v2pp_e8_s240.pth', 8, false, 108_000_000, 240),
    makeWeight('v2proplus', 'rin', 'gpt', 'rin_v2pp-e15.ckpt', 15, true, 154_000_000),
    makeWeight('v2proplus', 'rin', 'sovits', 'rin_v2pp_e12_s280.pth', 12, true, 106_000_000, 280),
    makeWeight('v4', 'rin', 'gpt', 'rin_v4-e12.ckpt', 12, true, 158_000_000),
    makeWeight('v4', 'rin', 'sovits', 'rin_v4_e8_s180_l32.pth', 8, true, 49_000_000, 180),
  ]

  const audios: AudioItem[] = [
    {
      id: 'aud-preview-001',
      character: 'alice',
      text: 'おはよう。今日はいい天気だね。',
      text_lang: 'ja',
      engine: 'v2proplus',
      gpt: 'alice_v2pp-e15.ckpt',
      sovits: 'alice_v2pp_e12_s360.pth',
      ref_id: 'ref-alice-calm',
      seed: 4201,
      speed: 1.0,
      fragment_interval: 0.3,
      aux_ref_ids: [],
      top_k: 15,
      top_p: 1.0,
      temperature: 0.95,
      repetition_penalty: 1.35,
      text_split_method: 'cut5',
      sample_steps: null,
      infer_sec: 0.45,
      synth_wall_sec: 0.5,
      semantic_tokens: 120,
      vram_peak_mb: 1450,
      ratio_vs_ref: [0.52],
      duration: 2.8,
      score: 0.92,
      audio_url: '/preview-audio/aud-preview-001.wav',
      created: '2026-11-15T08:20:00Z',
      review: {
        audio_id: 'aud-preview-001',
        updated: '2026-11-15T08:22:00Z',
        rating: 5,
        verdict: 'good',
        tags: [],
        note: '自然流畅',
      },
    },
    {
      id: 'aud-preview-002',
      character: 'alice',
      text: 'おはよう。今日はいい天気だね。',
      text_lang: 'ja',
      engine: 'v2proplus',
      gpt: 'alice_v2pp-e15.ckpt',
      sovits: 'alice_v2pp_e12_s360.pth',
      ref_id: 'ref-alice-calm',
      seed: 4202,
      speed: 1.0,
      fragment_interval: 0.3,
      aux_ref_ids: [],
      top_k: 15,
      top_p: 1.0,
      temperature: 0.95,
      repetition_penalty: 1.35,
      text_split_method: 'cut5',
      sample_steps: null,
      infer_sec: 0.45,
      synth_wall_sec: 0.5,
      semantic_tokens: 120,
      vram_peak_mb: 1450,
      ratio_vs_ref: [0.52],
      duration: 2.9,
      score: 0.87,
      audio_url: '/preview-audio/aud-preview-002.wav',
      created: '2026-11-15T08:20:10Z',
      review: null,
    },
    {
      id: 'aud-preview-003',
      character: 'rin',
      text: 'また明日、同じ場所で会おうね。',
      text_lang: 'ja',
      engine: 'v2proplus',
      gpt: 'rin_v2pp-e15.ckpt',
      sovits: 'rin_v2pp_e12_s280.pth',
      ref_id: 'ref-rin-happy',
      seed: 8801,
      speed: 1.02,
      fragment_interval: 0.28,
      aux_ref_ids: [],
      top_k: 15,
      top_p: 0.98,
      temperature: 1.0,
      repetition_penalty: 1.35,
      text_split_method: 'cut5',
      sample_steps: null,
      infer_sec: 0.45,
      synth_wall_sec: 0.5,
      semantic_tokens: 120,
      vram_peak_mb: 1450,
      ratio_vs_ref: [0.52],
      duration: 3.1,
      score: 0.89,
      audio_url: '/preview-audio/aud-preview-003.wav',
      created: '2026-11-15T08:30:00Z',
      review: {
        audio_id: 'aud-preview-003',
        updated: '2026-11-15T08:31:00Z',
        rating: 4,
        verdict: null,
        tags: ['节奏怪'],
        note: '',
      },
    },
  ]

  const works: Work[] = [
    {
      id: 'work-demo-01',
      title: '早安短对话演示',
      created: '2026-11-14T10:00:00Z',
      updated: '2026-11-15T08:35:00Z',
      render: null,
      lines: [
        {
          id: 'line-01',
          character: 'alice',
          text: 'おはよう。今日はいい天気だね。',
          engine: 'v2proplus',
          ref_id: 'ref-alice-calm',
          emotion: null,
          gpt: 'alice_v2pp-e15.ckpt',
          sovits: 'alice_v2pp_e12_s360.pth',
          version: 'ver-alice-v2pp-e15',
          top_k: 15,
          top_p: 1.0,
          temperature: 0.95,
          repetition_penalty: 1.35,
          seed: 4201,
          speed: 1.0,
          fragment_interval: 0.3,
          aux_ref_ids: [],
          text_split_method: 'cut5',
          sample_steps: null,
          lang: 'ja',
          pause_after: 0.5,
          candidates: [audios[0], audios[1]],
          picked: 'aud-preview-001',
        },
        {
          id: 'line-02',
          character: 'rin',
          text: 'また明日、同じ場所で会おうね。',
          engine: 'v2proplus',
          ref_id: 'ref-rin-happy',
          emotion: null,
          gpt: 'rin_v2pp-e15.ckpt',
          sovits: 'rin_v2pp_e12_s280.pth',
          version: 'ver-rin-v2pp-e15',
          top_k: 15,
          top_p: 0.98,
          temperature: 1.0,
          repetition_penalty: 1.35,
          seed: 8801,
          speed: 1.02,
          fragment_interval: 0.28,
          aux_ref_ids: [],
          text_split_method: 'cut5',
          sample_steps: null,
          lang: 'ja',
          pause_after: 0.4,
          candidates: [audios[2]],
          picked: 'aud-preview-003',
        },
      ],
    },
  ]

  const bestCombo = {
    gpt: 'alice_v2pp-e15.ckpt',
    sovits: 'alice_v2pp_e12_s360.pth',
    n: 12,
    cer_median: 0.04,
    spk_sim_median: 0.93,
    score_median: 0.91,
    cer_mean: 0.045,
    spk_sim_mean: 0.92,
    score_mean: 0.9,
  }

  const evals: Record<string, TrainEval> = {
    'job-train-alice': {
      job_id: 'job-train-alice',
      character: 'alice',
      engine: 'v2proplus',
      eval_set: 'mini',
      ref_id: 'ref-alice-calm',
      sentences: ['おはよう。今日はいい天気だね。', '次の駅で降りるから、準備してね。'],
      candidates_per_sentence: 3,
      combos: [
        bestCombo,
        {
          gpt: 'alice_v2pp-e10.ckpt',
          sovits: 'alice_v2pp_e8_s240.pth',
          n: 12,
          cer_median: 0.07,
          spk_sim_median: 0.88,
          score_median: 0.85,
          cer_mean: 0.075,
          spk_sim_mean: 0.87,
          score_mean: 0.84,
        },
      ],
      best: bestCombo,
    },
  }

  const jobs: Job[] = [
    {
      id: 'job-train-alice',
      kind: 'train',
      target: 'alice',
      status: 'succeeded',
      progress: 1,
      stage: '训练与评测完成',
      created: '2026-11-10T09:00:00Z',
      started: '2026-11-10T09:01:00Z',
      finished: '2026-11-10T11:58:00Z',
      error: null,
      completed: [],
      log_tail: [],
    },
  ]

  const datasets: DatasetInfo[] = [
    { id: 'ds-alice', name: 'alice', path: '/srv/tts-library/datasets/alice', character: 'alice', lines: 184, total_minutes: 18.7 },
    { id: 'ds-rin', name: 'rin', path: '/srv/tts-library/datasets/rin', character: 'rin', lines: 142, total_minutes: 14.3 },
  ]

  const evalSets: EvalSet[] = [
    {
      name: 'mini',
      description: '快速评测集',
      default: true,
      candidates: 3,
      sentences: [{ text: 'おはよう。今日はいい天気だね。', tests: ['daily'] }],
    },
    {
      name: 'hard',
      description: '难句评测集',
      default: false,
      candidates: 3,
      sentences: [{ text: '次の駅で降りるから、準備してね。', tests: ['prosody'] }],
    },
  ]

  const blinds: BlindTest[] = [
    {
      id: 'blind-demo-01',
      title: 'alice · mini · 2026-11-15 08:00',
      created: '2026-11-15T08:00:00Z',
      character: 'alice',
      eval_set: 'mini',
      repeats: 1,
      ref_id: 'ref-alice-calm',
      a: null,
      b: null,
      status: 'ready',
      job_id: 'job-blind-01',
      n_questions: 2,
      n_ready: 2,
      n_voted: 0,
      revealed: false,
      questions: [
        {
          id: 'q-0',
          index: 0,
          text: 'おはよう。今日はいい天気だね。',
          tests: ['daily'],
          ready: true,
          left_url: '/preview-audio/blind-0-left.wav',
          right_url: '/preview-audio/blind-0-right.wav',
          vote: null,
          note: '',
        },
        {
          id: 'q-1',
          index: 1,
          text: '次の駅で降りるから、準備してね。',
          tests: ['prosody'],
          ready: true,
          left_url: '/preview-audio/blind-1-left.wav',
          right_url: '/preview-audio/blind-1-right.wav',
          vote: null,
          note: '',
        },
      ],
    },
  ]

  const devices: ComputeDevice[] = [
    {
      id: 'local',
      name: 'Local Workstation',
      type: 'local',
      status: 'idle',
      engines: ['v2proplus', 'v2pro', 'v4'],
      loaded: ['v2proplus'],
      premium: false,
      wakeable: false,
      warm: 0,
      caps: ['tts', 'train'],
      speeds: {
        v2proplus: { sec_per_item: 0.45, source: 'measured' },
        v2pro: { sec_per_item: 0.42, source: 'measured' },
        v4: { sec_per_item: 0.85, source: 'reference' },
      },
      disk_free_bytes: 140_000_000_000,
      disk_total_bytes: 512_000_000_000,
      cache_bytes: 12_400_000_000,
    },
    {
      id: 'lan-studio-box',
      name: 'LAN GPU Node',
      type: 'lan',
      status: 'idle',
      engines: ['v2proplus', 'v2pro'],
      loaded: ['v2proplus'],
      premium: false,
      wakeable: false,
      warm: 0,
      caps: ['tts'],
      speeds: {
        v2proplus: { sec_per_item: 0.28, source: 'measured' },
        v2pro: { sec_per_item: 0.26, source: 'measured' },
      },
      disk_free_bytes: 280_000_000_000,
      disk_total_bytes: 1_000_000_000_000,
      cache_bytes: 8_200_000_000,
    },
    {
      id: 'colab-t4',
      name: 'Colab Pool · T4',
      type: 'cloud',
      status: 'idle',
      loaded: [],
      premium: false,
      wakeable: false,
      warm: 0,
      engines: ['v2proplus', 'v2pro', 'v4'],
      caps: ['tts', 'train'],
      speeds: {
        v2proplus: { sec_per_item: 0.35, source: 'reference' },
        v2pro: { sec_per_item: 0.33, source: 'reference' },
        v4: { sec_per_item: 0.62, source: 'reference' },
      },
    },
  ]

  const auto: AutoSettings = {
    mode: 'auto',
    device: null,
    ask_over: 2,
    ask_month: 500,
  }

  const library: LibraryInfo = {
    selected: true,
    path: '/srv/tts-library',
    kind: 'local',
    id: 'lib-preview',
    owner: { machine_id: 'local-preview', name: 'Preview Workbench' },
    owned: true,
    this_machine: { machine_id: 'local-preview', name: 'Preview Workbench' },
    conflicts: 0,
    conflict_files: [],
    broken_files: [],
  }

  const cloud: CloudInfo = {
    installed: true,
    account_labels: { 'acct-demo': 'demo-pool@example.invalid' },
    accounts: [
      {
        id: 'acct-demo',
        label: 'demo-pool@example.invalid',
        email: 'demo-pool@example.invalid',
        balance: 184.5,
        month_used_estimate: 42.5,
        gpus: ['T4', 'L4'],
        disabled: false,
        error: null,
      },
    ],
    gpus: [
      {
        gpu: 'T4',
        label: 'NVIDIA T4',
        account_count: 1,
        units_per_hour: 1.96,
        hours_left: 94.1,
        available: true,
        reason: null,
        premium: false,
        speeds: {
          v2proplus: { sec_per_item: 0.35, source: 'reference' },
          v2pro: { sec_per_item: 0.33, source: 'reference' },
        },
      },
      {
        gpu: 'L4',
        label: 'NVIDIA L4',
        account_count: 1,
        units_per_hour: 4.8,
        hours_left: 38.4,
        available: true,
        reason: null,
        premium: true,
        speeds: {
          v2proplus: { sec_per_item: 0.22, source: 'reference' },
          v4: { sec_per_item: 0.42, source: 'reference' },
        },
      },
    ],
    total_balance: 184.5,
    month_used_estimate: 42.5,
    usage_monthly: [],
    settings: {
      gpu_pref: 'T4',
      max_minutes: 120,
      keep_minutes: 15,
    },
  }

  const systemInfo: SystemInfo = {
    web_url: 'http://preview.local:5173/ui/?preview=1',
    host: 'preview.local',
    port: 5173,
    lan_reachable: false,
    web_available: true,
    machine: 'preview-workbench',
  }

  const storage: StorageOverview = {
    measured_at: NOW,
    disk: {
      path: '/srv/tts-library',
      total_bytes: 512_000_000_000,
      used_bytes: 372_000_000_000,
      free_bytes: 140_000_000_000,
    },
    library: {
      selected: true,
      kind: 'local',
      path: '/srv/tts-library',
      total_bytes: 18_400_000_000,
      local_bytes: 18_400_000_000,
      categories: [
        { key: 'weights', label: '模型权重', bytes: 12_000_000_000, files: 14 },
        { key: 'refs', label: '参考音频', bytes: 1_800_000_000, files: 320 },
        { key: 'audio', label: '生成历史', bytes: 4_600_000_000, files: 912 },
      ],
    },
    local: {
      machine: 'preview-workbench',
      total_bytes: 12_400_000_000,
      categories: [
        { key: 'cache', label: '引擎缓存', bytes: 12_400_000_000, files: 48 },
      ],
    },
  }

  const stats: ReviewStats = {
    overall: {
      key: 'overall',
      n: 3,
      avg_rating: 4.5,
      good_ratio: 0.67,
      bad_ratio: 0,
      avg_score: 0.89,
      tag_ratios: { 节奏怪: 0.33 },
    },
    dimensions: [],
  }

  return {
    engines,
    characters,
    prefs,
    versions,
    refs,
    weights,
    audios,
    works,
    jobs,
    datasets,
    evalSets,
    evals,
    blinds,
    devices,
    auto,
    monthUsed: 42.5,
    library,
    cloud,
    systemInfo,
    storage,
    stats,
  }
}
