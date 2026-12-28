import Foundation

extension StudioStore {
    func handleCoreInstallSucceeded(version: String, port: Int) async {
        connection.role = "control"
        connection.localPort = port
        connection.notifyLocalCoreChanged()
        connection.save()
        let target = "http://127.0.0.1:\(port)"
        if api.baseURL != target {
            try? setBaseURL(target)
            initialTask?.cancel(); initialTask = nil
            initialLoading = false
        } else {
            api.generation += 1
            probeGeneration += 1
            initialTask?.cancel(); initialTask = nil
            initialLoading = false
            generationTask?.cancel(); workTask?.cancel(); weightManager.evaluationTask?.cancel()
            computeRefreshTask?.cancel(); computeRefreshTask = nil
            for task in monitors.values { task.cancel() }
            monitors.removeAll()
            connected = false
            started = false
            healthFailures = 0
            versions.checking = false
            versions.error = nil
        }
        if !version.isEmpty {
            versions.serverVersion = version
        }
        await refreshConnection()
        if connected {
            await versions.readCurrent(api: api)
        }
    }
    func loadInitial() async {
        guard !started, !initialLoading else { return }
        let token = api.generation
        let probe = probeGeneration
        initialLoading = true
        defer { if api.isCurrent(token) && probe == probeGeneration { initialLoading = false } }
        if !connected { await refreshConnection() }
        guard api.isCurrent(token), probe == probeGeneration, connected, !Task.isCancelled else { return }
        do {
            let result: ModelsResponse = try await api.get("/models")
            guard api.isCurrent(token), probe == probeGeneration, !Task.isCancelled else { return }
            models = result.characters; engines = result.engines; applyDefaults()
            let jobList: JobList = try await api.get("/jobs")
            guard api.isCurrent(token), probe == probeGeneration, !Task.isCancelled else { return }
            jobs = jobList.jobs
            for job in activeJobs { monitor(job) }
            started = true
            computeRefreshTask?.cancel(); computeRefreshTask = nil
            await compute.refresh()
            guard api.isCurrent(token), probe == probeGeneration, !Task.isCancelled else { return }
            await versions.checkLatest(api: api)
        } catch is CancellationError { }
        catch {
            guard api.isCurrent(token), probe == probeGeneration, !Task.isCancelled else { return }
            errorMessage = error.localizedDescription
            if let failure = error as? APIError, failure.code == "library_not_selected" { settingsTab = .library; needsLibrarySelection = true }
        }
    }
    func refreshConnection() async {
        let token = api.generation
        let probe = probeGeneration
        let health: Health
        do {
            health = try await api.getWithoutRetry("/health")
        } catch {
            guard api.isCurrent(token), probe == probeGeneration, !Task.isCancelled else { return }
            healthFailures += 1
            if healthFailures >= 2 { connected = false }
            if error is URLError {
                do { try connection.wakeIfNeeded() } catch { errorMessage = error.localizedDescription }
            }
            return
        }
        guard api.isCurrent(token), probe == probeGeneration, !Task.isCancelled else { return }
        let wasConnected = connected
        healthFailures = 0
        connected = health.status == "ok"
        connection.retryWake()
        trainingJobID = health.training_job
        if connected && !wasConnected {
            errorMessage = nil
            status = health.training_job.map { "正在训练：\($0)" } ?? "准备就绪"
        } else if let training = health.training_job {
            status = "正在训练：\(training)"
        }
        if connected && !started { await loadInitial(); return }
        do {
            try await compute.refreshDevices()
            guard api.isCurrent(token), probe == probeGeneration, !Task.isCancelled else { return }
            let library: LibraryInfo = try await api.getWithoutRetry("/library")
            guard api.isCurrent(token), probe == probeGeneration, !Task.isCancelled else { return }
            compute.library = library
            compute.error = nil
        } catch is CancellationError { }
        catch {
            guard api.isCurrent(token), probe == probeGeneration, !Task.isCancelled else { return }
            if let failure = error as? APIError, failure.code == "library_not_selected" { settingsTab = .library; needsLibrarySelection = true }
            else { compute.error = error.localizedDescription }
        }
    }
    func applyConnection(role: String, address: String, alias: String, wakeMAC: String, broadcast: String) throws {
        let trimmedAddress = address.trimmingCharacters(in: .whitespacesAndNewlines)
        let target = role == "control" ? "http://127.0.0.1:\(connection.localPort)" : trimmedAddress
        _ = try APIClient(baseURL: target).url("/health")
        if role == "client", !wakeMAC.isEmpty { _ = try WakePacket.bytes(mac: wakeMAC) }
        connection.role = role
        connection.address = trimmedAddress
        connection.alias = alias
        connection.wakeMAC = wakeMAC
        connection.broadcast = broadcast
        connection.save()
        try setBaseURL(target)
    }
    func setBaseURL(_ string: String) throws {
        let cleaned = string.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        let probe = APIClient(baseURL: cleaned)
        _ = try probe.url("/health")
        if cleaned == api.baseURL {
            if !connected {
                probeGeneration += 1
                initialTask?.cancel(); initialTask = nil
                initialLoading = false
                errorMessage = nil; compute.error = nil; healthFailures = 0
                initialTask = perform { await self.refreshConnection() }
            }
            return
        }
        api.baseURL = cleaned
        defaults.set(cleaned, forKey: "baseURL")
        api.generation += 1
        probeGeneration += 1
        initialTask?.cancel(); initialTask = nil
        initialLoading = false
        generationTask?.cancel(); workTask?.cancel(); weightManager.evaluationTask?.cancel()
        computeRefreshTask?.cancel(); computeRefreshTask = nil
        for task in monitors.values { task.cancel() }
        monitors.removeAll()
        compute.reset()
        versions.checking = false; versions.error = nil
        errorMessage = nil; status = "准备就绪"; trainingJobID = nil
        models = []; engines = []; jobs = []; trainingJobs = []
        refs = []; selectedReferenceID = nil; resetReferenceAudition()
        refCountsByCharacter = [:]; characterVersionsCache = [:]; refsByCharacterCache = [:]
        refPrefsSaveTask?.cancel(); refPrefsSaveTask = nil; pendingRefPrefs = nil
        settingDefaultVersion = false; workSaving = false
        pendingBlindPrefill = nil; pendingComposerVersionID = nil
        generationPlanner.reset(); comparisonPlanner.reset(); workPlanner.reset(); trainingPlanner.reset(); sweepPlanner.reset(); composerVersions.reset()
        weightManager.planner.reset(); weightManager.versions.reset(); weightManager.pairRows = []; weightManager.gptID = ""; weightManager.sovitsID = ""; weightManager.manualPair = false; blindManager.planner.reset(); blindManager.regenerationPlanner.reset()
        connected = false; started = false; healthFailures = 0
        initialTask = perform { await self.loadInitial() }
    }
    func follow(_ job: Job) async throws -> Job {
        let token = api.generation
        let result = try await api.follow(job) { [weak self] update in
            guard let self, self.api.isCurrent(token) else { throw CancellationError() }
            try await self.consumeProgress(update)
        }
        guard api.isCurrent(token) else { throw CancellationError() }
        if localJobIDs.contains(job.id) { status = "任务完成" }
        if ["train", "sweep", "eval"].contains(result.kind) {
            // Metadata refresh is outside the job event stream and cannot change its outcome.
            do {
                if result.kind != "eval" { try await refreshTrainingCatalog() }
                guard api.isCurrent(token) else { throw CancellationError() }
                if models.contains(where: { $0.slug == params.character }) { try await loadComposerVersions() }
                guard api.isCurrent(token) else { throw CancellationError() }
                if models.contains(where: { $0.slug == weightManager.pairCharacter }) { try await weightManager.refreshVersions(studio: self) }
            } catch is CancellationError { throw CancellationError() }
            catch { NSLog("任务已完成，模型列表刷新失败：%@", error.localizedDescription) }
        }
        return result
    }
    func consumeProgress(_ job: Job) async throws {
        updateJob(job)
        // completed is cumulative: a coalesced SSE snapshot may add several items.
        if job.id == generationJobID {
            for item in job.completed where !candidates.contains(where: { $0.id == item.audio_id }) {
                let audio: AudioItem = try await api.get("/audio/\(item.audio_id)/meta")
                candidates.append(audio)
                candidates.sort { ($0.score ?? -.infinity) > ($1.score ?? -.infinity) }
                if selectedCandidate == nil { selectedCandidate = candidates.first?.id }
            }
        } else if work?.id == job.target {
            for item in job.completed {
                guard let lineID = item.line_id,
                      let line = work?.lines.first(where: { $0.id == lineID }),
                      !line.candidates.contains(where: { $0.id == item.audio_id }) else { continue }
                let audio: AudioItem = try await api.get("/audio/\(item.audio_id)/meta")
                if work?.id == job.target, let index = work?.lines.firstIndex(where: { $0.id == lineID }) {
                    work?.lines[index].candidates.append(audio)
                    work?.lines[index].candidates.sort { ($0.score ?? -.infinity) > ($1.score ?? -.infinity) }
                }
            }
        }
    }
    func scheduleComputeRefresh() {
        guard connected else { return }
        let token = api.generation
        computeRefreshTask?.cancel()
        computeRefreshTask = Task { [weak self] in
            guard let self, self.api.isCurrent(token), !Task.isCancelled else { return }
            await self.compute.refresh(refreshAccounts: false)
        }
    }
    func updateJob(_ job: Job) {
        let previous = jobs.first(where: { $0.id == job.id })
        if job.kind == "train" {
            if let index = trainingJobs.firstIndex(where: { $0.id == job.id }) { trainingJobs[index] = job }
            else { trainingJobs.insert(job, at: 0) }
        }
        if let i = jobs.firstIndex(where: { $0.id == job.id }) { jobs[i] = job }
        else { jobs.insert(job, at: 0) }
        if job.active && localJobIDs.contains(job.id) { status = job.stage }
        let enteredActive = job.active && previous?.active != true
        let statusChangedWhileActive = job.active && previous?.active == true && previous?.status != job.status
        let becameTerminal = !job.active && previous?.active == true
        if enteredActive || statusChangedWhileActive || becameTerminal {
            scheduleComputeRefresh()
        }
    }
    func monitor(_ job: Job) {
        guard monitors[job.id] == nil else { return }
        if job.active { scheduleComputeRefresh() }
        let token = api.generation
        monitors[job.id] = Task {
            defer { if api.isCurrent(token) { monitors[job.id] = nil } }
            do {
                _ = try await follow(job)
            }
            catch is CancellationError { }
            catch { if api.isCurrent(token), localJobIDs.contains(job.id) { errorMessage = error.localizedDescription } }
        }
    }
    func cancel(_ job: Job) async throws {
        let cancelled: Job = try await api.post("/jobs/\(job.id)/cancel")
        updateJob(cancelled)
    }
}
