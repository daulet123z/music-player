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
    var duration: Double?    // самой записи: у песни Spotify она бывает не такой, как написано в Spotify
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
    var personal: Bool       // для вошедшего; иначе — общая, как у гостя
    var connected: Bool      // вход сохранён; главная при этом общая — значит, он больше не действует
    var fresh: Bool          // сохранённая, но ещё свежая: перезагружать рано
}

/// Плейлист в библиотеке.
struct Playlist: Decodable, Identifiable, Hashable {
    var id: Int
    var name: String
    var count: Int
    var synced: String?      // чей это плейлист аккаунта: его ведёт площадка, обновляется сам
    var source: String       // с какой площадки: и из аккаунта, и добавленный самим; "" — свой
    var remote: Bool         // есть на площадке — можно обновить оттуда
    var remote_id: String    // его id там
    var editable: Bool       // можно добавлять и убирать песни
    var pinned: Bool
    var cover: String

    /// Свой или добавленный самим: его можно переименовать и удалить.
    var own: Bool { synced == nil }
    var kindTitle: String { own ? (remote ? "\(sourceTitle(source)) • добавлен тобой" : "свой") : sourceTitle(source) }
}

struct ImportResult: Decodable {
    var title: String
    var count: Int
    var skipped: Int
    var created: Bool
}

/// Что открыть по ссылке: kind — track, playlist или artist.
struct Link: Decodable {
    var kind: String
    var source: String
    var id: String
    var title: String
    var track: Track?
}

struct Account: Decodable, Identifiable {
    var source: String
    var title: String
    var account: String      // имя; пусто — не подключено
    var warning: String
    var syncing: Bool        // плейлисты сейчас обновляются — неважно, кто это начал
    var last_sync: Double?
    var can_switch: Bool     // с этим входом доступно несколько аккаунтов
    var dead: Bool           // вход сохранён, но площадка его больше не принимает

    var id: String { source }
    var connected: Bool { !account.isEmpty }
}

struct AccountChoice: Decodable, Identifiable {
    var id: String
    var label: String
    var current: Bool
}

struct SyncResult: Decodable {
    var busy: Bool?          // уже обновляется, второй раз не начали
    var playlists: Int?
    var failed: Int?
    var created: Int?
    var error: String?
}

struct DownloadList: Decodable {
    var tracks: [Track]
    var size: Int            // байты
}

struct Recordings: Decodable {
    var tracks: [Track]
    var current: String      // Track.key той, что играет сейчас; "" — ещё не подобрана
}

struct EngineInfo: Decodable {
    var version: String
    var updated: Bool?
}

func sourceTitle(_ source: String) -> String {
    ["ytmusic": "YouTube Music", "soundcloud": "SoundCloud", "spotify": "Spotify"][source] ?? source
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
