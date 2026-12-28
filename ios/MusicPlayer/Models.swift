import Foundation

// Модели — те же, что в player/sources/base.py: core.py отдаёт их строкой JSON.

struct Track: Codable, Hashable {
    var source: String
    var id: String
    var title: String
    var artist = ""
    var album = ""
    var duration: Double?
    var kind = "song"
    var thumbnail = ""
    /// Исполнители со ссылкой на страницу: [имя, id]. Пусто — id неизвестны, ищем по имени.
    var artists: [[String]] = []

    var key: String { "\(source):\(id)" }

    // Трек из поиска и он же из базы — одна песня, даже если подписи чуть разные.
    static func == (a: Track, b: Track) -> Bool { a.key == b.key }
    func hash(into hasher: inout Hasher) { hasher.combine(key) }

    var artistLinks: [(name: String, id: String)] {
        let known = artists.filter { $0.count == 2 && !$0[0].isEmpty }.map { (name: $0[0], id: $0[1]) }
        if !known.isEmpty { return known }
        let names = artist.replacingOccurrences(of: #",\s*|\s+&\s+|\s+(?:feat\.?|ft\.?|x)\s+"#, with: "\n",
                                                options: [.regularExpression, .caseInsensitive])
        return names.split(separator: "\n").map { (name: $0.trimmingCharacters(in: .whitespaces), id: "") }
    }
}

/// Прямая ссылка на звук и заголовки, с которыми её отдают.
struct SoundStream: Codable {
    var uri: String
    var headers: [String: String]
    var offline: Bool
}

/// Карточка: альбом, плейлист, исполнитель, а на главной — ещё и песня.
struct BrowseItem: Codable, Hashable {
    var kind: String
    var id: String
    var title: String
    var subtitle = ""
    var thumbnail = ""
    var track: Track?

    var kindTitle: String { ["artist": "Исполнитель", "album": "Альбом", "playlist": "Плейлист"][kind] ?? "" }
}

struct Found: Decodable {
    var tracks: [Track] = []
    var items: [BrowseItem] = []
}

struct RemotePlaylist: Decodable {
    var source: String
    var id: String
    var title: String
    var tracks: [Track]
    var skipped: Int
    var saved: Bool          // уже в библиотеке
}

struct ArtistPage: Decodable {
    struct Section: Decodable {
        var title: String
        var tracks: [Track]
        var items: [BrowseItem]
    }

    var source: String
    var id: String
    var name: String
    var thumbnail: String
    var about: String
    var sections: [Section]
}

struct HomePage: Decodable {
    struct Row: Decodable {
        var title: String
        var items: [BrowseItem]
    }

    var source: String
    var rows: [Row]
    var chips: [[String]]    // кнопки настроений: [название, параметр]
    var personal: Bool
    var fresh: Bool          // сохранённая, но ещё свежая: перезагружать рано
}

struct Lyrics: Decodable {
    struct Line: Decodable {
        var time: Double?    // секунды от начала; nil — текст без таймингов
        var text: String

        init(time: Double?, text: String) { (self.time, self.text) = (time, text) }

        init(from decoder: Decoder) throws {   // [время, строка]
            var pair = try decoder.unkeyedContainer()
            time = try pair.decodeIfPresent(Double.self)
            text = try pair.decode(String.self)
        }
    }

    var synced: Bool
    var source: String
    var lines: [Line]
    var shift: Double        // сдвиг текста относительно звука: его подгоняет сам человек
}

/// 1 трек, 2 трека, 5 треков.
func tracksWord(_ n: Int) -> String {
    if n % 10 == 1 && n % 100 != 11 { return "трек" }
    return (2...4).contains(n % 10) && !(12...14).contains(n % 100) ? "трека" : "треков"
}

/// 3:07 или 1:02:03.
func timeText(_ seconds: Double) -> String {
    let s = seconds.isFinite ? max(0, Int(seconds)) : 0
    return s >= 3600 ? String(format: "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) : String(format: "%d:%02d", s / 60, s % 60)
}
