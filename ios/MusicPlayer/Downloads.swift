import Combine
import SwiftUI

/// Скачивание для игры без интернета: по одной песне, с условием «только по Wi-Fi».
/// iOS усыпляет свёрнутое приложение, поэтому качается, пока оно открыто или играет музыку;
/// очередь переживает и закрытие, и пропажу сети.
@MainActor
final class Downloads: ObservableObject {
    /// Отдельно от очереди: меняется часто, а смотрит на неё одна строка на экране «Скачанное».
    @MainActor final class Progress: ObservableObject { @Published fileprivate(set) var part = 0.0 }

    private enum Outcome { case done, broken, later }

    @Published private(set) var done: Set<String> = []   // Track.key
    @Published private(set) var queue: [Track] = []
    @Published private(set) var error = ""
    @Published private(set) var wifiOnly = true
    @Published private(set) var stalled = false          // сеть вроде есть, а не качается: попробуем через минуту
    let progress = Progress()

    /// Почему очередь стоит; пусто — качается.
    var obstacle: String {
        let net = Internet.shared
        if !net.online { return "Ждёт интернет" }
        if wifiOnly && net.metered { return "Ждёт Wi-Fi — или выключи «Только по Wi-Fi»" }
        return stalled ? "Связь плохая — попробую ещё раз через минуту" : ""
    }

    private var blocked: Bool { !Internet.shared.online || wifiOnly && Internet.shared.metered }
    private var worker: Task<Void, Never>?
    private var loaded = false
    private var dropped = false      // очередь отменили, пока качалась первая песня
    private var watching: AnyCancellable?

    func load() async {
        done = Set((try? await Core.downloadedKeys()) ?? [])
        wifiOnly = await Core.setting("download_wifi_only", as: Bool.self) ?? true
        queue = (await Core.setting("download_queue", as: [Track].self) ?? []) + queue
        loaded = true
        let net = Internet.shared
        watching = net.$online.combineLatest(net.$metered).receive(on: DispatchQueue.main).sink { [weak self] _ in
            self?.objectWillChange.send()   // «Ждёт Wi-Fi» на экране
            self?.work()
        }
    }

    func isQueued(_ track: Track) -> Bool { queue.contains(track) }

    /// В очередь; скачанные и уже стоящие в ней пропускаются. Ответ — что сказать человеку.
    func add(_ tracks: [Track]) -> String {
        var known = done.union(queue.map(\.key))
        let fresh = tracks.filter { known.insert($0.key).inserted }
        guard !fresh.isEmpty else { return "Уже в очереди" }
        queue += fresh
        error = ""
        saveQueue()
        work()
        return !Internet.shared.online ? "Скачается, когда появится интернет"
            : blocked ? "Скачается, когда будет Wi-Fi" : "Скачиваю. Ход — во вкладке «Скачанное»"
    }

    func setWifiOnly(_ on: Bool) {
        wifiOnly = on
        Task { await Core.setSetting("download_wifi_only", value: on) }
        work()
    }

    /// Отменить всё, что ещё не началось; начатая песня докачается.
    func cancelAll() {
        dropped = worker != nil
        queue = worker == nil ? [] : Array(queue.prefix(1))
        saveQueue()
    }

    func delete(_ track: Track) async throws {
        try await Core.deleteDownload(track)
        done.remove(track.key)
    }

    func deleteAll() async throws {
        try await Core.deleteAllDownloads()
        done = []
    }

    private func saveQueue() {
        let queue = queue
        Task { await Core.setSetting("download_queue", value: queue) }
    }

    /// Качать дальше: появилась сеть, добавили песни, вернулись в приложение.
    func work() {
        guard loaded, worker == nil else { return }
        stalled = false
        worker = Task {
            var failures = 0
            while let track = queue.first, !blocked, failures < 3 {
                let outcome = await download(track)
                if case .later = outcome, !dropped {   // связь пропала — песня остаётся первой в очереди
                    failures += 1
                    try? await Task.sleep(for: .seconds(3))
                    continue
                }
                (failures, dropped) = (0, false)
                queue.removeAll { $0 == track }
                saveQueue()
            }
            worker = nil
            guard !queue.isEmpty, !blocked else { return }
            stalled = true
            try? await Task.sleep(for: .seconds(60))
            if stalled { work() }
        }
    }

    private func download(_ track: Track) async -> Outcome {
        progress.part = 0
        let watcher = Task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(500))
                if let part = try? await Core.downloadProgress(track), !Task.isCancelled { progress.part = part }
            }
        }
        defer { watcher.cancel() }
        for attempt in 1...2 {
            let time = BackgroundTime()   // свернули — начатую успеем докачать
            defer { time.end() }
            do {
                try await Core.download(track)
                done.insert(track.key)
                Task { await Covers.keep(track.thumbnail) }   // чтобы и без сети была с обложкой
                return .done
            } catch {
                // Нас усыпили посреди загрузки или пропала сеть — песня ни при чём.
                if time.expired || blocked { return .later }
                if await !Internet.shared.works() { return .later }
                if attempt == 2 { self.error = "«\(track.title)» не скачалась: \(error.localizedDescription)" }
            }
        }
        return .broken
    }
}

struct DownloadsScreen: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player
    @EnvironmentObject private var downloads: Downloads
    @State private var list = DownloadList(tracks: [], size: 0)
    @State private var deleting = false

    var body: some View {
        let tracks = list.tracks
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                ScreenTitle("Скачанное")
                Text("\(tracks.count) \(tracksWord(tracks.count)) • \(sizeText(list.size)) • играют без интернета")
                    .textSize(14).foregroundStyle(Palette.text2).padding(.horizontal, 16).padding(.top, 4)
                Toggle(isOn: Binding { downloads.wifiOnly } set: { downloads.setWifiOnly($0) }) {
                    Text("Только по Wi-Fi").textSize(15).foregroundStyle(Palette.text)
                    Text("Не тратить мобильный интернет на скачивание").textSize(12).foregroundStyle(Palette.text3)
                }.tint(Palette.accent).padding(16)
                if !downloads.error.isEmpty {
                    Text(downloads.error).textSize(13).foregroundStyle(Palette.like).padding(.horizontal, 16).padding(.bottom, 12)
                }
                if !downloads.queue.isEmpty { queue }
                if !tracks.isEmpty {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            PillButton(title: "Слушать", icon: "play.fill") { player.play(tracks, at: 0) }
                            PillButton(title: "Вперемешку", icon: "shuffle", primary: false) { player.play(tracks.shuffled(), at: 0) }
                            PillButton(title: "Удалить всё", icon: "trash", primary: false) { deleting = true }
                        }
                    }.contentMargins(.horizontal, 16, for: .scrollContent).padding(.bottom, 8)
                } else if downloads.queue.isEmpty {
                    EmptyState(icon: "arrow.down.circle", title: "Скачанного пока нет",
                               text: "Долгое нажатие на песню → «Скачать», или «Скачать» на странице плейлиста")
                }
                ForEach(listed(tracks)) { row in TrackRow(track: row.value) { player.play(tracks, at: row.index) } }
            }
        }
        .task(id: downloads.done) { if let new = try? await Core.downloads() { list = new } }
        .alert("Удалить всё скачанное?", isPresented: $deleting) {
            Button("Удалить", role: .destructive) {
                Task { do { try await downloads.deleteAll(); app.say("Удалено") } catch { app.say(error.localizedDescription) } }
            }
            Button("Отмена", role: .cancel) {}
        } message: {
            Text("\(tracks.count) \(tracksWord(tracks.count)) (\(sizeText(list.size))) удалятся с телефона. В плейлистах они останутся и будут играть из интернета.")
        }
    }

    @ViewBuilder private var queue: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text("В очереди: \(downloads.queue.count)").textSize(17, .semibold).foregroundStyle(Palette.text)
                Text(downloads.obstacle.isEmpty ? "Качается, пока плеер открыт или играет" : downloads.obstacle)
                    .textSize(12).foregroundStyle(Palette.text3)
            }
            Spacer()
            Button("Отменить") { downloads.cancelAll() }.foregroundStyle(Palette.text2)
        }.padding(.horizontal, 16)
        ForEach(listed(Array(downloads.queue.prefix(30)), "очередь")) { row in
            HStack(spacing: 12) {
                Cover(address: row.value.thumbnail, size: 40)
                Text(row.value.title).textSize(14).foregroundStyle(Palette.text2).lineLimit(1)
                Spacer()
                if row.index == 0 { Percent(progress: downloads.progress) }
            }.padding(.horizontal, 16).padding(.vertical, 6)
        }
        Color.clear.frame(height: 12)
    }

    private struct Percent: View {
        @ObservedObject var progress: Downloads.Progress
        var body: some View {
            if progress.part > 0 { Text("\(Int(progress.part * 100))%").textSize(13).foregroundStyle(Palette.text2) }
        }
    }
}

/// «Скачать» для списка песен.
struct DownloadAllButton: View {
    let tracks: [Track]
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var downloads: Downloads

    var body: some View {
        let ready = tracks.allSatisfy { downloads.done.contains($0.key) }
        PillButton(title: ready ? "Скачано" : "Скачать", icon: ready ? "checkmark" : "arrow.down", primary: false) {
            if !ready { app.say(downloads.add(tracks)) }
        }
    }
}

func sizeText(_ bytes: Int) -> String {
    let megabytes = Double(bytes) / 1_048_576
    if megabytes >= 1024 { return String(format: "%.1f ГБ", megabytes / 1024).replacingOccurrences(of: ".", with: ",") }
    if megabytes >= 10 || bytes == 0 { return "\(Int(megabytes.rounded())) МБ" }
    return String(format: "%.1f МБ", max(0.1, megabytes)).replacingOccurrences(of: ".", with: ",")
}
