import Foundation

/// Ошибка из общего кода; текст — для человека.
struct CoreError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

/// Общий код на Python (core.py): всё, что умеет Android-версия, — через него.
enum Core {
    /// Запустить Python, открыть базу. Ответ — версия Python.
    static func start() async throws -> String {
        let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].path
        PythonBridge.protect = VaultKey.protect
        PythonBridge.unprotect = VaultKey.unprotect
        return try await onPythonThread {
            if let error = PythonBridge.start() { throw CoreError(message: error) }
            return try answer("start", [folder])
        }
    }

    // MARK: - Поиск и просмотр

    static func search(_ source: String, _ query: String) async throws -> [Track] { try await json("search", [source, query]) }

    /// Исполнители и альбомы — карточки над найденными песнями.
    static func searchCards(_ source: String, _ query: String) async throws -> [BrowseItem] {
        try await json("search_collections", [source, query])
    }

    /// Фильтры поиска площадки: [вид, название кнопки].
    static func searchKinds(_ source: String) async throws -> [[String]] { try await json("search_kinds", [source]) }

    static func search(_ source: String, _ query: String, kind: String) async throws -> Found {
        try await json("search_kind", [source, query, kind])
    }

    static func playlist(_ source: String, _ id: String) async throws -> RemotePlaylist { try await json("get_playlist", [source, id]) }

    static func addToLibrary(_ playlist: RemotePlaylist) async throws {
        try await run("add_to_library", [playlist.source, playlist.id])
    }

    static func artist(_ source: String, _ id: String, _ name: String) async throws -> ArtistPage {
        try await json("get_artist", [source, id, name])
    }

    static func artistRadio(_ source: String, _ id: String, _ name: String) async throws -> [Track] {
        try await json("artist_radio", [source, id, name])
    }

    /// Прошлая главная — сразу, без сети; nil — ещё не загружали.
    static func homeSaved(_ source: String) async throws -> HomePage? { try await jsonOrNil("home_saved", [source]) }

    static func home(_ source: String, chip: String) async throws -> HomePage { try await json("home", [source, chip]) }

    // MARK: - Песня

    static func resolve(_ track: Track) async throws -> SoundStream { try await json("resolve", [try text(track)]) }

    /// Похожие на песню — для автоплея.
    static func related(_ track: Track) async throws -> [Track] { try await json("related", [try text(track)]) }

    /// Ссылка протухла — следующий resolve возьмёт свежую.
    static func forget(_ track: Track) async throws { try await run("forget", [try text(track)]) }

    /// Песню послушали, а не пролистнули, — в историю.
    static func addPlay(_ track: Track) async throws { try await run("add_play", [try text(track)]) }

    /// nil — у песни текста нет.
    static func lyrics(_ track: Track) async throws -> Lyrics? { try await jsonOrNil("lyrics", [try text(track)]) }

    static func setLyricsShift(_ track: Track, _ shift: Double) async throws { try await run("set_lyrics_shift", [try text(track), shift]) }

    static func liked() async throws -> [Track] { try await json("liked", []) }

    static func setLiked(_ track: Track, _ liked: Bool) async throws { try await run("set_liked", [try text(track), liked]) }

    // MARK: - Настройки и проверка

    /// Значение настройки как JSON-текст; "null" — не задана.
    static func setting(_ key: String) async throws -> String { try await onPythonThread { try answer("get_setting", [key]) } }

    static func setSetting(_ key: String, _ json: String) async throws { try await run("set_setting", [key, json]) }

    /// Записать пробный вход, прочитать и удалить. true — шифр работает.
    static func vaultWorks() async throws -> Bool {
        struct Check: Decodable { let ok: Bool }
        let check: Check = try await json("vault_selftest", [])
        return check.ok
    }

    // MARK: - Как это устроено

    private static func text(_ track: Track) throws -> String { String(decoding: try JSONEncoder().encode(track), as: UTF8.self) }

    /// Функция core, ответ которой не нужен.
    private static func run(_ function: String, _ arguments: [Any]) async throws {
        let _: Any = try await onPythonThread { try answer(function, arguments) }
    }

    /// Функция core, которая отвечает строкой JSON.
    private static func json<T: Decodable>(_ function: String, _ arguments: [Any]) async throws -> T {
        guard let value: T = try await jsonOrNil(function, arguments) else { throw CoreError(message: "Пустой ответ \(function)") }
        return value
    }

    /// То же, но вместо ответа может прийти null.
    private static func jsonOrNil<T: Decodable>(_ function: String, _ arguments: [Any]) async throws -> T? {
        try await onPythonThread {
            let text: String = try answer(function, arguments)
            return try text == "null" ? nil : JSONDecoder().decode(T.self, from: Data(text.utf8))
        }
    }

    private static func answer<T>(_ function: String, _ arguments: [Any]) throws -> T {
        let input = String(decoding: try JSONSerialization.data(withJSONObject: arguments), as: UTF8.self)
        let output = PythonBridge.call(function, arguments: input)
        let object = try JSONSerialization.jsonObject(with: Data(output.utf8)) as? [String: Any]
        if let error = object?["error"] as? String { throw CoreError(message: error) }
        guard let value = object?["ok"] as? T else { throw CoreError(message: "Неожиданный ответ \(function)") }
        return value
    }

    /// Свой поток с большим стеком: у обычных фоновых потоков iOS он 512 КБ, а yt-dlp нужно больше.
    private static func onPythonThread<T>(_ work: @escaping () throws -> T) async throws -> T {
        try await withCheckedThrowingContinuation { continuation in
            let thread = Thread { continuation.resume(with: Result { try work() }) }
            thread.stackSize = 8 << 20
            thread.qualityOfService = .userInitiated
            thread.start()
        }
    }
}
