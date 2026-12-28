import Foundation

/// Самопроверка для сборки на сервере (переменная PROBE): найти и включить песню с каждой
/// площадки и записать, что вышло, в probe.json. Обычному пользователю не видна.
@MainActor
enum Probe {
    static var wanted: Bool { ProcessInfo.processInfo.environment["PROBE"] != nil }
    private static var report: [String: String] = [:]

    static func run(_ model: SearchModel, _ player: Player) async {
        note("python", model.python.isEmpty ? "ОШИБКА: \(model.error)" : model.python)
        for (source, query) in [("ytmusic", "MACAN"), ("soundcloud", "phonk")] {
            let began = Date()
            (model.source, model.query) = (source, query)
            await model.search()
            guard let first = model.tracks.first else { note(source, "ОШИБКА поиска: \(model.error)"); continue }
            note("\(source) поиск", "\(model.tracks.count) песен за \(since(began)), первая: \(first.artist) — \(first.title)")
            let opened = Date()
            await player.play(first)
            for _ in 0..<40 where player.position < 5 && player.error.isEmpty { try? await Task.sleep(for: .milliseconds(500)) }
            note("\(source) игра", player.error.isEmpty ? "позиция \(String(format: "%.1f", player.position)) с через \(since(opened))"
                                                        : "ОШИБКА: \(player.error)")
        }
        note("готово", "да")
    }

    private static func since(_ date: Date) -> String { String(format: "%.1f с", Date().timeIntervalSince(date)) }

    private static func note(_ key: String, _ value: String) {
        print("PROBE \(key): \(value)")
        report[key] = value
        let file = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("probe.json")
        try? JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys]).write(to: file)
    }
}
