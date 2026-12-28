import SwiftUI

/// Страница поверх вкладки: альбом или плейлист, исполнитель.
enum Page: Hashable {
    case collection(source: String, item: BrowseItem)
    case artist(source: String, id: String, name: String)

    init(source: String, item: BrowseItem) {
        self = item.kind == "artist" ? .artist(source: source, id: item.id, name: item.title) : .collection(source: source, item: item)
    }
}

/// Общее для всех экранов: где мы, что понравилось и короткие сообщения.
@MainActor
final class AppState: ObservableObject {
    enum Tab: Hashable { case home, search }

    @Published var tab = Tab.home
    @Published var paths: [Tab: [Page]] = [:]
    @Published var showPlayer = false
    @Published var playerPanel: FullPlayer.Panel?         // самопроверка просит показать очередь или текст
    @Published private(set) var liked: Set<String> = []   // Track.key понравившихся
    @Published private(set) var toast = ""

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
            try? await Task.sleep(for: .seconds(2.5))
            if mine == toastNumber { withAnimation { toast = "" } }
        }
    }

    func loadLiked() async { liked = Set(((try? await Core.liked()) ?? []).map(\.key)) }

    func toggleLike(_ track: Track) {
        let on = !liked.contains(track.key)
        if on { liked.insert(track.key) } else { liked.remove(track.key) }
        Task {
            do { try await Core.setLiked(track, on) }
            catch { say(error.localizedDescription); await loadLiked() }
        }
    }
}

/// Меню песни: долгое нажатие в списке или «⋯» в большом плеере.
struct TrackMenu: View {
    let track: Track
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player

    var body: some View {
        Button("Играть следующей", systemImage: "text.line.first.and.arrowtriangle.forward") {
            player.playNext(track)
            app.say("Будет следующей")
        }
        Button("Добавить в очередь", systemImage: "text.append") {
            player.addToQueue(track)
            app.say("Добавлено в очередь")
        }
        let liked = app.liked.contains(track.key)
        Button(liked ? "Убрать из понравившихся" : "Нравится", systemImage: liked ? "heart.slash" : "heart") { app.toggleLike(track) }
        ForEach(Array(track.artistLinks.prefix(4).enumerated()), id: \.offset) { _, link in
            Button("Исполнитель: \(link.name)", systemImage: "person") {
                app.open(.artist(source: track.source, id: link.id, name: link.name))
            }
        }
    }
}

/// Короткое сообщение внизу экрана, как Toast на Android.
struct ToastView: ViewModifier {
    @EnvironmentObject private var app: AppState

    func body(content: Content) -> some View {
        content.overlay(alignment: .bottom) {
            if !app.toast.isEmpty {
                Text(app.toast).font(.subheadline).foregroundStyle(Palette.text)
                    .padding(.horizontal, 18).padding(.vertical, 12).background(Palette.selected, in: Capsule())
                    .padding(.bottom, 150).padding(.horizontal, 24).transition(.opacity).allowsHitTesting(false)
            }
        }
    }
}
