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
    @State private var lastSync = Date.distantPast   // когда последний раз пробовали обновить плейлисты
    @State private var wasAway = false
    @State private var leaves = 0      // сколько раз уходили в фон
    @Environment(\.scenePhase) private var phase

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
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)   // крупнее строки уже не помещаются
        .task { await start() }
        .onChange(of: phase) { _, now in
            // Шторка и Пункт управления — тоже «неактивно», а нас интересует настоящий уход в фон.
            if now == .background { (wasAway, leaves) = (true, leaves + 1) }
            guard now == .active, wasAway else { return }
            wasAway = false
            Task { await returned() }
        }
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
        } else if !python.isEmpty {
            await syncAccounts()
        }
    }

    /// Приложение живёт в памяти днями, поэтому свежее подгружаем не только при запуске, но и при возврате.
    private func returned() async {
        guard !python.isEmpty, !Probe.wanted else { return }
        downloads.work()
        if app.tab == .home { await home.appeared(app.loginVersion) }
        await syncAccounts()
    }

    /// Плейлисты аккаунтов, если давно не обновлялись. Не чаще раза в полчаса, даже если не вышло:
    /// с недействительным входом каждая попытка зря открывала бы сайт Spotify.
    private func syncAccounts() async {
        guard Date().timeIntervalSince(lastSync) > 30 * 60, await Internet.shared.works() else { return }
        lastSync = Date()
        let began = leaves
        guard let report = try? await Core.syncAll(maxAge: 30 * 60), !report.isEmpty else { return }
        await app.reloadLibrary()
        await accounts.load()
        // Свернули посреди обновления, и оно оборвалось, — вход ни при чём, пробуем ещё раз без ожидания.
        if leaves != began, report.values.contains(where: { $0.error != nil }) {
            lastSync = .distantPast
            if !wasAway { await syncAccounts() }
        }
    }

    private var tabs: some View {
        TabView(selection: $app.tab) {
            tab(.home, "Главная", "house.fill") { HomeScreen(model: home) }
            tab(.search, "Поиск", "magnifyingglass") { SearchScreen(model: search) }
            tab(.library, "Библиотека", "music.note.list") { LibraryScreen() }
            tab(.downloads, "Скачанное", "arrow.down.circle") { DownloadsScreen() }
            tab(.connections, "Аккаунты", "person.crop.circle") { ConnectionsScreen(model: accounts) }
        }
        .tint(Palette.text)
        .modifier(Overlays(inPlayer: false))
    }

    /// Вкладка со своей стопкой страниц; мини-плеер — над нижней панелью, место под него — MiniPlayerRoom.
    private func tab<Content: View>(_ tab: AppState.Tab, _ title: String, _ icon: String,
                                    @ViewBuilder content: () -> Content) -> some View {
        NavigationStack(path: app.path(tab)) {
            content()
                .modifier(MiniPlayerRoom())
                .frame(maxWidth: .infinity, maxHeight: .infinity).background(Palette.bg.ignoresSafeArea())
                .toolbar(.hidden, for: .navigationBar)
                .navigationDestination(for: Page.self) { PageScreen(page: $0) }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { if player.track != nil { MiniPlayer() } }
        .tabItem { Label(title, systemImage: icon) }
        .tag(tab)
    }
}
