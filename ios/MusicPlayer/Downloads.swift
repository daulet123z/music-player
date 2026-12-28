import Network
import SwiftUI

/// Скачивание для игры без интернета: по одной песне, с условием «только по Wi-Fi».
/// iOS усыпляет свёрнутое приложение, поэтому качается, пока оно открыто или играет музыку;
/// очередь переживает и закрытие.
@MainActor
final class Downloads: ObservableObject {
    /// Отдельно от очереди: меняется часто, а смотрит на неё одна строка на экране «Скачанное».
    @MainActor final class Progress: ObservableObject { @Published fileprivate(set) var part = 0.0 }

    @Published private(set) var done: Set<String> = []   // Track.key
    @Published private(set) var queue: [Track] = []
    @Published private(set) var error = ""
    @Published private(set) var wifiOnly = true
    @Published private(set) var metered = false          // сейчас мобильный интернет
    let progress = Progress()

    var waiting: Bool { wifiOnly && metered && !queue.isEmpty }

    private var worker: Task<Void, Never>?
    private let network = NWPathMonitor()

    func load() async {
        done = Set((try? await Core.downloadedKeys()) ?? [])
        wifiOnly = await Core.setting("download_wifi_only", as: Bool.self) ?? true
        queue = await Core.setting("download_queue", as: [Track].self) ?? []
        network.pathUpdateHandler = { [weak self] path in
            Task { @MainActor in
                self?.metered = path.isExpensive
                self?.work()
            }
        }
        network.start(queue: .main)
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
        return waiting ? "Скачается, когда будет Wi-Fi" : "Скачиваю. Ход — во вкладке «Скачанное»"
    }

    func setWifiOnly(_ on: Bool) {
        wifiOnly = on
        Task { await Core.setSetting("download_wifi_only", value: on) }
        work()
    }

    /// Отменить всё, что ещё не началось; начатая песня докачается.
    func cancelAll() {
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

    private func work() {
        guard worker == nil else { return }
        worker = Task {
            while let track = queue.first, !waiting {
                await download(track)
                queue.removeAll { $0 == track }
                saveQueue()
            }
            worker = nil
        }
    }

    private func download(_ track: Track) async {
        let background = UIApplication.shared.beginBackgroundTask()   // свернули — начатую успеем докачать
        progress.part = 0
        let watcher = Task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(500))
                if let part = try? await Core.downloadProgress(track), !Task.isCancelled { progress.part = part }
            }
        }
        defer {
            watcher.cancel()
            UIApplication.shared.endBackgroundTask(background)
        }
        for attempt in 1...2 {   // приложение могли усыпить посреди загрузки — тогда связь рвётся
            do {
                try await Core.download(track)
                done.insert(track.key)
                return
            } catch {
                if attempt == 2 { self.error = "«\(track.title)» не скачалась: \(error.localizedDescription)" }
            }
        }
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
                    .font(.system(size: 14)).foregroundStyle(Palette.text2).padding(.horizontal, 16).padding(.top, 4)
                Toggle(isOn: Binding { downloads.wifiOnly } set: { downloads.setWifiOnly($0) }) {
                    Text("Только по Wi-Fi").font(.system(size: 15)).foregroundStyle(Palette.text)
                    Text("Не тратить мобильный интернет на скачивание").font(.system(size: 12)).foregroundStyle(Palette.text3)
                }.tint(Palette.accent).padding(16)
                if !downloads.error.isEmpty {
                    Text(downloads.error).font(.system(size: 13)).foregroundStyle(Palette.like).padding(.horizontal, 16).padding(.bottom, 12)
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
                ForEach(Array(tracks.enumerated()), id: \.offset) { i, track in TrackRow(track: track) { player.play(tracks, at: i) } }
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
                Text("В очереди: \(downloads.queue.count)").font(.system(size: 17, weight: .semibold)).foregroundStyle(Palette.text)
                Text(downloads.waiting ? "Ждёт Wi-Fi — или выключи «Только по Wi-Fi»" : "Качается, пока плеер открыт или играет")
                    .font(.system(size: 12)).foregroundStyle(Palette.text3)
            }
            Spacer()
            Button("Отменить") { downloads.cancelAll() }.foregroundStyle(Palette.text2)
        }.padding(.horizontal, 16)
        ForEach(Array(downloads.queue.prefix(30).enumerated()), id: \.offset) { i, track in
            HStack(spacing: 12) {
                Cover(address: track.thumbnail, size: 40)
                Text(track.title).font(.system(size: 14)).foregroundStyle(Palette.text2).lineLimit(1)
                Spacer()
                if i == 0 { Percent(progress: downloads.progress) }
            }.padding(.horizontal, 16).padding(.vertical, 6)
        }
        Color.clear.frame(height: 12)
    }

    private struct Percent: View {
        @ObservedObject var progress: Downloads.Progress
        var body: some View {
            if progress.part > 0 { Text("\(Int(progress.part * 100))%").font(.system(size: 13)).foregroundStyle(Palette.text2) }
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
    return megabytes >= 1 || bytes == 0 ? "\(Int(megabytes)) МБ" : "\(bytes / 1024) КБ"
}
