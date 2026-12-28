import AVFoundation
import MediaPlayer
import SwiftUI
import WebKit

/// Самопроверка для сборки на сервере (переменная PROBE): проходит по экранам и пробует всё, что можно
/// без аккаунтов. Что вышло — в probe.json, снимки делает сборка. Обычному пользователю не видна.
@MainActor
final class Probe {
    private static let environment = ProcessInfo.processInfo.environment
    static var wanted: Bool { environment["PROBE"] != nil }

    private let app: AppState
    private let player: Player
    private let downloads: Downloads
    private let search: SearchModel
    private let home: HomeModel
    private let accounts: AccountsModel
    private var report: [String: String] = [:]

    init(_ app: AppState, _ player: Player, _ downloads: Downloads, _ search: SearchModel, _ home: HomeModel, _ accounts: AccountsModel) {
        (self.app, self.player, self.downloads) = (app, player, downloads)
        (self.search, self.home, self.accounts) = (search, home, accounts)
    }

    func run(python: String, error: String) async {
        note("python", python.isEmpty ? "ОШИБКА: \(error)" : python)
        await check("хранилище") { try await Core.vaultWorks() ? "работает" : "ОШИБКА: прочиталось не то" }
        if let file = Self.environment["PROBE_FILE"] {
            await format(file)
            await mishaps(file)
        }
        await queue()
        await screens()
        await library()
        await connections()
        await play("ytmusic", "MACAN")
        await play("soundcloud", "phonk")
        if player.track != nil { await playerScreens() }
        await offline()
        if player.playing { await background() }
        await remembered()
        await check("движок") {
            let engine = try await Core.updateEngine()
            return "yt-dlp \(engine.version), обновился: \(engine.updated == true ? "да" : "нет, уже свежий")"
        }
        note("готово", "да")
    }

    /// Файл с тем же устройством, что у звука YouTube (ios/testdata): играет ли, перематывается ли, верна ли длина.
    private func format(_ path: String) async {
        player.resolve = { track in
            track.source == "probe" ? SoundStream(uri: path, headers: [:], offline: true, duration: 20) : try await Core.resolve(track)
        }
        let seconds = 20.0
        player.setRepeat(.all)  // без автоплея: похожих на гудок не бывает
        player.play([Track(source: "probe", id: "1", title: "Гудок", duration: seconds),
                     Track(source: "probe", id: "2", title: "Гудок 2", duration: seconds)], at: 0)
        await wait(15) { player.position > 2 }
        let started = player.position
        player.seek(17)
        await wait(12) { player.index == 1 && player.position > 1 }
        note("формат YouTube", started > 2 && player.index == 1
             ? "играет, перематывается и сам переходит к следующей" : "ОШИБКА: место \(started), песня \(player.index), \(player.error)")
        player.pause()
        player.setRepeat(.off)
    }

    /// То, что в жизни случается не вовремя: пауза и перемотка во время загрузки, пропажа сети, конец очереди.
    private func mishaps(_ path: String) async {
        let songs = (1...3).map { Track(source: "probe", id: "м\($0)", title: "Гудок \($0)", duration: 20) }
        let usual = player.resolve
        player.resolve = { track in   // ссылка ищется две секунды, а без сети не находится
            guard track.source == "probe" else { return try await Core.resolve(track) }
            try await Task.sleep(for: .seconds(2))
            if await Internet.shared.pretend == false { throw CoreError(message: "нет сети") }
            return SoundStream(uri: path, headers: [:], offline: true, duration: 20)
        }
        player.play(songs, at: 0)
        player.toggle()
        try? await Task.sleep(for: .seconds(4))
        let silent = !player.playing && !player.loading && player.position == 0
        player.toggle()
        await wait(8) { player.position > 1 }
        note("пауза при загрузке", silent && player.position > 1 ? "работает" : "ОШИБКА: \(silent), \(player.position)")

        player.skip(to: 1)
        player.resume()          // ▶ с экрана блокировки: прежняя песня зазвучать не должна
        player.seek(10)
        try? await Task.sleep(for: .seconds(1))
        let quiet = !player.playing && player.index == 1
        await wait(10) { player.position > 11 }
        note("перемотка при загрузке", quiet && player.position > 11 && player.position < 16 ? "работает" : "ОШИБКА: \(quiet), \(player.position)")

        Internet.shared.pretend = false
        player.skip(to: 0)
        await wait(12) { !player.error.isEmpty }
        try? await Task.sleep(for: .seconds(5))
        let stays = player.index == 0 && player.error.contains("Нет интернета") && !player.playing
        await shot("no-internet")
        Internet.shared.pretend = nil
        await wait(20) { player.position > 1 }
        note("сеть пропала и вернулась", stays && player.index == 0 && player.position > 1
             ? "ждёт на той же песне и сам продолжает" : "ОШИБКА: \(stays), песня \(player.index), \(player.position), \(player.error)")

        await wait(20) { player.position > 13 }
        let place = await Core.setting("queue_position", as: [String: Double].self)?["position_ms"] ?? 0
        note("место на ходу", place > 9_000 ? "сохраняется" : "ОШИБКА: \(place)")

        let autoplay = player.autoplay
        player.setAutoplay(false)
        player.play([songs[0]], at: 0)
        await wait(8) { player.position > 1 }
        player.seek(18)
        await wait(10) { !player.playing && player.position == 0 }
        let stopped = !player.playing && player.position == 0
        player.resume()
        await wait(8) { player.position > 1 && player.playing }
        note("конец очереди", stopped && player.playing ? "▶ начинает сначала" : "ОШИБКА: \(stopped), \(player.position)")

        let twice = [songs[0], songs[1], songs[0], songs[2]]   // одна песня стоит дважды, играет вторая из них
        player.play(twice, at: 2)
        player.toggleShuffle()
        player.toggleShuffle()
        note("вперемешку", player.index == 2 && player.queue == twice ? "возвращает на место" : "ОШИБКА: \(player.index)")
        player.pause()
        player.setAutoplay(autoplay)
        player.resolve = usual
    }

    /// Очередь и лайк: то, что нажимают в меню песни и в большом плеере.
    private func queue() async {
        let songs = (1...4).map { Track(source: "probe", id: "\($0)", title: "Гудок \($0)", duration: 20) }
        player.play(Array(songs.prefix(2)), at: 0)
        player.addToQueue(songs[3])
        player.playNext(songs[2])
        let order = player.queue.map(\.id).joined()
        player.toggleShuffle()
        let mixed = player.queue.count == 4 && player.track == songs[0]
        player.toggleShuffle()
        player.skip(to: 2)
        note("очередь", order == "1324" && mixed && player.queue.map(\.id).joined() == "1324" && player.track == songs[1]
             ? "работает" : "ОШИБКА: \(order), \(player.queue.map(\.id))")
        player.pause()
        app.toggleLike(songs[0])
        await wait(10) { app.likedTracks == [songs[0]] }
        let saved = app.likedTracks == [songs[0]]
        app.toggleLike(songs[0])
        await wait(10) { app.likedTracks.isEmpty }
        note("лайк", saved && app.likedTracks.isEmpty ? "работает" : "ОШИБКА: \(saved), \(app.likedTracks.count)")
    }

    /// Главная, поиск с фильтрами и страницы — каждую снимает сборка.
    private func screens() async {
        app.tab = .home
        await wait(40) { home.page != nil || !home.error.isEmpty }
        note("главная", home.page.map { "\($0.rows.count) рядов" } ?? "ОШИБКА: \(home.error)")
        await shot("home")
        app.tab = .search
        search.query = "Imagine Dragons"
        await search.search()
        await wait(20) { !search.cards.isEmpty }
        await shot("search")
        await scrollToEnd()
        await shot("search-end")
        if let track = search.tracks.first {
            await check("текст песни") { try await Core.lyrics(track).map { "строк \($0.lines.count)" } ?? "не нашёлся" }
        }
        for (kind, name) in [("playlists", "playlist"), ("artists", "artist")] {
            search.pick(kind: kind)
            await answered()
            guard let item = search.items.first else { note(name, "ОШИБКА: не нашлось (\(search.error))"); continue }
            await check(name) {
                if kind == "artists" {
                    let page = try await Core.artist(search.source, item.id, item.title)
                    return "\(page.name), разделов \(page.sections.count)"
                }
                let found = try await Core.playlist(search.source, item.id)
                try await Core.addToLibrary(found)
                return "\(found.tracks.count) \(tracksWord(found.tracks.count))"
            }
            app.open(Page(source: search.source, item: item))
            await shot(name, after: 10)
            await scrollToEnd()
            await shot("\(name)-end")   // последние строки не должны прятаться под мини-плеером
            app.paths = [:]
        }
        search.pick(kind: "")
        await answered()
    }

    /// Свой плейлист: создать, наполнить, закрепить, убрать песню, переименовать, удалить.
    private func library() async {
        let songs = Array(search.tracks.prefix(3))
        await check("библиотека") {
            let id = try await Core.createPlaylist("Проверка")
            for song in songs { try await Core.add(song, to: id) }
            try await Core.remove(songs[1], row: 0, from: id)   // номер с экрана устарел — убрать надо всё равно ту песню
            try await Core.renamePlaylist(id, "Моя проверка")
            try await Core.setPinned(id, true)
            await app.reloadLibrary()
            let kept = try await Core.playlistTracks(id)
            guard let mine = app.playlists.first(where: { $0.id == id }), mine.pinned, mine.own, mine.name == "Моя проверка",
                  kept == [songs[0], songs[2]], app.targets(for: songs[0]).contains(mine),
                  app.playlists.contains(where: { $0.source == "ytmusic" && $0.own }) else { return "ОШИБКА: \(app.playlists)" }
            return "работает"
        }
        app.tab = .library
        await shot("library")
        if let mine = app.playlists.first(where: \.pinned) {
            app.open(.playlist(mine.id))
            await shot("my-playlist")
            app.paths = [:]
            app.change { try await Core.deletePlaylist(mine.id) }
        }
    }

    /// Подключения и страницы входа (ничего не вводим), невидимое окно Spotify — гостем.
    private func connections() async {
        app.tab = .connections
        await wait(10) { !accounts.accounts.isEmpty }
        note("подключения", accounts.accounts.map(\.title).joined(separator: ", "))
        await shot("connections")
        for source in ["ytmusic", "soundcloud", "spotify"] {
            accounts.site = LoginSite.of(source)
            await shot("login-\(source)", after: 20)
            note("вход \(source)", await openPage())
            accounts.site = nil
            try? await Task.sleep(for: .seconds(2))
        }
        await check("окно Spotify") { try await Core.spotifyWindowCheck() }
    }

    /// Что за страница открыта в окне входа: адрес без параметров, заголовок, начало текста.
    private func openPage() async -> String {
        func all(_ view: UIView) -> [UIView] { [view] + view.subviews.flatMap(all) }
        let windows = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap(\.windows)
        guard let web = windows.flatMap(all).compactMap({ $0 as? WKWebView }).last else { return "ОШИБКА: окна нет" }
        let script = """
            return JSON.stringify([location.host + location.pathname, document.title, document.readyState,
              document.body ? document.body.innerText.slice(0, 120) : '', document.querySelectorAll('input').length,
              [...document.querySelectorAll('iframe')].map(f => { try { return new URL(f.src).host } catch (e) { return '' } })])
            """
        let answer = try? await web.callAsyncJavaScript(script, arguments: [:], in: nil, contentWorld: .defaultClient)
        return answer as? String ?? "ОШИБКА: страница не ответила"
    }

    /// Большой плеер: обложка, очередь и текст. Строки свои: настоящий текст в снимки не кладём.
    private func playerScreens() async {
        await shot("mini")
        let lines = (0..<40).map { Lyrics.Line(time: Double($0) * 3, text: "Строка для проверки \($0 + 1)") }
        app.loadLyrics = { _ in Lyrics(synced: true, source: "проверка", lines: lines, shift: 0) }
        app.showPlayer = true
        await shot("player")
        app.playerPanel = .queue
        await shot("queue")
        app.playerPanel = .lyrics
        await shot("lyrics")
        app.showPlayer = false
        app.playerPanel = nil
        app.loadLyrics = Core.lyrics
        try? await Task.sleep(for: .seconds(2))
    }

    /// Скачать песню и сыграть её из файла.
    private func offline() async {
        guard let track = player.queue.first(where: { $0.source == "soundcloud" }) else { return }
        app.tab = .downloads
        Internet.shared.pretend = false
        let answer = downloads.add([track])
        try? await Task.sleep(for: .seconds(4))
        let kept = downloads.queue == [track] && downloads.obstacle == "Ждёт интернет"
        await shot("downloads-waiting")
        Internet.shared.pretend = nil
        note("очередь без сети", kept ? "ждёт" : "ОШИБКА: \(answer), \(downloads.queue.count), \(downloads.obstacle)")
        await wait(90) { downloads.queue.isEmpty }
        await shot("downloads")
        guard downloads.done.contains(track.key) else { note("скачанное", "ОШИБКА: \(downloads.error), \(downloads.obstacle)"); return }
        await check("скачанное") {
            let stream = try await Core.resolve(track)
            let size = (try FileManager.default.attributesOfItem(atPath: stream.uri)[.size] as? Int) ?? 0
            let length = try await AVURLAsset(url: URL(fileURLWithPath: stream.uri)).load(.duration).seconds
            player.play([track], at: 0)
            await wait(20) { player.position > 2 || !player.error.isEmpty }
            let begun = player.position
            player.seek(60)   // дальше первого кусочка: у склеенного файла должно быть общее оглавление
            await wait(15) { player.position > 62 || !player.error.isEmpty }
            return stream.offline && begun > 2 && player.position > 62 && abs(length - (track.duration ?? 0)) < 3
                ? "играет из файла и перематывается, \(sizeText(size)), \(timeText(length))" : "ОШИБКА: \(stream.offline), \(begun), \(player.position), длина \(length), \(player.error)"
        }
        await wait(15) { player.queue.count > 1 }   // автоплей: дальше проверяем переход в фоне
    }

    private func play(_ source: String, _ query: String) async {
        app.tab = .search
        let began = Date()
        search.query = query
        if search.source == source { await search.search() } else { search.pick(source: source); await answered() }
        guard !search.tracks.isEmpty else { note(source, "ОШИБКА поиска: \(search.error)"); return }
        note("\(source) поиск", "\(search.tracks.count) песен за \(since(began))")
        let opened = Date()
        player.play(Array(search.tracks.prefix(1)), at: 0)  // одна песня: заодно проверим автоплей
        await wait(40) { player.position > 5 || !player.error.isEmpty }
        note("\(source) игра", player.position > 5 ? "играет, 5 с звука через \(since(opened))" : "ОШИБКА: \(player.error.prefix(120))")
        guard player.playing else { return }
        await wait(15) { player.queue.count > 1 }
        note("\(source) автоплей", "в очереди \(player.queue.count)")
    }

    /// Сборка видит «жду» и открывает поверх другую программу — мы оказываемся в фоне.
    private func background() async {
        note("фон", "жду")
        await wait(300) { UIApplication.shared.applicationState == .background }  // машины на сервере медленные
        guard UIApplication.shared.applicationState == .background else { note("фон", "не ушли в фон — не проверено"); return }
        let before = player.position
        try? await Task.sleep(for: .seconds(8))
        let gone = player.position - before
        let first = player.index
        player.seek(max(0, player.duration - 4))
        await wait(30) { player.index == first + 1 && player.position > 3 }
        let info = MPNowPlayingInfoCenter.default().nowPlayingInfo
        note("фон", "за 8 с сыграно \(String(format: "%.1f", gone)) с; "
             + (player.index == first + 1 && player.position > 3 ? "следующая включилась сама" : "ОШИБКА: следующая не включилась (\(player.error))"))
        note("экран блокировки", "\(info?[MPMediaItemPropertyTitle] ?? "пусто"), обложка \(info?[MPMediaItemPropertyArtwork] == nil ? "нет" : "есть")")
    }

    /// Очередь и место переживают закрытие: новый плеер поднимает то же, что было у этого.
    private func remembered() async {
        player.pause()
        await player.save()
        let next = Player()
        await next.restore()
        note("продолжить", next.queue == player.queue && next.index == player.index && abs(next.position - player.position) < 1
             ? "очередь и место сохранились" : "ОШИБКА: \(next.queue.count), \(next.index), \(next.position)")
    }

    // MARK: - Помощники

    private func check(_ name: String, _ work: () async throws -> String) async {
        do { note(name, try await work()) } catch { note(name, "ОШИБКА: \(error.localizedDescription)") }
    }

    /// Попросить сборку снять экран и дождаться, пока снимет: она оставит файл shot-<имя>.
    private func shot(_ name: String, after pause: Double = 4) async {
        try? await Task.sleep(for: .seconds(pause))   // обложкам нужно догрузиться
        note("снимок", name)
        let done = URL.documentsDirectory.appendingPathComponent("shot-\(name)").path
        await wait(60) { FileManager.default.fileExists(atPath: done) }
    }

    /// Дождаться ответа на поиск, запущенный кнопкой.
    private func answered() async {
        await wait(5) { search.busy }
        await wait(40) { !search.busy }
    }

    /// Пролистать открытую страницу до конца, как пальцем: по экрану за раз.
    private func scrollToEnd() async {
        func all(_ view: UIView) -> [UIView] { [view] + view.subviews.flatMap(all) }
        let windows = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap(\.windows)
        guard let list = windows.flatMap(all).compactMap({ $0 as? UIScrollView })
            .last(where: { $0.bounds.height > 300 && $0.contentSize.height > $0.bounds.height }) else { return }
        for _ in 0..<40 {
            let end = list.contentSize.height - list.bounds.height + list.adjustedContentInset.bottom
            guard list.contentOffset.y < end - 1 else { break }
            list.setContentOffset(CGPoint(x: 0, y: min(end, list.contentOffset.y + list.bounds.height * 0.7)), animated: false)
            try? await Task.sleep(for: .milliseconds(150))
        }
    }

    private func wait(_ seconds: Double, until done: () -> Bool) async {
        let end = Date().addingTimeInterval(seconds)
        while !done() && Date() < end { try? await Task.sleep(for: .milliseconds(250)) }
    }

    private func since(_ date: Date) -> String { String(format: "%.1f с", Date().timeIntervalSince(date)) }

    private func note(_ key: String, _ value: String) {
        print("PROBE \(key): \(value)")
        report[key] = value
        try? JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
            .write(to: URL.documentsDirectory.appendingPathComponent("probe.json"), options: .atomic)
    }
}
