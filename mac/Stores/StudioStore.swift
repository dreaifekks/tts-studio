import SwiftUI
import Observation
import UniformTypeIdentifiers

@MainActor @Observable
final class StudioStore {
    static let shared = StudioStore()
    var page: StudioPage = .generate
    var characterTab: CharacterTab = .versions
    var generateMode: GenerateMode = .candidates
    var generateRightTab: GenerateRightTab = .candidates
    var compareEngines: Set<String> = []
    var pendingBlindPrefill: BlindPrefill?
    var pendingComposerVersionID: String?
    var refCountsByCharacter: [String: Int] = [:]
    var characterVersionsCache: [String: [ModelVersion]] = [:]
    var refsByCharacterCache: [String: [Ref]] = [:]
    var savingPrefs = false
    var settingDefaultVersion = false
    var workSaving = false
    var workEditRevision = 0
    struct PendingRefPrefs {
        let slug: String
        let lastRefID: String?
        let auxRefIDs: [String]
        let generation: Int
    }
    var pendingRefPrefs: PendingRefPrefs?
    var refPrefsSaveTask: Task<Void, Never>?
    var api: APIClient
    let connection: StudioConnection
    @ObservationIgnored lazy var compute = ComputeStore(api: api, defaults: defaults)
    var settingsTab: SettingsTab = .compute
    let generationPlanner = TaskPlanner()
    let comparisonPlanner = TaskPlanner()
    let workPlanner = TaskPlanner()
    let composerVersions = ModelVersionStore()
    var composerManual = false
    let trainingPlanner = TaskPlanner()
    let sweepPlanner = TaskPlanner()
    let audio = AudioPlayer()
    let versions = VersionStore()
    let coreInstaller = CoreInstaller()
    @ObservationIgnored lazy var weightManager = WeightStore(api: api, defaults: defaults, character: params.character, engine: params.engine)
    @ObservationIgnored lazy var blindManager = BlindStore(api: api, onJobCreated: { [weak self] id in
        guard let self else { return }
        self.recordLocalJob(id)
        self.perform {
            let job: Job = try await self.api.get("/jobs/\(id)")
            self.updateJob(job)
            if job.active { self.monitor(job) }
        }
    })
    var models: [CharacterInfo] = []
    var engines: [EngineInfo] = []
    var composerWeights: [WeightEntry] = []
    var composerWeightsLoading = false
    var trainingJobs: [Job] = []
    var trainingJobID: String?
    var refs: [Ref] = []
    var selectedReferenceID: String?
    var referenceAudition: ReferenceAudition?
    var candidates: [AudioItem] = []
    var selectedCandidate: String?
    var jobs: [Job] = []
    private(set) var localJobIDs: Set<String> = []
    func recordLocalJob(_ id: String) {
        localJobIDs.insert(id)
        defaults.set(Array(localJobIDs), forKey: "localJobIDs")
    }
    var works: [WorkSummary] = []
    var work: Work?
    var workDirty = false
    var selectedWorkLineIDs: Set<String> = []
    var staleLines: [String: [String]] = [:]
    var obsoleteCandidates: [String: [String: [String]]] = [:]
    private(set) var trainingCatalogLoaded = false
    let defaults: UserDefaults
    var dirtyRenders: Set<String> = []
    func invalidateRender(_ workID: String? = nil) {
        guard let id = workID ?? work?.id else { return }
        dirtyRenders.insert(id)
        defaults.set(Array(dirtyRenders), forKey: "dirtyWorkRenders")
        if work?.id == id { work?.render = nil }
    }
    func forgetWorkState(_ id: String) {
        staleLines.removeValue(forKey: id)
        obsoleteCandidates.removeValue(forKey: id)
        defaults.set(obsoleteCandidates, forKey: "obsoleteWorkCandidates")
        dirtyRenders.remove(id)
        defaults.set(staleLines, forKey: "staleWorkLines")
        defaults.set(Array(dirtyRenders), forKey: "dirtyWorkRenders")
    }
    func changeLine(_ value: WorkLine) {
        guard let id = work?.id, let index = work?.lines.firstIndex(where: { $0.id == value.id }) else { return }
        if work!.lines[index].synthesisInput != value.synthesisInput {
            let oldIDs = work!.lines[index].candidates.map(\.id)
            if !oldIDs.isEmpty {
                var rows = obsoleteCandidates[id] ?? [:]
                rows[value.id] = Array(Set((rows[value.id] ?? []) + oldIDs))
                obsoleteCandidates[id] = rows
                defaults.set(obsoleteCandidates, forKey: "obsoleteWorkCandidates")
            }
            staleLines[id] = Array(Set((staleLines[id] ?? []) + [value.id]))
            defaults.set(staleLines, forKey: "staleWorkLines")
        }
        work?.lines[index] = value
        invalidateRender()
        markWorkEdited()
    }
    func markWorkEdited() {
        workEditRevision += 1
        workDirty = true
    }
    func needsRegeneration(_ line: WorkLine) -> Bool {
        (staleLines[work?.id ?? ""] ?? []).contains(line.id) || line.picked == nil
    }
    func canPick(_ audio: AudioItem, for line: WorkLine) -> Bool {
        line.matches(audio, engineSupportsAuxRefs: engineSupportsAuxRefs(line.engine))
            && !(obsoleteCandidates[work?.id ?? ""]?[line.id] ?? []).contains(audio.id)
    }
    func isDeletedTrainingCharacter(_ job: Job) -> Bool {
        job.status == "succeeded" && trainingCatalogLoaded && !models.contains(where: { $0.slug == job.target })
    }
    func refreshTrainingCatalog() async throws {
        trainingCatalogLoaded = false
        try await reloadModels(resetSelection: false)
        trainingCatalogLoaded = true
    }
    func clearStaleLines(workID: String, lineIDs: [String]) {
        staleLines[workID]?.removeAll { lineIDs.contains($0) }
        defaults.set(staleLines, forKey: "staleWorkLines")
    }
    var datasets: [DatasetInfo] = []
    var history = AudioPage(total: 0, items: [])
    var stats: ReviewStats?
    var evaluation: TrainEval?
    var computeSummary: String {
        if connection.waking { return "\(connection.controllerName) 唤醒中" }
        if connected { return compute.summary }
        if connection.localCoreMissing { return "本机未安装主控服务" }
        return "主控不在线"
    }
    var unavailableTitle: String {
        if connection.localCoreMissing { return "本机未安装主控服务" }
        return connection.waking ? "\(connection.controllerName) 唤醒中" : "主控不在线"
    }
    var unavailableDescription: String {
        if connection.localCoreMissing { return "这台电脑还没安装主控服务，可以在设置里改选「连接到另一台」。" }
        return connection.waking ? "连接后会继续显示任务和资料库。" : "连接主控后继续。"
    }
    var shouldPromptLocalLibrarySelection: Bool { !connection.isClient }
    var status = "准备就绪"
    private var waitingRequests: [UUID: (message: String, time: Date)] = [:]
    var waitingStatus: String? { waitingRequests.values.max { $0.time < $1.time }?.message }
    var needsLibrarySelection = false
    var errorMessage: String?
    var connected = false
    var generationBusy = false
    var generationTask: Task<Void, Never>?
    var workTask: Task<Void, Never>?
    var generationJobID: String?
    var tagQueue: Task<Void, Never>?
    var reviewWrites: [String: Task<Void, Error>] = [:]
    struct ReviewSnapshot { let value: Review? }
    var reviewSnapshots: [String: ReviewSnapshot] = [:]
    var reviewRevision = 0
    var workBusy = false
    var params = CandidatesParams(text: "おはよう。今日はいい天気だね。")
    var referenceMode = "默认"
    var emotion = "平静"
    var started = false
    var initialLoading = false
    var initialTask: Task<Void, Never>?
    var probeGeneration = 0
    var healthFailures = 0
    var monitors: [String: Task<Void, Never>] = [:]
    var computeRefreshTask: Task<Void, Never>?

    init(defaults: UserDefaults = .standard, connection: StudioConnection? = nil) {
        self.defaults = defaults
        localJobIDs = Set(defaults.stringArray(forKey: "localJobIDs") ?? [])
        dirtyRenders = Set(defaults.stringArray(forKey: "dirtyWorkRenders") ?? [])
        obsoleteCandidates = defaults.dictionary(forKey: "obsoleteWorkCandidates") as? [String: [String: [String]]] ?? [:]
        staleLines = defaults.dictionary(forKey: "staleWorkLines") as? [String: [String]] ?? [:]
        self.connection = connection ?? StudioConnection(defaults: defaults)
        api = APIClient(baseURL: self.connection.baseURL)
        api.onStatus = { [weak self] message in self?.status = message }
        api.onWaitState = { [weak self] id, message in
            if let message { self?.waitingRequests[id] = (message, Date()) }
            else { self?.waitingRequests.removeValue(forKey: id) }
        }
        let savedCount = defaults.integer(forKey: "defaultCandidateCount")
        params.n = (1...16).contains(savedCount) ? savedCount : 6
        let savedCommon = Set(defaults.stringArray(forKey: "commonModels") ?? ["v2proplus"])
        params.engine = ComputeStore.resolvePreferredEngine(commonModels: savedCommon, availableEngines: [])
        coreInstaller.onSucceeded = { [weak self] version, port in
            await self?.handleCoreInstallSucceeded(version: version, port: port)
        }
    }
    var defaultCandidateCount: Int {
        get {
            let value = defaults.integer(forKey: "defaultCandidateCount")
            return (1...16).contains(value) ? value : 6
        }
        set {
            let clamped = min(16, max(1, newValue))
            defaults.set(clamped, forKey: "defaultCandidateCount")
        }
    }
    var defaultExportFormat: ExportFormat {
        get { ExportFormat(rawValue: defaults.string(forKey: "defaultExportFormat") ?? "wav") ?? .wav }
        set { defaults.set(newValue.rawValue, forKey: "defaultExportFormat") }
    }
    var activeCharacter: String {
        get { params.character }
        set { selectCharacter(newValue) }
    }
    var character: CharacterInfo? { models.first { $0.slug == params.character } }
    var currentEngine: EngineInfo? { engines.first { $0.id == params.engine } }
    var installedComputeEngines: Set<String> {
        let deviceEngines = Set(compute.devices.flatMap(\.engines))
        if !deviceEngines.isEmpty { return deviceEngines }
        return Set(compute.engines)
    }
    var trainableComputeEngines: Set<String> {
        let trainableDevices = compute.devices.filter { $0.type == "local" || $0.type == "cloud" }
        if !trainableDevices.isEmpty {
            return Set(trainableDevices.flatMap(\.engines))
        }
        if !compute.devices.isEmpty {
            return []
        }
        return Set(compute.engines)
    }
    var allKnownEngines: [String] {
        let combined = compute.engines + engines.map(\.id)
        return sortedEngines(combined)
    }
    var sortedAllEngines: [EngineInfo] {
        sortedEngineInfos(engines, installed: installedComputeEngines)
    }
    var sortedTrainableEngines: [EngineInfo] {
        sortedEngineInfos(engines.filter(\.trainable), installed: trainableComputeEngines)
    }
    var preferredEngine: String {
        let pool = compute.engines.isEmpty ? engines.map(\.id) : compute.engines
        return ComputeStore.resolvePreferredEngine(commonModels: compute.commonModels, availableEngines: pool)
    }
    func preferredTrainableEngine(from candidates: [EngineInfo]? = nil) -> EngineInfo? {
        let list = candidates ?? sortedTrainableEngines
        guard !list.isEmpty else { return nil }
        let installed = trainableComputeEngines
        let installedList = installed.isEmpty ? list : list.filter { installed.contains($0.id) }
        let scope = installedList.isEmpty ? list : installedList
        let preferred = ComputeStore.resolvePreferredEngine(
            commonModels: compute.commonModels,
            availableEngines: scope.map(\.id)
        )
        return scope.first(where: { $0.id == preferred }) ?? scope.first
    }
    func engineSupportsAuxRefs(_ engineID: String) -> Bool {
        engines.first(where: { $0.id == engineID })?.supports_aux_refs ?? false
    }
    var currentEngineSupportsAuxRefs: Bool { engineSupportsAuxRefs(params.engine) }
    var currentEngineSupportsSampleSteps: Bool { ["v3", "v4", "v5turbo", "v5dev"].contains(params.engine) }
    var comparisonEnginesList: [String] { sortedEngines(compareEngines.union([params.engine])) }
    func effectiveAuxRefIDs(for engineIDs: [String], primaryRefID: String? = nil) -> [String] {
        guard !engineIDs.isEmpty, engineIDs.allSatisfy({ engineSupportsAuxRefs($0) }) else { return [] }
        return normalizedAuxRefIDs(params.aux_ref_ids, primaryRefID: primaryRefID, engineSupportsAuxRefs: true)
    }
    var effectivePrimaryRefIDForCurrentMode: String? {
        switch referenceMode {
        case "情绪":
            return nil
        case "默认":
            return character?.default_ref
        default:
            return params.ref_id ?? character?.default_ref
        }
    }
    func effectiveGenerationCapabilities(for engineIDs: [String]) -> (auxRefIDs: [String], fragmentInterval: Double?) {
        let aux = effectiveAuxRefIDs(for: engineIDs, primaryRefID: effectivePrimaryRefIDForCurrentMode)
        let interval = abs(params.fragment_interval - 0.3) > 1e-9 ? params.fragment_interval : nil
        return (aux, interval)
    }
    var generationPlanInput: PlanInput {
        let caps = effectiveGenerationCapabilities(for: [params.engine])
        return PlanInput(
            kind: "gen",
            engine: params.engine,
            items: params.n,
            character: params.character.isEmpty ? nil : params.character,
            version: params.version,
            gpt: params.gpt,
            sovits: params.sovits,
            ref_id: effectivePrimaryRefIDForCurrentMode,
            aux_ref_ids: caps.auxRefIDs.isEmpty ? nil : caps.auxRefIDs,
            fragment_interval: caps.fragmentInterval
        )
    }
    func comparisonPlanInput(engines: [String]) -> PlanInput {
        let caps = effectiveGenerationCapabilities(for: engines)
        return PlanInput(
            kind: "gen",
            engines: engines,
            items: params.n,
            character: params.character.isEmpty ? nil : params.character,
            version: params.version,
            gpt: params.gpt,
            sovits: params.sovits,
            ref_id: effectivePrimaryRefIDForCurrentMode,
            aux_ref_ids: caps.auxRefIDs.isEmpty ? nil : caps.auxRefIDs,
            fragment_interval: caps.fragmentInterval
        )
    }
    var hasValidEmotionReference: Bool {
        guard referenceMode == "情绪" else { return true }
        return hasEligiblePrimaryRef(for: emotion, in: refs, character: params.character)
    }
    var weights: EngineWeights? { character?.engines[params.engine] }
    var composerIsZeroShot: Bool { !composerWeightsLoading && !composerWeights.isEmpty && !composerWeights.contains { $0.character == params.character } }
    var modelCompletionKey: String { jobs.filter { !$0.active && ["train", "sweep", "eval"].contains($0.kind) }.map { $0.id + $0.status }.joined(separator: "|") }
    var currentCandidate: AudioItem? { candidates.first { $0.id == selectedCandidate } }
    var activeJobs: [Job] { jobs.filter(\.active) }
    var localActiveJobs: [Job] { activeJobs.filter { localJobIDs.contains($0.id) } }
    var otherActiveJobs: [Job] { activeJobs.filter { !localJobIDs.contains($0.id) } }

    @discardableResult
    func perform(_ action: @escaping @MainActor () async throws -> Void) -> Task<Void, Never> {
        let token = api.generation
        return Task {
            guard api.isCurrent(token) else { return }
            do { try await action() }
            catch is CancellationError { }
            catch {
                api.ifCurrent(token) {
                    errorMessage = error.localizedDescription; status = error.localizedDescription
                    if let failure = error as? APIError, failure.code == "library_not_selected" { settingsTab = .library; needsLibrarySelection = true }
                }
            }
        }
    }
    var composerReady: Bool { composerManual || composerVersions.selected != nil }
    var activeMonitorCount: Int { monitors.count }
    var defaultReferenceLabel: String { refs.first { $0.id == character?.default_ref }?.label ?? "默认参考音频" }
}
