import SwiftUI

/// Главная площадки — те же ряды, что на её сайте.
@MainActor
final class HomeModel: ObservableObject {
    static let platforms = searchPlatforms + [Chip(id: "spotify", title: "Spotify")]
    @Published private(set) var source = "ytmusic"
    @Published private(set) var page: HomePage?
    @Published private(set) var chips: [Chip] = []
    @Published private(set) var chip = ""        // нажатая кнопка настроения
    @Published private(set) var busy = false
    @Published private(set) var error = ""
    private var request = 0
    private var loginVersion = 0

    func pick(source: String) {
        guard source != self.source else { return }
        (self.source, page, chips, chip) = (source, nil, [], "")
        Task {
            await Core.setSetting("home_source", value: source)
            await load()
        }
    }

    /// При запуске — та площадка, что была открыта в прошлый раз.
    func restore() async {
        if let last = await Core.setting("home_source", as: String.self), Self.platforms.contains(where: { $0.id == last }) { source = last }
    }

    /// Нажать ещё раз — вернуть всю главную.
    func pick(chip: String) {
        self.chip = chip == self.chip ? "" : chip
        Task { await load() }
    }

    /// Экран открылся или сменился вход.
    func appeared(_ login: Int) async {
        if login != loginVersion {
            (loginVersion, page, chips, chip) = (login, nil, [], "")
        } else if !chip.isEmpty || busy { return }   // выбрано настроение — его не перебиваем
        await load()   // в сеть пойдёт, только если сохранённой больше получаса
    }

    /// Сразу показать прошлую, а если она старая — подгрузить свежую.
    func load(force: Bool = false) async {
        request += 1
        let (mine, source, chip) = (request, self.source, self.chip)
        (busy, error) = (true, "")
        let saved = chip.isEmpty ? (try? await Core.homeSaved(source)) : nil
        guard mine == request else { return }
        if let saved { show(saved) } else if page?.source != source || !chip.isEmpty { page = nil }
        if let saved, saved.fresh, !force { busy = false; return }
        do {
            let fresh = try await Core.home(source, chip: chip)
            guard mine == request else { return }
            show(fresh)
        } catch {
            guard mine == request else { return }
            self.error = error.localizedDescription
        }
        busy = false
    }

    private func show(_ new: HomePage) {
        if chip.isEmpty { chips = new.chips.filter { $0.count == 2 }.map { Chip(id: $0[1], title: $0[0]) } }
        page = new
    }
}

struct HomeScreen: View {
    @ObservedObject var model: HomeModel
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player

    var body: some View {
        VStack(spacing: 12) {
            HStack(spacing: 0) {
                ChipRow(chips: HomeModel.platforms, selected: model.source) { model.pick(source: $0) }
                Group {
                    if model.busy && model.page != nil { ProgressView() }
                    else { Button { Task { await model.load(force: true) } } label: { Label("Обновить", systemImage: "arrow.clockwise").labelStyle(.iconOnly) } }
                }.foregroundStyle(Palette.text2).frame(width: 52)
            }.padding(.top, 8)
            if !model.chips.isEmpty { ChipRow(chips: model.chips, selected: model.chip) { model.pick(chip: $0) } }
            if let page = model.page {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        if !page.personal { note(page) }
                        if !model.error.isEmpty {
                            Text("Не удалось обновить: \(model.error)").textSize(13).foregroundStyle(Palette.text2).padding(.horizontal, 16)
                        }
                        ForEach(Array(page.rows.enumerated()), id: \.offset) { _, row in
                            Text(row.title).textSize(20, .bold).foregroundStyle(Palette.text).padding(.horizontal, 16)
                            CardRow(items: row.items, open: open).padding(.bottom, 8)
                        }
                    }
                }
                .refreshable { await model.load(force: true) }
            } else if !model.error.isEmpty {
                EmptyState(icon: "wifi.slash", title: "Не получилось загрузить", text: model.error) { Task { await model.load() } }
                Spacer()
            } else {
                ProgressView().frame(maxHeight: .infinity)
            }
        }
        .task(id: app.loginVersion) { await model.appeared(app.loginVersion) }
    }

    /// Без входа главная общая, с недействительным — тоже: говорим об этом и ведём в «Подключения».
    private func note(_ page: HomePage) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(page.connected ? "\(sourceTitle(page.source)) больше не принимает сохранённый вход, поэтому главная общая. Войди заново — появятся твои подборки."
                 : "Это общая главная. Войди в \(sourceTitle(page.source)) — появятся твои подборки.").textSize(14).foregroundStyle(Palette.text)
            PillButton(title: page.connected ? "Войти заново" : "Войти", icon: "link") { app.tab = .connections }
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding(14)
        .background(Palette.surface, in: RoundedRectangle(cornerRadius: 12)).padding(.horizontal, 16).padding(.bottom, 6)
    }

    private func open(_ item: BrowseItem) {
        // Песня играет сразу; дальше похожие подберёт автоплей.
        if let track = item.track { player.play([track], at: 0) } else { app.open(Page(source: model.source, item: item)) }
    }
}
