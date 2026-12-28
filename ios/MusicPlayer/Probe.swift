import MediaPlayer
import UIKit

/// Самопроверка для сборки на сервере (переменная PROBE): хранилище, игра, экраны, поиск и фон.
/// Что вышло — в probe.json. Обычному пользователю не видна.
@MainActor
enum Probe {
    private static let environment = ProcessInfo.processInfo.environment
    static var wanted: Bool { environment["PROBE"] != nil }
    private static var report: [String: String] = [:]

    static func run(python: String, error: String, _ app: AppState, _ player: Player, _ search: SearchModel, _ home: HomeModel) async {
        note("python", python.isEmpty ? "ОШИБКА: \(error)" : python)
        do { note("хранилище", try await Core.vaultWorks() ? "работает" : "ОШИБКА: прочиталось не то") }
        catch { note("хранилище", "ОШИБКА: \(error.localizedDescription)") }
        if let file = environment["PROBE_FILE"] { await format(file, player) }
        await queue(app, player)
        await screens(app, search, home)
        await play("ytmusic", "MACAN", search, player)
        await play("soundcloud", "phonk", search, player)
        if player.track != nil { await playerScreens(app, player) }
        if player.playing { await background(player) }
        note("готово", "да")
    }

    /// Файл с тем же устройством, что у звука YouTube (ios/testdata): играет ли, перематывается ли, верна ли длина.
    private static func format(_ path: String, _ player: Player) async {
        player.resolve = { track in
            track.source == "probe" ? SoundStream(uri: path, headers: [:], offline: true) : try await Core.resolve(track)
        }
        let seconds = 20.0
        player.repeatMode = .all  // без автоплея: похожих на гудок не бывает
        player.play([Track(source: "probe", id: "1", title: "Гудок", duration: seconds),
                     Track(source: "probe", id: "2", title: "Гудок 2", duration: seconds)], at: 0)
        await wait(15) { player.position > 2 }
        let started = player.position
        player.seek(17)
        await wait(12) { player.index == 1 && player.position > 1 }
        note("формат YouTube", started > 2 && player.index == 1
             ? "играет, перематывается и сам переходит к следующей" : "ОШИБКА: место \(started), песня \(player.index), \(player.error)")
        player.pause()
        player.repeatMode = .off
    }

    /// Очередь и лайк: то, что нажимают в меню песни и в большом плеере.
    private static func queue(_ app: AppState, _ player: Player) async {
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
        try? await Task.sleep(for: .seconds(1))
        let saved = (try? await Core.liked()) ?? []
        app.toggleLike(songs[0])
        try? await Task.sleep(for: .seconds(1))
        let left = (try? await Core.liked()) ?? [songs[0]]
        note("лайк", saved == [songs[0]] && left.isEmpty ? "работает" : "ОШИБКА: \(saved.count), \(left.count)")
    }

    /// Главная, поиск с фильтрами и страницы — каждую снимает сборка.
    private static func screens(_ app: AppState, _ search: SearchModel, _ home: HomeModel) async {
        app.tab = .home
        await wait(40) { home.page != nil || !home.error.isEmpty }
        note("главная", home.page.map { "\($0.rows.count) рядов" } ?? "ОШИБКА: \(home.error)")
        await shot("home")
        app.tab = .search
        search.query = "Imagine Dragons"
        await search.search()
        await wait(20) { !search.cards.isEmpty }
        await shot("search")
        for (kind, name) in [("playlists", "playlist"), ("artists", "artist")] {
            search.pick(kind: kind)
            await wait(5) { search.busy }
            await wait(30) { !search.busy }
            await shot("search-\(name)s")
            guard let item = search.items.first else { note(name, "ОШИБКА: не нашлось (\(search.error))"); continue }
            do {
                if kind == "artists" {
                    let page = try await Core.artist(search.source, item.id, item.title)
                    note(name, "\(page.name), разделов \(page.sections.count)")
                } else {
                    let found = try await Core.playlist(search.source, item.id)
                    note(name, "\(found.tracks.count) \(tracksWord(found.tracks.count))")
                }
            } catch { note(name, "ОШИБКА: \(error.localizedDescription)") }
            app.open(Page(source: search.source, item: item))
            await shot(name, after: 10)
            app.paths = [:]
        }
        search.pick(kind: "")
    }

    /// Большой плеер: обложка, очередь и текст. Строки свои: настоящий текст в снимки не кладём.
    private static func playerScreens(_ app: AppState, _ player: Player) async {
        if let track = player.track {
            do { note("текст песни", try await Core.lyrics(track).map { "строк \($0.lines.count)" } ?? "у этой песни нет — ответ верный") }
            catch { note("текст песни", "ОШИБКА: \(error.localizedDescription)") }
        }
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

    /// Попросить сборку снять экран и дождаться, пока снимет: она оставит файл shot-<имя>.
    private static func shot(_ name: String, after pause: Double = 4) async {
        try? await Task.sleep(for: .seconds(pause))   // обложкам нужно догрузиться
        note("снимок", name)
        let done = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("shot-\(name)").path
        await wait(60) { FileManager.default.fileExists(atPath: done) }
    }

    private static func play(_ source: String, _ query: String, _ model: SearchModel, _ player: Player) async {
        let began = Date()
        model.pick(source: source)
        model.query = query
        await model.search()
        guard !model.tracks.isEmpty else { note(source, "ОШИБКА поиска: \(model.error)"); return }
        note("\(source) поиск", "\(model.tracks.count) песен за \(since(began))")
        let opened = Date()
        player.play(Array(model.tracks.prefix(1)), at: 0)  // одна песня: заодно проверим автоплей
        await wait(40) { player.position > 5 || !player.error.isEmpty }
        note("\(source) игра", player.position > 5 ? "играет, 5 с звука через \(since(opened))" : "ОШИБКА: \(player.error)")
        guard player.playing else { return }
        await wait(15) { player.queue.count > 1 }
        note("\(source) автоплей", "в очереди \(player.queue.count)")
    }

    /// Сборка видит «жду» и открывает поверх другую программу — мы оказываемся в фоне.
    private static func background(_ player: Player) async {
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

    private static func wait(_ seconds: Double, until done: () -> Bool) async {
        let end = Date().addingTimeInterval(seconds)
        while !done() && Date() < end { try? await Task.sleep(for: .milliseconds(250)) }
    }

    private static func since(_ date: Date) -> String { String(format: "%.1f с", Date().timeIntervalSince(date)) }

    private static func note(_ key: String, _ value: String) {
        print("PROBE \(key): \(value)")
        report[key] = value
        let file = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("probe.json")
        try? JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys]).write(to: file, options: .atomic)
    }
}
