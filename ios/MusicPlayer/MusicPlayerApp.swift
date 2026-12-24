import SwiftUI

/// Шаг I0 из docs/IOS_PLAN.md: пустое приложение — проверить, что оно
/// собирается без Mac, ставится на iPhone и открывается.
@main
struct MusicPlayerApp: App {
    var body: some Scene {
        WindowGroup { HelloView() }
    }
}

struct HelloView: View {
    private var version: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
    }

    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: "play.circle.fill")
                .font(.system(size: 84))
                .foregroundStyle(.white, .red)
            Text("Music Player").font(.largeTitle.bold())
            Text("Приложение для iPhone работает").foregroundStyle(.secondary)
            Text("Версия \(version) • iOS \(UIDevice.current.systemVersion)")
                .font(.footnote).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.black.ignoresSafeArea())
        .preferredColorScheme(.dark)
    }
}
