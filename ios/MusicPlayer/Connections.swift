import SwiftUI

/// Подключённые аккаунты. Плейлисты догрузятся, даже если экран уже закрыли.
@MainActor
final class AccountsModel: ObservableObject {
    @Published private(set) var accounts: [Account] = []
    @Published private(set) var syncing: Set<String> = []
    @Published var message = ""
    @Published var site: LoginSite?      // открыт вход на сайте этой площадки
    @Published var switching = false     // узнаём или меняем аккаунт того же входа

    func load() async { if let all = try? await Core.accounts() { accounts = all } }

    /// Обновлять список, пока плейлисты где-то обновляются: начать это могли и не с этого экрана.
    func follow() async {
        await load()
        while !Task.isCancelled, accounts.contains(where: \.syncing) {
            try? await Task.sleep(for: .seconds(2))
            await load()
        }
    }

    /// После входа: что подключено и ещё ни разу не загружалось — загрузить.
    func connected(_ now: [Account], _ app: AppState) {
        accounts = now
        app.loginVersion += 1
        for account in now where account.connected && account.last_sync == nil {
            message = "\(account.title): подключено (\(account.account)), загружаю плейлисты…"
            sync(account, app)
        }
    }

    func sync(_ account: Account, _ app: AppState) {
        guard syncing.insert(account.source).inserted else { return }
        Task {
            do {
                let result = try await Core.sync(account.source)
                if result.busy == true {   // уже обновляется само — дождёмся конца
                    message = "\(account.title): уже обновляется…"
                    await follow()
                    message = ""
                } else {
                    let (new, failed) = (result.created ?? 0, result.failed ?? 0)
                    message = "\(account.title): плейлистов — \(result.playlists ?? 0)"
                        + (new > 0 ? ", новых \(new)" : "") + (failed > 0 ? ", не загрузилось \(failed)" : "")
                }
            } catch { message = "\(account.title): \(error.localizedDescription)" }
            syncing.remove(account.source)
            await load()
            await app.reloadLibrary()
        }
    }

    /// Любое действие со входом: сделать и показать новый список аккаунтов.
    func act(_ app: AppState, _ begin: String, _ work: @escaping () async throws -> [Account]) {
        message = begin
        Task {
            defer { switching = false }
            do {
                let now = try await work()
                message = ""
                connected(now, app)
            } catch { message = error.localizedDescription }
            await app.reloadLibrary()
        }
    }
}

/// Подключения площадок: вход на их сайте прямо здесь или QR-кодом с ПК.
struct ConnectionsScreen: View {
    @ObservedObject var model: AccountsModel
    @EnvironmentObject private var app: AppState
    @State private var scanning = false
    @State private var leaving: Account?
    @State private var choosing: Account?
    @State private var choices: [AccountChoice] = []

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                ScreenTitle("Аккаунты")
                Text("Подключи аккаунты — их плейлисты появятся в библиотеке сами.").textSize(14).foregroundStyle(Palette.text2)
                    .padding(.horizontal, 16)
                if !model.message.isEmpty { Text(model.message).textSize(14).foregroundStyle(Palette.text).padding(.horizontal, 16) }
                ForEach(model.accounts) { account in Panel { card(account) } }
                Panel { EngineCard() }
            }.padding(.bottom, 16)
        }
        .task { await model.follow() }
        .fullScreenCover(item: $model.site) { site in WebLogin(site: site) { model.connected($0, app) }.preferredColorScheme(.dark) }
        .sheet(isPresented: $scanning) {
            QRScanner { code in model.act(app, "Проверяю вход…") { try await Core.importLogin(code) } }
        }
        .alert("Отключить \(leaving?.title ?? "")?", isPresented: Binding { leaving != nil } set: { if !$0 { leaving = nil } }, presenting: leaving) { account in
            Button("Отключить", role: .destructive) { model.act(app, "") { try await Core.logout(account.source) } }
            Button("Отмена", role: .cancel) {}
        } message: { account in
            Text("Вход (\(account.account)) удалится с телефона, плейлисты аккаунта уберутся из библиотеки. На ПК и на сайте ничего не изменится.")
        }
        .confirmationDialog("Чьи плейлисты показывать?", isPresented: Binding { choosing != nil } set: { if !$0 { choosing = nil } },
                            titleVisibility: .visible, presenting: choosing) { account in
            ForEach(choices) { choice in
                Button((choice.current ? "✓ " : "") + choice.label) {
                    guard !choice.current else { return }
                    model.switching = true
                    model.act(app, "Меняю аккаунт…") { try await Core.chooseAccount(account.source, choice.id) }
                }
            }
        }
    }

    @ViewBuilder private func card(_ account: Account) -> some View {
        Text(account.title).textSize(17, .semibold).foregroundStyle(Palette.text)
        if account.connected {
            Text((account.dead ? "Нужно войти заново: " : "Подключено: ") + account.account).textSize(14)
                .foregroundStyle(account.dead ? Palette.like : Palette.ok)
            if let time = account.last_sync {
                Text("Обновлено: " + Date(timeIntervalSince1970: time).formatted(.dateTime.day().month().hour().minute()))
                    .textSize(12).foregroundStyle(Palette.text2)
            }
            if !account.warning.isEmpty { Text(account.warning).textSize(12).foregroundStyle(Palette.like) }
        } else {
            Text("Не подключено").textSize(14).foregroundStyle(Palette.text2)
            Text(Self.hints[account.source] ?? "").textSize(12).foregroundStyle(Palette.text3)
        }
        HStack(spacing: 8) {
            if account.connected && !account.dead {
                let busy = account.syncing || model.syncing.contains(account.source)
                PillButton(title: busy ? "Обновляю…" : "Обновить", icon: "arrow.clockwise") { if !busy { model.sync(account, app) } }
            } else {
                PillButton(title: account.dead ? "Войти заново" : "Войти", icon: "link") { model.message = ""; model.site = LoginSite.of(account.source) }
                PillButton(title: "QR с ПК", icon: "qrcode.viewfinder", primary: false) { model.message = ""; scanning = true }
            }
        }.padding(.top, 8)
        if account.connected {
            HStack(spacing: 20) {
                if account.can_switch && !account.dead {
                    Button(model.switching ? "Подожди…" : "Сменить аккаунт") { loadChoices(account) }
                        .disabled(model.switching || account.syncing || model.syncing.contains(account.source))
                }
                Button("Отключить") { leaving = account }
            }.textSize(14).foregroundStyle(Palette.text2).padding(.top, 6)
        }
    }

    private func loadChoices(_ account: Account) {
        guard !model.switching else { return }
        model.switching = true
        model.message = "Смотрю, какие аккаунты есть в этом входе…"
        Task {
            do {
                choices = try await Core.accountChoices(account.source)
                model.message = choices.count > 1 ? "" : "В этом входе только один аккаунт"
                if choices.count > 1 { choosing = account }
            } catch { model.message = error.localizedDescription }
            model.switching = false
        }
    }

    private static let hints = [
        "ytmusic": "«Войти» — вход на странице Google. Если Google не пускает — «QR с ПК»: Music Player на ПК → Подключения → «QR для телефона».",
        "soundcloud": "«Войти» — вход на сайте SoundCloud. Если входишь через Google и он не пускает — «QR с ПК».",
        "spotify": "Плейлисты и любимые треки. Premium не нужен: песни играют из YouTube Music и SoundCloud. Входишь в Spotify через Google — надёжнее «QR с ПК».",
    ]
}

/// Карточка на экране подключений.
private struct Panel<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 4) { content }
            .frame(maxWidth: .infinity, alignment: .leading).padding(16)
            .background(Palette.card, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(Palette.border)).padding(.horizontal, 16)
    }
}

/// yt-dlp достаёт звук с площадок. YouTube часто меняет сайт — тогда помогает свежая версия.
private struct EngineCard: View {
    @State private var version = "…"
    @State private var status = ""
    @State private var busy = false

    var body: some View {
        Text("Движок звука").textSize(17, .semibold).foregroundStyle(Palette.text)
        Text("yt-dlp \(version)").textSize(14).foregroundStyle(Palette.text2)
            .task { if let now = try? await Core.engineVersion() { version = now } }
        Text("Если песни с YouTube перестали играть — обнови: YouTube часто меняет сайт.").textSize(12).foregroundStyle(Palette.text3)
        if !status.isEmpty { Text(status).textSize(13).foregroundStyle(Palette.text) }
        PillButton(title: busy ? "Проверяю…" : "Обновить движок", icon: "arrow.clockwise", primary: false, action: update).padding(.top, 8)
    }

    private func update() {
        guard !busy else { return }
        (busy, status) = (true, "")
        Task {
            do {
                let engine = try await Core.updateEngine()
                version = engine.version
                status = engine.updated == true ? "Обновлено до \(engine.version)" : "Уже самая свежая версия"
            } catch { status = "Не получилось: \(error.localizedDescription)" }
            busy = false
        }
    }
}
