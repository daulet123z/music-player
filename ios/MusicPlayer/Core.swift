import Foundation

/// Ошибка из общего кода; текст — для человека.
struct CoreError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

/// Трек — тот же, что Track в player/sources/base.py.
struct Track: Codable, Hashable {
    var source: String
    var id: String
    var title: String
    var artist = ""
    var album = ""
    var duration: Double?
    var kind = "song"
    var thumbnail = ""
    var artists: [[String]] = []
}

/// Прямая ссылка на звук и заголовки, с которыми её отдают.
struct SoundStream: Codable {
    var uri: String
    var headers: [String: String]
    var offline: Bool
}

/// Общий код на Python (core.py): всё, что умеет Android-версия, — через него.
enum Core {
    /// Запустить Python, открыть базу. Ответ — версия Python.
    static func start() async throws -> String {
        let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].path
        return try await onPythonThread {
            if let error = PythonBridge.start() { throw CoreError(message: error) }
            return try answer("start", [folder])
        }
    }

    static func search(_ source: String, _ query: String) async throws -> [Track] { try await json("search", [source, query]) }

    static func resolve(_ track: Track) async throws -> SoundStream {
        let text = String(decoding: try JSONEncoder().encode(track), as: UTF8.self)
        return try await json("resolve", [text])
    }

    /// Функция core, которая отвечает строкой JSON.
    private static func json<T: Decodable>(_ function: String, _ arguments: [Any]) async throws -> T {
        try await onPythonThread {
            let text: String = try answer(function, arguments)
            return try JSONDecoder().decode(T.self, from: Data(text.utf8))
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
