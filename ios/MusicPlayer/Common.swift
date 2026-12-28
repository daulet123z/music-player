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
    private static let cache: NSCache<NSString, UIImage> = {
        let cache = NSCache<NSString, UIImage>()
        cache.countLimit = 600
        return cache
    }()

    static func cached(_ address: String, _ pixels: CGFloat) -> UIImage? { cache.object(forKey: "\(Int(pixels)) \(address)" as NSString) }

    /// pixels — сколько точек нужно по меньшей стороне: крупные уменьшаем, чтобы не держать их в памяти.
    static func load(_ address: String, _ pixels: CGFloat) async -> UIImage? {
        if let ready = cached(address, pixels) { return ready }
        guard let url = URL(string: address), let (data, response) = try? await URLSession.shared.data(from: url),
              (response as? HTTPURLResponse)?.statusCode ?? 200 < 400, let image = UIImage(data: data) else { return nil }
        let scale = pixels / max(1, min(image.size.width, image.size.height))
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        var ready = image
        if scale < 1 { ready = await image.byPreparingThumbnail(ofSize: size) ?? image }
        else { ready = await image.byPreparingForDisplay() ?? image }
        cache.setObject(ready, forKey: "\(Int(pixels)) \(address)" as NSString)
        return ready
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
            image = nil
            for candidate in Covers.big(address) {
                if let found = await Covers.load(candidate, 1200) { image = found; return }
            }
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
                    Text(track.title).font(.system(size: 15)).foregroundStyle(Palette.text)
                    Text(track.artist).font(.system(size: 13)).foregroundStyle(Palette.text2)
                }.lineLimit(1)
                Spacer(minLength: 8)
                if downloads.done.contains(track.key) {
                    Image(systemName: "arrow.down.circle.fill").font(.system(size: 14)).foregroundStyle(Palette.accent)
                } else if downloads.isQueued(track) { ProgressView().controlSize(.small) }
                if let seconds = track.duration { Text(timeText(seconds)).font(.system(size: 13)).foregroundStyle(Palette.text2) }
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
                Text(item.title).font(.system(size: 14)).foregroundStyle(Palette.text)
                Text(item.subtitle.isEmpty ? item.kindTitle : item.subtitle).font(.system(size: 12)).foregroundStyle(Palette.text2)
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

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            LazyHStack(alignment: .top, spacing: 12) {
                ForEach(Array(items.enumerated()), id: \.offset) { _, item in BrowseCard(item: item) { open(item) } }
            }.padding(.horizontal, 16)
        }.frame(height: 184)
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
                    Text(item.title).font(.system(size: 15)).foregroundStyle(Palette.text)
                    Text(item.subtitle.isEmpty ? item.kindTitle : item.subtitle).font(.system(size: 13)).foregroundStyle(Palette.text2)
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
                        Text(chip.title).font(.system(size: 14, weight: .medium)).foregroundStyle(on ? Palette.bg : Palette.text)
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
            Label(title, systemImage: icon).font(.system(size: 14, weight: .semibold)).lineLimit(1)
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
        Text(text).font(.system(size: 28, weight: .bold)).foregroundStyle(Palette.text)
            .frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 16).padding(.top, 8)
    }
}
