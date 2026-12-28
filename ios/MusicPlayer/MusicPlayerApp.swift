import SwiftUI

@main
struct MusicPlayerApp: App {
    var body: some Scene {
        WindowGroup { RootView() }
    }
}

/// Каркас: сначала запускается Python (секунды), потом — вкладки, мини-плеер и большой плеер поверх.
struct RootView: View {
    @StateObject private var app = AppState()
    @StateObject private var player = Player()
    @StateObject private var downloads = Downloads()
    @StateObject private var accounts = AccountsModel()
    @StateObject private var search = SearchModel()
    @StateObject private var home = HomeModel()
    @State private var python = ""      // версия; пусто — ещё не запустился
    @State private var error = ""

    var body: some View {
        Group {
            if !python.isEmpty { tabs }
            else if !error.isEmpty { EmptyState(icon: "exclamationmark.triangle", title: "Плеер не запустился", text: error) }
            else { Image(systemName: "music.note").font(.system(size: 64)).foregroundStyle(Palette.accent) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Palette.bg.ignoresSafeArea())
        .fullScreenCover(isPresented: $app.showPlayer) {
            FullPlayer().modifier(Overlays(inPlayer: true))
                .environmentObject(app).environmentObject(player).environmentObject(downloads).preferredColorScheme(.dark)
        }
        .environmentObject(app)
        .environmentObject(player)
        .environmentObject(downloads)
        .preferredColorScheme(.dark)
        .task { await start() }
    }

    private func start() async {
        do {
            let version = try await Core.start()
            await home.restore()
            python = version
        } catch { self.error = error.localizedDescription }
        if !python.isEmpty {
            await player.loadSettings()
            await app.reloadLibrary()
            await downloads.load()
            await player.restore()
        }
        if Probe.wanted {
            await Probe(app, player, downloads, search, home, accounts).run(python: python, error: error)
        } else if !python.isEmpty, let report = try? await Core.syncAll(maxAge: 30 * 60), !report.isEmpty {
            await app.reloadLibrary()   // плейлисты аккаунтов: при запуске, если давно не обновлялись
        }
    }

    private var tabs: some View {
        TabView(selection: $app.tab) {
            tab(.home, "Главная", "house.fill") { HomeScreen(model: home) }
            tab(.search, "Поиск", "magnifyingglass") { SearchScreen(model: search) }
            tab(.library, "Библиотека", "music.note.list") { LibraryScreen() }
            tab(.downloads, "Скачанное", "arrow.down.circle") { DownloadsScreen() }
            tab(.connections, "Подключения", "link") { ConnectionsScreen(model: accounts) }
        }
        .tint(Palette.text)
        .modifier(Overlays(inPlayer: false))
    }

    /// Вкладка со своей стопкой страниц; мини-плеер — над нижней панелью.
    private func tab<Content: View>(_ tab: AppState.Tab, _ title: String, _ icon: String,
                                    @ViewBuilder content: () -> Content) -> some View {
        NavigationStack(path: app.path(tab)) {
            content()
                .frame(maxWidth: .infinity, maxHeight: .infinity).background(Palette.bg.ignoresSafeArea())
                .toolbar(.hidden, for: .navigationBar)
                .navigationDestination(for: Page.self) { PageScreen(page: $0) }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { if player.track != nil { MiniPlayer() } }
        .tabItem { Label(title, systemImage: icon) }
        .tag(tab)
    }
}
