import Foundation
extension StudioStore {
    func reloadModels(resetSelection: Bool = true) async throws {
        let result: ModelsResponse = try await api.get("/models")
        models = result.characters
        engines = result.engines
        if resetSelection { applyDefaults() }
    }
    func applyDefaults() {
        if character == nil, let first = models.first { params.character = first.slug }
        if !engines.isEmpty && !engines.contains(where: { $0.id == params.engine }) {
            let preferred = preferredEngine
            params.engine = engines.contains(where: { $0.id == preferred })
                ? preferred
                : (sortedEngines(engines.map(\.id)).first ?? engines[0].id)
        }
        params.gpt = nil
        params.sovits = nil
        params.version = nil
        composerManual = false
        weightManager.character = params.character
        weightManager.pairCharacter = params.character
        if blindManager.character.isEmpty { blindManager.character = params.character }
        applyCharacterPrefs(for: params.character)
        if composerVersions.character == params.character {
            if let version = composerVersions.selected { selectComposerVersion(version.id) }
        } else { composerVersions.reset() }
    }
    func selectCharacter(_ slug: String, applyPrefs: Bool = true) {
        let changed = params.character != slug
        if changed {
            flushPendingRefPrefs()
        }
        params.character = slug
        weightManager.character = slug
        weightManager.pairCharacter = slug
        blindManager.character = slug
        guard changed else { return }
        refs = []
        selectedReferenceID = nil
        resetReferenceAudition()
        params.gpt = nil
        params.sovits = nil
        params.version = nil
        composerManual = false
        composerVersions.reset()
        if applyPrefs { applyCharacterPrefs(for: slug) }
    }
    func applyCharacterPrefs(for slug: String) {
        let prefs = models.first(where: { $0.slug == slug })?.prefs
        let sp = prefs?.synth_params
        params.speed = sp?.speed ?? 1.0
        params.fragment_interval = sp?.fragment_interval ?? 0.3
        params.top_k = sp?.top_k ?? 15
        params.top_p = sp?.top_p ?? 1.0
        params.temperature = sp?.temperature ?? 1.0
        params.repetition_penalty = sp?.repetition_penalty ?? 1.35
        params.text_split_method = sp?.text_split_method ?? "cut5"
        params.sample_steps = sp?.sample_steps
        params.text_lang = sp?.text_lang ?? "ja"
        if let lastRef = prefs?.last_ref_id, !lastRef.isEmpty {
            referenceMode = "参考库"
            params.ref_id = lastRef
        } else {
            referenceMode = "默认"
            params.ref_id = nil
        }
        params.aux_ref_ids = prefs?.aux_ref_ids ?? []
    }
    // MARK: - Character preferences & reference selection
    var currentSynthParamsState: SynthParamsState {
        let saved = character?.prefs?.synth_params
        let baseSpeed = saved?.speed ?? 1.0
        let baseInterval = saved?.fragment_interval ?? 0.3
        let baseTopK = saved?.top_k ?? 15
        let baseTopP = saved?.top_p ?? 1.0
        let baseTemp = saved?.temperature ?? 1.0
        let baseRep = saved?.repetition_penalty ?? 1.35
        let baseSplit = saved?.text_split_method ?? "cut5"
        let baseSteps = saved?.sample_steps
        let baseLang = saved?.text_lang ?? "ja"
        let matchesBase =
            abs(params.speed - baseSpeed) < 0.001 &&
            abs(params.fragment_interval - baseInterval) < 0.001 &&
            params.top_k == baseTopK &&
            abs(params.top_p - baseTopP) < 0.001 &&
            abs(params.temperature - baseTemp) < 0.001 &&
            abs(params.repetition_penalty - baseRep) < 0.001 &&
            params.text_split_method == baseSplit &&
            params.sample_steps == baseSteps &&
            params.text_lang == baseLang
        if !matchesBase { return .modified }
        if let saved, !saved.isEmpty { return .saved }
        return .default
    }
    func currentCharacterSynthParams() -> CharacterSynthParams {
        CharacterSynthParams(
            speed: params.speed,
            fragment_interval: params.fragment_interval,
            top_k: params.top_k,
            top_p: params.top_p,
            temperature: params.temperature,
            repetition_penalty: params.repetition_penalty,
            text_split_method: params.text_split_method,
            sample_steps: currentEngineSupportsSampleSteps ? params.sample_steps : nil,
            text_lang: params.text_lang
        )
    }
    func applyUpdatedPrefs(_ prefs: CharacterPrefs) {
        if let index = models.firstIndex(where: { $0.slug == prefs.slug }) {
            models[index].prefs = prefs
            if let explicitDefault = prefs.default_ref {
                models[index].default_ref = explicitDefault
            }
        }
    }

    func saveCharacterSynthParams() async throws {
        let targetSlug = params.character
        guard !targetSlug.isEmpty else { return }
        let token = api.generation
        let snapshot = currentCharacterSynthParams()
        savingPrefs = true
        defer { savingPrefs = false }
        let patch = CharacterPrefsPatch(
            synth_params: .some(snapshot),
            reset_synth_params: true
        )
        let updated: CharacterPrefs = try await api.send("/characters/\(targetSlug)/prefs", method: "PATCH", body: patch)
        guard api.isCurrent(token) else { return }
        applyUpdatedPrefs(updated)
        if params.character == targetSlug {
            status = "已存为 \(characterName(targetSlug)) 的默认参数"
        }
    }

    func resetCharacterSynthParams() async throws {
        let targetSlug = params.character
        guard !targetSlug.isEmpty else { return }
        let token = api.generation
        savingPrefs = true
        defer { savingPrefs = false }
        let patch = CharacterPrefsPatch(reset_synth_params: true)
        let updated: CharacterPrefs = try await api.send("/characters/\(targetSlug)/prefs", method: "PATCH", body: patch)
        guard api.isCurrent(token) else { return }
        applyUpdatedPrefs(updated)
        guard params.character == targetSlug else { return }
        params.speed = 1.0
        params.fragment_interval = 0.3
        params.top_k = 15
        params.top_p = 1.0
        params.temperature = 1.0
        params.repetition_penalty = 1.35
        params.text_split_method = "cut5"
        params.sample_steps = nil
        params.text_lang = "ja"
        status = "已恢复默认参数"
    }

    func setCharacterDefaultRef(_ refID: String?, for slug: String? = nil) async throws {
        let target = slug ?? params.character
        guard !target.isEmpty else { return }
        let token = api.generation
        let patch = CharacterPrefsPatch(default_ref: .some(refID))
        let updated: CharacterPrefs = try await api.send("/characters/\(target)/prefs", method: "PATCH", body: patch)
        guard api.isCurrent(token) else { return }
        applyUpdatedPrefs(updated)
        if refID == nil {
            try? await reloadModels(resetSelection: false)
        }
        if target == params.character || refs.first?.character == target {
            try? await loadRefs(character: target)
        }
        status = refID == nil ? "已恢复自动默认参考" : "已设为默认参考"
    }

    func persistRefPrefsNow(slug: String? = nil) async throws {
        let target = slug ?? params.character
        guard !target.isEmpty else { return }
        let token = api.generation
        let lastRef: String? = (referenceMode == "参考库") ? params.ref_id : nil
        let auxRefs = params.aux_ref_ids
        if pendingRefPrefs?.slug == target {
            pendingRefPrefs = nil
            refPrefsSaveTask?.cancel()
            refPrefsSaveTask = nil
        }
        try await sendRefPrefsPatch(slug: target, lastRefID: lastRef, auxRefIDs: auxRefs, token: token)
    }

    func sendRefPrefsPatch(slug: String, lastRefID: String?, auxRefIDs: [String], token: Int) async throws {
        guard api.isCurrent(token) else { return }
        let patch = CharacterPrefsPatch(last_ref_id: .some(lastRefID), aux_ref_ids: auxRefIDs)
        let updated: CharacterPrefs = try await api.send("/characters/\(slug)/prefs", method: "PATCH", body: patch)
        guard api.isCurrent(token) else { return }
        applyUpdatedPrefs(updated)
    }

    func scheduleRefPrefsSave(delayMs: Int = 350) {
        let slug = params.character
        guard !slug.isEmpty else { return }
        let snapshot = PendingRefPrefs(
            slug: slug,
            lastRefID: (referenceMode == "参考库") ? params.ref_id : nil,
            auxRefIDs: params.aux_ref_ids,
            generation: api.generation
        )
        pendingRefPrefs = snapshot
        refPrefsSaveTask?.cancel()
        refPrefsSaveTask = Task {
            do {
                try await Task.sleep(for: .milliseconds(delayMs))
                try Task.checkCancellation()
            } catch { return }
            guard let pending = self.pendingRefPrefs,
                  pending.slug == snapshot.slug,
                  pending.generation == snapshot.generation else { return }
            self.pendingRefPrefs = nil
            self.refPrefsSaveTask = nil
            // Detach the in-flight network PATCH from the debounce timer so character switches cannot cancel it.
            Task {
                do {
                    try await self.sendRefPrefsPatch(
                        slug: pending.slug,
                        lastRefID: pending.lastRefID,
                        auxRefIDs: pending.auxRefIDs,
                        token: pending.generation
                    )
                } catch is CancellationError { }
                catch {
                    // Non-fatal background preference sync (e.g. read-only library).
                    NSLog("角色参考偏好保存跳过：%@", error.localizedDescription)
                }
            }
        }
    }

    @discardableResult
    func flushPendingRefPrefs() -> Task<Void, Never>? {
        refPrefsSaveTask?.cancel()
        refPrefsSaveTask = nil
        guard let pending = pendingRefPrefs else { return nil }
        pendingRefPrefs = nil
        guard api.isCurrent(pending.generation) else { return nil }
        return Task {
            do {
                try await self.sendRefPrefsPatch(
                    slug: pending.slug,
                    lastRefID: pending.lastRefID,
                    auxRefIDs: pending.auxRefIDs,
                    token: pending.generation
                )
            } catch is CancellationError { }
            catch {
                NSLog("角色参考偏好即时保存跳过：%@", error.localizedDescription)
            }
        }
    }

    func flushPendingRefPrefsNow() async {
        await flushPendingRefPrefs()?.value
    }

    func selectPrimaryRef(_ refID: String?) {
        if let refID, !refID.isEmpty {
            referenceMode = "参考库"
            params.ref_id = refID
            params.aux_ref_ids.removeAll { $0 == refID }
        } else {
            referenceMode = "默认"
            params.ref_id = nil
        }
        scheduleRefPrefsSave()
    }

    func toggleAuxRef(_ refID: String) {
        guard !refID.isEmpty else { return }
        if params.aux_ref_ids.contains(refID) {
            params.aux_ref_ids.removeAll { $0 == refID }
        } else if refID != (params.ref_id ?? character?.default_ref) {
            params.aux_ref_ids.append(refID)
        }
        scheduleRefPrefsSave()
    }

    // MARK: - Cross-workspace navigation & history reuse

    func openCharacter(_ slug: String, tab: CharacterTab = .versions) {
        if !slug.isEmpty { selectCharacter(slug) }
        characterTab = tab
        page = .characters
    }

    func synthesizeWith(character slug: String, versionID: String? = nil, refID: String? = nil) {
        if !slug.isEmpty { selectCharacter(slug) }
        if let versionID {
            pendingComposerVersionID = versionID
            if composerVersions.character == params.character && composerVersions.rows.contains(where: { $0.id == versionID }) {
                pendingComposerVersionID = nil
                selectComposerVersion(versionID)
            }
        }
        if let refID, !refID.isEmpty {
            selectPrimaryRef(refID)
        }
        generateMode = .candidates
        page = .generate
    }

    func startBlindPK(character slug: String, versionA: String? = nil, versionB: String? = nil, comboA: BlindSide? = nil, comboB: BlindSide? = nil) {
        if !slug.isEmpty { selectCharacter(slug) }
        pendingBlindPrefill = BlindPrefill(character: slug, versionA: versionA, versionB: versionB, comboA: comboA, comboB: comboB)
        characterTab = .blind
        page = .characters
    }

    func reuseHistoryItem(_ item: AudioItem) {
        if params.character != item.character {
            selectCharacter(item.character, applyPrefs: false)
        }
        params.text = item.text
        if let lang = item.text_lang, !lang.isEmpty { params.text_lang = lang }
        params.speed = item.speed ?? 1.0
        params.fragment_interval = item.fragment_interval ?? 0.3
        params.temperature = item.temperature ?? 1.0
        params.repetition_penalty = item.repetition_penalty ?? 1.35
        params.top_k = item.top_k ?? 15
        params.top_p = item.top_p ?? 1.0
        params.text_split_method = item.text_split_method ?? "cut5"
        params.sample_steps = item.sample_steps
        params.seed = item.seed
        if !item.ref_id.isEmpty {
            referenceMode = "参考库"
            params.ref_id = item.ref_id
        } else {
            referenceMode = "默认"
            params.ref_id = nil
        }
        params.aux_ref_ids = item.aux_ref_ids

        let matchingVersion = (characterVersionsCache[item.character] ?? composerVersions.rows).first {
            $0.engine == item.engine && $0.gpt == item.gpt && $0.sovits == item.sovits
        }
        if let matchingVersion {
            pendingComposerVersionID = matchingVersion.id
            if composerVersions.character == item.character {
                pendingComposerVersionID = nil
                selectComposerVersion(matchingVersion.id)
            } else {
                params.engine = item.engine
                params.gpt = item.gpt
                params.sovits = item.sovits
                params.version = matchingVersion.id
                composerManual = false
            }
        } else {
            pendingComposerVersionID = nil
            useManualComposer()
            params.engine = item.engine
            params.gpt = item.gpt
            params.sovits = item.sovits
        }
        generateMode = .candidates
        page = .generate
        status = "已复用参数与种子（#\(item.seed)）"
    }
    func setDefaultVersion(character slug: String, engine: String, gpt: String, sovits: String) async throws {
        guard !settingDefaultVersion else { return }
        let token = api.generation
        settingDefaultVersion = true
        defer { settingDefaultVersion = false }

        let weights = try await visibleWeights(character: slug, engine: engine)
        guard api.isCurrent(token) else { return }
        guard let gptEntry = weights.first(where: { $0.type == "gpt" && $0.name == gpt }),
              let sovitsEntry = weights.first(where: { $0.type == "sovits" && $0.name == sovits }) else {
            throw APIError(status: 404, message: "找不到该版本对应的权重文件，无法设为默认。")
        }

        let _: WeightEntry = try await api.send("/weights/\(gptEntry.id)", method: "PATCH", body: WeightPatch(is_default: true, character: slug))
        do {
            guard api.isCurrent(token) else { return }
            let _: WeightEntry = try await api.send("/weights/\(sovitsEntry.id)", method: "PATCH", body: WeightPatch(is_default: true, character: slug))
        } catch {
            if api.isCurrent(token) { try? await reloadModels(resetSelection: false) }
            throw APIError(status: 0, message: "GPT 默认已更新，SoVITS 设置未完成：\(error.localizedDescription)")
        }
        guard api.isCurrent(token) else { return }
        try await reloadModels(resetSelection: false)
        guard api.isCurrent(token) else { return }
        if params.character == slug { try? await loadComposerVersions(preferRecommended: true) }
        if weightManager.pairCharacter == slug { try? await weightManager.refreshVersions(studio: self, preferRecommended: true) }
        try? await weightManager.load()
        status = "已设为 \(characterName(slug)) 的默认声音"
    }
}
