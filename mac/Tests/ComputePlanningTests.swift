import XCTest
import SwiftUI
import AppKit
@testable import TTSStudio

final class ComputeFixture: @unchecked Sendable {
    let lock = NSLock()
    var requests: [URLRequest] = []
    var handler: @Sendable (URLRequest, Int) -> (Int, Data) = { _, _ in (200, Data()) }
    func respond(_ request: URLRequest) -> (Int, Data) {
        lock.lock(); defer { lock.unlock() }
        var copy = request
        if copy.httpBody == nil, let stream = request.httpBodyStream {
            stream.open(); defer { stream.close() }
            var data = Data(); var bytes = [UInt8](repeating: 0, count: 4096)
            while stream.hasBytesAvailable { let n = stream.read(&bytes, maxLength: bytes.count); if n <= 0 { break }; data.append(contentsOf: bytes.prefix(n)) }
            copy.httpBody = data
        }
        requests.append(copy)
        return handler(copy, requests.count)
    }
    var count: Int { lock.lock(); defer { lock.unlock() }; return requests.count }
}
final class ComputeProtocol: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var fixture: ComputeFixture!
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let (status, data) = Self.fixture.respond(request)
        client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: data)
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() { }
}
struct Submitted: Decodable { var id: String }
final class ComputePlanningTests: XCTestCase {
    static func quote(units: Double = 2.345, device: String = "colab-L4") -> String {
        """
        {"recommended":"colab-L4","chosen":"\(device)","reason_code":"train_needs_gpu","reason":"训练", "candidates":[
          {"device":"colab-L4","name":"云端 L4","type":"cloud","gpu":"L4","seconds":4200,"units":\(units),"speed_source":"reference","available":true,"idle":true,"premium":false},
          {"device":"local","name":"studio-host","type":"local","seconds":32400,"available":true,"idle":true,"premium":false}],
          "confirm":["over_task"],"month_used":151,"ask_over":2,"ask_month":500}
        """
    }
    @MainActor static func makeAPI(_ handler: @escaping @Sendable (URLRequest, Int) -> (Int, Data)) -> APIClient {
        let fixture = ComputeFixture(); fixture.handler = handler; ComputeProtocol.fixture = fixture
        let config = URLSessionConfiguration.ephemeral; config.protocolClasses = [ComputeProtocol.self]
        return APIClient(baseURL: "http://fixture", session: URLSession(configuration: config))
    }
    static func readBody(_ request: URLRequest) throws -> [String: Any] {
        if let data = request.httpBody { return try JSONSerialization.jsonObject(with: data) as! [String: Any] }
        let stream = try XCTUnwrap(request.httpBodyStream)
        stream.open(); defer { stream.close() }
        var data = Data(); var bytes = [UInt8](repeating: 0, count: 4096)
        while stream.hasBytesAvailable { let n = stream.read(&bytes, maxLength: bytes.count); if n <= 0 { break }; data.append(contentsOf: bytes.prefix(n)) }
        return try JSONSerialization.jsonObject(with: data) as! [String: Any]
    }
    @MainActor static func waitForConfirmation(_ planner: TaskPlanner, units: Double) async throws {
        for _ in 0..<200 {
            if planner.confirmation?.selected?.units == units { return }
            try await Task.sleep(for: .milliseconds(10))
        }
        XCTFail("Expected quote \(units)")
    }
    @MainActor func api(_ handler: @escaping @Sendable (URLRequest, Int) -> (Int, Data)) -> APIClient {
        Self.makeAPI(handler)
    }
    func body(_ request: URLRequest) throws -> [String: Any] {
        try Self.readBody(request)
    }
    @MainActor func awaitConfirmation(_ planner: TaskPlanner, units: Double) async throws {
        try await Self.waitForConfirmation(planner, units: units)
    }
    @MainActor func testTypedConflictKeepsCodeAndFullQuote() throws {
        let data = Data("{\"code\":\"confirm_required\",\"detail\":\"先问\",\"plan\":\(Self.quote())}".utf8)
        let failure = APIClient.error(data, status: 409)
        XCTAssertEqual(failure.code, "confirm_required")
        XCTAssertEqual(failure.plan?.selected?.units, 2.345)
    }
    @MainActor func testRequoteRequiresNewApprovalAndExactBudget() async throws {
        let api = api { _, attempt in
            if attempt < 3 {
                let quote = Self.quote(units: attempt == 1 ? 2.345 : 3.456)
                return (409, Data("{\"code\":\"confirm_required\",\"detail\":\"确认\",\"plan\":\(quote)}".utf8))
            }
            return (200, Data(#"{"id":"created"}"#.utf8))
        }
        let planner = TaskPlanner()
        let operation = Task { () -> Submitted in try await planner.submit(api: api, path: "/train", input: ["slug":"test"]) }
        try await awaitConfirmation(planner, units: 2.345)
        XCTAssertEqual(ComputeProtocol.fixture.count, 1)
        planner.resolve(true)
        try await awaitConfirmation(planner, units: 3.456)
        XCTAssertEqual(ComputeProtocol.fixture.count, 2)
        planner.resolve(true)
        let value = try await operation.value
        XCTAssertEqual(value.id, "created")
        let requests = ComputeProtocol.fixture.requests
        XCTAssertNil(try body(requests[0])["approved"])
        XCTAssertEqual(try body(requests[1])["approved_device"] as? String, "colab-L4")
        XCTAssertEqual(try body(requests[1])["approved_units"] as? Double, 2.345)
        XCTAssertEqual(try body(requests[2])["approved_units"] as? Double, 3.456)
        XCTAssertNil(planner.selected)
        XCTAssertNil(planner.confirmation)
    }
    @MainActor func testCancelQuoteDoesNotResubmit() async throws {
        let api = api { _, _ in (409, Data("{\"code\":\"confirm_required\",\"detail\":\"确认\",\"plan\":\(Self.quote())}".utf8)) }
        let planner = TaskPlanner()
        let operation = Task { () -> Submitted in try await planner.submit(api: api, path: "/train", input: ["slug":"test"]) }
        try await awaitConfirmation(planner, units: 2.345)
        operation.cancel()
        do { _ = try await operation.value; XCTFail("Expected cancellation") } catch { XCTAssertTrue(error is CancellationError) }
        XCTAssertEqual(ComputeProtocol.fixture.count, 1)
        XCTAssertFalse(planner.submitting)
        XCTAssertNil(planner.confirmation)
    }
    @MainActor func testChoosingFreeAlternativeUsesThatDeviceAndOverrideResets() async throws {
        let api = api { _, count in
            count == 1 ? (409, Data("{\"code\":\"confirm_required\",\"detail\":\"确认\",\"plan\":\(Self.quote())}".utf8)) : (200, Data(#"{"id":"created"}"#.utf8))
        }
        let planner = TaskPlanner(); planner.selected = "colab-L4"
        let operation = Task { () -> Submitted in try await planner.submit(api: api, path: "/train", input: ["slug":"test"]) }
        try await awaitConfirmation(planner, units: 2.345)
        planner.confirmationDevice = "local"; planner.resolve(true)
        _ = try await operation.value
        let _: Submitted = try await planner.submit(api: api, path: "/train", input: ["slug":"again"])
        let requests = ComputeProtocol.fixture.requests
        XCTAssertEqual(try body(requests[1])["compute"] as? String, "local")
        XCTAssertEqual(try body(requests[1])["approved_device"] as? String, "local")
        XCTAssertNil(try body(requests[2])["compute"])
        XCTAssertNil(try body(requests[2])["approved"])
    }
    @MainActor func testAllCompletedSweepHasNoPlan() async throws {
        let api = api { _, _ in (200, Data(#"{"plan":null,"groups":[{"slug":"dave-123","character":"dave","engine":"v2proplus","status":"skipped"}]}"#.utf8)) }
        let planner = TaskPlanner()
        await planner.refresh(api: api, input: SweepRequest(characters: ["dave"], engines: ["v2proplus"]), sweep: true)
        XCTAssertTrue(planner.allCompleted)
        XCTAssertNil(planner.plan)
        XCTAssertEqual(planner.groups.first?.status, "skipped")
        XCTAssertEqual(ComputeProtocol.fixture.requests.first?.url?.path, "/train/sweep/plan")
    }
    @MainActor func testUnavailableShowsUserReasonWithoutSubmittingAgain() async throws {
        let quote = Self.quote().replacingOccurrences(of: "\"available\":true", with: "\"available\":false,\"reason_code\":\"insufficient_balance\"")
        let api = api { _, _ in (409, Data("{\"code\":\"compute_unavailable\",\"detail\":\"internal\",\"plan\":\(quote)}".utf8)) }
        let planner = TaskPlanner()
        do {
            let _: Submitted = try await planner.submit(api: api, path: "/train", input: ["slug":"test"])
            XCTFail("Expected conflict")
        } catch { XCTAssertEqual(error.localizedDescription, "剩余单元不够") }
        XCTAssertEqual(ComputeProtocol.fixture.count, 1)
    }
    @MainActor func testVersionsUseSelectedController() async {
        let api = api { _, _ in (200, Data(#"{"studio":{"current":"0.1.0","latest":"0.2.0","notes_url":null},"core":{"current":"0.1.0"}}"#.utf8)) }
        let versions = VersionStore()
        await versions.checkLatest(api: api)
        XCTAssertEqual(versions.latest?.studio.latest, "0.2.0")
        XCTAssertEqual(ComputeProtocol.fixture.requests.first?.url?.path, "/system/versions")
        XCTAssertEqual(ComputeProtocol.fixture.requests.first?.url?.host, "fixture")
    }
    @MainActor func testIdentityDefaultsAndClientRole() {
        let name = "compute-tests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defer { defaults.removePersistentDomain(forName: name) }
        let connection = StudioConnection(defaults: defaults, localCoreInstalled: { false })
        XCTAssertFalse(connection.configured)
        XCTAssertEqual(connection.baseURL, "http://127.0.0.1:9880")
        XCTAssertTrue(connection.localCoreMissing)
        connection.role = "client"; connection.address = "http://studio.local:9980"; connection.alias = "mini"; connection.save()
        let restored = StudioConnection(defaults: defaults, localCoreInstalled: { false })
        XCTAssertTrue(restored.configured)
        XCTAssertTrue(restored.isClient)
        XCTAssertFalse(restored.localCoreMissing)
        XCTAssertEqual(restored.controllerName, "mini")
        XCTAssertEqual(restored.baseURL, "http://studio.local:9980")
        restored.alias = "   "
        XCTAssertEqual(restored.controllerName, "主控")
    }
    @MainActor func testCloudLoginHandshakeWithMockAuthorizationCode() async throws {
        let api = api { request, _ in
            switch (request.httpMethod!, request.url!.path) {
            case ("POST", "/cloud/accounts/login"):
                return (200, Data(#"{"login_id":"login-test","auth_url":"https://example.com/authorize","needs_code":true}"#.utf8))
            case ("POST", "/cloud/accounts/login/login-test"):
                return (200, Data(#"{"state":"waiting","account":null,"error":null}"#.utf8))
            case ("GET", "/cloud/accounts/login/login-test"):
                let cloud = try! JSONDecoder().decode(CloudInfo.self, from: Data(StudioFixtures.cloud.utf8))
                let account = String(decoding: try! JSONEncoder().encode(cloud.accounts[0]), as: UTF8.self)
                return (200, Data("{\"state\":\"done\",\"account\":\(account),\"error\":null}".utf8))
            default: return (404, Data())
            }
        }
        let start: CloudLogin = try await api.post("/cloud/accounts/login")
        XCTAssertTrue(start.needs_code)
        XCTAssertEqual(start.auth_url.host, "example.com")
        let accepted: CloudLoginStatus = try await api.send("/cloud/accounts/login/\(start.login_id)", body: ["code":"mock-authorization-code"])
        XCTAssertEqual(accepted.state, "waiting")
        let result: CloudLoginStatus = try await api.getWithoutRetry("/cloud/accounts/login/\(start.login_id)")
        XCTAssertEqual(result.state, "done")
        XCTAssertEqual(result.account?.id, "a")
        XCTAssertEqual(try body(ComputeProtocol.fixture.requests[1])["code"] as? String, "mock-authorization-code")
    }
    @MainActor func testCloudAndDeviceMutationContractsWithMocks() async throws {
        let api = api { request, _ in
            switch (request.httpMethod!, request.url!.path) {
            case ("GET", "/compute"): return (200, Data(StudioFixtures.compute.utf8))
            case ("POST", "/compute/devices"), ("PATCH", "/compute/devices/lan-dev"):
                let list = try! JSONDecoder().decode(ComputeList.self, from: Data(StudioFixtures.compute.utf8))
                return (200, try! JSONEncoder().encode(list.devices[1]))
            case ("GET", "/cloud"): return (200, Data(StudioFixtures.cloud.utf8))
            case ("PUT", "/cloud/settings"): return (200, Data(#"{"gpu_pref":"auto","max_minutes":null,"keep_minutes":0}"#.utf8))
            case ("POST", "/cloud/accounts/a/disable"): return (204, Data())
            default: return (404, Data())
            }
        }
        let store = ComputeStore(api: api)
        let added = try await store.addDevice(name: "gpu-worker", address: "http://worker.local", pairCode: "ABC-DEF")
        XCTAssertEqual(added.id, "lan-dev")
        try await store.patch(added.id, fields: ["wake":DeviceWake(mac: "00:11:22:33:44:55", broadcast: "192.168.1.255").jsonValue])
        try await store.patch(added.id, fields: ["wake":.null])
        try await store.saveCloud(CloudSettings())
        try await store.disableAccount("a")
        let requests = ComputeProtocol.fixture.requests
        XCTAssertEqual(requests.filter { $0.url?.path == "/compute/devices" }.count, 1)
        let patches = requests.filter { $0.httpMethod == "PATCH" }
        XCTAssertEqual((try body(patches[0])["wake"] as? [String: String])?["mac"], "00:11:22:33:44:55")
        XCTAssertEqual((try body(patches[0])["wake"] as? [String: String])?["broadcast"], "192.168.1.255")
        XCTAssertTrue(try body(patches[1])["wake"] is NSNull)
        let settings = try XCTUnwrap(requests.first { $0.url?.path == "/cloud/settings" })
        XCTAssertEqual(settings.httpMethod, "PUT")
        XCTAssertTrue(try body(settings)["max_minutes"] is NSNull)
        XCTAssertTrue(requests.contains { $0.httpMethod == "POST" && $0.url?.path == "/cloud/accounts/a/disable" })
    }
    func testCloudAutomaticDurationEncodesExplicitNull() throws {
        let data = try JSONEncoder().encode(CloudSettings())
        let object = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        XCTAssertTrue(object["max_minutes"] is NSNull)
        let decoded = try JSONDecoder().decode(CloudSettings.self, from: Data(#"{"gpu_pref":"auto","max_minutes":null,"keep_minutes":0}"#.utf8))
        XCTAssertNil(decoded.max_minutes)
    }
    @MainActor func testGoogleDrivePickerUsesFirstDirectoryAndFallsBack() throws {
        let files = FileManager.default
        let home = files.temporaryDirectory.resolvingSymlinksInPath().appending(path: "tts-library-picker-\(UUID().uuidString)")
        let cloudStorage = home.appending(path: "Library/CloudStorage")
        try files.createDirectory(at: home, withIntermediateDirectories: false)
        defer { try? files.removeItem(at: home) }

        XCTAssertEqual(LibrarySettingsView.googleDrivePickerDirectory(home: home).path, home.path)
        try files.createDirectory(at: cloudStorage, withIntermediateDirectories: true)
        let decoy = cloudStorage.appending(path: "GoogleDrive-00-file")
        try Data().write(to: decoy)
        XCTAssertEqual(LibrarySettingsView.googleDrivePickerDirectory(home: home).path, cloudStorage.path)

        let firstDrive = cloudStorage.appending(path: "GoogleDrive-a")
        let laterMyDrive = cloudStorage.appending(path: "GoogleDrive-z/My Drive")
        try files.createDirectory(at: laterMyDrive, withIntermediateDirectories: true)
        try files.createDirectory(at: firstDrive, withIntermediateDirectories: false)
        XCTAssertEqual(LibrarySettingsView.googleDrivePickerDirectory(home: home).lastPathComponent, firstDrive.lastPathComponent)

        let myDrive = firstDrive.appending(path: "My Drive")
        try files.createDirectory(at: myDrive, withIntermediateDirectories: false)
        let picked = LibrarySettingsView.googleDrivePickerDirectory(home: home)
        XCTAssertEqual(picked.lastPathComponent, myDrive.lastPathComponent)
        XCTAssertEqual(picked.deletingLastPathComponent().lastPathComponent, firstDrive.lastPathComponent)
    }
    func testWakePacketAndSpeedBoundaries() throws {
        let packet = try WakePacket.bytes(mac: "aa:bb:cc:dd:ee:ff")
        XCTAssertEqual(packet.count, 102)
        XCTAssertEqual(Array(packet.prefix(6)), Array(repeating: 255, count: 6))
        XCTAssertEqual(Array(packet.suffix(6)), [0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff])
        XCTAssertEqual(EngineSpeed(sec_per_item: 4, source: "measured").grade, "快")
        XCTAssertEqual(EngineSpeed(sec_per_item: 12, source: "reference").grade, "中")
        XCTAssertEqual(EngineSpeed(sec_per_item: 12.1, source: "measured").grade, "慢")
        XCTAssertNil(EngineSpeed(sec_per_item: 3, source: "untested").grade)
    }
}


final class ConnectionFixtureState: @unchecked Sendable {
    let lock = NSLock()
    private var failures = 0
    private var counts: [String: Int] = [:]
    func failNext(_ value: Int) { lock.lock(); failures = value; lock.unlock() }
    func respond(_ request: URLRequest) -> (Int, Data) {
        lock.lock(); defer { lock.unlock() }
        let path = request.url!.path
        counts[path, default: 0] += 1
        if path == "/health" {
            if failures > 0 { failures -= 1; return (503, Data(#"{"detail":"暂不可用"}"#.utf8)) }
            return (200, Data(#"{"status":"ok","time":"","workers":{},"version":"0.1.3","commit":"fixture"}"#.utf8))
        }
        let value: String
        switch path {
        case "/models": value = StudioFixtures.models
        case "/system/info": value = StudioFixtures.systemInfo
        case "/jobs": value = #"{"jobs":[{"id":"restored","kind":"train","target":"test","status":"succeeded","progress":1,"stage":"完成","created":"","log_tail":[],"completed":[]}],"total":1}"#
        case "/compute": value = StudioFixtures.compute
        case "/library": value = StudioFixtures.library
        case "/cloud": value = StudioFixtures.cloud
        case "/system/versions": value = #"{"studio":{"current":"0.1.3","latest":"0.1.3","notes_url":null},"core":{"current":"0.1.3"}}"#
        default: value = "{}"
        }
        return (200, Data(value.utf8))
    }
    func count(_ path: String) -> Int { lock.lock(); defer { lock.unlock() }; return counts[path, default: 0] }
}
extension ComputePlanningTests {
    @MainActor func testDuplicateSubmissionCannotOverwritePendingApproval() async throws {
        let api = api { _, n in n == 1 ? (409, Data("{\"code\":\"confirm_required\",\"detail\":\"确认\",\"plan\":\(Self.quote())}".utf8)) : (200, Data(#"{"id":"only-one"}"#.utf8)) }
        let planner = TaskPlanner()
        let first = Task { () -> Submitted in try await planner.submit(api: api, path: "/train", input: ["slug":"test"]) }
        try await awaitConfirmation(planner, units: 2.345)
        do { let _: Submitted = try await planner.submit(api: api, path: "/train", input: ["slug":"second"]); XCTFail("Duplicate accepted") }
        catch { XCTAssertTrue(error is CancellationError) }
        XCTAssertEqual(ComputeProtocol.fixture.count, 1)
        planner.resolve(true)
        let created = try await first.value
        XCTAssertEqual(created.id, "only-one")
        XCTAssertEqual(ComputeProtocol.fixture.count, 2)
    }
    @MainActor func testWakeCanRunAgainAfterSuccessfulConnectionAndUsesBroadcast() throws {
        let defaults = UserDefaults(suiteName: "wake-\(UUID().uuidString)")!
        var packets: [(String, String)] = []
        let connection = StudioConnection(defaults: defaults) { packets.append(($0, $1)) }
        connection.role = "client"; connection.wakeMAC = "00:11:22:33:44:55"; connection.broadcast = "192.168.1.255"
        try connection.wakeIfNeeded(); try connection.wakeIfNeeded()
        XCTAssertEqual(packets.count, 1)
        connection.retryWake() // the health-success path clears the prior attempt
        try connection.wakeIfNeeded()
        XCTAssertEqual(packets.count, 2)
        XCTAssertEqual(packets.last?.1, "192.168.1.255")
    }
    @MainActor func testAutomaticReconnectLoadsInitialDataAndInitializationCannotRace() async throws {
        let state = ConnectionFixtureState()
        state.failNext(1)
        let api = api { request, _ in state.respond(request) }
        let studio = StudioStore(defaults: UserDefaults(suiteName: "reconnect-\(UUID().uuidString)")!)
        studio.api = api
        await studio.loadInitial()
        XCTAssertTrue(studio.jobs.isEmpty)
        await studio.refreshConnection()
        XCTAssertTrue(studio.connected)
        XCTAssertEqual(studio.jobs.first?.id, "restored")
        XCTAssertNotNil(studio.compute.cloud)
        XCTAssertNotNil(studio.versions.latest)
        async let first: Void = studio.loadInitial()
        async let second: Void = studio.loadInitial()
        _ = await (first, second)
        XCTAssertEqual(state.count("/jobs"), 1)
        XCTAssertEqual(state.count("/models"), 1)
        let cloud = ComputeProtocol.fixture.requests.first { $0.url?.path == "/cloud" }
        XCTAssertNil(cloud?.url?.query)
        await studio.compute.refresh(refreshAccounts: true)
        XCTAssertEqual(ComputeProtocol.fixture.requests.last { $0.url?.path == "/cloud" }?.url?.query, "refresh=true")
    }
    @MainActor func testConcurrentFirstInitializationFetchesJobsOnce() async {
        let state = ConnectionFixtureState()
        let api = api { request, _ in state.respond(request) }
        let studio = StudioStore(defaults: UserDefaults(suiteName: "initialize-\(UUID().uuidString)")!)
        studio.api = api
        async let first: Void = studio.loadInitial()
        async let second: Void = studio.loadInitial()
        _ = await (first, second)
        XCTAssertEqual(state.count("/jobs"), 1)
    }
    @MainActor func testTwoHealthFailuresAreNeededAndSameAddressKeepsCurrentFollow() async throws {
        let state = ConnectionFixtureState()
        let api = api { request, _ in state.respond(request) }
        let studio = StudioStore(defaults: UserDefaults(suiteName: "health-\(UUID().uuidString)")!)
        studio.api = api
        await studio.loadInitial()
        state.failNext(2)
        await studio.refreshConnection(); XCTAssertTrue(studio.connected)
        await studio.refreshConnection(); XCTAssertFalse(studio.connected)
        await studio.refreshConnection(); XCTAssertTrue(studio.connected)
        studio.generationPlanner.selected = "lan-dev"
        let follow = Task<Void, Never> { _ = try? await Task.sleep(for: .seconds(10)) }
        studio.generationTask = follow
        try studio.setBaseURL("http://fixture/")
        XCTAssertFalse(follow.isCancelled)
        XCTAssertEqual(studio.generationPlanner.selected, "lan-dev")
        follow.cancel()
        for planner in [studio.generationPlanner, studio.trainingPlanner, studio.sweepPlanner, studio.weightManager.planner, studio.blindManager.planner] { planner.selected = "old-device" }
        try studio.setBaseURL("http://second-fixture")
        XCTAssertTrue([studio.generationPlanner, studio.trainingPlanner, studio.sweepPlanner, studio.weightManager.planner, studio.blindManager.planner].allSatisfy { $0.selected == nil })
        for _ in 0..<100 { if state.count("/system/versions") == 2 && !studio.versions.checking { break }; try await Task.sleep(for: .milliseconds(10)) }
    }
    @MainActor func testIncompleteSweepDoesNotRequestPlan() async {
        let api = api { _, _ in (422, Data()) }
        let planner = TaskPlanner()
        await planner.refresh(api: api, input: SweepRequest(), sweep: true)
        XCTAssertEqual(ComputeProtocol.fixture.count, 0)
        XCTAssertNil(planner.error)
    }
    @MainActor func testUnavailableWithoutPlanPreservesChineseCoreReason() async {
        let api = api { _, _ in (409, Data(#"{"code":"compute_unavailable","detail":"测试算力 唤醒超时，请稍后再试","plan":null}"#.utf8)) }
        let studio = StudioStore(defaults: UserDefaults(suiteName: "unavailable-\(UUID().uuidString)")!)
        studio.api = api
        let operation = studio.perform {
            let _: Submitted = try await studio.trainingPlanner.submit(api: api, path: "/train", input: ["slug":"test"])
        }
        await operation.value
        XCTAssertEqual(studio.errorMessage, "测试算力 唤醒超时，请稍后再试")
        XCTAssertEqual(ComputeProtocol.fixture.count, 1)
    }
    @MainActor func testCloudLoginPollingRecoversAfterOneFailedRequest() async {
        let api = api { _, n in n == 1 ? (500, Data(#"{"detail":"temporary"}"#.utf8)) : (200, Data(#"{"state":"done","account":null,"error":null}"#.utf8)) }
        var errors = 0; var states: [String] = []
        await api.pollCloudLogin("fake-login", every: .milliseconds(1), update: { states.append($0.state) }, report: { _ in errors += 1 })
        XCTAssertEqual(errors, 1); XCTAssertEqual(states, ["done"])
        XCTAssertEqual(ComputeProtocol.fixture.count, 2)
    }
    func testSnapshotSpeedsAndHoursAreConsistentAndWakeBroadcastDecodes() throws {
        let cloud = try JSONDecoder().decode(CloudInfo.self, from: Data(StudioFixtures.cloud.utf8))
        XCTAssertTrue(cloud.installed)
        XCTAssertEqual(displayUnits(0.25), "0.3")
        XCTAssertEqual(displayUnits(5.03), "5")
        let a100 = try XCTUnwrap(cloud.gpus.first { $0.gpu == "A100" })
        let g4 = try XCTUnwrap(cloud.gpus.first { $0.gpu == "G4" })
        XCTAssertEqual(a100.speeds["v2proplus"]?.grade, "快")
        XCTAssertEqual(g4.speeds["v2proplus"]?.grade, "快")
        XCTAssertNil(cloud.gpus.first { $0.gpu == "H100" }?.speeds["v2proplus"]?.grade)
        for gpu in cloud.gpus where gpu.available {
            let balance = cloud.accounts.filter { $0.gpus.contains(gpu.gpu) && !$0.disabled }.reduce(0) { $0 + ($1.balance ?? 0) }
            XCTAssertEqual(gpu.hours_left!, balance / gpu.units_per_hour!, accuracy: 0.01)
        }
        var plan = try JSONDecoder().decode(ComputePlan.self, from: Data(StudioFixtures.plan.utf8))
        plan.confirm = ["premium_gpu"]; plan.ask_over = 100; plan.ask_month = 1000
        plan.candidates[0].premium = true
        XCTAssertTrue(plan.reminder.contains("花费较高"))
        XCTAssertEqual(plan.reminder(for: plan.candidates.last), "")
        var device = try JSONDecoder().decode(ComputeList.self, from: Data(StudioFixtures.compute.utf8)).devices[1]
        device.status = "offline"; device.wakeable = true
        XCTAssertEqual(device.statusLabel, "睡眠中")
        let wake = DeviceWake(mac: "00:11:22:33:44:55", broadcast: "192.168.1.255")
        XCTAssertEqual(try JSONDecoder().decode(DeviceWake.self, from: JSONEncoder().encode(wake)).broadcast, "192.168.1.255")
    }
}


extension ComputePlanningTests {
    @MainActor func testPairingAndRepairNeverSendToken() async throws {
        let api = api { request, _ in
            if request.url!.path == "/compute" { return (200, Data(StudioFixtures.compute.utf8)) }
            let dev = try! JSONDecoder().decode(ComputeList.self, from: Data(StudioFixtures.compute.utf8)).devices[1]
            return (200, try! JSONEncoder().encode(dev))
        }
        let compute = ComputeStore(api: api)
        let device = try await compute.addDevice(name: "worker", address: "http://worker.local:9981", pairCode: "ABC-DEF", wake: DeviceWake(mac: "00:11:22:33:44:55", broadcast: "192.168.1.255"))
        try await compute.repairDevice(device.id, address: "http://worker.local:9981", pairCode: "GHT-234")
        let writes = ComputeProtocol.fixture.requests.filter { $0.httpMethod != "GET" }
        XCTAssertEqual(try body(writes[0])["pair_code"] as? String, "ABC-DEF")
        XCTAssertEqual(try body(writes[1])["pair_code"] as? String, "GHT-234")
        XCTAssertNil(try body(writes[0])["token"])
        XCTAssertEqual((try body(writes[0])["wake"] as? [String: String])?["broadcast"], "192.168.1.255")
    }
    @MainActor func testPairCodeFailureIsChinese() async {
        let api = api { _, _ in (400, Data(#"{"detail":"配对码不对或已过期"}"#.utf8)) }
        let store = ComputeStore(api: api)
        do { _ = try await store.addDevice(name: "test", address: "http://worker", pairCode: "AAA-BBB"); XCTFail("Accepted expired code") }
        catch { XCTAssertEqual(error.localizedDescription, "配对码不对或已过期，请从那台电脑重新取得配对码。") }
    }
    @MainActor func testRemovedAccountLabelsAndFailedRemovalRemainRetryable() async throws {
        let api = api { request, n in
            if request.httpMethod == "DELETE" { return n == 1 ? (502, Data(#"{"detail":"forget failed"}"#.utf8)) : (204, Data()) }
            var cloud = try! JSONDecoder().decode(CloudInfo.self, from: Data(StudioFixtures.cloud.utf8))
            if n == 2 { cloud.accounts[0].disabled = true }
            if n >= 4 { cloud.accounts.removeAll { $0.id == "a" } }
            return (200, try! JSONEncoder().encode(cloud))
        }
        let compute = ComputeStore(api: api)
        try await compute.removeAccount("a")
        XCTAssertEqual(compute.accountError, "这个账号的授权没删掉，已先停用，可以再试")
        XCTAssertTrue(compute.cloud!.accounts.first { $0.id == "a" }!.disabled)
        try await compute.removeAccount("a")
        XCTAssertNil(compute.accountError)
        XCTAssertFalse(compute.cloud!.accounts.contains { $0.id == "a" })
        XCTAssertEqual(compute.cloud!.account_labels["a"], "studio@example.com")
        XCTAssertEqual(compute.cloud!.account_labels["removed"], "旧账号（已移除）")
    }
    @MainActor func testDefaultDisableAndEnableUseExplicitRoutes() async throws {
        let api = api { _, _ in (200, Data(StudioFixtures.cloud.utf8)) }
        let compute = ComputeStore(api: api)
        try await compute.disableAccount("default"); try await compute.enableAccount("a")
        let writes = ComputeProtocol.fixture.requests.filter { $0.httpMethod != "GET" }
        XCTAssertEqual(writes.map { $0.url!.path }, ["/cloud/accounts/default/disable", "/cloud/accounts/a/enable"])
        XCTAssertTrue(writes.allSatisfy { $0.httpMethod == "POST" })
    }
    @MainActor func testModelVersionSubmissionAndInvalidationRequireReselection() async throws {
        let api = api { request, _ in
            if request.url!.path.hasSuffix("/versions") { return (200, Data(StudioFixtures.versions.utf8)) }
            return (409, Data(#"{"code":"version_unavailable","detail":"这个角色的模型已经没有了"}"#.utf8))
        }
        let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
        try await studio.loadComposerVersions()
        XCTAssertEqual(studio.params.version, "v4/alice-g.ckpt/alice-s.pth")
        XCTAssertEqual(studio.params.engine, "v4")
        studio.applyDefaults()
        XCTAssertEqual(studio.params.version, studio.composerVersions.selectedID)
        do { try await studio.generate(); XCTFail("Expected missing version") } catch { XCTAssertEqual((error as? APIError)?.code, "version_unavailable") }
        XCTAssertNil(studio.composerVersions.selectedID)
        XCTAssertNil(studio.params.version)
        XCTAssertEqual(studio.composerVersions.rows.count, 2)
        try await studio.loadComposerVersions()
        XCTAssertNil(studio.composerVersions.selectedID)
        let post = try XCTUnwrap(ComputeProtocol.fixture.requests.first { $0.httpMethod == "POST" })
        XCTAssertEqual(try body(post)["version"] as? String, "v4/alice-g.ckpt/alice-s.pth")
        do { try await studio.generate(); XCTFail("Resubmitted without selection") } catch { }
        XCTAssertEqual(ComputeProtocol.fixture.requests.filter { $0.httpMethod == "POST" }.count, 1)
        studio.selectComposerVersion(studio.composerVersions.rows[1].id)
        XCTAssertEqual(studio.params.engine, "v2proplus")
        XCTAssertEqual(studio.params.version, "v2proplus/july-g.ckpt/july-s.pth")
    }
    @MainActor func testVersionEmptyAndScoreSetAreNotCrossRanked() async throws {
        let api = api { _, _ in (200, Data("[]".utf8)) }
        let catalog = ModelVersionStore(); try await catalog.load(api: api, character: "empty")
        XCTAssertTrue(catalog.rows.isEmpty); XCTAssertNil(catalog.selected)
        let values = try JSONDecoder().decode([ModelVersion].self, from: Data(StudioFixtures.versions.utf8))
        XCTAssertTrue(values[0].recommended)
        XCTAssertTrue(values[0].scoreLabel!.contains("难句评测"))
        XCTAssertTrue(values[1].scoreLabel!.contains("快速评测"))
        XCTAssertFalse(values[1].recommended) // higher numeric score from another set is not re-ranked by the client
    }
    @MainActor func testMixedEnginePlanPreservesEachSideAndOmitsScalarEngine() async throws {
        let api = api { _, _ in (200, Data(StudioFixtures.generationPlan.utf8)) }
        let planner = TaskPlanner()
        await planner.refresh(api: api, input: PlanInput(kind: "gen", engines: ["v2pro", "v4"], items: 36))
        let fields = try body(ComputeProtocol.fixture.requests[0])
        XCTAssertEqual(fields["engines"] as? [String], ["v2pro", "v4"])
        XCTAssertNil(fields["engine"])
        XCTAssertEqual(fields["items"] as? Int, 36)
        let data = try TaskPlanner.body(PlanInput(kind: "gen", engines: ["v2pro", "v2pro"], items: 3), compute: nil)
        let duplicate = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        XCTAssertEqual(duplicate["engines"] as? [String], ["v2pro", "v2pro"])
        let parts = try TaskPlanner.body(PlanInput(kind: "gen", parts: [PlanPart(engine: "v2pro", items: 1), PlanPart(engine: "v4", items: 5)]), compute: nil)
        XCTAssertNotNil((try JSONSerialization.jsonObject(with: parts) as? [String: Any])?["parts"])
    }
    func testBlindAndCompareVersionsEncodeBoundEngineAndReadableRef() throws {
        let a = BlindSide(engine: "v4", gpt: "g", sovits: "s", version: "v4/g/s")
        let obj = try JSONSerialization.jsonObject(with: JSONEncoder().encode(a)) as! [String: Any]
        XCTAssertEqual(obj["version"] as? String, "v4/g/s")
        let request = CompareParams(engine: "v4", text: "test", engines: ["v4", "v2pro"], version: "v4/g/s")
        let compare = try JSONSerialization.jsonObject(with: JSONEncoder().encode(request)) as! [String: Any]
        XCTAssertEqual(compare["version"] as? String, "v4/g/s")
        XCTAssertEqual(compare["engines"] as? [String], ["v4", "v2pro"])
        let refs = try JSONDecoder().decode(RefList.self, from: Data(StudioFixtures.refs.utf8))
        XCTAssertEqual(refs.refs[0].label, "默认参考音频 · 6.1 秒")
        let info = try JSONDecoder().decode(SystemInfo.self, from: Data(StudioFixtures.systemInfo.utf8))
        XCTAssertFalse(info.web_available)
        XCTAssertEqual(info.web_url.absoluteString, "http://studio-host.local:9980/ui/")
    }
}


extension ComputePlanningTests {
    @MainActor func testEvaluationMapsChosenVersionToItsExactPair() async throws {
        let api = api { request, _ in
            if request.url!.path.hasSuffix("/versions") { return (200, Data(StudioFixtures.versions.utf8)) }
            if request.url!.path == "/weights/eval" { return (200, try! JSONEncoder().encode(Job(id: "eval-version", kind: "eval", target: "alice", status: "succeeded", progress: 1, stage: "完成", created: ""))) }
            return (200, Data(#"{"weights":[],"total":0}"#.utf8))
        }
        let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
        let manager = WeightStore(api: api, defaults: MemoryDefaults(), character: "alice", engine: "v2pro")
        try await manager.versions.load(api: api, character: "alice")
        manager.selectVersion(manager.versions.selectedID)
        manager.pairEngine = "v2pro" // A metadata refresh must not change the version submitted.
        try await manager.evaluate(studio: studio)
        let request = try XCTUnwrap(ComputeProtocol.fixture.requests.first { $0.url?.path == "/weights/eval" })
        let obj = try body(request)
        XCTAssertEqual(obj["engine"] as? String, "v4")
        XCTAssertEqual(obj["gpt"] as? String, "alice-g.ckpt")
        XCTAssertEqual(obj["sovits"] as? String, "alice-s.pth")
        XCTAssertEqual(obj["version"] as? String, "v4/alice-g.ckpt/alice-s.pth")
        XCTAssertEqual(obj["character"] as? String, "alice") // required whenever version is present
    }
    @MainActor func testComparisonSubmitsSelectedVersionAndEngineList() async throws {
        let api = api { request, _ in
            if request.url!.path.hasSuffix("/versions") { return (200, Data(StudioFixtures.versions.utf8)) }
            return (200, try! JSONEncoder().encode(Job(id: "compare-version", kind: "compare", target: "alice", status: "succeeded", progress: 1, stage: "完成", created: "")))
        }
        let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
        studio.params.character = "alice"
        try await studio.loadComposerVersions()
        try await studio.compare(engines: ["v2pro", "v4"])
        let request = try XCTUnwrap(ComputeProtocol.fixture.requests.first { $0.url?.path == "/compare/jobs" })
        let obj = try body(request)
        XCTAssertEqual(obj["version"] as? String, "v4/alice-g.ckpt/alice-s.pth")
        XCTAssertEqual(obj["character"] as? String, "alice") // required whenever version is present
        XCTAssertEqual(obj["engine"] as? String, "v4")
        XCTAssertEqual(obj["engines"] as? [String], ["v2pro", "v4"])
    }
}

extension ComputePlanningTests {
    @MainActor func testUnselectedVersionBlocksGenerationCommand() {
        let studio = StudioStore(defaults: MemoryDefaults())
        XCTAssertFalse(studio.composerReady)
        studio.startGeneration()
        XCTAssertNil(studio.generationTask)
        studio.useManualComposer()
        XCTAssertTrue(studio.composerReady)
    }
}

extension ComputePlanningTests {
    @MainActor func testPreviewIdentityIsStableAcrossViewUpdates() {
        let input = PlanInput(kind: "gen", engines: ["v2pro", "v4"], items: 36)
        XCTAssertEqual(Set((0..<50).map { _ in TaskPlanner.previewID(input) }).count, 1)
        XCTAssertNotEqual(TaskPlanner.previewID(input), TaskPlanner.previewID(PlanInput(kind: "gen", engine: "v4", items: 36)))
    }
}

extension ComputePlanningTests {
    @MainActor func testControllerSwitchResetsEvaluationVersions() async throws {
        let api = api { request, _ in
            if request.url!.path.hasSuffix("/versions") { return (200, Data(StudioFixtures.versions.utf8)) }
            return (200, Data("{}".utf8))
        }
        let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
        try await studio.weightManager.versions.load(api: api, character: "alice")
        XCTAssertNotNil(studio.weightManager.versions.selected)
        try studio.setBaseURL("http://other-controller")
        XCTAssertTrue(studio.weightManager.versions.rows.isEmpty)
        XCTAssertNil(studio.weightManager.versions.selectedID)
        XCTAssertEqual(studio.weightManager.versions.character, "")
    }
    @MainActor func testModelProducingJobsRefreshBothCurrentVersionLists() async throws {
        let api = api { request, _ in
            if request.url!.path == "/models" { return (200, Data(StudioFixtures.models.utf8)) }
            if request.url!.path.hasSuffix("/versions") { return (200, Data(StudioFixtures.versions.utf8)) }
            return (200, Data(#"{"weights":[],"total":0}"#.utf8))
        }
        let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
        studio.models = try JSONDecoder().decode(ModelsResponse.self, from: Data(StudioFixtures.models.utf8)).characters
        studio.applyDefaults()
        for kind in ["train", "sweep", "eval"] {
            studio.composerVersions.rows = []; studio.weightManager.versions.rows = []
            _ = try await studio.follow(Job(id: kind, kind: kind, target: "alice", status: "succeeded", progress: 1, stage: "完成", created: ""))
            XCTAssertEqual(studio.composerVersions.rows.count, 2)
            XCTAssertEqual(studio.weightManager.versions.rows.count, 2)
            XCTAssertEqual(studio.composerVersions.selected?.score_set, "hard")
        }
        XCTAssertEqual(ComputeProtocol.fixture.requests.filter { $0.url!.path.hasSuffix("/versions") }.count, 6)
    }
    @MainActor func testAccountErrorIsScopedAndClearedBySuccessfulActions() async throws {
        let api = api { request, _ in
            if request.httpMethod == "DELETE" { return (502, Data(#"{"detail":"delete failed"}"#.utf8)) }
            if request.url!.path == "/cloud" { return (200, Data(StudioFixtures.cloud.utf8)) }
            return (200, Data("{}".utf8))
        }
        let store = ComputeStore(api: api, defaults: MemoryDefaults())
        for action in ["disable", "enable", "refresh"] {
            try await store.removeAccount("a")
            XCTAssertEqual(store.accountErrorDevice, "a")
            store.clearAccountError("b"); XCTAssertNotNil(store.accountError)
            if action == "disable" { try await store.disableAccount("a") }
            if action == "enable" { try await store.enableAccount("a") }
            if action == "refresh" { try await store.refreshAccount("a") }
            XCTAssertNil(store.accountError); XCTAssertNil(store.accountErrorDevice)
        }
    }
    @MainActor func testOrdinaryPairingEditPreservesFieldsAndUsesChineseFailure() async throws {
        let api = api { _, _ in (400, Data(#"{"detail":"ConnectError: connection failed"}"#.utf8)) }
        let store = ComputeStore(api: api, defaults: MemoryDefaults())
        do {
            try await store.repairDevice("lan-test", address: "http://test", pairCode: "ABC-DEF", fields: ["name":.string("书房"), "wake":DeviceWake(mac: "00:11:22:33:44:55", broadcast: "192.168.1.255").jsonValue])
            XCTFail("Expected pairing failure")
        } catch { XCTAssertTrue(error.localizedDescription.contains("重新配对没有完成")) }
        let value = try body(ComputeProtocol.fixture.requests[0])
        XCTAssertEqual(value["name"] as? String, "书房")
        XCTAssertEqual(value["pair_code"] as? String, "ABC-DEF")
        XCTAssertEqual((value["wake"] as? [String: Any])?["broadcast"] as? String, "192.168.1.255")
    }
    @MainActor func testHiddenBoundVersionIsRetainedInAdvancedSelection() async throws {
        let api = api { request, _ in
            if request.url!.path.hasSuffix("/versions") { return (200, Data(StudioFixtures.versions.utf8)) }
            return (200, Data(#"{"weights":[],"total":0}"#.utf8))
        }
        let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
        studio.params.character = "alice"
        try await studio.loadComposerVersions()
        let gpt = studio.params.gpt
        try await studio.loadComposerWeights()
        XCTAssertEqual(studio.params.gpt, gpt)
        try await studio.weightManager.loadPair(studio: studio)
        XCTAssertTrue(studio.weightManager.gptID.hasPrefix("version-gpt:"))
        XCTAssertTrue(studio.weightManager.sovitsID.hasPrefix("version-sovits:"))
    }
    func testHumanReadableMetricsAndPremiumReminderLines() throws {
        XCTAssertEqual(displayAccuracy(0.1), "90%")
        XCTAssertEqual(displaySimilarity(0.9), "90%")
        XCTAssertEqual(displayScore(92.345), "92")
        XCTAssertEqual(displaySeconds(31), "31")
        XCTAssertEqual(displayHours(2097), "2,100")
        XCTAssertEqual(displaySplit("cut5"), "按标点分句")
        var plan = try JSONDecoder().decode(ComputePlan.self, from: Data(StudioFixtures.plan.utf8))
        var card = plan.candidates.first { $0.type == "cloud" }!
        card.premium = true; card.units = 5.03
        plan.ask_over = 2; plan.ask_month = 150; plan.month_used = 149
        XCTAssertTrue(plan.reminder(for: card).contains("一次 2 单元"))
        XCTAssertTrue(plan.reminder(for: card).contains("本月 150 单元"))
        plan.ask_over = 100; plan.ask_month = 500
        XCTAssertTrue(plan.reminder(for: card).contains("一次 100 单元"))
        XCTAssertTrue(plan.reminder(for: card).contains("单元花费较高"))
    }
    func testBlindCharacterUsesAvailableRoleAndEmptyLibrary() {
        XCTAssertEqual(preferredBlindCharacter("", available: ["bob", "carol"]), "bob")
        XCTAssertEqual(preferredBlindCharacter("carol", available: ["bob", "carol"]), "carol")
        XCTAssertNil(preferredBlindCharacter("alice", available: []))
    }
    @MainActor func testUnavailableVersionClearsOldPreview() async throws {
        let planner = TaskPlanner()
        planner.plan = try JSONDecoder().decode(ComputePlan.self, from: Data(StudioFixtures.generationPlan.utf8))
        planner.error = "old"
        planner.clearPreview()
        XCTAssertNil(planner.plan); XCTAssertNil(planner.error); XCTAssertFalse(planner.loading)
    }
    @MainActor func testCompletedJobsSurviveCatalogAndVersionRefreshErrors() async throws {
        for failedPath in ["/models", "/characters/alice/versions", "/weights"] {
            for completion in ["initial", "sse", "poll"] {
                let finished = Job(id: "done", kind: "train", target: "alice", status: "succeeded", progress: 1, stage: "完成", created: "")
                let data = try JSONEncoder().encode(finished)
                let api = api { request, _ in
                    let path = request.url!.path
                    if path == "/jobs/done/events" {
                        return completion == "poll" ? (200, Data()) : (200, Data("data: \(String(decoding: data, as: UTF8.self))\n\n".utf8))
                    }
                    if path == "/jobs/done" { return (200, data) }
                    if path == failedPath { return (500, Data(#"{"detail":"mock metadata failure"}"#.utf8)) }
                    if path == "/models" { return (200, Data(StudioFixtures.models.utf8)) }
                    if path.hasSuffix("/versions") { return (200, Data(StudioFixtures.versions.utf8)) }
                    return (200, Data(#"{"weights":[],"total":0}"#.utf8))
                }
                let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
                var statuses: [String] = []
                api.onStatus = { statuses.append($0) }
                studio.models = try JSONDecoder().decode(ModelsResponse.self, from: Data(StudioFixtures.models.utf8)).characters
                studio.recordLocalJob(finished.id)
                var initial = finished
                if completion != "initial" { initial.status = "running" }
                let result = try await studio.follow(initial)
                XCTAssertEqual(result.status, "succeeded", "\(failedPath) / \(completion)")
                XCTAssertEqual(studio.jobs.first?.status, "succeeded")
                XCTAssertEqual(studio.status, "任务完成")
                XCTAssertTrue(statuses.isEmpty, "metadata errors must never be reported as an event disconnection")
                XCTAssertNil(studio.errorMessage)
                if completion == "sse" { XCTAssertFalse(ComputeProtocol.fixture.requests.contains { $0.url?.path == "/jobs/done" }) }
                if completion == "poll" { XCTAssertTrue(ComputeProtocol.fixture.requests.contains { $0.url?.path == "/jobs/done" }) }
            }
        }
    }
    @MainActor func testEvaluationSuccessSurvivesScoreRefreshError() async throws {
        let api = api { request, _ in
            if request.url!.path.hasSuffix("/versions") { return (200, Data(StudioFixtures.versions.utf8)) }
            if request.url!.path == "/weights/eval" { return (200, try! JSONEncoder().encode(Job(id: "eval-ok", kind: "eval", target: "alice", status: "succeeded", progress: 1, stage: "完成", created: ""))) }
            return (500, Data(#"{"detail":"refresh failed"}"#.utf8))
        }
        let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
        let manager = WeightStore(api: api, defaults: MemoryDefaults(), character: "alice", engine: "v4")
        try await manager.versions.load(api: api, character: "alice")
        try await manager.evaluate(studio: studio)
        XCTAssertFalse(manager.evaluationBusy)
        XCTAssertTrue(manager.notice?.contains("评测完成") == true)
        XCTAssertEqual(studio.jobs.first?.status, "succeeded")
        XCTAssertNil(studio.errorMessage)
    }
    @MainActor func testManualEvaluationOmitsVersionAndPreservesFiles() async throws {
        let api = api { request, _ in
            if request.url!.path == "/weights/eval" { return (200, try! JSONEncoder().encode(Job(id: "manual", kind: "eval", target: "alice", status: "succeeded", progress: 1, stage: "完成", created: ""))) }
            return (200, Data(StudioFixtures.weights.utf8))
        }
        let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
        let manager = WeightStore(api: api, defaults: MemoryDefaults(), character: "alice", engine: "v4")
        manager.pairRows = try JSONDecoder().decode(WeightList.self, from: Data(StudioFixtures.weights.utf8)).weights
        manager.useManualPair()
        manager.gptID = "v4:alice-g.ckpt"; manager.sovitsID = "v4:alice-s.pth"
        try await manager.evaluate(studio: studio)
        let request = try XCTUnwrap(ComputeProtocol.fixture.requests.first { $0.url?.path == "/weights/eval" })
        let obj = try body(request)
        XCTAssertNil(obj["version"])
        XCTAssertEqual(obj["gpt"] as? String, "alice-g.ckpt")
        XCTAssertEqual(obj["sovits"] as? String, "alice-s.pth")
    }
    @MainActor func testEvaluationUnavailableVersionRequiresReselection() async throws {
        let api = api { request, _ in
            if request.url!.path.hasSuffix("/versions") { return (200, Data(StudioFixtures.versions.utf8)) }
            return (409, Data(#"{"code":"version_unavailable","detail":"gone"}"#.utf8))
        }
        let studio = StudioStore(defaults: MemoryDefaults()); studio.api = api
        let manager = WeightStore(api: api, defaults: MemoryDefaults(), character: "alice", engine: "v4")
        try await manager.versions.load(api: api, character: "alice")
        do { try await manager.evaluate(studio: studio); XCTFail("Expected unavailable version") }
        catch let failure as APIError { XCTAssertEqual(failure.code, "version_unavailable") }
        XCTAssertNil(manager.versions.selectedID)
        XCTAssertTrue(manager.versions.message?.contains("重新选择") == true)
        XCTAssertEqual(ComputeProtocol.fixture.requests.filter { $0.url?.path == "/weights/eval" }.count, 1)
    }
    func testReadableCheckpointLabelsPreferMetadataAndNeverExposeFiles() throws {
        let values = try JSONDecoder().decode([ModelVersion].self, from: Data(StudioFixtures.versions.utf8))
        XCTAssertEqual(modelVersionLabel(gpt: values[0].gpt, sovits: values[0].sovits, versions: values), "11 月训练 · v4")
        XCTAssertEqual(modelVersionLabel(gpt: "run-e15.ckpt", sovits: "voice_e8_s100.pth", versions: values), "GPT 第 15 轮 · SoVITS 第 8 轮")
        var weights = try JSONDecoder().decode(WeightList.self, from: Data(StudioFixtures.weights.utf8)).weights
        weights[0].epoch = 20; weights[1].epoch = 10
        XCTAssertEqual(modelVersionLabel(gpt: weights[0].name, sovits: weights[1].name, versions: [], weights: weights), "GPT · 11 月训练 · GPT · SoVITS · 11 月训练 · SoVITS")
        weights[0].display_name = nil; weights[1].display_name = nil
        let autumn = modelVersionLabel(gpt: weights[0].name, sovits: weights[1].name, versions: [], weights: weights)
        XCTAssertEqual(autumn, "GPT 2026-11-20 · 第 20 轮 · SoVITS 2026-11-20 · 第 10 轮")
        weights[0].created_at = "2026-07-20"; weights[1].created_at = "2026-07-20"
        XCTAssertNotEqual(autumn, modelVersionLabel(gpt: weights[0].name, sovits: weights[1].name, versions: [], weights: weights))
        weights[0].display_name = "11 月训练"
        weights[0].epoch = nil
        XCTAssertTrue(modelVersionLabel(gpt: weights[0].name, sovits: "unknown.pth", versions: [], weights: weights).contains("11 月训练"))
    }
    func testAutomaticModelNamesDistinguishSameDayAndFormatMetrics() throws {
        var entry = try JSONDecoder().decode(WeightList.self, from: Data(StudioFixtures.weights.utf8)).weights[0]
        entry.display_name = nil; entry.created_at = "2026-11-20T00:25:03+00:00"
        let first = entry.modelLabel
        entry.created_at = "2026-11-20T01:25:03.123+00:00"
        XCTAssertNotEqual(first, entry.modelLabel)
        entry.created_at = "2026-11-20T00:25:04+00:00"
        XCTAssertNotEqual(first, entry.modelLabel, "same-minute entries remain distinguishable")
        let second = entry.modelLabel
        entry.epoch = 15
        XCTAssertNotEqual(second, entry.modelLabel)
        XCTAssertTrue(entry.modelLabel.contains("第 15 轮"))
        XCTAssertFalse(first.contains("T00:"))
        XCTAssertEqual(displayScore(94.2), "94")
        XCTAssertEqual(scoreHelp(94.2), "评分：94.2")
        XCTAssertEqual(displaySeconds(5.80), "5.8")
    }

    @MainActor func testBlindRegenerateUnavailableVersionPreservesRecordAndRequiresReselection() async throws {
        let api = api { _, _ in (409, Data(#"{"code":"version_unavailable","detail":"missing bound weights"}"#.utf8)) }
        var jobs: [String] = []
        let manager = BlindStore(api: api, onJobCreated: { jobs.append($0) })
        manager.select("expired")
        manager.test = BlindTest(id: "expired", title: "既有盲听", created: "", character: "alice", eval_set: "mini", repeats: 1, ref_id: "r", status: "failed", job_id: "old", n_questions: 3, n_ready: 1, n_voted: 1, revealed: false, questions: [])
        do { try await manager.regenerate(); XCTFail("Expected version conflict") }
        catch let error as APIError {
            XCTAssertEqual(error.code, "version_unavailable")
            XCTAssertTrue(error.message.contains("重新选择版本"))
        }
        XCTAssertFalse(manager.busy)
        XCTAssertTrue(manager.regenerationNeedsVersion)
        XCTAssertEqual(manager.test?.job_id, "old")
        XCTAssertEqual(manager.test?.n_ready, 1)
        XCTAssertEqual(manager.test?.n_voted, 1)
        XCTAssertTrue(jobs.isEmpty)
        try await manager.regenerate()
        XCTAssertEqual(ComputeProtocol.fixture.count, 1, "stale test cannot be resubmitted before choosing new versions")
        manager.select(nil)
        XCTAssertFalse(manager.regenerationNeedsVersion)
    }
    @MainActor func testBlindRegenerateKeepsOtherFailuresUnchanged() async throws {
        let api = api { _, _ in (409, Data(#"{"code":"compute_unavailable","detail":"设备暂不可用"}"#.utf8)) }
        let manager = BlindStore(api: api)
        manager.select("existing")
        do { try await manager.regenerate(); XCTFail("Expected compute failure") }
        catch let error as APIError {
            XCTAssertEqual(error.code, "compute_unavailable")
            XCTAssertEqual(error.message, "设备暂不可用")
        }
        XCTAssertFalse(manager.regenerationNeedsVersion)
        XCTAssertFalse(manager.busy)
    }

}

