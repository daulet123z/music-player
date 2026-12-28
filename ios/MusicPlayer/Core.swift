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
        PythonBridge.web = SpotifyWindow.shared.call
        // Скачанное можно скачать снова — в резервную копию iPhone его не кладём.
        var downloads = URL(fileURLWithPath: folder).appendingPathComponent("downloads")
        try? FileManager.default.createDirectory(at: downloads, withIntermediateDirectories: true)
        downloads.skipBackup()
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

    /// Что открыть по ссылке: песня, плейлист или исполнитель.
    static func openLink(_ text: String) async throws -> Link { try await json("open_link", [text]) }

    // MARK: - Библиотека

    static func playlists() async throws -> [Playlist] { try await json("playlists", []) }

    static func playlistTracks(_ id: Int) async throws -> [Track] { try await json("playlist_tracks", [id]) }

    static func createPlaylist(_ name: String) async throws -> Int { try await onPythonThread { try answer("create_playlist", [name]) } }

    static func renamePlaylist(_ id: Int, _ name: String) async throws { try await run("rename_playlist", [id, name]) }

    static func deletePlaylist(_ id: Int) async throws { try await run("delete_playlist", [id]) }

    static func setPinned(_ id: Int, _ pinned: Bool) async throws { try await run("set_playlist_pinned", [id, pinned]) }

    static func add(_ track: Track, to id: Int) async throws { try await run("add_to_playlist", [id, try text([track])]) }

    /// row — номер строки: одна песня может стоять в плейлисте дважды. Плейлист тем временем
    /// мог обновиться — ядро сверит, та ли это песня.
    static func remove(_ track: Track, row: Int, from id: Int) async throws {
        try await run("remove_from_playlist", [id, "[\(row)]", try text([track.key])])
    }

    static func importPlaylist(_ link: String) async throws -> ImportResult { try await json("import_playlist", [link]) }

    static func refreshPlaylist(_ id: Int) async throws { try await run("refresh_playlist", [id]) }

    // MARK: - Аккаунты

    static func accounts() async throws -> [Account] { try await json("accounts", []) }

    /// Войти по cookie со страницы площадки; потом — sync.
    static func login(_ source: String, _ secret: String) async throws -> [Account] { try await json("login", [source, secret]) }

    /// Вход из QR-кода с ПК.
    static func importLogin(_ code: String) async throws -> [Account] { try await json("import_login", [code]) }

    static func logout(_ source: String) async throws -> [Account] { try await json("logout", [source]) }

    static func accountChoices(_ source: String) async throws -> [AccountChoice] { try await json("account_choices", [source]) }

    static func chooseAccount(_ source: String, _ id: String) async throws -> [Account] { try await json("choose_account", [source, id]) }

    static func sync(_ source: String) async throws -> SyncResult { try await json("sync", [source]) }

    /// Обновить плейлисты аккаунтов, которые не обновлялись дольше maxAge секунд.
    static func syncAll(maxAge: Double = 0) async throws -> [String: SyncResult] { try await json("sync_all", [maxAge]) }

    // MARK: - Скачанное

    /// Долго: ответ — когда песня скачалась целиком.
    static func download(_ track: Track) async throws { try await run("download", [try text(track)]) }

    /// Доля скачанного, 0…1.
    static func downloadProgress(_ track: Track) async throws -> Double { try await onPythonThread { try answer("download_progress", [track.key]) } }

    static func downloads() async throws -> DownloadList { try await json("downloads", []) }

    static func downloadedKeys() async throws -> [String] { try await json("downloaded_keys", []) }

    static func deleteDownload(_ track: Track) async throws { try await run("delete_download", [try text(track)]) }

    static func deleteAllDownloads() async throws { try await run("delete_all_downloads", []) }

    // MARK: - Песня

    static func resolve(_ track: Track) async throws -> SoundStream { try await json("resolve", [try text(track)]) }

    /// Похожие на песню — для автоплея.
    static func related(_ track: Track) async throws -> [Track] { try await json("related", [try text(track)]) }

    /// Страница песни на площадке; пусто — её нет.
    static func page(of track: Track) async throws -> String { try await onPythonThread { try answer("track_url", [try text(track)]) } }

    /// Какими записями можно сыграть песню Spotify.
    static func recordings(_ track: Track, _ query: String) async throws -> Recordings { try await json("recordings", [try text(track), query]) }

    static func choose(_ recording: Track, for track: Track) async throws {
        try await run("choose_recording", [try text(track), try text(recording)])
    }

    /// Ссылка протухла — следующий resolve возьмёт свежую.
    static func forget(_ track: Track) async throws { try await run("forget", [try text(track)]) }

    /// Песню послушали, а не пролистнули, — в историю.
    static func addPlay(_ track: Track) async throws { try await run("add_play", [try text(track)]) }

    /// nil — у песни текста нет.
    static func lyrics(_ track: Track) async throws -> Lyrics? { try await jsonOrNil("lyrics", [try text(track)]) }

    static func setLyricsShift(_ track: Track, _ shift: Double) async throws { try await run("set_lyrics_shift", [try text(track), shift]) }

    static func liked() async throws -> [Track] { try await json("liked", []) }

    static func setLiked(_ track: Track, _ liked: Bool) async throws { try await run("set_liked", [try text(track), liked]) }

    /// Открываются ли площадки на самом деле. Без связи ответ — через несколько секунд.
    static func online() async throws -> Bool { try await onPythonThread { try answer("online", []) } }

    // MARK: - Очередь, настройки, движок

    static func saveQueue(_ tracks: [Track]) async throws { try await run("save_queue", [try text(tracks)]) }

    static func loadQueue() async throws -> [Track] { try await json("load_queue", []) }

    static func engineVersion() async throws -> String {
        let info: EngineInfo = try await json("engine_info", [])
        return info.version
    }

    static func updateEngine() async throws -> EngineInfo { try await json("update_engine", []) }

    /// Значение настройки как JSON-текст; "null" — не задана.
    static func setting(_ key: String) async throws -> String { try await onPythonThread { try answer("get_setting", [key]) } }

    static func setSetting(_ key: String, _ json: String) async throws { try await run("set_setting", [key, json]) }

    /// Значение настройки; nil — не задана или другого вида.
    static func setting<T: Codable>(_ key: String, as type: T.Type) async -> T? {
        guard let json = try? await setting(key) else { return nil }
        return try? JSONDecoder().decode(T.self, from: Data(json.utf8))
    }

    static func setSetting<T: Codable>(_ key: String, value: T) async { try? await setSetting(key, try text(value)) }

    /// Для самопроверки: видно ли в невидимом окне сайт Spotify.
    static func spotifyWindowCheck() async throws -> String { try await onPythonThread { try answer("spotify_window_check", []) } }

    /// Записать пробный вход, прочитать и удалить. true — шифр работает.
    static func vaultWorks() async throws -> Bool {
        struct Check: Decodable { let ok: Bool }
        let check: Check = try await json("vault_selftest", [])
        return check.ok
    }

    // MARK: - Как это устроено

    private static func text<T: Encodable>(_ value: T) throws -> String { String(decoding: try JSONEncoder().encode(value), as: UTF8.self) }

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
        // Ошибки общего кода называют экран по-ПК-шному.
        if let error = object?["error"] as? String { throw CoreError(message: error.replacingOccurrences(of: "«Подключения»", with: "«Аккаунты»")) }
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
