import SwiftUI

/// Главная площадки — те же ряды, что на её сайте.
@MainActor
final class HomeModel: ObservableObject {
    @Published private(set) var source = platforms[0].id
    @Published private(set) var page: HomePage?
    @Published private(set) var chips: [Chip] = []
    @Published private(set) var chip = ""        // нажатая кнопка настроения
    @Published private(set) var busy = false
    @Published private(set) var error = ""
    private var request = 0

    func pick(source: String) {
        guard source != self.source else { return }
        (self.source, page, chips, chip) = (source, nil, [], "")
        Task { await load() }
    }

    /// Нажать ещё раз — вернуть всю главную.
    func pick(chip: String) {
        self.chip = chip == self.chip ? "" : chip
        Task { await load() }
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
                ChipRow(chips: platforms, selected: model.source) { model.pick(source: $0) }
                Group {
                    if model.busy && model.page != nil { ProgressView() }
                    else { Button { Task { await model.load(force: true) } } label: { Image(systemName: "arrow.clockwise") } }
                }.foregroundStyle(Palette.text2).frame(width: 52)
            }.padding(.top, 8)
            if !model.chips.isEmpty { ChipRow(chips: model.chips, selected: model.chip) { model.pick(chip: $0) } }
            if let page = model.page {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        ForEach(Array(page.rows.enumerated()), id: \.offset) { _, row in
                            Text(row.title).font(.system(size: 20, weight: .bold)).foregroundStyle(Palette.text).padding(.horizontal, 16)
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
        .task { if model.page == nil { await model.load() } }
    }

    private func open(_ item: BrowseItem) {
        // Песня играет сразу; дальше похожие подберёт автоплей.
        if let track = item.track { player.play([track], at: 0) } else { app.open(Page(source: model.source, item: item)) }
    }
}
