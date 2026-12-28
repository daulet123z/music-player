import SwiftUI

/// Загрузка страницы: крутилка, ошибка с «Ещё раз» или содержимое.
struct Loaded<Value, Content: View>: View {
    let load: () async throws -> Value
    @ViewBuilder let content: (Value) -> Content
    @State private var value: Value?
    @State private var error = ""
    @State private var attempt = 0

    var body: some View {
        Group {
            if let value { content(value) }
            else if !error.isEmpty { EmptyState(icon: "wifi.slash", title: "Не получилось", text: error) { error = ""; attempt += 1 } }
            else { ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity) }
        }
        .task(id: attempt) {
            guard value == nil else { return }
            do { value = try await load() } catch { self.error = error.localizedDescription }
        }
    }
}

struct PageScreen: View {
    let page: Page

    var body: some View {
        Group {
            switch page {
            case .collection(let source, let item):
                Loaded { try await Core.playlist(source, item.id) } content: { CollectionView(item: item, playlist: $0) }
            case .artist(let source, let id, let name):
                Loaded { try await Core.artist(source, id, name) } content: { ArtistView(page: $0) }
            case .liked: PlaylistView(id: nil)
            case .playlist(let id): PlaylistView(id: id)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Palette.bg.ignoresSafeArea())
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// Альбом или чужой плейлист.
struct CollectionView: View {
    let item: BrowseItem
    let playlist: RemotePlaylist
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player
    @State private var saved = false
    @State private var saving = false

    var body: some View {
        let tracks = playlist.tracks
        ScrollView {
            LazyVStack(spacing: 0) {
                VStack(spacing: 8) {
                    // Открыли по ссылке — обложки у карточки нет, берём у первой песни.
                    Cover(address: item.thumbnail.isEmpty ? tracks.first { !$0.thumbnail.isEmpty }?.thumbnail ?? "" : item.thumbnail,
                          size: 200, corner: 8)
                    Text(playlist.title.isEmpty ? item.title : playlist.title).font(.system(size: 22, weight: .bold)).foregroundStyle(Palette.text)
                    // В подписи карточки часто уже есть счёт — второй раз не пишем.
                    Text([item.subtitle, item.subtitle.contains("трек") ? "" : "\(tracks.count) \(tracksWord(tracks.count))"]
                        .filter { !$0.isEmpty }.joined(separator: " • ")).font(.system(size: 14)).foregroundStyle(Palette.text2)
                    HStack(spacing: 10) {
                        PillButton(title: "Слушать", icon: "play.fill") { player.play(tracks, at: 0) }
                        PillButton(title: "Вперемешку", icon: "shuffle", primary: false) { player.play(tracks.shuffled(), at: 0) }
                    }.padding(.top, 6)
                    HStack(spacing: 10) {
                        PillButton(title: saved ? "В библиотеке" : "В библиотеку", icon: saved ? "checkmark" : "plus", primary: false, action: save)
                        DownloadAllButton(tracks: tracks)
                    }
                }
                .multilineTextAlignment(.center).padding(16)
                ForEach(Array(tracks.enumerated()), id: \.offset) { i, track in TrackRow(track: track) { player.play(tracks, at: i) } }
            }
        }
        .onAppear { if playlist.saved { saved = true } }
    }

    private func save() {
        guard !saving else { return }
        if saved { app.say("Уже в библиотеке"); return }
        saving = true
        Task {
            do {
                try await Core.addToLibrary(playlist)
                saved = true
                app.say("Добавлено в библиотеку")
            } catch { app.say(error.localizedDescription) }
            saving = false
            await app.reloadLibrary()
        }
    }
}

struct ArtistView: View {
    let page: ArtistPage
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player
    @State private var radioBusy = false

    var body: some View {
        ScrollView {
            // Не «ленивый»: строк немного, а у ленивого при рывке в конец страница оставалась пустой.
            VStack(alignment: .leading, spacing: 0) {
                VStack(spacing: 8) {
                    Cover(address: page.thumbnail, size: 160, corner: 80)
                    Text(page.name).font(.system(size: 24, weight: .bold)).foregroundStyle(Palette.text)
                    if !page.about.isEmpty { Text(page.about).font(.system(size: 14)).foregroundStyle(Palette.text2) }
                    PillButton(title: radioBusy ? "Подбираю…" : "Радио", icon: "dot.radiowaves.left.and.right", action: radio).padding(.top, 4)
                }
                .multilineTextAlignment(.center).frame(maxWidth: .infinity).padding(16)
                ForEach(Array(page.sections.enumerated()), id: \.offset) { _, section in
                    Text(section.title).font(.system(size: 18, weight: .bold)).foregroundStyle(Palette.text)
                        .padding(.horizontal, 16).padding(.top, 16).padding(.bottom, 8)
                    ForEach(Array(section.tracks.enumerated()), id: \.offset) { i, track in
                        TrackRow(track: track) { player.play(section.tracks, at: i) }
                    }
                    if !section.items.isEmpty { CardRow(items: section.items) { app.open(Page(source: page.source, item: $0)) } }
                }
            }
        }
    }

    private func radio() {
        guard !radioBusy else { return }
        radioBusy = true
        Task {
            do {
                let tracks = try await Core.artistRadio(page.source, page.id, page.name)
                if tracks.isEmpty { app.say("Радио не нашлось") } else { player.play(tracks, at: 0) }
            } catch { app.say(error.localizedDescription) }
            radioBusy = false
        }
    }
}
