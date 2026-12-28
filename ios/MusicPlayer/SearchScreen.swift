import SwiftUI

/// Где ищем. В Spotify не ищем: песни играют не оттуда, оттуда только плейлисты и главная.
let searchPlatforms = [Chip(id: "ytmusic", title: "YouTube Music"), Chip(id: "soundcloud", title: "SoundCloud")]

/// Состояние поиска живёт выше экрана: ушёл на другую вкладку и вернулся — результаты на месте.
@MainActor
final class SearchModel: ObservableObject {
    @Published var query = ""
    @Published private(set) var source = "ytmusic"
    @Published private(set) var kind = ""                 // фильтр: "" — всё вместе
    @Published private(set) var kinds: [Chip] = []
    @Published private(set) var tracks: [Track] = []
    @Published private(set) var items: [BrowseItem] = []  // найденное с фильтром «Плейлисты», «Альбомы»…
    @Published private(set) var cards: [BrowseItem] = []  // исполнители и альбомы над песнями
    @Published private(set) var busy = false
    @Published private(set) var searched = false
    @Published private(set) var error = ""
    @Published private(set) var foundSource = "ytmusic"   // чьё найденное на экране: кнопку площадки могли уже переключить
    private var asked = ""                                // последний запрос: поле могли очистить
    private var request = 0                               // ответы на прежний поиск не нужны

    func pick(source: String) {
        guard source != self.source else { return }
        self.source = source
        if searched || busy { Task { await search() } }
    }

    func pick(kind: String) {
        guard kind != self.kind else { return }
        self.kind = kind
        Task { await search() }
    }

    func search() async {
        let typed = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let text = typed.isEmpty ? asked : typed
        guard !text.isEmpty else { return }
        (asked, foundSource) = (text, source)
        request += 1
        let (mine, source) = (request, self.source)
        (busy, error, tracks, items, cards) = (true, "", [], [], [])
        let kinds = ((try? await Core.searchKinds(source)) ?? []).filter { $0.count == 2 }.map { Chip(id: $0[0], title: $0[1]) }
        guard mine == request else { return }
        self.kinds = [Chip(id: "", title: "Все")] + kinds
        if !kinds.contains(where: { $0.id == kind }) { kind = "" }  // видео в SoundCloud, например, нет
        if kind.isEmpty {  // карточки — отдельным запросом: песни их не ждут
            Task {
                let found = (try? await Core.searchCards(source, text)) ?? []
                if mine == request { cards = found }
            }
        }
        do {
            let found = try await kind.isEmpty ? Found(tracks: Core.search(source, text)) : Core.search(source, text, kind: kind)
            guard mine == request else { return }
            (tracks, items) = (found.tracks, found.items)
        } catch {
            guard mine == request else { return }
            self.error = error.localizedDescription
        }
        (busy, searched) = (false, true)
    }
}

struct SearchScreen: View {
    @ObservedObject var model: SearchModel
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player
    @FocusState private var typing: Bool

    var body: some View {
        VStack(spacing: 12) {
            ScreenTitle("Поиск")
            HStack {
                Image(systemName: "magnifyingglass").foregroundStyle(Palette.text2)
                TextField("Песня, исполнитель или ссылка", text: $model.query)
                    .submitLabel(.search).autocorrectionDisabled().focused($typing)
                    .onSubmit { if model.query.hasPrefix("http") { openLink() } else { search() } }
                if !model.query.isEmpty {
                    Button { model.query = ""; typing = true } label: { Label("Очистить", systemImage: "xmark.circle.fill").labelStyle(.iconOnly) }
                        .foregroundStyle(Palette.text2)
                }
            }
            .padding(.horizontal, 14).padding(.vertical, 11).background(Palette.surface, in: Capsule()).padding(.horizontal, 16)
            ChipRow(chips: searchPlatforms, selected: model.source) { model.pick(source: $0) }
            if model.searched, model.kinds.count > 1 {
                ChipRow(chips: model.kinds, selected: model.kind) { model.pick(kind: $0) }
            }
            results
        }
    }

    @ViewBuilder private var results: some View {
        if model.busy {
            ProgressView().frame(maxHeight: .infinity)
        } else if !model.error.isEmpty {
            EmptyState(icon: "wifi.slash", title: "Не получилось", text: model.error) { Task { await model.search() } }
            Spacer()
        } else if !model.searched {
            EmptyState(icon: "magnifyingglass", title: "Что послушаем?", text: "Ищи в YouTube Music и SoundCloud")
            Spacer()
        } else if model.tracks.isEmpty && model.items.isEmpty {
            EmptyState(icon: "magnifyingglass", title: "Ничего не нашлось", text: "Попробуй написать иначе")
            Spacer()
        } else {
            ScrollView {
                LazyVStack(spacing: 0) {
                    if !model.cards.isEmpty { CardRow(items: model.cards, open: open).padding(.bottom, 8) }
                    ForEach(listed(model.items, "карточки")) { row in BrowseRow(item: row.value) { open(row.value) } }
                    ForEach(listed(model.tracks, "песни")) { row in TrackRow(track: row.value) { player.play(model.tracks, at: row.index) } }
                }
            }
            .scrollDismissesKeyboard(.immediately)
        }
    }

    private func search() { Task { await model.search() } }

    /// Вместо запроса вставили ссылку: песню играем, плейлист или исполнителя открываем.
    private func openLink() {
        app.say("Открываю ссылку…")
        Task {
            do {
                let link = try await Core.openLink(model.query.trimmingCharacters(in: .whitespacesAndNewlines))
                if let track = link.track { player.play([track], at: 0) }
                else { app.open(Page(source: link.source, item: BrowseItem(kind: link.kind, id: link.id, title: link.title))) }
            } catch { app.say(error.localizedDescription) }
        }
    }

    private func open(_ item: BrowseItem) { app.open(Page(source: model.foundSource, item: item)) }
}
