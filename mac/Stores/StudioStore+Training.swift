import Foundation

extension StudioStore {
    func loadDatasets() async throws {
        let list: DatasetList = try await api.get("/datasets")
        datasets = list.datasets
    }
    func loadTrainingJobs() async throws {
        async let catalog: Void = refreshTrainingCatalog()
        let result: JobList = try await api.get("/jobs", query: ["kind":"train", "limit":"500", "sort":defaults.string(forKey: "trainingSort") ?? "created", "order":defaults.string(forKey: "trainingOrder") ?? "desc"])
        try Task.checkCancellation()
        let sweeps: JobList = try await api.get("/jobs", query: ["kind":"sweep", "limit":"500", "sort":defaults.string(forKey: "trainingSort") ?? "created", "order":defaults.string(forKey: "trainingOrder") ?? "desc"])
        var seen: Set<String> = []
        trainingJobs = (result.jobs + sweeps.jobs).filter { seen.insert($0.id).inserted }
        let field = defaults.string(forKey: "trainingSort") ?? "created"
        let ascending = defaults.string(forKey: "trainingOrder") == "asc"
        trainingJobs.sort { a, b in
            if field == "progress" { return ascending ? a.progress < b.progress : a.progress > b.progress }
            func value(_ job: Job) -> String { switch field { case "started": job.started ?? ""; case "finished": job.finished ?? ""; case "kind": job.kind; case "status": job.status; default: job.created } }
            return ascending ? value(a) < value(b) : value(a) > value(b)
        }
        for job in trainingJobs { updateJob(job); if job.active { monitor(job) } }
        try await catalog
    }
    func submitTraining(_ request: TrainRequest, lines: Int? = nil) async throws {
        trainingPlanner.previewKind = "train"; trainingPlanner.previewEngine = request.engine
        trainingPlanner.taskSummary = "训练 \(request.slug) · \(displayEngine(request.engine))" + ((lines ?? request.max_lines).map { "（\($0) 句）" } ?? "")
        let job: Job = try await trainingPlanner.submit(api: api, path: "/train", input: request)
        recordLocalJob(job.id)
        updateJob(job)
        monitor(job)
    }
    func loadEvaluation(_ job: Job) async throws {
        try await refreshTrainingCatalog()
        guard !isDeletedTrainingCharacter(job) else { status = "角色已删除"; return }
        evaluation = try await api.get("/train/\(job.id)/eval")
    }
    func tryCombination(_ combo: ComboEval, evaluation: TrainEval) async throws {
        try await reloadModels(resetSelection: false)
        guard models.contains(where: { $0.slug == evaluation.character }) else { status = "角色已删除"; return }
        if params.character != evaluation.character {
            selectCharacter(evaluation.character, applyPrefs: true)
        }
        useManualComposer()
        params.engine = evaluation.engine
        params.gpt = combo.gpt
        params.sovits = combo.sovits
        params.aux_ref_ids = []
        if !evaluation.ref_id.isEmpty {
            params.ref_id = evaluation.ref_id
            referenceMode = "参考库"
        } else {
            params.ref_id = nil
            referenceMode = "默认"
        }
        generateMode = .candidates
        page = .generate
    }
}
