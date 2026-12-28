import SwiftUI
import UIKit

/// Цвета — те же, что на ПК (player/ui/theme.py) и на Android.
enum Palette {
    static let bg = Color(hex: 0x030303)
    static let surface = Color(hex: 0x212121)
    static let card = Color(hex: 0x151515)
    static let border = Color(hex: 0x3A3A3A)
    static let selected = Color(hex: 0x333333)
    static let text = Color.white
    static let text2 = Color(hex: 0xAAAAAA)
    static let text3 = Color(hex: 0x717171)
    static let accent = Color(hex: 0xFF0000)
    static let like = Color(hex: 0xFF4E45)
    static let ok = Color(hex: 0x6FCF6F)

    /// Цвет площадки.
    static func source(_ name: String) -> Color {
        ["ytmusic": Color(hex: 0xFF0033), "soundcloud": Color(hex: 0xFF5500), "spotify": Color(hex: 0x1ED760)][name] ?? text2
    }
}

extension Color {
    init(hex: UInt32) {
        self.init(red: Double(hex >> 16 & 0xFF) / 255, green: Double(hex >> 8 & 0xFF) / 255, blue: Double(hex & 0xFF) / 255)
    }
}

/// Загруженные обложки. AsyncImage при прокрутке грузит картинки заново — списки мигали бы.
enum Covers {
    /// Однажды загруженные остаются на диске (до 300 МБ) и показываются без сети. Папка — не Caches:
    /// ту iOS чистит сама, когда мало места.
    private static let session: URLSession = {
        var folder = URL.applicationSupportDirectory.appendingPathComponent("covers", isDirectory: true)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        folder.skipBackup()
        let settings = URLSessionConfiguration.default
        settings.urlCache = URLCache(memoryCapacity: 8 << 20, diskCapacity: 300 << 20, directory: folder)
        settings.requestCachePolicy = .returnCacheDataElseLoad
        return URLSession(configuration: settings)
    }()

    private static let cache: NSCache<NSString, UIImage> = {
        let cache = NSCache<NSString, UIImage>()
        cache.totalCostLimit = 100 << 20   // байты распакованных картинок
        return cache
    }()

    static func cached(_ address: String, _ pixels: CGFloat) -> UIImage? { cache.object(forKey: "\(Int(pixels)) \(address)" as NSString) }

    /// pixels — сколько точек нужно по меньшей стороне: крупные уменьшаем, чтобы не держать их в памяти.
    static func load(_ address: String, _ pixels: CGFloat) async -> UIImage? {
        if let ready = cached(address, pixels) { return ready }
        guard let data = await data(address, pixels), let image = UIImage(data: data) else { return nil }
        let scale = pixels / max(1, min(image.size.width, image.size.height))
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        var ready = image
        if scale < 1 { ready = await image.byPreparingThumbnail(ofSize: size) ?? image }
        else { ready = await image.byPreparingForDisplay() ?? image }
        let cost = Int(ready.size.width * ready.size.height * ready.scale * ready.scale) * 4
        cache.setObject(ready, forKey: "\(Int(pixels)) \(address)" as NSString, cost: cost)
        return ready
    }

    /// Файл картинки — с диска или из сети (и на диск).
    private static func data(_ address: String, _ pixels: CGFloat) async -> Data? {
        // Spotify присылает только крупную, 640 точек; для строки списка хватит 300.
        let fitting = pixels <= 200 ? address.replacingOccurrences(of: "/ab67616d0000b273", with: "/ab67616d00001e02") : address
        guard let url = URL(string: fitting), let (data, response) = try? await session.data(from: url),
              (response as? HTTPURLResponse)?.statusCode ?? 200 < 400 else { return nil }
        return data
    }

    /// Крупная обложка — та же, что в большом плеере.
    static func loadBig(_ address: String) async -> UIImage? {
        for candidate in big(address) { if let found = await load(candidate, 1200) { return found } }
        return nil
    }

    /// Положить на диск обе обложки песни: для строки списка и для плеера.
    static func keep(_ address: String) async {
        _ = await data(address, 144)
        for candidate in big(address) { if await data(candidate, 1200) != nil { return } }
    }

    /// Адреса крупной обложки, от лучшей к запасной: 1280×720 есть не у каждого видео.
    static func big(_ address: String) -> [String] {
        if address.isEmpty { return [] }
        if let found = address.range(of: #"(?<=i\.ytimg\.com/(vi|vi_webp)/)[\w-]+"#, options: .regularExpression) {
            let base = "https://i.ytimg.com/vi/\(address[found])"
            return ["\(base)/hq720.jpg", "\(base)/sddefault.jpg", address]
        }
        let large = address.replacingOccurrences(of: #"=w\d+-h\d+"#, with: "=w1200-h1200", options: .regularExpression)
        return large == address ? [address] : [large, address]
    }
}

/// Квадратная обложка; пока грузится или её нет — серый квадрат с нотой.
struct Cover: View {
    let address: String
    let size: CGFloat
    var corner: CGFloat = 4
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            Palette.surface
            if let image = image ?? Covers.cached(address, size * 3) {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                Image(systemName: "music.note").font(.system(size: size / 3)).foregroundStyle(Palette.text3)
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: corner))
        .task(id: address) {
            image = nil
            image = await Covers.load(address, size * 3)
        }
    }
}

/// Большая обложка в плеере: картинка целиком, у широкой сверху и снизу чёрное.
struct BigCover: View {
    let address: String
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            image == nil ? Palette.surface : Color.black
            if let image { Image(uiImage: image).resizable().scaledToFit() }
            else { Image(systemName: "music.note").font(.system(size: 80)).foregroundStyle(Palette.text3) }
        }
        .aspectRatio(1, contentMode: .fit)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .task(id: address) {
            image = Covers.big(address).lazy.compactMap { Covers.cached($0, 1200) }.first
            if image != nil { return }
            // Пока едет крупная, видна маленькая из списка.
            if let small = await Covers.load(address, 144), !Task.isCancelled { image = small }
            if let found = await Covers.loadBig(address), !Task.isCancelled { image = found }
        }
    }
}

extension URL {
    /// Это можно загрузить снова — в резервную копию iPhone не кладём.
    mutating func skipBackup() {
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? setResourceValues(values)
    }
}

/// Строка списка с собственным именем: оно не меняется, когда соседние уходят, и не путается с именами
/// другого списка на том же экране. Одна песня бывает в плейлисте дважды — такие нумеруем.
struct Listed<Value>: Identifiable {
    let id: String
    let index: Int
    let value: Value
}

func listed(_ tracks: [Track], _ list: String = "") -> [Listed<Track>] { listed(tracks, list, \.key) }

func listed(_ items: [BrowseItem], _ list: String = "") -> [Listed<BrowseItem>] { listed(items, list) { "\($0.kind):\($0.id)" } }

private func listed<Value>(_ values: [Value], _ list: String, _ key: (Value) -> String) -> [Listed<Value>] {
    var seen: [String: Int] = [:]
    return values.enumerated().map { index, value in
        let name = key(value)
        seen[name, default: 0] += 1
        return Listed(id: "\(list)|\(name)|\(seen[name] ?? 0)", index: index, value: value)
    }
}

/// Размер текста, который растёт вместе с настройкой «Размер текста» в iPhone.
private struct TextSize: ViewModifier {
    @ScaledMetric private var size: CGFloat
    private let weight: Font.Weight

    init(_ size: CGFloat, _ weight: Font.Weight) {
        _size = ScaledMetric(wrappedValue: size, relativeTo: .body)
        self.weight = weight
    }

    func body(content: Content) -> some View { content.font(.system(size: size, weight: weight)) }
}

extension View {
    func textSize(_ size: CGFloat, _ weight: Font.Weight = .regular) -> some View { modifier(TextSize(size, weight)) }
}

/// Место под мини-плеер внизу страницы: иначе он закрывает последние строки. Сам он нарисован
/// поверх всей вкладки (RootView), и страницы о нём не знают.
struct MiniPlayerRoom: ViewModifier {
    @EnvironmentObject private var player: Player

    func body(content: Content) -> some View {
        content.safeAreaInset(edge: .bottom, spacing: 0) {
            if player.track != nil { Color.clear.frame(height: 70).allowsHitTesting(false) }
        }
    }
}

/// Песня в списке. Долгое нажатие — меню.
struct TrackRow: View {
    let track: Track
    var remove: (() -> Void)?      // в плейлисте, из которого её можно убрать
    let action: () -> Void
    @EnvironmentObject private var player: Player
    @EnvironmentObject private var downloads: Downloads

    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                Cover(address: track.thumbnail, size: 48)
                VStack(alignment: .leading, spacing: 3) {
                    Text(track.title).textSize(15).foregroundStyle(Palette.text)
                    if !track.artist.isEmpty { Text(track.artist).textSize(13).foregroundStyle(Palette.text2) }
                }.lineLimit(1)
                Spacer(minLength: 8)
                if downloads.done.contains(track.key) {
                    Image(systemName: "arrow.down.circle.fill").font(.system(size: 14)).foregroundStyle(Palette.accent)
                        .accessibilityLabel("Скачано")
                } else if downloads.isQueued(track) { ProgressView().controlSize(.small) }
                if let seconds = track.duration { Text(timeText(seconds)).textSize(13).foregroundStyle(Palette.text2) }
            }
            .padding(.horizontal, 16).padding(.vertical, 8)
            .background(player.track == track ? Palette.selected : .clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu { TrackMenu(track: track, remove: remove) }
    }
}

/// Карточка в ряду: альбом, плейлист, исполнитель (круглая) или песня — со значком «играть».
struct BrowseCard: View {
    let item: BrowseItem
    let action: () -> Void

    var body: some View {
        let card = Button(action: action) {
            VStack(alignment: .leading, spacing: 4) {
                Cover(address: item.thumbnail, size: 136, corner: item.kind == "artist" ? 68 : 6)
                    .overlay(alignment: .bottomTrailing) {
                        if item.track != nil {
                            Image(systemName: "play.fill").font(.system(size: 13)).foregroundStyle(.white)
                                .frame(width: 30, height: 30).background(.black.opacity(0.65), in: Circle()).padding(6)
                        }
                    }
                Text(item.title).textSize(14).foregroundStyle(Palette.text)
                Text(item.subtitle.isEmpty ? item.kindTitle : item.subtitle).textSize(12).foregroundStyle(Palette.text2)
            }
            .lineLimit(1).frame(width: 136, alignment: .leading)
        }.buttonStyle(.plain)
        if let track = item.track { card.contextMenu { TrackMenu(track: track) } } else { card }
    }
}

/// Ряд карточек, листается вбок.
struct CardRow: View {
    let items: [BrowseItem]
    let open: (BrowseItem) -> Void
    @ScaledMetric(relativeTo: .body) private var captions = 44.0   // две строки подписи

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            LazyHStack(alignment: .top, spacing: 12) {
                ForEach(listed(items)) { row in BrowseCard(item: row.value) { open(row.value) } }
            }
        }.contentMargins(.horizontal, 16, for: .scrollContent).frame(height: 140 + captions)
    }
}

/// Карточка строкой — в поиске с фильтром «Плейлисты», «Альбомы», «Исполнители».
struct BrowseRow: View {
    let item: BrowseItem
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                Cover(address: item.thumbnail, size: 60, corner: item.kind == "artist" ? 30 : 4)
                VStack(alignment: .leading, spacing: 3) {
                    Text(item.title).textSize(15).foregroundStyle(Palette.text)
                    Text(item.subtitle.isEmpty ? item.kindTitle : item.subtitle).textSize(13).foregroundStyle(Palette.text2)
                }.lineLimit(1)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 16).padding(.vertical, 8).contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
}

struct Chip: Identifiable, Hashable {
    let id: String
    let title: String
}

/// Ряд кнопок-фильтров: выбранная — белая.
struct ChipRow: View {
    let chips: [Chip]
    let selected: String
    let pick: (String) -> Void

    var body: some View {
        ScrollViewReader { row in
            buttons.onChange(of: selected, initial: true) { withAnimation { row.scrollTo(selected) } }  // выбранная — всегда на виду
        }
    }

    private var buttons: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(chips) { chip in
                    let on = chip.id == selected
                    Button { pick(chip.id) } label: {
                        Text(chip.title).textSize(14, .medium).foregroundStyle(on ? Palette.bg : Palette.text)
                            .padding(.horizontal, 14).padding(.vertical, 8)
                            .background(on ? Palette.text : .clear, in: Capsule())
                            .overlay(Capsule().stroke(on ? .clear : Palette.border))
                    }.buttonStyle(.plain)
                }
            }
        }.contentMargins(.horizontal, 16, for: .scrollContent)
    }
}

/// Кнопка-«таблетка»: «Слушать», «Вперемешку»…
struct PillButton: View {
    let title: String
    let icon: String
    var primary = true
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title, systemImage: icon).textSize(14, .semibold).lineLimit(1)
                .foregroundStyle(primary ? Palette.bg : Palette.text)
                .padding(.horizontal, 18).padding(.vertical, 11)
                .background(primary ? Palette.text : Palette.surface, in: Capsule())
        }.buttonStyle(.plain)
    }
}

/// Пустой экран или ошибка: значок, пояснение и, если есть смысл, «Ещё раз».
struct EmptyState: View {
    let icon: String
    let title: String
    let text: String
    var retry: (() -> Void)?

    var body: some View {
        VStack(spacing: 8) {
            Image(systemName: icon).font(.system(size: 44)).foregroundStyle(Palette.text3).padding(.bottom, 6)
            Text(title).font(.headline).foregroundStyle(Palette.text)
            Text(text).font(.subheadline).foregroundStyle(Palette.text2)
            if let retry { PillButton(title: "Ещё раз", icon: "arrow.clockwise", primary: false, action: retry).padding(.top, 8) }
        }
        .multilineTextAlignment(.center).padding(32).frame(maxWidth: .infinity)
    }
}

struct ScreenTitle: View {
    let text: String
    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text).textSize(28, .bold).foregroundStyle(Palette.text)
            .frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 16).padding(.top, 8)
    }
}
