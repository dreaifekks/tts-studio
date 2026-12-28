import Foundation

extension StudioStore {
    func loadComposerWeights() async throws {
        composerWeightsLoading = true
        defer { composerWeightsLoading = false }
        let character = params.character, engine = params.engine
        let result = try await visibleWeights(character: character, engine: engine)
        try Task.checkCancellation()
        guard params.character == character && params.engine == engine else { return }
        composerWeights = result
    }
    func visibleWeights(character: String, engine: String, evalSet: String = "hard") async throws -> [WeightEntry] {
        async let owned: WeightList = api.get("/weights", query: ["character":character,"engine":engine,"hidden":"false","eval_set":evalSet])
        async let base: WeightList = api.get("/weights", query: ["source":"pretrained","engine":engine,"hidden":"false","eval_set":evalSet])
        let (a, b) = try await (owned, base)
        var seen: Set<String> = []
        return (a.weights + b.weights).filter { seen.insert($0.id).inserted }
    }
    func startGeneration() {
        guard composerReady, !generationBusy else { return }
        generationTask = perform { try await self.generate() }
    }
    func stopGeneration() {
        generationTask?.cancel()
        if let job = jobs.first(where: { $0.id == generationJobID && $0.active }) { perform { try await self.cancel(job) } }
    }
    func generate() async throws {
        if let message = composerVersions.message { throw APIError(status: 409, message: message, code: "version_unavailable") }
        guard !generationBusy else { return }
        generationBusy = true
        defer { generationBusy = false }
        var request = params
        request.return_json = true
        if referenceMode == "情绪" { request.ref_id = nil; request.emotion = emotion }
        else { request.emotion = nil; if referenceMode == "默认" { request.ref_id = nil } }
        let caps = effectiveGenerationCapabilities(for: [request.engine])
        request.aux_ref_ids = caps.auxRefIDs
        if !["v3", "v4", "v5turbo", "v5dev"].contains(request.engine) { request.sample_steps = nil }
        candidates = []
        selectedCandidate = nil
        generationJobID = nil
        let job: Job
        do { job = try await generationPlanner.submit(api: api, path: "/tts/candidates/jobs", input: request) }
        catch let failure as APIError where failure.code == "version_unavailable" {
            params.version = nil; composerManual = false
            try await composerVersions.invalidate(api: api, character: request.character)
            throw APIError(status: 409, message: "这个模型版本已不可用，请重新选择。", code: failure.code)
        }
        recordLocalJob(job.id)
        generationJobID = job.id
        let result = try await follow(job)
        candidates = (result.candidates_result?.candidates ?? candidates).map { item in
            var value = item
            value.review = candidates.first(where: { $0.id == item.id })?.review ?? item.review
            return value
        }.sorted { ($0.score ?? -.infinity) > ($1.score ?? -.infinity) }
        if selectedCandidate == nil { selectedCandidate = candidates.first?.id }
        generateRightTab = .candidates
        status = "已生成 \(candidates.count) 个候选"
    }
    func loadComposerVersions(preferRecommended: Bool = false) async throws {
        let character = params.character
        try await composerVersions.load(
            api: api,
            character: character,
            chooseDefault: !composerManual && (composerVersions.character != character || composerVersions.message == nil),
            preferRecommended: preferRecommended
        )
        try Task.checkCancellation()
        guard params.character == character else { return }
        characterVersionsCache[character] = composerVersions.rows
        if let pendingID = pendingComposerVersionID {
            pendingComposerVersionID = nil
            if composerVersions.rows.contains(where: { $0.id == pendingID }) {
                selectComposerVersion(pendingID)
                return
            }
        }
        if preferRecommended || !composerManual { selectComposerVersion(composerVersions.selectedID) }
    }
    func loadVersions(for slug: String) async throws -> [ModelVersion] {
        let values: [ModelVersion] = try await api.get("/characters/\(slug)/versions")
        try Task.checkCancellation()
        characterVersionsCache[slug] = values
        return values
    }
    func selectComposerVersion(_ id: String?) {
        composerVersions.selectedID = id
        guard let version = composerVersions.selected else { params.version = nil; return }
        composerVersions.message = nil
        composerManual = false
        params.engine = version.engine; params.gpt = version.gpt; params.sovits = version.sovits; params.version = version.id
    }
    func useManualComposer() { params.version = nil; composerVersions.selectedID = nil; composerVersions.message = nil; composerManual = true }
    func startPrimaryGeneration() {
        switch generateMode {
        case .candidates:
            startGeneration()
        case .compare:
            let targets = comparisonEnginesList
            guard targets.count >= 2 else { return }
            startComparison(engines: targets)
        }
    }
    func startComparison(engines: [String]) {
        guard composerReady, !generationBusy else { return }
        generationTask = perform { try await self.compare(engines: engines) }
    }
    func compare(engines: [String]) async throws {
        if let message = composerVersions.message { throw APIError(status: 409, message: message, code: "version_unavailable") }
        guard !generationBusy else { return }
        generationBusy = true; defer { generationBusy = false }
        var request = params
        request.return_json = true
        if referenceMode == "情绪" { request.ref_id = nil; request.emotion = emotion }
        else { request.emotion = nil; if referenceMode == "默认" { request.ref_id = nil } }
        let caps = effectiveGenerationCapabilities(for: engines)
        request.aux_ref_ids = caps.auxRefIDs
        var fields = try JSONSerialization.jsonObject(with: JSONEncoder().encode(request)) as! [String: Any]
        fields["engines"] = engines; fields["n"] = params.n
        let input = try JSONDecoder().decode(CompareParams.self, from: JSONSerialization.data(withJSONObject: fields))
        candidates = []; selectedCandidate = nil; generationJobID = nil
        let job: Job
        do { job = try await comparisonPlanner.submit(api: api, path: "/compare/jobs", input: input) }
        catch let failure as APIError where failure.code == "version_unavailable" {
            params.version = nil; composerManual = false
            try await composerVersions.invalidate(api: api, character: input.character)
            throw APIError(status: 409, message: "这个模型版本已不可用，请重新选择。", code: failure.code)
        }
        recordLocalJob(job.id); generationJobID = job.id
        let result = try await follow(job)
        candidates = (result.compare_result?.results.flatMap(\.candidates) ?? candidates).sorted { ($0.score ?? -.infinity) > ($1.score ?? -.infinity) }
        selectedCandidate = candidates.first?.id
        generateRightTab = .candidates
        status = "对比完成"
    }
}
