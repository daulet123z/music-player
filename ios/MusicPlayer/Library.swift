import SwiftUI

/// Библиотека: понравившиеся, свои плейлисты и плейлисты площадок — у каждой свой заголовок.
struct LibraryScreen: View {
    @EnvironmentObject private var app: AppState
    @State private var creating = false
    @State private var importing = false
    @State private var text = ""
    @State private var syncing = false

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                ScreenTitle("Библиотека")
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        PillButton(title: "Новый", icon: "plus", primary: false) { text = ""; creating = true }
                        PillButton(title: "По ссылке", icon: "link", primary: false) { text = ""; importing = true }
                        PillButton(title: syncing ? "Обновляю…" : "Обновить", icon: "arrow.clockwise", primary: false, action: sync)
                    }
                }.contentMargins(.horizontal, 16, for: .scrollContent).padding(.vertical, 12)
                LibraryRow(icon: "heart.fill", title: "Понравившиеся",
                           subtitle: "\(app.likedTracks.count) \(tracksWord(app.likedTracks.count))") { app.open(.liked) }
                ForEach(groups, id: \.source) { group in
                    if !group.source.isEmpty { PlatformTitle(source: group.source, count: group.playlists.count) }
                    ForEach(group.playlists) { playlist in
                        LibraryRow(icon: "music.note.list", title: playlist.name,
                                   subtitle: "\(playlist.count) \(tracksWord(playlist.count)) • \(playlist.kindTitle)",
                                   cover: playlist.cover, pinned: playlist.pinned) { app.open(.playlist(playlist.id)) }
                            .contextMenu { PinButton(playlist: playlist) }
                    }
                }
                if app.playlists.isEmpty {
                    Text("Создай свой плейлист или подключи аккаунты — их плейлисты появятся здесь сами.")
                        .textSize(13).foregroundStyle(Palette.text3).padding(16)
                }
            }
        }
        .alert("Новый плейлист", isPresented: $creating) {
            TextField("Название", text: $text)
            Button("Создать") {
                let name = text.trimmingCharacters(in: .whitespaces)
                if !name.isEmpty { app.change { _ = try await Core.createPlaylist(name) } }
            }
            Button("Отмена", role: .cancel) {}
        }
        .alert("Плейлист по ссылке", isPresented: $importing) {
            TextField("https://…", text: $text).textInputAutocapitalization(.never).autocorrectionDisabled()
            Button("Добавить", action: importPlaylist)
            Button("Отмена", role: .cancel) {}
        } message: {
            Text("Ссылка на плейлист или альбом YouTube Music, SoundCloud или плейлист Spotify.")
        }
    }

    private struct Group { let source: String; let playlists: [Playlist] }

    /// Закреплённые и свои — сразу, дальше по площадкам. Добавленные самим — первыми у своей площадки, последний — выше всех.
    private var groups: [Group] {
        var order = [""]
        var all: [String: [Playlist]] = [:]
        for playlist in app.playlists {
            let source = playlist.pinned ? "" : playlist.source
            if !order.contains(source) { order.append(source) }
            all[source, default: []].append(playlist)
        }
        return order.map { source in
            let list = all[source] ?? []
            if source.isEmpty { return Group(source: source, playlists: list) }
            return Group(source: source, playlists: Array(list.filter(\.own).reversed()) + list.filter { !$0.own })
        }
    }

    private func sync() {
        guard !syncing else { return }
        syncing = true
        Task {
            do {
                let report = try await Core.syncAll()
                if report.isEmpty { app.say("Подключи аккаунты на вкладке «Аккаунты»") }
                else if let failed = report.first(where: { $0.value.error != nil || ($0.value.failed ?? 0) > 0 }) {
                    app.say("\(sourceTitle(failed.key)): "
                            + (failed.value.error ?? "не загрузилось плейлистов: \(failed.value.failed ?? 0)"))
                }
            } catch { app.say(error.localizedDescription) }
            await app.reloadLibrary()
            syncing = false
        }
    }

    private func importPlaylist() {
        let link = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !link.isEmpty else { return }
        app.say("Загружаю плейлист…")
        app.change {
            let done = try await Core.importPlaylist(link)
            app.say("\(done.created ? "Добавлен" : "Обновлён") «\(done.title)»: \(done.count) \(tracksWord(done.count))"
                    + (done.skipped > 0 ? " (недоступных пропущено: \(done.skipped))" : ""))
        }
    }
}

private struct PinButton: View {
    let playlist: Playlist
    @EnvironmentObject private var app: AppState

    var body: some View {
        Button(playlist.pinned ? "Открепить" : "Закрепить", systemImage: playlist.pinned ? "pin.slash" : "pin") {
            app.change { try await Core.setPinned(playlist.id, !playlist.pinned) }
        }
    }
}

/// Заголовок площадки: цветная метка, название и сколько плейлистов — как в меню на ПК.
private struct PlatformTitle: View {
    let source: String
    let count: Int

    var body: some View {
        HStack(spacing: 10) {
            RoundedRectangle(cornerRadius: 2).fill(Palette.source(source)).frame(width: 4, height: 20)
            Text(sourceTitle(source)).textSize(20, .bold).foregroundStyle(Palette.text)
            Spacer()
            Text("\(count)").textSize(14).foregroundStyle(Palette.text2)
        }.padding(.horizontal, 16).padding(.top, 20).padding(.bottom, 6)
    }
}

private struct LibraryRow: View {
    let icon: String
    let title: String
    let subtitle: String
    var cover = ""
    var pinned = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                if cover.isEmpty {
                    Image(systemName: icon).font(.system(size: 22)).foregroundStyle(Palette.text).frame(width: 56, height: 56)
                        .background(Palette.surface, in: RoundedRectangle(cornerRadius: 4))
                } else { Cover(address: cover, size: 56) }
                VStack(alignment: .leading, spacing: 3) {
                    Text(title).textSize(16).foregroundStyle(Palette.text)
                    Text(subtitle).textSize(13).foregroundStyle(Palette.text2)
                }.lineLimit(1)
                Spacer(minLength: 0)
                if pinned { Image(systemName: "pin.fill").font(.system(size: 13)).foregroundStyle(Palette.text2) }
            }.padding(.horizontal, 16).padding(.vertical, 8).contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
}

/// Плейлист из библиотеки; nil — «Понравившиеся».
struct PlaylistView: View {
    let id: Int?
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player
    @State private var tracks: [Track]?
    @State private var renaming = false
    @State private var deleting = false
    @State private var refreshing = false
    @State private var name = ""

    var body: some View {
        let playlist = app.playlists.first { $0.id == id }
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                if let tracks { header(playlist, tracks) }
                else { ProgressView().frame(maxWidth: .infinity).padding(.top, 120) }
                if tracks?.isEmpty == true {
                    Text(id == nil ? "Нажми ♡ в плеере — песня появится здесь." : "Пусто. Долгое нажатие на любую песню → «Добавить в плейлист».")
                        .textSize(13).foregroundStyle(Palette.text3).padding(16)
                }
                ForEach(listed(tracks ?? [])) { row in
                    TrackRow(track: row.value, remove: remover(playlist, row.index, row.value)) { player.play(tracks ?? [], at: row.index) }
                }
            }
        }
        .task(id: app.libraryVersion) {
            guard let id else { tracks = app.likedTracks; return }
            guard playlist != nil else { return }   // только что удалён: страница уже закрывается
            do { tracks = try await Core.playlistTracks(id) } catch { app.say(error.localizedDescription) }
        }
        .alert("Переименовать", isPresented: $renaming) {
            TextField("Название", text: $name)
            Button("Сохранить") { if let id { app.change { [name] in try await Core.renamePlaylist(id, name) } } }
            Button("Отмена", role: .cancel) {}
        }
        .alert("Удалить «\(playlist?.name ?? "")»?", isPresented: $deleting) {
            Button("Удалить", role: .destructive) {
                if let id { app.change { try await Core.deletePlaylist(id) } }   // страница закроется сама
            }
            Button("Отмена", role: .cancel) {}
        } message: { Text("Плейлист удалится с телефона. Сами песни никуда не денутся.") }
    }

    private func header(_ playlist: Playlist?, _ tracks: [Track]) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(playlist?.name ?? (id == nil ? "Понравившиеся" : "")).textSize(24, .bold).foregroundStyle(Palette.text)
            Text(["\(tracks.count) \(tracksWord(tracks.count))", playlist?.kindTitle ?? ""].filter { !$0.isEmpty }.joined(separator: " • "))
                .textSize(14).foregroundStyle(Palette.text2)
            if let playlist, let synced = playlist.synced { Text(note(playlist, synced)).textSize(12).foregroundStyle(Palette.text3) }
            HStack(spacing: 8) {
                PillButton(title: "Слушать", icon: "play.fill") { player.play(tracks, at: 0) }
                PillButton(title: "Вперемешку", icon: "shuffle", primary: false) { player.play(tracks.shuffled(), at: 0) }
            }.padding(.top, 8)
            HStack(spacing: 8) {
                if !tracks.isEmpty { DownloadAllButton(tracks: tracks) }
                if let playlist { more(playlist) }
            }
        }.padding(16)
    }

    private func more(_ playlist: Playlist) -> some View {
        Menu {
            PinButton(playlist: playlist)
            if playlist.own {
                if playlist.remote {
                    Button(refreshing ? "Обновляю…" : "Обновить", systemImage: "arrow.clockwise") { refresh(playlist) }.disabled(refreshing)
                }
                Button("Переименовать", systemImage: "pencil") { name = playlist.name; renaming = true }
                Button("Удалить", systemImage: "trash", role: .destructive) { deleting = true }
            }
        } label: {
            Label("Ещё", systemImage: "ellipsis").textSize(14, .semibold).foregroundStyle(Palette.text)
                .padding(.horizontal, 18).padding(.vertical, 11).frame(minHeight: 40).background(Palette.surface, in: Capsule())
        }
    }

    private func note(_ playlist: Playlist, _ synced: String) -> String {
        if synced == "spotify" { return "Меняется в Spotify, сюда приходит сам. Песни играют из YouTube Music и SoundCloud." }
        if !playlist.editable { return "Чужой плейлист из \(sourceTitle(synced)): менять его может только автор." }
        return synced == "soundcloud" ? "Плейлист аккаунта: меняется в SoundCloud, сюда приходит сам."
                                      : "Плейлист аккаунта: добавленное здесь появится и в \(sourceTitle(synced))."
    }

    private func refresh(_ playlist: Playlist) {
        refreshing = true
        app.change("Обновлено") {
            defer { refreshing = false }
            try await Core.refreshPlaylist(playlist.id)
        }
    }

    /// Убрать песню отсюда; nil — нельзя.
    private func remover(_ playlist: Playlist?, _ row: Int, _ track: Track) -> (() -> Void)? {
        guard id != nil else { return { app.toggleLike(track) } }
        guard let playlist, playlist.editable, playlist.synced != "soundcloud" else { return nil }
        return { app.change("Убрано из «\(playlist.name)»") { try await Core.remove(track, row: row, from: playlist.id) } }
    }
}
