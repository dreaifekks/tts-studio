// Core HTTP API value types aligned with api/openapi.json (verified by ContractTests).
import Foundation

struct AddLineRequest: Codable, Sendable {
    var line: WorkLineIn? = nil
    var audio_id: String? = nil
    var position: Int? = nil
}

struct AttachRequest: Codable, Sendable {
    var audio_id: String
    var pick: Bool = true
}

struct AudioItem: Codable, Sendable, Identifiable {
    var id: String
    var created: String
    var audio_url: String
    var mel_url: String? = nil
    var text: String
    var text_lang: String? = nil
    var character: String
    var engine: String
    var gpt: String
    var sovits: String
    var ref_id: String
    var seed: Int
    var top_k: Int? = nil
    var top_p: Double? = nil
    var temperature: Double? = nil
    var repetition_penalty: Double? = nil
    var speed: Double? = nil
    var fragment_interval: Double? = nil
    var text_split_method: String? = nil
    var sample_steps: Int? = nil
    var aux_ref_ids: [String] = []
    var duration: Double
    var infer_sec: Double
    var synth_wall_sec: Double
    var semantic_tokens: Int
    var vram_peak_mb: Int
    var ratio_vs_ref: [Double]
    var asr_text: String? = nil
    var cer: Double? = nil
    var cer_kana: Double? = nil
    var spk_sim: Double? = nil
    var score: Double? = nil
    var segments: [Segment]? = nil
    var work_id: String? = nil
    var compute: String? = nil
    var review: Review? = nil

    enum CodingKeys: String, CodingKey {
        case id, created, audio_url, mel_url, text, text_lang, character, engine, gpt, sovits, ref_id, seed
        case top_k, top_p, temperature, repetition_penalty, speed, fragment_interval, text_split_method, sample_steps, aux_ref_ids
        case duration, infer_sec, synth_wall_sec, semantic_tokens, vram_peak_mb, ratio_vs_ref
        case asr_text, cer, cer_kana, spk_sim, score, segments, work_id, compute, review
    }

    init(
        id: String, created: String, audio_url: String, mel_url: String? = nil,
        text: String, text_lang: String? = nil, character: String, engine: String,
        gpt: String, sovits: String, ref_id: String, seed: Int,
        top_k: Int? = nil, top_p: Double? = nil, temperature: Double? = nil,
        repetition_penalty: Double? = nil, speed: Double? = nil, fragment_interval: Double? = nil,
        text_split_method: String? = nil, sample_steps: Int? = nil, aux_ref_ids: [String] = [],
        duration: Double, infer_sec: Double, synth_wall_sec: Double, semantic_tokens: Int,
        vram_peak_mb: Int, ratio_vs_ref: [Double], asr_text: String? = nil,
        cer: Double? = nil, cer_kana: Double? = nil, spk_sim: Double? = nil,
        score: Double? = nil, segments: [Segment]? = nil, work_id: String? = nil,
        compute: String? = nil, review: Review? = nil
    ) {
        self.id = id; self.created = created; self.audio_url = audio_url; self.mel_url = mel_url
        self.text = text; self.text_lang = text_lang; self.character = character; self.engine = engine
        self.gpt = gpt; self.sovits = sovits; self.ref_id = ref_id; self.seed = seed
        self.top_k = top_k; self.top_p = top_p; self.temperature = temperature
        self.repetition_penalty = repetition_penalty; self.speed = speed; self.fragment_interval = fragment_interval
        self.text_split_method = text_split_method; self.sample_steps = sample_steps; self.aux_ref_ids = aux_ref_ids
        self.duration = duration; self.infer_sec = infer_sec; self.synth_wall_sec = synth_wall_sec
        self.semantic_tokens = semantic_tokens; self.vram_peak_mb = vram_peak_mb; self.ratio_vs_ref = ratio_vs_ref
        self.asr_text = asr_text; self.cer = cer; self.cer_kana = cer_kana; self.spk_sim = spk_sim
        self.score = score; self.segments = segments; self.work_id = work_id
        self.compute = compute; self.review = review
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        created = try c.decode(String.self, forKey: .created)
        audio_url = try c.decode(String.self, forKey: .audio_url)
        mel_url = try c.decodeIfPresent(String.self, forKey: .mel_url)
        text = try c.decode(String.self, forKey: .text)
        text_lang = try c.decodeIfPresent(String.self, forKey: .text_lang)
        character = try c.decode(String.self, forKey: .character)
        engine = try c.decode(String.self, forKey: .engine)
        gpt = try c.decode(String.self, forKey: .gpt)
        sovits = try c.decode(String.self, forKey: .sovits)
        ref_id = try c.decode(String.self, forKey: .ref_id)
        seed = try c.decode(Int.self, forKey: .seed)
        top_k = try c.decodeIfPresent(Int.self, forKey: .top_k)
        top_p = try c.decodeIfPresent(Double.self, forKey: .top_p)
        temperature = try c.decodeIfPresent(Double.self, forKey: .temperature)
        repetition_penalty = try c.decodeIfPresent(Double.self, forKey: .repetition_penalty)
        speed = try c.decodeIfPresent(Double.self, forKey: .speed)
        fragment_interval = try c.decodeIfPresent(Double.self, forKey: .fragment_interval)
        text_split_method = try c.decodeIfPresent(String.self, forKey: .text_split_method)
        sample_steps = try c.decodeIfPresent(Int.self, forKey: .sample_steps)
        aux_ref_ids = try c.decodeIfPresent([String].self, forKey: .aux_ref_ids) ?? []
        duration = try c.decode(Double.self, forKey: .duration)
        infer_sec = try c.decode(Double.self, forKey: .infer_sec)
        synth_wall_sec = try c.decode(Double.self, forKey: .synth_wall_sec)
        semantic_tokens = try c.decode(Int.self, forKey: .semantic_tokens)
        vram_peak_mb = try c.decode(Int.self, forKey: .vram_peak_mb)
        ratio_vs_ref = try c.decode([Double].self, forKey: .ratio_vs_ref)
        asr_text = try c.decodeIfPresent(String.self, forKey: .asr_text)
        cer = try c.decodeIfPresent(Double.self, forKey: .cer)
        cer_kana = try c.decodeIfPresent(Double.self, forKey: .cer_kana)
        spk_sim = try c.decodeIfPresent(Double.self, forKey: .spk_sim)
        score = try c.decodeIfPresent(Double.self, forKey: .score)
        segments = try c.decodeIfPresent([Segment].self, forKey: .segments)
        work_id = try c.decodeIfPresent(String.self, forKey: .work_id)
        compute = try c.decodeIfPresent(String.self, forKey: .compute)
        review = try c.decodeIfPresent(Review.self, forKey: .review)
    }
}

struct AudioPage: Codable, Sendable {
    var total: Int
    var items: [AudioItem]
}

struct BlindCombo: Codable, Sendable {
    var engine: String
    var gpt: String
    var sovits: String
}

struct BlindComboResult: Codable, Sendable {
    var label: String
    var combo: BlindCombo
    var wins: Int
    var losses: Int
    var ties: Int
    var win_rate: Double? = nil
    var auto_score_mean: Double? = nil
}

struct BlindCreate: Codable, Sendable {
    var character: String
    var a: BlindSide
    var b: BlindSide
    var eval_set: String = "hard"
    var repeats: Int = 1
    var ref_id: String? = nil
    var title: String? = nil
}

struct BlindGenerateInput: Codable, Sendable {}

struct BlindList: Codable, Sendable {
    var total: Int
    var tests: [BlindSummary]
}

struct BlindQuestion: Codable, Sendable, Identifiable {
    var id: String
    var index: Int
    var text: String
    var tests: [String]
    var ready: Bool
    var left_url: String? = nil
    var right_url: String? = nil
    var vote: String? = nil
    var note: String = ""
    var voted_at: String? = nil
}

struct BlindResult: Codable, Sendable, Identifiable {
    var id: String
    var title: String
    var character: String
    var eval_set: String
    var n_questions: Int
    var n_voted: Int
    var revealed_at: String
    var a: BlindComboResult
    var b: BlindComboResult
    var questions: [BlindRevealQuestion]
}

struct BlindRevealQuestion: Codable, Sendable, Identifiable {
    var id: String
    var index: Int
    var text: String
    var tests: [String]
    var vote: String? = nil
    var note: String
    var left: String? = nil
    var winner: String? = nil
    var a_audio_url: String? = nil
    var b_audio_url: String? = nil
    var a_score: Double? = nil
    var b_score: Double? = nil
}

struct BlindSide: Codable, Sendable, Equatable {
    var engine: String = "v2proplus"
    var gpt: String? = nil
    var sovits: String? = nil
    var version: String? = nil
}

struct BlindSummary: Codable, Sendable, Identifiable {
    var id: String
    var title: String
    var created: String
    var character: String
    var eval_set: String
    var repeats: Int
    var ref_id: String
    var a: BlindCombo? = nil
    var b: BlindCombo? = nil
    var status: String
    var job_id: String
    var n_questions: Int
    var n_ready: Int
    var n_voted: Int
    var revealed: Bool
}

struct BlindTest: Codable, Sendable, Identifiable {
    var id: String
    var title: String
    var created: String
    var character: String
    var eval_set: String
    var repeats: Int
    var ref_id: String
    var a: BlindCombo? = nil
    var b: BlindCombo? = nil
    var status: String
    var job_id: String
    var n_questions: Int
    var n_ready: Int
    var n_voted: Int
    var revealed: Bool
    var questions: [BlindQuestion]
}

struct BlindVote: Codable, Sendable {
    var choice: String
    var note: String = ""
}

struct Body_upload_ref_refs_upload_post: Codable, Sendable {
    var audio: String
    var text: String
    var lang: String = "ja"
    var character: String = "custom"
}

struct CandidatesParams: Codable, Sendable, Equatable {
    var engine: String = "v2proplus"
    var ref_id: String? = nil
    var emotion: String? = nil
    var gpt: String? = nil
    var sovits: String? = nil
    var top_k: Int = 15
    var top_p: Double = 1.0
    var temperature: Double = 1.0
    var repetition_penalty: Double = 1.35
    var seed: Int = -1
    var speed: Double = 1.0
    var fragment_interval: Double = 0.3
    var text_split_method: String = "cut5"
    var sample_steps: Int? = nil
    var aux_ref_ids: [String] = []
    var text: String
    var character: String = ""
    var text_lang: String = "ja"
    var format: String = "wav"
    var debug: Bool = false
    var return_json: Bool = false
    var n: Int = 6
    var version: String? = nil
}

struct CandidatesResult: Codable, Sendable {
    var engine: String
    var ref_id: String
    var ref_text: String
    var elapsed_sec: Double
    var candidates: [AudioItem]
}

struct CharacterSynthParams: Codable, Sendable, Equatable {
    var speed: Double? = nil
    var fragment_interval: Double? = nil
    var top_k: Int? = nil
    var top_p: Double? = nil
    var temperature: Double? = nil
    var repetition_penalty: Double? = nil
    var text_split_method: String? = nil
    var sample_steps: Int? = nil
    var text_lang: String? = nil

    var isEmpty: Bool {
        speed == nil && fragment_interval == nil && top_k == nil && top_p == nil &&
        temperature == nil && repetition_penalty == nil && text_split_method == nil &&
        sample_steps == nil && text_lang == nil
    }
}

struct CharacterPrefs: Codable, Sendable, Equatable {
    var slug: String
    var default_ref: String? = nil
    var synth_params: CharacterSynthParams = CharacterSynthParams()
    var last_ref_id: String? = nil
    var aux_ref_ids: [String] = []

    enum CodingKeys: String, CodingKey {
        case slug, default_ref, synth_params, last_ref_id, aux_ref_ids
    }

    init(slug: String, default_ref: String? = nil, synth_params: CharacterSynthParams = CharacterSynthParams(), last_ref_id: String? = nil, aux_ref_ids: [String] = []) {
        self.slug = slug
        self.default_ref = default_ref
        self.synth_params = synth_params
        self.last_ref_id = last_ref_id
        self.aux_ref_ids = aux_ref_ids
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        slug = try c.decode(String.self, forKey: .slug)
        default_ref = try c.decodeIfPresent(String.self, forKey: .default_ref)
        synth_params = try c.decodeIfPresent(CharacterSynthParams.self, forKey: .synth_params) ?? CharacterSynthParams()
        last_ref_id = try c.decodeIfPresent(String.self, forKey: .last_ref_id)
        aux_ref_ids = try c.decodeIfPresent([String].self, forKey: .aux_ref_ids) ?? []
    }
}

/// Partial update payload for PATCH /characters/{slug}/prefs.
/// Outer `nil` omits the field from JSON; inner `nil` encodes explicit JSON `null`.
struct CharacterPrefsPatch: Encodable, Sendable {
    var default_ref: String?? = nil
    var synth_params: CharacterSynthParams?? = nil
    var reset_synth_params: Bool? = nil
    var last_ref_id: String?? = nil
    var aux_ref_ids: [String]? = nil

    enum CodingKeys: String, CodingKey {
        case default_ref, synth_params, reset_synth_params, last_ref_id, aux_ref_ids
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        if let default_ref {
            if let value = default_ref { try c.encode(value, forKey: .default_ref) }
            else { try c.encodeNil(forKey: .default_ref) }
        }
        if let synth_params {
            if let value = synth_params { try c.encode(value, forKey: .synth_params) }
            else { try c.encodeNil(forKey: .synth_params) }
        }
        if let reset_synth_params {
            try c.encode(reset_synth_params, forKey: .reset_synth_params)
        }
        if let last_ref_id {
            if let value = last_ref_id { try c.encode(value, forKey: .last_ref_id) }
            else { try c.encodeNil(forKey: .last_ref_id) }
        }
        if let aux_ref_ids {
            try c.encode(aux_ref_ids, forKey: .aux_ref_ids)
        }
    }
}

struct CharacterInfo: Codable, Sendable {
    var slug: String
    var source: String
    var dataset_id: String? = nil
    var default_ref: String? = nil
    var prefs: CharacterPrefs? = nil
    var engines: [String: EngineWeights]

    enum CodingKeys: String, CodingKey {
        case slug, source, dataset_id, default_ref, prefs, engines
    }

    init(slug: String, source: String, dataset_id: String? = nil, default_ref: String? = nil, prefs: CharacterPrefs? = nil, engines: [String: EngineWeights]) {
        self.slug = slug
        self.source = source
        self.dataset_id = dataset_id
        self.default_ref = default_ref
        self.prefs = prefs
        self.engines = engines
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        slug = try c.decode(String.self, forKey: .slug)
        source = try c.decode(String.self, forKey: .source)
        dataset_id = try c.decodeIfPresent(String.self, forKey: .dataset_id)
        default_ref = try c.decodeIfPresent(String.self, forKey: .default_ref)
        prefs = try c.decodeIfPresent(CharacterPrefs.self, forKey: .prefs)
        engines = try c.decode([String: EngineWeights].self, forKey: .engines)
    }
}

struct ComboEval: Codable, Sendable {
    var gpt: String
    var sovits: String
    var n: Int
    var cer_median: Double
    var spk_sim_median: Double
    var score_median: Double
    var cer_mean: Double? = nil
    var cer_max: Double? = nil
    var spk_sim_mean: Double? = nil
    var spk_sim_min: Double? = nil
    var score_mean: Double? = nil
    var score_min: Double? = nil
    var per_sentence: [SentenceEval]? = nil
}

struct ComboScore: Codable, Sendable {
    var gpt: String
    var sovits: String
    var n: Int
    var cer_median: Double
    var spk_sim_median: Double
    var score_median: Double
    var cer_mean: Double? = nil
    var cer_max: Double? = nil
    var spk_sim_mean: Double? = nil
    var spk_sim_min: Double? = nil
    var score_mean: Double? = nil
    var score_min: Double? = nil
    var per_sentence: [SentenceEval]? = nil
    var eval_set: String
    var character: String
    var ref_id: String
    var job_id: String
    var evaluated_at: String
}

struct CompareParams: Codable, Sendable {
    var engine: String = "v2proplus"
    var ref_id: String? = nil
    var emotion: String? = nil
    var gpt: String? = nil
    var sovits: String? = nil
    var top_k: Int = 15
    var top_p: Double = 1.0
    var temperature: Double = 1.0
    var repetition_penalty: Double = 1.35
    var seed: Int = -1
    var speed: Double = 1.0
    var fragment_interval: Double = 0.3
    var text_split_method: String = "cut5"
    var sample_steps: Int? = nil
    var aux_ref_ids: [String] = []
    var text: String
    var character: String = ""
    var text_lang: String = "ja"
    var format: String = "wav"
    var debug: Bool = false
    var return_json: Bool = false
    var engines: [String] = ["v2proplus", "v5turbo"]
    var n: Int = 1
    var version: String? = nil
}

struct CompareResult: Codable, Sendable {
    var text: String
    var ref_id: String
    var ref_text: String
    var base_seed: Int
    var elapsed_sec: Double
    var results: [CandidatesResult]
}

struct DatasetInfo: Codable, Sendable, Identifiable {
    var id: String
    var name: String
    var path: String
    var character: String? = nil
    var lines: Int
    var total_minutes: Double
}

struct DatasetList: Codable, Sendable {
    var datasets: [DatasetInfo]
}

struct DatasetPreview: Codable, Sendable, Identifiable {
    var id: String
    var lines_total: Int
    var lines_kept: Int
    var minutes_kept: Double
    var excluded_short: Int
    var excluded_long: Int
    var excluded_interjection: Int
    var interjection_examples: [String]
}

struct DefaultChange: Codable, Sendable {
    var character: String
    var gpt: String
    var sovits: String
}

struct DeletedCharacter: Codable, Sendable {
    var slug: String
    var runs: [String]
    var audio_deleted: Int
}

struct DeletedWeight: Codable, Sendable, Identifiable {
    var id: String
    var path: String
    var was_default_for: [String]
    var new_defaults: [DefaultChange]
}

struct TrainDefaults: Codable, Sendable, Equatable {
    var sovits_epochs: Int
    var sovits_save_every: Int
    var sovits_batch: Int
    var gpt_epochs: Int
    var gpt_save_every: Int
    var gpt_batch: Int
    var lora: Bool
    var lora_rank: Int? = nil
    var lora_ranks: [Int] = []

    enum CodingKeys: String, CodingKey {
        case sovits_epochs, sovits_save_every, sovits_batch
        case gpt_epochs, gpt_save_every, gpt_batch
        case lora, lora_rank, lora_ranks
    }

    init(
        sovits_epochs: Int, sovits_save_every: Int, sovits_batch: Int,
        gpt_epochs: Int, gpt_save_every: Int, gpt_batch: Int,
        lora: Bool, lora_rank: Int? = nil, lora_ranks: [Int] = []
    ) {
        self.sovits_epochs = sovits_epochs
        self.sovits_save_every = sovits_save_every
        self.sovits_batch = sovits_batch
        self.gpt_epochs = gpt_epochs
        self.gpt_save_every = gpt_save_every
        self.gpt_batch = gpt_batch
        self.lora = lora
        self.lora_rank = lora_rank
        self.lora_ranks = lora_ranks
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sovits_epochs = try c.decode(Int.self, forKey: .sovits_epochs)
        sovits_save_every = try c.decode(Int.self, forKey: .sovits_save_every)
        sovits_batch = try c.decode(Int.self, forKey: .sovits_batch)
        gpt_epochs = try c.decode(Int.self, forKey: .gpt_epochs)
        gpt_save_every = try c.decode(Int.self, forKey: .gpt_save_every)
        gpt_batch = try c.decode(Int.self, forKey: .gpt_batch)
        lora = try c.decode(Bool.self, forKey: .lora)
        lora_rank = try c.decodeIfPresent(Int.self, forKey: .lora_rank)
        lora_ranks = try c.decodeIfPresent([Int].self, forKey: .lora_ranks) ?? []
    }
}

struct EngineInfo: Codable, Sendable, Identifiable {
    var id: String
    var version: String
    var code: String
    var code_path: String
    var zero_shot: Bool
    var trainable: Bool
    var train_method: String
    var pretrained_gpt: String
    var pretrained_sovits: String
    var has_july_weights: Bool
    var supports_aux_refs: Bool = false
    var train_defaults: TrainDefaults? = nil

    enum CodingKeys: String, CodingKey {
        case id, version, code, code_path, zero_shot, trainable, train_method
        case pretrained_gpt, pretrained_sovits, has_july_weights
        case supports_aux_refs, train_defaults
    }

    init(
        id: String, version: String, code: String, code_path: String,
        zero_shot: Bool, trainable: Bool, train_method: String,
        pretrained_gpt: String, pretrained_sovits: String, has_july_weights: Bool,
        supports_aux_refs: Bool = false, train_defaults: TrainDefaults? = nil
    ) {
        self.id = id; self.version = version; self.code = code; self.code_path = code_path
        self.zero_shot = zero_shot; self.trainable = trainable; self.train_method = train_method
        self.pretrained_gpt = pretrained_gpt; self.pretrained_sovits = pretrained_sovits
        self.has_july_weights = has_july_weights
        self.supports_aux_refs = supports_aux_refs; self.train_defaults = train_defaults
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        version = try c.decode(String.self, forKey: .version)
        code = try c.decode(String.self, forKey: .code)
        code_path = try c.decode(String.self, forKey: .code_path)
        zero_shot = try c.decode(Bool.self, forKey: .zero_shot)
        trainable = try c.decode(Bool.self, forKey: .trainable)
        train_method = try c.decode(String.self, forKey: .train_method)
        pretrained_gpt = try c.decode(String.self, forKey: .pretrained_gpt)
        pretrained_sovits = try c.decode(String.self, forKey: .pretrained_sovits)
        has_july_weights = try c.decode(Bool.self, forKey: .has_july_weights)
        supports_aux_refs = try c.decodeIfPresent(Bool.self, forKey: .supports_aux_refs) ?? false
        train_defaults = try c.decodeIfPresent(TrainDefaults.self, forKey: .train_defaults)
    }
}

struct EngineWeights: Codable, Sendable {
    var gpt: [WeightFile]
    var sovits: [WeightFile]
    var default_gpt: String
    var default_sovits: String
}

struct ErrorResponse: Codable, Sendable {
    var detail: String
}

struct EvalRequest: Codable, Sendable {
    var version: String? = nil
    var engine: String
    var gpt: String
    var sovits: String
    var character: String? = nil
    var ref_id: String? = nil
    var eval_set: String = "hard"
    var candidates: Int? = nil
}

struct EvalSentence: Codable, Sendable {
    var text: String
    var tests: [String]
}

struct EvalSet: Codable, Sendable {
    var name: String
    var description: String
    var `default`: Bool
    var candidates: Int
    var sentences: [EvalSentence]
}

struct EvalSetList: Codable, Sendable {
    var sets: [EvalSet]
}

struct GenerateRequest: Codable, Sendable {
    var line_ids: [String]? = nil
    var n: Int = 3
}

struct GenerateResult: Codable, Sendable {
    var work_id: String
    var lines: [LineGenResult]
}

struct HTTPValidationError: Codable, Sendable {
    var detail: [ValidationError]? = nil
}

struct Health: Codable, Sendable {
    var status: String
    var time: String
    var training_job: String? = nil
    var workers: [String: WorkerStatus]
    var version: String
    var commit: String
}

struct Job: Codable, Sendable, Identifiable {
    var id: String
    var kind: String
    var target: String
    var status: String
    var progress: Double
    var stage: String
    var created: String
    var started: String? = nil
    var finished: String? = nil
    var error: String? = nil
    var log_tail: [String] = []
    var train_result: TrainResult? = nil
    var generate_result: GenerateResult? = nil
    var render_result: RenderResult? = nil
    var candidates_result: CandidatesResult? = nil
    var compare_result: CompareResult? = nil
    var eval_result: TrainEval? = nil
    var latest: JobItemDone? = nil
    var completed: [JobItemDone] = []
    var compute: JobCompute? = nil
}

struct JobItemDone: Codable, Sendable {
    var audio_id: String
    var audio_url: String
    var score: Double? = nil
    var seed: Int
    var line_id: String? = nil
    var done: Int
    var total: Int
}

struct JobList: Codable, Sendable {
    var jobs: [Job]
    var total: Int? = nil
}

struct LineGenResult: Codable, Sendable {
    var line_id: String
    var picked: String
    var best_score: Double
    var candidates: [String]
}

struct ModelsResponse: Codable, Sendable {
    var characters: [CharacterInfo]
    var engines: [EngineInfo] = []
}

struct PickRequest: Codable, Sendable {
    var audio_id: String
}

struct Ref: Codable, Sendable, Identifiable {
    var id: String
    var audio_url: String
    var character: String
    var text: String
    var lang: String
    var duration: Double
    var tags: [String]
    var label: String = ""
}

struct RefList: Codable, Sendable {
    var count: Int
    var refs: [Ref]
}

struct RegenerateRequest: Codable, Sendable {
    var n: Int = 3
}

struct RenderResult: Codable, Sendable {
    var work_id: String
    var rendered_at: String
    var duration: Double
    var wav_url: String
    var mp3_url: String
    var srt_url: String
    var lrc_url: String
    var lines: [RenderTiming]
}

struct RenderTiming: Codable, Sendable {
    var line_id: String
    var character: String
    var text: String
    var start: Double
    var end: Double
}

struct Review: Codable, Sendable {
    var rating: Int? = nil
    var verdict: String? = nil
    var tags: [String] = []
    var note: String = ""
    var audio_id: String
    var updated: String
}

struct ReviewIn: Codable, Sendable {
    var rating: Int? = nil
    var verdict: String? = nil
    var tags: [String] = []
    var note: String = ""
}

struct ReviewStats: Codable, Sendable {
    var overall: StatsGroup
    var dimensions: [StatsDimension]
}

struct Segment: Codable, Sendable {
    var n_tokens: Int
    var text_phones: Int
    var phones: [String]
    var tokens_per_phone: Double
    var ref_tokens_per_phone: Double
    var ratio_vs_ref: Double
    var hit_max_len: Bool
    var eos_step: Int? = nil
    var eos_by: String? = nil
    var steps: [Step]? = nil
}

struct SentenceEval: Codable, Sendable {
    var index: Int
    var text: String
    var n: Int
    var cer_median: Double
    var cer_max: Double
    var spk_sim_median: Double
    var spk_sim_min: Double
    var score_median: Double
    var score_min: Double
}

struct StatsDimension: Codable, Sendable {
    var dimension: String
    var groups: [StatsGroup]
}

struct StatsGroup: Codable, Sendable {
    var key: String
    var n: Int
    var avg_rating: Double? = nil
    var good_ratio: Double
    var bad_ratio: Double
    var avg_score: Double? = nil
    var tag_ratios: [String: Double]
}

struct Step: Codable, Sendable {
    var step: Int
    var token: Int
    var p: Double
    var p_raw: Double
    var entropy: Double
    var top5: [TokenProb]
}

struct SystemVersion: Codable, Sendable {
    var version: String
    var commit: String
    var dirty: Bool
    var branch: String
}

struct TTSParams: Codable, Sendable {
    var engine: String = "v2proplus"
    var ref_id: String? = nil
    var emotion: String? = nil
    var gpt: String? = nil
    var sovits: String? = nil
    var top_k: Int = 15
    var top_p: Double = 1.0
    var temperature: Double = 1.0
    var repetition_penalty: Double = 1.35
    var seed: Int = -1
    var speed: Double = 1.0
    var fragment_interval: Double = 0.3
    var text_split_method: String = "cut5"
    var sample_steps: Int? = nil
    var aux_ref_ids: [String] = []
    var version: String? = nil
    var text: String
    var character: String = ""
    var text_lang: String = "ja"
    var format: String = "wav"
    var debug: Bool = false
    var return_json: Bool = false
}

struct TagsBody: Codable, Sendable {
    var tags: [String]
}

struct TokenProb: Codable, Sendable {
    var token: Int
    var p: Double
}

struct TrainEval: Codable, Sendable {
    var job_id: String
    var engine: String
    var character: String
    var ref_id: String
    var eval_set: String = "mini"
    var sentences: [String]
    var candidates_per_sentence: Int
    var combos: [ComboEval]
    var best: ComboEval
}

struct TrainFilter: Codable, Sendable {
    var min_sec: Double
    var max_sec: Double
    var exclude_interjections: Bool
    var max_lines: Int? = nil
}

struct TrainRequest: Codable, Sendable, Equatable {
    var slug: String
    var dataset_id: String
    var min_sec: Double = 1.0
    var max_sec: Double = 12.0
    var exclude_interjections: Bool = true
    var max_lines: Int? = nil
    var engine: String = "v2proplus"
    var sovits_epochs: Int = 8
    var sovits_batch: Int = 8
    var sovits_save_every: Int = 4
    var gpt_epochs: Int = 15
    var gpt_batch: Int = 8
    var gpt_save_every: Int = 5
    var lora_rank: Int? = nil
    var ref_id: String? = nil
}

struct TrainResult: Codable, Sendable {
    var slug: String
    var engine: String
    var run_name: String
    var lines_used: Int
    var minutes_used: Double
    var gpt_weights: [String]
    var sovits_weights: [String]
    var eval: TrainEval? = nil
}

struct UpdateRequest: Codable, Sendable {
    var tag: String
}

struct UpdateResult: Codable, Sendable {
    var from: String
    var to: String
}

struct ValidationError: Codable, Sendable {
    var loc: [JSONValue]
    var msg: String
    var type: String
    var input: JSONValue? = nil
    var ctx: [String: JSONValue]? = nil
}

struct WeightEntry: Codable, Sendable, Identifiable {
    var id: String
    var name: String
    var engine: String
    var type: String
    var character: String? = nil
    var source: String
    var epoch: Int? = nil
    var step: Int? = nil
    var job_id: String? = nil
    var run_name: String? = nil
    var dataset_id: String? = nil
    var filter: TrainFilter? = nil
    var lines_used: Int? = nil
    var minutes_used: Double? = nil
    var created_at: String
    var size_bytes: Int
    var path: String
    var display_name: String? = nil
    var note: String = ""
    var hidden: Bool = false
    var default_for: [String]
    var is_default: Bool
    var evals: [ComboScore]
    var best_eval: ComboScore? = nil
    var deletable: Bool
}

struct WeightFile: Codable, Sendable {
    var name: String
    var source: String
    var epoch: Int? = nil
    var job_id: String? = nil
    var id: String? = nil
    var display_name: String? = nil
    var hidden: Bool = false
}

struct WeightList: Codable, Sendable {
    var total: Int
    var weights: [WeightEntry]
}

struct WeightPatch: Codable, Sendable {
    var display_name: String? = nil
    var note: String? = nil
    var hidden: Bool? = nil
    var is_default: Bool? = nil
    var character: String? = nil
}

struct Work: Codable, Sendable, Identifiable {
    var id: String
    var title: String
    var created: String
    var updated: String
    var lines: [WorkLine]
    var render: RenderResult? = nil
}

struct WorkCreate: Codable, Sendable {
    var title: String
    var lines: [WorkLineIn] = []
}

struct WorkLine: Codable, Sendable, Identifiable {
    var engine: String = "v2proplus"
    var ref_id: String? = nil
    var emotion: String? = nil
    var gpt: String? = nil
    var sovits: String? = nil
    var top_k: Int = 15
    var top_p: Double = 1.0
    var temperature: Double = 1.0
    var repetition_penalty: Double = 1.35
    var seed: Int = -1
    var speed: Double = 1.0
    var fragment_interval: Double = 0.3
    var text_split_method: String = "cut5"
    var sample_steps: Int? = nil
    var aux_ref_ids: [String] = []
    var version: String? = nil
    var id: String
    var character: String = ""
    var text: String
    var lang: String = "ja"
    var pause_after: Double = 0.5
    var candidates: [AudioItem] = []
    var picked: String? = nil

    enum CodingKeys: String, CodingKey {
        case engine, ref_id, emotion, gpt, sovits, top_k, top_p, temperature, repetition_penalty
        case seed, speed, fragment_interval, text_split_method, sample_steps, aux_ref_ids, version
        case id, character, text, lang, pause_after, candidates, picked
    }

    init(
        engine: String = "v2proplus", ref_id: String? = nil, emotion: String? = nil,
        gpt: String? = nil, sovits: String? = nil, top_k: Int = 15, top_p: Double = 1.0,
        temperature: Double = 1.0, repetition_penalty: Double = 1.35, seed: Int = -1,
        speed: Double = 1.0, fragment_interval: Double = 0.3, text_split_method: String = "cut5",
        sample_steps: Int? = nil, aux_ref_ids: [String] = [], version: String? = nil,
        id: String, character: String = "", text: String, lang: String = "ja",
        pause_after: Double = 0.5, candidates: [AudioItem] = [], picked: String? = nil
    ) {
        self.engine = engine; self.ref_id = ref_id; self.emotion = emotion
        self.gpt = gpt; self.sovits = sovits; self.top_k = top_k; self.top_p = top_p
        self.temperature = temperature; self.repetition_penalty = repetition_penalty; self.seed = seed
        self.speed = speed; self.fragment_interval = fragment_interval; self.text_split_method = text_split_method
        self.sample_steps = sample_steps; self.aux_ref_ids = aux_ref_ids; self.version = version
        self.id = id; self.character = character; self.text = text; self.lang = lang
        self.pause_after = pause_after; self.candidates = candidates; self.picked = picked
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        engine = try c.decodeIfPresent(String.self, forKey: .engine) ?? "v2pro"
        ref_id = try c.decodeIfPresent(String.self, forKey: .ref_id)
        emotion = try c.decodeIfPresent(String.self, forKey: .emotion)
        gpt = try c.decodeIfPresent(String.self, forKey: .gpt)
        sovits = try c.decodeIfPresent(String.self, forKey: .sovits)
        top_k = try c.decodeIfPresent(Int.self, forKey: .top_k) ?? 15
        top_p = try c.decodeIfPresent(Double.self, forKey: .top_p) ?? 1.0
        temperature = try c.decodeIfPresent(Double.self, forKey: .temperature) ?? 1.0
        repetition_penalty = try c.decodeIfPresent(Double.self, forKey: .repetition_penalty) ?? 1.35
        seed = try c.decodeIfPresent(Int.self, forKey: .seed) ?? -1
        speed = try c.decodeIfPresent(Double.self, forKey: .speed) ?? 1.0
        fragment_interval = try c.decodeIfPresent(Double.self, forKey: .fragment_interval) ?? 0.3
        text_split_method = try c.decodeIfPresent(String.self, forKey: .text_split_method) ?? "cut5"
        sample_steps = try c.decodeIfPresent(Int.self, forKey: .sample_steps)
        aux_ref_ids = try c.decodeIfPresent([String].self, forKey: .aux_ref_ids) ?? []
        version = try c.decodeIfPresent(String.self, forKey: .version)
        id = try c.decode(String.self, forKey: .id)
        text = try c.decode(String.self, forKey: .text)
        lang = try c.decodeIfPresent(String.self, forKey: .lang) ?? "ja"
        pause_after = try c.decodeIfPresent(Double.self, forKey: .pause_after) ?? 0.5
        candidates = try c.decodeIfPresent([AudioItem].self, forKey: .candidates) ?? []
        picked = try c.decodeIfPresent(String.self, forKey: .picked)
        character = try c.decodeIfPresent(String.self, forKey: .character)
            ?? candidates.first(where: { $0.id == picked })?.character
            ?? candidates.first?.character
            ?? ""
    }
}

struct WorkLineIn: Codable, Sendable, Equatable {
    var engine: String = "v2proplus"
    var ref_id: String? = nil
    var emotion: String? = nil
    var gpt: String? = nil
    var sovits: String? = nil
    var top_k: Int = 15
    var top_p: Double = 1.0
    var temperature: Double = 1.0
    var repetition_penalty: Double = 1.35
    var seed: Int = -1
    var speed: Double = 1.0
    var fragment_interval: Double = 0.3
    var text_split_method: String = "cut5"
    var sample_steps: Int? = nil
    var aux_ref_ids: [String] = []
    var version: String? = nil
    var id: String? = nil
    var character: String = ""
    var text: String
    var lang: String = "ja"
    var pause_after: Double = 0.5
}

struct WorkList: Codable, Sendable {
    var works: [WorkSummary]
}

struct WorkPatch: Codable, Sendable {
    var title: String? = nil
    var lines: [WorkLineIn]? = nil
}

struct WorkSummary: Codable, Sendable, Identifiable {
    var id: String
    var title: String
    var created: String
    var updated: String
    var n_lines: Int
    var n_picked: Int
    var rendered_at: String? = nil
}

struct WorkerNames: Codable, Sendable {
    var workers: [String]
}

struct WorkerStatus: Codable, Sendable {
    var running: Bool
    var pid: Int? = nil
    var busy: Int
    var idle_sec: Int
}
