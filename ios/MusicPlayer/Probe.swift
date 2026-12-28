import MediaPlayer
import UIKit

/// Самопроверка для сборки на сервере (переменная PROBE): поиск, игра, хранилище и фон.
/// Что вышло — в probe.json. Обычному пользователю не видна.
@MainActor
enum Probe {
    private static let environment = ProcessInfo.processInfo.environment
    static var wanted: Bool { environment["PROBE"] != nil }
    private static var report: [String: String] = [:]

    static func run(_ model: SearchModel, _ player: Player) async {
        note("python", model.python.isEmpty ? "ОШИБКА: \(model.error)" : model.python)
        do { note("хранилище", try await Core.vaultWorks() ? "работает" : "ОШИБКА: прочиталось не то") }
        catch { note("хранилище", "ОШИБКА: \(error.localizedDescription)") }
        if let file = environment["PROBE_FILE"] { await format(file, player) }
        await search("ytmusic", "MACAN", model, player)
        await search("soundcloud", "phonk", model, player)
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

    private static func search(_ source: String, _ query: String, _ model: SearchModel, _ player: Player) async {
        let began = Date()
        (model.source, model.query) = (source, query)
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
