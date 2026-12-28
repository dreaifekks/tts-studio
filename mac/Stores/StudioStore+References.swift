import AppKit
import Foundation
import UniformTypeIdentifiers

extension StudioStore {
    func loadRefs(character: String, sort: String? = nil, order: String? = nil) async throws {
        let result: RefList = try await api.get("/refs", query: ["character": character, "sort":sort ?? defaults.string(forKey: "refsSort") ?? "id", "order":order ?? defaults.string(forKey: "refsOrder") ?? "asc"])
        try Task.checkCancellation()
        refs = result.refs
        refCountsByCharacter[character] = result.count
        refsByCharacterCache[character] = result.refs
    }
    func fetchRefs(for character: String) async throws -> [Ref] {
        let result: RefList = try await api.get("/refs", query: ["character": character, "sort": "id", "order": "asc"])
        try Task.checkCancellation()
        refCountsByCharacter[character] = result.count
        refsByCharacterCache[character] = result.refs
        return result.refs
    }
    func play(_ item: AudioItem) async throws { try await play(path: item.audio_url, id: item.id) }
    func play(path: String, id: String) async throws {
        if audio.currentID == id { audio.toggle(); return }
        let data = try await api.data(api.request(path))
        try Task.checkCancellation()
        try audio.play(id: id, data: data)
        status = "正在播放"
    }
    func resetReferenceAudition() {
        referenceAudition = nil
        if audio.currentID?.hasPrefix("ref-") == true { audio.stop() }
    }
    func auditionReference(_ id: String?, restart: Bool = true) {
        selectedReferenceID = id
        referenceAudition = id.map { ReferenceAudition(referenceID: $0, restart: restart) }
    }
    func moveReference(offset: Int, visibleIDs: [String]) {
        guard !visibleIDs.isEmpty else { return }
        let index = visibleIDs.firstIndex { $0 == selectedReferenceID } ?? (offset > 0 ? -1 : visibleIDs.count)
        let next = min(max(0, index + offset), visibleIDs.count - 1)
        auditionReference(visibleIDs[next])
    }
    func playReference(_ ref: Ref, restart: Bool = true) async throws {
        let id = "ref-" + ref.id
        if !restart && audio.currentID == id { audio.toggle(); return }
        audio.stop()
        let data = try await api.data(api.request(ref.audio_url, query: ["format":"mp3"]))
        try Task.checkCancellation()
        try audio.play(id: id, data: data)
        status = "正在试听参考：\(ref.id)"
    }
    @discardableResult
    func tagAndAdvance(_ tag: String, visibleIDs: [String]) -> Task<Void, Never>? {
        guard let index = visibleIDs.firstIndex(where: { $0 == selectedReferenceID }),
              let ref = refs.first(where: { $0.id == selectedReferenceID }) else { return nil }
        auditionReference(visibleIDs.indices.contains(index + 1) ? visibleIDs[index + 1] : nil)
        return queueTag(ref, tag: tag)
    }
    @discardableResult
    func queueTag(_ ref: Ref, tag: String, remove: Bool = false) -> Task<Void, Never> {
        let previous = tagQueue
        let task = perform {
            await previous?.value
            let current = self.refs.first(where: { $0.id == ref.id }) ?? ref
            let tags = remove ? current.tags.filter { $0 != tag } : Array(Set(current.tags + [tag])).sorted()
            try await self.tag(current, tags: tags)
        }
        tagQueue = task
        return task
    }
    func selectCandidate(offset: Int) {
        guard !candidates.isEmpty else { return }
        let current = candidates.firstIndex { $0.id == selectedCandidate } ?? 0
        selectedCandidate = candidates[min(max(0, current + offset), candidates.count - 1)].id
    }
    func currentReview(_ item: AudioItem) -> Review? {
        let copies = candidates.filter { $0.id == item.id } + history.items.filter { $0.id == item.id }
            + (work?.lines.flatMap(\.candidates).filter { $0.id == item.id } ?? [])
        if let newest = copies.max(by: { ($0.review?.updated ?? "") < ($1.review?.updated ?? "") }) { return newest.review }
        if let snapshot = reviewSnapshots[item.id] { return snapshot.value }
        return item.review
    }
    func writeReview(_ item: AudioItem, operation: @escaping @MainActor (Review?) async throws -> Review?) async throws {
        let previous = reviewWrites[item.id]
        let task = Task { @MainActor in
            if let previous { _ = try? await previous.value }
            let result = try await operation(self.currentReview(item))
            self.updateReview(item.id, review: result)
        }
        reviewWrites[item.id] = task
        try await task.value
    }
    func updateReview(_ id: String, review: Review?) {
        reviewSnapshots[id] = ReviewSnapshot(value: review)
        if let i = candidates.firstIndex(where: { $0.id == id }) { candidates[i].review = review }
        if let i = history.items.firstIndex(where: { $0.id == id }) { history.items[i].review = review }
        if var work {
            for i in work.lines.indices {
                if let j = work.lines[i].candidates.firstIndex(where: { $0.id == id }) { work.lines[i].candidates[j].review = review }
            }
            self.work = work
        }
        reviewRevision += 1
    }
    func review(_ item: AudioItem, rating: Int?, tags: [String]) async throws {
        try await writeReview(item) { current in
            try await self.api.send("/audio/\(item.id)/review", body: ReviewIn(rating: rating, verdict: current?.verdict, tags: tags, note: current?.note ?? ""))
        }
        status = "评价已保存"
    }
    func setRating(_ item: AudioItem, rating: Int) async throws {
        try await writeReview(item) { current in
            try await self.api.send("/audio/\(item.id)/review", body: ReviewIn(rating: rating, verdict: current?.verdict, tags: current?.tags ?? [], note: current?.note ?? ""))
        }
        status = "评价已保存"
    }
    func toggleReviewTag(_ item: AudioItem, tag: String) async throws {
        try await writeReview(item) { current in
            var tags = current?.tags ?? []
            if tags.contains(tag) { tags.removeAll { $0 == tag } } else { tags.append(tag) }
            return try await self.api.send("/audio/\(item.id)/review", body: ReviewIn(rating: current?.rating, verdict: current?.verdict, tags: tags, note: current?.note ?? ""))
        }
        status = "评价已保存"
    }
    func clearReview(_ item: AudioItem) async throws {
        try await writeReview(item) { _ in
            _ = try await self.api.data(self.api.request("/audio/\(item.id)/review", method: "DELETE"))
            return nil
        }
        status = "评价已清除"
    }
    func rateSelected(_ rating: Int) {
        guard let item = currentCandidate else { return }
        perform { try await self.setRating(item, rating: rating) }
    }
    func tag(_ ref: Ref, tags: [String]) async throws {
        let updated: Ref = try await api.send("/refs/\(ref.id)", method: "PUT", body: TagsBody(tags: tags))
        if let i = refs.firstIndex(where: { $0.id == updated.id }) { refs[i] = updated }
        status = "标签已保存：\(tags.joined(separator: "、"))"
    }
    func exportAudio(_ item: AudioItem, format: String) async throws {
        let panel = NSSavePanel()
        panel.title = "导出音频"
        let prefix = "\(item.character)-\(item.engine)-\(item.seed)"
        panel.nameFieldStringValue = "\(prefix).\(format)"
        panel.allowedContentTypes = [UTType(filenameExtension: format) ?? .audio]
        guard await panel.begin() == .OK, let url = panel.url else { return }
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let data = try await api.data(api.request(item.audio_url, query: ["format": format]))
        try data.write(to: url, options: .atomic)
        status = "已导出：\(url.lastPathComponent)"
    }
}
