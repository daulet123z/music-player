import Combine
import Network
import UIKit

/// Есть ли интернет и мобильный ли он. Один на всё приложение.
@MainActor
final class Internet: ObservableObject {
    static let shared = Internet()

    @Published private(set) var online = true      // пока система не ответила — считаем, что есть
    @Published private(set) var metered = true     // мобильный или раздача с телефона; пока не ответила — бережём трафик

    /// Для самопроверки: false — как будто сети нет.
    var pretend: Bool? { didSet { online = pretend ?? seen } }

    private var seen = true
    private let monitor = NWPathMonitor()

    private init() {
        monitor.pathUpdateHandler = { [weak self] path in
            Task { @MainActor in
                guard let self else { return }
                self.seen = path.status == .satisfied
                self.online = self.pretend ?? self.seen
                self.metered = path.isExpensive
            }
        }
        monitor.start(queue: .main)
    }

    /// Работает ли он на деле: в метро и до входа в чужой Wi-Fi значок сети есть, а связи нет.
    func works() async -> Bool {
        guard online else { return false }
        if pretend != nil { return true }
        return (try? await Core.online()) ?? true
    }
}

/// Просьба не усыплять свёрнутое приложение, пока дело не кончено. Время система даёт недолгое
/// (десятки секунд). Не закрыть просьбу вовремя нельзя: iOS завершила бы приложение совсем.
@MainActor
final class BackgroundTime {
    private(set) var expired = false
    private var id = UIBackgroundTaskIdentifier.invalid

    init() {
        id = UIApplication.shared.beginBackgroundTask {
            MainActor.assumeIsolated {
                self.expired = true
                self.end()
            }
        }
    }

    func end() {
        guard id != .invalid else { return }
        UIApplication.shared.endBackgroundTask(id)
        id = .invalid
    }
}
