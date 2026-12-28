import AppKit
import Foundation
import UniformTypeIdentifiers

extension StudioStore {
    func performWork(_ action: @escaping @MainActor () async throws -> Void) { workTask = perform(action) }
    func stopWork() {
        workTask?.cancel()
        for job in activeJobs where job.target == work?.id { perform { try await self.cancel(job) } }
    }
    func loadWorks() async throws {
        let result: WorkList = try await api.get("/works", query: ["sort":defaults.string(forKey: "worksSort") ?? "created", "order":defaults.string(forKey: "worksOrder") ?? "desc"])
        try Task.checkCancellation()
        works = result.works
    }
    func openWork(_ id: String) async throws {
        work = try await api.get("/works/\(id)")
        if dirtyRenders.contains(id) { work?.render = nil }
        workDirty = false
    }
    func createWork(title: String) async throws {
        work = try await api.send("/works", body: WorkCreate(title: title))
        workDirty = false
        try await loadWorks()
    }
    func saveWork() async throws {
        guard let work else { return }
        let targetID = work.id
        let editRevision = workEditRevision
        let token = api.generation
        workSaving = true
        defer { workSaving = false }
        let saved: Work = try await api.send("/works/\(work.id)", method: "PATCH", body: WorkPatch(title: work.title, lines: work.lines.map(\.input)))
        guard api.isCurrent(token), self.work?.id == targetID else { return }
        let ids = Dictionary(uniqueKeysWithValues: zip(work.lines, saved.lines).map { ($0.id, $1.id) })
        selectedWorkLineIDs = Set(selectedWorkLineIDs.compactMap { ids[$0] ?? $0 })
        staleLines[work.id] = (staleLines[work.id] ?? []).compactMap { ids[$0] ?? $0 }
        if let oldRows = obsoleteCandidates[work.id] {
            obsoleteCandidates[work.id] = Dictionary(uniqueKeysWithValues: oldRows.map { oldID, audioIDs in
                (ids[oldID] ?? oldID, audioIDs)
            })
            defaults.set(obsoleteCandidates, forKey: "obsoleteWorkCandidates")
        }
        defaults.set(staleLines, forKey: "staleWorkLines")
        if workEditRevision == editRevision {
            self.work = saved
            if dirtyRenders.contains(saved.id) { self.work?.render = nil }
            workDirty = false
        } else if var latest = self.work {
            // Preserve edits made while the save request was in flight; only remap draft IDs.
            for index in latest.lines.indices {
                if let mappedID = ids[latest.lines[index].id] {
                    latest.lines[index].id = mappedID
                }
            }
            self.work = latest
            workDirty = true
        }
        try await loadWorks()
    }
    func deleteWork() async throws {
        guard let work else { return }
        _ = try await api.data(api.request("/works/\(work.id)", method: "DELETE"))
        self.work = nil
        forgetWorkState(work.id)
        try await loadWorks()
    }
    func addLine() {
        let slug = params.character
        let prefs = models.first(where: { $0.slug == slug })?.prefs
        let recommended = characterVersionsCache[slug]?.first(where: \.recommended)
            ?? (composerVersions.character == slug ? composerVersions.selected : nil)
        let useManual = recommended == nil && composerManual
        let engine = recommended?.engine ?? (useManual ? params.engine : preferredEngine)
        let gpt = recommended?.gpt ?? (useManual ? params.gpt : nil)
        let sovits = recommended?.sovits ?? (useManual ? params.sovits : nil)
        let aux = engineSupportsAuxRefs(engine) ? (prefs?.aux_ref_ids ?? []) : []
        work?.lines.append(WorkLine(
            engine: engine,
            gpt: gpt,
            sovits: sovits,
            fragment_interval: prefs?.synth_params.fragment_interval ?? 0.3,
            aux_ref_ids: aux,
            version: recommended?.id,
            id: "draft-\(UUID().uuidString)",
            character: slug,
            text: "",
            lang: prefs?.synth_params.text_lang ?? params.text_lang
        ))
        invalidateRender()
        markWorkEdited()
    }
    func addCandidateToWork(_ item: AudioItem, workID: String?, lineID: String? = nil, position: Int? = nil) async throws {
        let draftPosition = work?.id == workID ? work?.lines.firstIndex(where: { $0.id == lineID }) : nil
        if workDirty { try await saveWork() }
        let targetID: String
        if let workID { targetID = workID }
        else { try await createWork(title: "新作品"); targetID = work!.id }
        let updated: Work
        if let lineID {
            let resolvedID = draftPosition.map { work!.lines[$0].id } ?? lineID
            updated = try await api.send("/works/\(targetID)/lines/\(resolvedID)/candidates", body: AttachRequest(audio_id: item.id))
            // This is an explicit new audio choice, not an implicit reuse after edits.
            clearStaleLines(workID: targetID, lineIDs: [resolvedID])
            obsoleteCandidates[targetID]?[resolvedID]?.removeAll { $0 == item.id }
            defaults.set(obsoleteCandidates, forKey: "obsoleteWorkCandidates")
        } else {
            updated = try await api.send("/works/\(targetID)/lines", body: AddLineRequest(audio_id: item.id, position: position))
        }
        work = updated
        invalidateRender(targetID)
        workDirty = false
        selectedWorkLineIDs = []
        try await loadWorks()
        page = .works
        status = lineID == nil ? "已加入新行并选用此音频" : "已挂到该行并选用此音频"
    }
    func generateWork(lineIDs: [String]?) async throws {
        workBusy = true
        defer { workBusy = false }
        let positions = lineIDs.map { ids in work?.lines.enumerated().filter { ids.contains($0.element.id) }.map(\.offset) ?? [] }
        try await saveWork()
        guard let work else { return }
        let resolvedIDs = positions.map { indices in indices.map { work.lines[$0].id } }
        workPlanner.previewKind = "gen"
        workPlanner.taskSummary = "生成作品（\(computeTaskContent(workPlan(lineIDs: resolvedIDs), title: work.title))）"
        let job: Job = try await workPlanner.submit(api: api, path: "/works/\(work.id)/generate", input: GenerateRequest(line_ids: resolvedIDs, n: 3))
        invalidateRender(work.id)
        recordLocalJob(job.id)
        _ = try await follow(job)
        clearStaleLines(workID: work.id, lineIDs: resolvedIDs ?? work.lines.map(\.id))
        if self.work?.id == work.id { try await openWork(work.id) }
        try await loadWorks()
    }
    func regenerate(_ line: WorkLine) async throws {
        workBusy = true
        defer { workBusy = false }
        try await saveWork()
        guard let work else { return }
        workPlanner.previewKind = "gen"; workPlanner.previewEngine = line.engine
        workPlanner.taskSummary = "重新生成（\(work.title) · 3 句 \(displayEngine(line.engine))）"
        let job: Job = try await workPlanner.submit(api: api, path: "/works/\(work.id)/lines/\(line.id)/regenerate", input: RegenerateRequest(n: 3))
        invalidateRender(work.id)
        recordLocalJob(job.id)
        _ = try await follow(job)
        clearStaleLines(workID: work.id, lineIDs: [line.id])
        if self.work?.id == work.id { try await openWork(work.id) }
    }
    func pick(_ audio: AudioItem, line: WorkLine) async throws {
        guard let work, let currentLine = work.lines.first(where: { $0.id == line.id }) else { return }
        guard canPick(audio, for: currentLine) else {
            throw APIError(status: 0, message: "这条候选来自旧台词或声音设置，只可试听；请选用当前设置的候选。")
        }
        self.work = try await api.send("/works/\(work.id)/lines/\(line.id)/pick", method: "PUT", body: PickRequest(audio_id: audio.id))
        invalidateRender(work.id)
    }
    func renderWork() async throws {
        workBusy = true
        defer { workBusy = false }
        try await saveWork()
        guard let work else { return }
        guard work.lines.allSatisfy({ !needsRegeneration($0) }) else { throw APIError(status: 0, message: "请先为修改过的台词重新生成候选。") }
        let job: Job = try await api.post("/works/\(work.id)/render")
        recordLocalJob(job.id)
        _ = try await follow(job)
        dirtyRenders.remove(work.id)
        defaults.set(Array(dirtyRenders), forKey: "dirtyWorkRenders")
        if self.work?.id == work.id { try await openWork(work.id) }
        try await loadWorks()
    }
    func export(path: String, extension ext: String) async throws {
        let panel = NSSavePanel()
        panel.title = "导出作品"
        panel.nameFieldStringValue = "\(work?.title ?? "作品").\(ext)"
        panel.allowedContentTypes = [UTType(filenameExtension: ext) ?? .data]
        guard await panel.begin() == .OK, let url = panel.url else { return }
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let data = try await api.data(api.request(path))
        try data.write(to: url, options: .atomic)
        status = "已导出：\(url.lastPathComponent)"
    }
    /// Computes the work plan across all lines (matching "生成全部").
    var workPickerInput: PlanInput { workPlan(lineIDs: nil) }
    var workPickerAction: String { "生成全部 \(work?.lines.count ?? 0) 行" }
    func workPlan(lineIDs: [String]?) -> PlanInput {
        let lines = (work?.lines ?? []).filter { (lineIDs == nil || lineIDs!.contains($0.id)) && !$0.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        let counts = Dictionary(grouping: lines, by: \.engine).mapValues { $0.count * 3 }
        let auxRefs = Array(Set(lines.flatMap { line in
            normalizedAuxRefIDs(line.aux_ref_ids, primaryRefID: line.ref_id, engineSupportsAuxRefs: engineSupportsAuxRefs(line.engine))
        })).sorted()
        let customInterval = lines.first(where: { abs($0.fragment_interval - 0.3) > 1e-9 })?.fragment_interval
        return PlanInput(
            kind: "gen",
            parts: counts.keys.sorted().map { PlanPart(engine: $0, items: counts[$0]!) },
            items: counts.values.reduce(0, +),
            aux_ref_ids: auxRefs.isEmpty ? nil : auxRefs,
            fragment_interval: customInterval,
            cloud_capable: false
        )
    }
}
