import UIKit
import WebKit

/// Невидимое окно с сайтом Spotify — им читаем плейлисты (player/spotify_page.py, класс PhonePage).
/// Функции зовёт Python из фонового потока и ждёт ответа, а само окно живёт в главном.
/// Хранилище cookie у окна своё и только в памяти: закрыли — вход забыт.
final class SpotifyWindow: NSObject {
    static let shared = SpotifyWindow()
    @MainActor private var web: WKWebView?

    /// Действие по имени — как методы SpotifyWindow.kt. nil — не вышло.
    func call(_ action: String, _ json: String) -> String? {
        let arguments = (try? JSONSerialization.jsonObject(with: Data(json.utf8))) as? [Any] ?? []
        func text(_ i: Int) -> String { arguments.count > i ? arguments[i] as? String ?? "" : "" }
        switch action {
        case "start":
            return onMain(20) { await self.start(cookies: text(0), script: text(1), blocked: text(2)) ? "" : nil }
        case "open":
            return onMain(10) {
                guard let web = self.web, let url = URL(string: text(0)) else { return nil }
                web.load(URLRequest(url: url))
                return ""
            }
        case "run":   // не вышло или долго — пустой ответ: Python сам решит, что делать
            let seconds = (arguments.count > 1 ? arguments[1] as? Double : nil) ?? 10_000
            return onMain(seconds / 1000) { await self.run(text(0)) } ?? ""
        case "cookies":
            return onMain(10) { await self.cookies() }
        default:
            return onMain(10) { self.close(); return "" } ?? ""
        }
    }

    /// Выполнить в главном потоке и дождаться. Звать только из фонового.
    private func onMain(_ seconds: Double, _ work: @escaping @MainActor () async -> String?) -> String? {
        final class Answer { var text: String? }
        let (answer, done) = (Answer(), DispatchSemaphore(value: 0))
        Task { @MainActor in
            answer.text = await work()
            done.signal()
        }
        return done.wait(timeout: .now() + seconds) == .success ? answer.text : nil
    }

    @MainActor private func start(cookies: String, script: String, blocked: String) async -> Bool {
        close()
        let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
        guard let window = scene?.windows.first else { return false }
        let settings = WKWebViewConfiguration()
        settings.websiteDataStore = .nonPersistent()
        settings.defaultWebpagePreferences.preferredContentMode = .desktop   // на телефоне сайт показывает урезанный плеер
        settings.mediaTypesRequiringUserActionForPlayback = .all             // музыку это окно не играет никогда
        settings.userContentController.addUserScript(
            WKUserScript(source: script, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        // Правила WebKit не понимают «или» — на каждый адрес своё.
        let rules = blocked.split(separator: "|").map { ["trigger": ["url-filter": String($0)], "action": ["type": "block"]] }
        if let json = try? JSONSerialization.data(withJSONObject: rules),
           let list = try? await WKContentRuleListStore.default().compileContentRuleList(
               forIdentifier: "spotify", encodedContentRuleList: String(decoding: json, as: UTF8.self)) {
            settings.userContentController.add(list)
        } else {
            print("Spotify: правила блокировки не подошли")
            return false
        }
        // По размеру сайт решает, показывать ли медиатеку. Окно лежит под экраном приложения:
        // убрать его совсем нельзя — у страницы без места на экране замирают таймеры.
        let view = WKWebView(frame: CGRect(x: 0, y: 0, width: 1280, height: 900), configuration: settings)
        view.isUserInteractionEnabled = false
        view.accessibilityElementsHidden = true
        for (name, value) in (try? JSONSerialization.jsonObject(with: Data(cookies.utf8))) as? [String: String] ?? [:] {
            guard let cookie = HTTPCookie(properties: [.name: name, .value: value, .domain: ".spotify.com", .path: "/", .secure: "TRUE"])
            else { continue }
            await settings.websiteDataStore.httpCookieStore.setCookie(cookie)
        }
        window.insertSubview(view, at: 0)
        web = view
        return true
    }

    /// Выполнить code на странице (обещание — дождаться) и вернуть JSON.
    @MainActor private func run(_ code: String) async -> String {
        let answer = try? await web?.callAsyncJavaScript("const v = await (\(code)); return JSON.stringify(v) || '';",
                                                         arguments: [:], in: nil, contentWorld: .page)
        return answer as? String ?? ""
    }

    @MainActor private func cookies() async -> String {
        guard let store = web?.configuration.websiteDataStore.httpCookieStore else { return "{}" }
        let found = await store.allCookies().filter { $0.matches("open.spotify.com") }
        let all = Dictionary(found.map { ($0.name, $0.value) }, uniquingKeysWith: { $1 })
        return (try? JSONSerialization.data(withJSONObject: all)).map { String(decoding: $0, as: UTF8.self) } ?? "{}"
    }

    @MainActor private func close() {
        web?.stopLoading()
        web?.removeFromSuperview()
        web = nil
    }
}

extension HTTPCookie {
    /// Пошлёт ли браузер эту cookie на главную страницу сайта host.
    func matches(_ host: String) -> Bool {
        let own = domain.hasPrefix(".") ? String(domain.dropFirst()) : domain
        return path == "/" && !value.isEmpty && (host == own || host.hasSuffix("." + own))
    }
}
