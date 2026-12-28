import AVFoundation
import SwiftUI
import WebKit

/// Вход на сайте площадки прямо в приложении — как WebLogin.kt на Android.
/// Пароль вводится на странице самой площадки, приложение его не видит. Когда вход выполнен,
/// сайт кладёт его данные в cookie; забираем их и отдаём ядру. Хранилище окна — только в памяти:
/// закрыли окно — остаётся лишь зашифрованная запись в хранилище входов.
struct LoginSite: Identifiable {
    let source: String
    let start: String
    var passing: Set<String> = []     // страница ещё сама переходит ко входу, делать тут нечего
    var failure: String?              // свой текст, если у ядра он про копирование cookie на ПК
    /// Данные входа, если он уже выполнен.
    let read: (_ page: URL, _ cookies: [HTTPCookie]) -> String?

    var id: String { source }

    static func of(_ source: String) -> LoginSite? { [youTube, soundCloud, spotify].first { $0.source == source } }

    // Тот же адрес, что у кнопки «Войти» на music.youtube.com: Google → YouTube → YouTube Music.
    private static let youTube = LoginSite(
        source: "ytmusic",
        start: "https://accounts.google.com/ServiceLogin?ltmpl=music&service=youtube&continue="
            + escaped("https://www.youtube.com/signin?action_handle_signin=true&next=" + escaped("https://music.youtube.com/")),
        failure: "YouTube Music не подтвердил вход. Проверь интернет и войди ещё раз",
        read: { page, cookies in
            guard page.host == "music.youtube.com" else { return nil }
            let own = cookies.filter { $0.matches("music.youtube.com") }
            let names = Set(own.map(\.name))
            guard names.contains("__Secure-3PAPISID"), names.contains("__Secure-3PSID") else { return nil }
            return own.map { "\($0.name)=\($0.value)" }.joined(separator: "; ")
        })

    private static let soundCloud = LoginSite(
        source: "soundcloud", start: "https://soundcloud.com/signin", passing: ["soundcloud.com", "m.soundcloud.com"],
        read: { _, cookies in
            func value(_ name: String) -> String? {
                cookies.last { $0.name == name && $0.domain.hasSuffix("soundcloud.com") && !$0.value.isEmpty }?.value
            }
            guard let access = value("oauth_token"), let refresh = value("oauth_refresh_token") else { return nil }
            return "oauth_token=\(access); oauth_refresh_token=\(refresh)"
        })

    private static let spotify = LoginSite(
        source: "spotify", start: "https://accounts.spotify.com/login?continue=" + escaped("https://open.spotify.com/"),
        failure: "Spotify не подтвердил вход. Проверь интернет и войди ещё раз",
        read: { page, cookies in
            guard page.host?.hasSuffix("spotify.com") == true else { return nil }
            // sp_dc сайт ставит только вошедшим; берём ровно то, по чему он узнаёт аккаунт.
            var found: [String: String] = [:]
            for cookie in cookies where cookie.matches("open.spotify.com") { found[cookie.name] = cookie.value }
            guard let login = found["sp_dc"] else { return nil }
            return "sp_dc=\(login)" + (found["sp_key"].map { "; sp_key=\($0)" } ?? "")
        })

    private static func escaped(_ text: String) -> String {
        text.addingPercentEncoding(withAllowedCharacters: .alphanumerics.union(CharacterSet(charactersIn: "-._~"))) ?? text
    }
}

@MainActor
final class LoginModel: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    @Published private(set) var host = ""
    @Published private(set) var status = ""
    @Published private(set) var busy = false
    @Published private(set) var failed = false   // страница не открылась
    let web: WKWebView
    private let site: LoginSite

    init(_ site: LoginSite) {
        self.site = site
        let settings = WKWebViewConfiguration()
        settings.websiteDataStore = .nonPersistent()
        web = WKWebView(frame: .zero, configuration: settings)
        super.init()
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        open()
    }

    private var fromStart = true   // открываем первую страницу: не вышло — можно повторять самим

    private func open() {
        fromStart = true
        if let url = URL(string: site.start) { web.load(URLRequest(url: url)) }
    }

    /// «Повторить»: первую страницу — заново, а посреди входа — ту, что открыта, иначе человека выбросит в начало.
    func retry() {
        failed = false
        if fromStart { open() } else { web.reload() }
    }

    /// После входа страница может и не перезагрузиться — поэтому cookie проверяем раз в секунду.
    func watch() async -> [Account]? {
        var seconds = 0
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(1))
            seconds += 1
            if failed, fromStart, seconds % 5 == 0 { retry() }
            guard let page = web.url, page.scheme == "https" else { continue }
            host = page.host ?? ""
            if host == "accounts.google.com", page.path.contains("/rejected") {
                status = "Google не разрешил вход в этом окне. Закрой его и войди через QR с ПК"
                continue
            }
            let cookies = await web.configuration.websiteDataStore.httpCookieStore.allCookies()
            guard let secret = site.read(page, cookies) else { continue }
            (busy, status) = (true, "Вход выполнен, проверяю…")
            do { return try await Core.login(site.source, secret) }
            catch {
                status = site.failure ?? error.localizedDescription
                let store = web.configuration.websiteDataStore
                await store.removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast)
                open()
                busy = false
            }
        }
        return nil
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        // «Открыть в приложении» не нужно: вход должен остаться здесь.
        let ours = ["https", "about", "blob", "data"].contains(action.request.url?.scheme ?? "")
        return ours ? Self.stayHere : .cancel
    }

    /// «Разрешить и не отдавать установленной программе площадки»: при обычном .allow iOS открыла бы
    /// YouTube Music или Spotify, и вход закончился бы там, а не у нас. Имени у этого значения нет —
    /// в WebKit это _WKNavigationActionPolicyAllowWithoutTryingAppLink.
    private static let stayHere = WKNavigationActionPolicy(rawValue: WKNavigationActionPolicy.allow.rawValue + 2) ?? .allow

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) { (failed, fromStart) = (false, false) }

    /// Нет сети. Своей страницы об этом WKWebView не показывает — осталось бы пустое окно.
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let error = error as NSError
        let ours = error.domain == NSURLErrorDomain && error.code == NSURLErrorCancelled || error.domain == "WebKitErrorDomain" && error.code == 102
        if !ours { failed = true }   // остальное — мы сами отменили переход
    }

    /// Сайт просит новое окно — открываем в этом же.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        webView.load(action.request)
        return nil
    }
}

struct WebLogin: View {
    let site: LoginSite
    let done: ([Account]) -> Void
    @Environment(\.dismiss) private var dismiss
    @StateObject private var model: LoginModel

    init(site: LoginSite, done: @escaping ([Account]) -> Void) {
        (self.site, self.done) = (site, done)
        _model = StateObject(wrappedValue: LoginModel(site))
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Button { dismiss() } label: { Label("Закрыть", systemImage: "xmark").labelStyle(.iconOnly).font(.title3).frame(width: 44, height: 44) }
                VStack(alignment: .leading, spacing: 2) {
                    // Адрес виден всегда: перед вводом пароля можно убедиться, чья это страница.
                    Text(["Вход в \(sourceTitle(site.source))", model.host].filter { !$0.isEmpty }.joined(separator: " · ")).textSize(15)
                    Text(model.failed ? "Страница не открылась. Проверь интернет" : !model.status.isEmpty ? model.status
                         : model.host.isEmpty || site.passing.contains(model.host) ? "Открываю страницу, подожди немного…"
                         : "Пароль вводится на сайте — приложение его не видит").textSize(12).foregroundStyle(Palette.text2)
                }
                Spacer(minLength: 0)
                if model.busy { ProgressView().padding(.trailing, 12) }
                else if model.failed { Button("Повторить") { model.retry() }.textSize(14).padding(.trailing, 12) }
            }.foregroundStyle(Palette.text).padding(4)
            Page(web: model.web).ignoresSafeArea(edges: .bottom)
        }
        .background(Palette.bg.ignoresSafeArea())
        .task {
            if let accounts = await model.watch() {
                done(accounts)
                dismiss()
            }
        }
    }

    private struct Page: UIViewRepresentable {
        let web: WKWebView
        func makeUIView(context: Context) -> WKWebView { web }
        func updateUIView(_ view: WKWebView, context: Context) {}
    }
}

/// Камера для QR-кода с ПК: Music Player на ПК → Подключения → «QR для телефона».
struct QRScanner: View {
    let found: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var problem = ""

    var body: some View {
        VStack(spacing: 16) {
            HStack {
                Text("Наведи на QR-код на экране ПК").font(.headline)
                Spacer()
                Button("Отмена") { dismiss() }
            }.padding(.horizontal, 16).padding(.top, 16)
            if problem.isEmpty {
                Camera(found: { text in found(text); dismiss() }, failed: { problem = $0 })
                    .clipShape(RoundedRectangle(cornerRadius: 12)).padding(.horizontal, 16).padding(.bottom, 16)
            } else {
                EmptyState(icon: "camera", title: "Камера не открылась", text: problem)
                Spacer()
            }
        }
        .foregroundStyle(Palette.text).background(Palette.bg.ignoresSafeArea())
    }

    private struct Camera: UIViewRepresentable {
        let found: (String) -> Void
        let failed: (String) -> Void
        func makeUIView(context: Context) -> CameraView { CameraView(found: found, failed: failed) }
        func updateUIView(_ view: CameraView, context: Context) {}
        static func dismantleUIView(_ view: CameraView, coordinator: ()) { view.stop() }
    }
}

final class CameraView: UIView, AVCaptureMetadataOutputObjectsDelegate {
    private let session = AVCaptureSession()
    private let work = DispatchQueue(label: "camera")   // запуск камеры — не на главном потоке: он небыстрый
    private let found: (String) -> Void
    private var reported = false

    override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }

    init(found: @escaping (String) -> Void, failed: @escaping (String) -> Void) {
        self.found = found
        super.init(frame: .zero)
        let preview = layer as? AVCaptureVideoPreviewLayer
        preview?.session = session
        preview?.videoGravity = .resizeAspectFill
        Task { @MainActor in
            guard await AVCaptureDevice.requestAccess(for: .video) else {
                failed("Разреши доступ к камере: Настройки → Music Player → Камера")
                return
            }
            if !setUp() { failed("На этом устройстве камера недоступна") }
        }
    }

    required init?(coder: NSCoder) { fatalError("не используется") }

    private func setUp() -> Bool {
        let output = AVCaptureMetadataOutput()
        guard let device = AVCaptureDevice.default(for: .video), let input = try? AVCaptureDeviceInput(device: device),
              session.canAddInput(input), session.canAddOutput(output) else { return false }
        session.addInput(input)
        session.addOutput(output)
        output.setMetadataObjectsDelegate(self, queue: .main)
        guard output.availableMetadataObjectTypes.contains(.qr) else { return false }
        output.metadataObjectTypes = [.qr]
        // Код плотный, а вблизи камера не наводится: приближаем, чтобы держать телефон подальше.
        if (try? device.lockForConfiguration()) != nil {
            device.videoZoomFactor = min(2, device.activeFormat.videoMaxZoomFactor)
            device.unlockForConfiguration()
        }
        work.async { [session] in session.startRunning() }
        return true
    }

    func stop() { work.async { [session] in session.stopRunning() } }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject], from connection: AVCaptureConnection) {
        guard !reported, let text = (objects.first as? AVMetadataMachineReadableCodeObject)?.stringValue else { return }
        reported = true
        stop()
        found(text)
    }
}
