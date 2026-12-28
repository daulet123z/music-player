import SwiftUI

/// Страница поверх вкладки.
enum Page: Hashable {
    case collection(source: String, item: BrowseItem)          // альбом или чужой плейлист
    case artist(source: String, id: String, name: String)
    case liked
    case playlist(Int)                                         // свой, из библиотеки

    init(source: String, item: BrowseItem) {
        self = item.kind == "artist" ? .artist(source: source, id: item.id, name: item.title) : .collection(source: source, item: item)
    }
}

/// Общее для всех экранов: где мы, библиотека и короткие сообщения.
@MainActor
final class AppState: ObservableObject {
    enum Tab: Hashable { case home, search, library, downloads, connections }

    @Published var tab = Tab.home
    @Published var paths: [Tab: [Page]] = [:]
    @Published var showPlayer = false
    @Published var playerPanel: FullPlayer.Panel?         // самопроверка просит показать очередь или текст
    @Published private(set) var likedTracks: [Track] = []
    @Published private(set) var liked: Set<String> = []   // их Track.key
    @Published private(set) var playlists: [Playlist] = []
    @Published private(set) var libraryVersion = 0        // выросла — открытые списки перечитываются
    @Published var loginVersion = 0                       // выросла — вошли или вышли: главная теперь другая
    @Published private(set) var toast = ""
    @Published var newPlaylistFor: Track?                 // спросить название и положить туда эту песню
    @Published var recordingFor: Track?                   // выбрать запись для этой песни Spotify

    /// Откуда брать текст песни; самопроверка подставляет свой.
    var loadLyrics: (Track) async throws -> Lyrics? = Core.lyrics

    private var toastNumber = 0

    func path(_ tab: Tab) -> Binding<[Page]> {
        Binding { self.paths[tab] ?? [] } set: { self.paths[tab] = $0 }
    }

    /// Открыть страницу на текущей вкладке; большой плеер при этом сворачивается.
    func open(_ page: Page) {
        showPlayer = false
        if paths[tab]?.last != page { paths[tab, default: []].append(page) }
    }

    func say(_ text: String) {
        toastNumber += 1
        let mine = toastNumber
        withAnimation { toast = text }
        Task {
            try? await Task.sleep(for: .seconds(3))
            if mine == toastNumber { withAnimation { toast = "" } }
        }
    }

    // MARK: - Библиотека

    func reloadLibrary() async {
        if let tracks = try? await Core.liked() { (likedTracks, liked) = (tracks, Set(tracks.map(\.key))) }
        if let all = try? await Core.playlists() {
            playlists = all
            // Плейлиста больше нет (удалили, вышли из аккаунта) — его страницу закрываем на любой вкладке.
            let ids = Set(all.map(\.id))
            for (tab, pages) in paths {
                let left = pages.filter { if case .playlist(let id) = $0 { return ids.contains(id) } else { return true } }
                if left.count != pages.count { paths[tab] = left }
            }
        }
        libraryVersion += 1
    }

    /// Поменять что-то в библиотеке: сделать, сказать об этом и перечитать.
    func change(_ done: String = "", _ work: @escaping () async throws -> Void) {
        Task {
            do {
                try await work()
                if !done.isEmpty { say(done) }
            } catch { say(error.localizedDescription) }
            await reloadLibrary()
        }
    }

    func toggleLike(_ track: Track) {
        let on = !liked.contains(track.key)
        if on { liked.insert(track.key) } else { liked.remove(track.key) }   // сердечко — сразу, база — следом
        change { try await Core.setLiked(track, on) }
    }

    /// Куда можно положить песню: в свои — всегда; в плейлист аккаунта — только той же площадки и не чужой.
    /// SoundCloud менять свои плейлисты даёт только у себя.
    func targets(for track: Track) -> [Playlist] {
        playlists.filter { $0.own || ($0.synced == track.source && $0.editable && track.source != "soundcloud") }
    }

    func add(_ track: Track, to playlist: Playlist) {
        change("Добавлено в «\(playlist.name)»") { try await Core.add(track, to: playlist.id) }
    }
}

/// Меню песни: долгое нажатие в списке или «⋯» в большом плеере.
struct TrackMenu: View {
    let track: Track
    var remove: (() -> Void)?     // песня открыта в плейлисте, из которого её можно убрать
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player
    @EnvironmentObject private var downloads: Downloads
    @Environment(\.openURL) private var openURL

    var body: some View {
        Button("Играть следующей", systemImage: "text.line.first.and.arrowtriangle.forward") {
            player.playNext(track)
            app.say("Будет следующей")
        }
        Button("Добавить в очередь", systemImage: "text.append") {
            player.addToQueue(track)
            app.say("Добавлено в очередь")
        }
        Menu("Добавить в плейлист", systemImage: "plus") {
            Button("Новый плейлист…", systemImage: "plus") { app.newPlaylistFor = track }
            ForEach(app.targets(for: track)) { playlist in
                Button(playlist.name) { app.add(track, to: playlist) }
            }
        }
        let liked = app.liked.contains(track.key)
        Button(liked ? "Убрать из понравившихся" : "Нравится", systemImage: liked ? "heart.slash" : "heart") { app.toggleLike(track) }
        if downloads.done.contains(track.key) {
            Button("Удалить скачанное", systemImage: "trash") {
                Task { do { try await downloads.delete(track); app.say("Удалено с телефона") } catch { app.say(error.localizedDescription) } }
            }
        } else if !downloads.isQueued(track) {
            Button("Скачать", systemImage: "arrow.down.circle") { app.say(downloads.add([track])) }
        }
        ForEach(Array(track.artistLinks.prefix(4).enumerated()), id: \.offset) { _, link in
            Button("Исполнитель: \(link.name)", systemImage: "person") {
                app.open(.artist(source: track.source, id: link.id, name: link.name))
            }
        }
        if track.source == "spotify" {
            Button("Выбрать другую запись", systemImage: "arrow.triangle.2.circlepath") { app.recordingFor = track }
        }
        if track.source == "soundcloud" {
            Button("Открыть в SoundCloud", systemImage: "arrow.up.forward.app") {
                Task {
                    do { if let url = URL(string: try await Core.page(of: track)) { openURL(url) } }
                    catch { app.say(error.localizedDescription) }
                }
            }
        }
        if let remove { Button("Убрать отсюда", systemImage: "minus.circle", role: .destructive, action: remove) }
    }
}

/// То, что появляется поверх экрана: сообщение внизу, «Новый плейлист», выбор записи. Большой плеер
/// закрывает собой вкладки, поэтому у него — своё такое же; показывает то, которое сверху.
struct Overlays: ViewModifier {
    let inPlayer: Bool
    @EnvironmentObject private var app: AppState
    @State private var name = ""

    func body(content: Content) -> some View {
        content
            .overlay(alignment: .bottom) {
                if !app.toast.isEmpty {
                    Text(app.toast).font(.subheadline).foregroundStyle(Palette.text).multilineTextAlignment(.center)
                        .padding(.horizontal, 18).padding(.vertical, 12).background(Palette.selected, in: RoundedRectangle(cornerRadius: 20))
                        .padding(.bottom, 150).padding(.horizontal, 24).transition(.opacity).allowsHitTesting(false)
                }
            }
            .alert("Новый плейлист", isPresented: shown(\.newPlaylistFor), presenting: app.newPlaylistFor) { track in
                TextField("Название", text: $name)
                Button("Создать") {
                    let title = name.trimmingCharacters(in: .whitespaces)
                    name = ""
                    guard !title.isEmpty else { return }
                    app.change("Добавлено в «\(title)»") { try await Core.add(track, to: Core.createPlaylist(title)) }
                }
                Button("Отмена", role: .cancel) { name = "" }
            }
            .sheet(isPresented: shown(\.recordingFor)) { if let track = app.recordingFor { RecordingSheet(track: track) } }
    }

    private func shown(_ what: ReferenceWritableKeyPath<AppState, Track?>) -> Binding<Bool> {
        Binding { app[keyPath: what] != nil && app.showPlayer == inPlayer } set: { if !$0 { app[keyPath: what] = nil } }
    }
}

/// «Выбрать другую запись»: песне Spotify плеер подбирает запись сам, но иногда ошибается.
struct RecordingSheet: View {
    let track: Track
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player
    @EnvironmentObject private var downloads: Downloads
    @State private var query = ""
    @State private var found: Recordings?
    @State private var error = ""
    @State private var request = 0     // ответ на прежний запрос не нужен

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Какой записью играть?").textSize(18, .bold).padding(.top, 20)
            Text("В Spotify: \(track.artist) — \(track.title)" + (track.duration.map { " • \(timeText($0))" } ?? ""))
                .textSize(13).foregroundStyle(Palette.text2)
            TextField("Поиск", text: $query).submitLabel(.search).autocorrectionDisabled()
                .padding(12).background(Palette.selected, in: Capsule()).onSubmit { Task { await search() } }
            if !error.isEmpty { Text(error).foregroundStyle(Palette.like) }
            else if let found {
                if found.tracks.isEmpty { Text("Ничего не нашлось. Попробуй написать иначе.").foregroundStyle(Palette.text2) }
                ScrollView {
                    LazyVStack(spacing: 0) { ForEach(listed(found.tracks)) { row($0.value, found.current) } }
                }
            } else { ProgressView().frame(maxWidth: .infinity) }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 16).foregroundStyle(Palette.text).presentationBackground(Palette.surface)
        .task {
            query = "\(track.artist) \(track.title)"
            await search()
        }
    }

    private func search() async {
        request += 1
        let mine = request
        (found, error) = (nil, "")
        do {
            let answer = try await Core.recordings(track, query)
            if mine == request { found = answer }
        } catch {
            if mine == request { self.error = error.localizedDescription }
        }
    }

    private func row(_ item: Track, _ current: String) -> some View {
        Button { choose(item) } label: {
            HStack(spacing: 12) {
                Cover(address: item.thumbnail, size: 48)
                VStack(alignment: .leading, spacing: 2) {
                    Text(item.title).textSize(15)
                    Text([item.artist, item.kind == "video" ? "видео" : "", item.source == "soundcloud" ? "SoundCloud" : ""]
                        .filter { !$0.isEmpty }.joined(separator: " • ")).textSize(13).foregroundStyle(Palette.text2)
                    if item.key == current { Text("сейчас играет эта").textSize(12).foregroundStyle(Palette.ok) }
                }.lineLimit(1)
                Spacer(minLength: 0)
                if let seconds = item.duration { Text(timeText(seconds)).textSize(13).foregroundStyle(Palette.text2) }
            }.padding(.vertical, 8).contentShape(Rectangle())
        }.buttonStyle(.plain)
    }

    private func choose(_ item: Track) {
        app.recordingFor = nil
        Task {
            do {
                try await Core.choose(item, for: track)
                if downloads.done.contains(track.key) { try await downloads.delete(track) }   // скачана была прежняя запись
                player.reload(track)
                app.say("Теперь играет так: \(item.artist) — \(item.title)")
            } catch { app.say(error.localizedDescription) }
        }
    }
}
