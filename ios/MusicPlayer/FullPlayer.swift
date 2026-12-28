import SwiftUI

/// Мини-плеер над нижней панелью. Нажать — большой плеер.
struct MiniPlayer: View {
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player

    var body: some View {
        if let track = player.track {
            VStack(spacing: 0) {
                HStack(spacing: 10) {
                    Button { app.showPlayer = true } label: {
                        HStack(spacing: 10) {
                            Cover(address: track.thumbnail, size: 44)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(track.title).textSize(14).foregroundStyle(Palette.text)
                                let line = player.error.isEmpty ? track.artist : player.error
                                if !line.isEmpty {
                                    Text(line).textSize(12).foregroundStyle(player.error.isEmpty ? Palette.text2 : Palette.like)
                                }
                            }.lineLimit(1)
                            Spacer(minLength: 0)
                        }.contentShape(Rectangle())
                    }.buttonStyle(.plain).accessibilityHint("Открыть плеер")
                    Button { player.toggle() } label: { PlayIcon(size: 22) }.frame(width: 44, height: 44)
                    Button { player.next() } label: { Label("Следующая", systemImage: "forward.fill").labelStyle(.iconOnly) }
                        .frame(width: 40, height: 44)
                }
                .foregroundStyle(Palette.text).padding(8)
                ProgressLine(clock: player.clock, duration: player.duration)
            }
            .background(Palette.surface).clipShape(RoundedRectangle(cornerRadius: 10))
            .padding(.horizontal, 8).padding(.vertical, 4)
        }
    }
}

private struct ProgressLine: View {
    @ObservedObject var clock: PlayClock
    let duration: Double

    var body: some View {
        GeometryReader { area in
            Palette.text.frame(width: duration > 0 ? area.size.width * min(1, clock.position / duration) : 0)
        }.frame(height: 2).background(Palette.border)
    }
}

/// «Играть» или «пауза»; пока песня грузится — крутилка.
struct PlayIcon: View {
    let size: CGFloat
    @EnvironmentObject private var player: Player

    var body: some View {
        // Нажали паузу, пока грузится, — показываем «играть»: песня откроется, но сама не зазвучит.
        if player.loading && player.wantsToPlay { ProgressView().accessibilityLabel("Загружается") }
        else {
            Image(systemName: player.playing ? "pause.fill" : "play.fill").font(.system(size: size))
                .accessibilityLabel(player.playing ? "Пауза" : "Играть")
        }
    }
}

/// Плеер на весь экран. Закрыть — стрелка или потянуть вниз.
struct FullPlayer: View {
    enum Panel { case cover, queue, lyrics }

    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player
    @State private var panel = Panel.cover

    var body: some View {
        VStack(spacing: 0) {
            top
            if let track = player.track {
                Group {
                    switch panel {
                    case .cover: BigCover(address: track.thumbnail)
                    case .queue: QueuePanel()
                    case .lyrics: LyricsPanel(track: track, clock: player.clock).id(track)
                    }
                }.frame(maxWidth: .infinity, maxHeight: .infinity).padding(.vertical, 12)
                titles(track)
                SeekBar(clock: player.clock).padding(.top, 10)
                controls.padding(.vertical, 14)
                Text(player.error).font(.footnote).foregroundStyle(Palette.like).lineLimit(2).multilineTextAlignment(.center)
            }
        }
        .padding(.horizontal, 24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Palette.bg.ignoresSafeArea())
        .onChange(of: app.playerPanel, initial: true) { if let wanted = app.playerPanel { panel = wanted } }
    }

    private var top: some View {
        HStack {
            Button { app.showPlayer = false } label: { icon("Свернуть", "chevron.down").font(.title3).frame(width: 44, height: 44) }
            Text("\(player.index + 1) из \(player.queue.count)").font(.footnote).foregroundStyle(Palette.text3)
            Spacer()
            switcher(.lyrics, "Текст песни", "quote.bubble")
            switcher(.queue, "Очередь", "list.bullet")
        }
        .foregroundStyle(Palette.text).contentShape(Rectangle())
        .gesture(DragGesture(minimumDistance: 30).onEnded { if $0.translation.height > 60 { app.showPlayer = false } })
    }

    /// Кнопка-значок; название читает VoiceOver.
    private func icon(_ title: String, _ name: String) -> some View { Label(title, systemImage: name).labelStyle(.iconOnly) }

    private func switcher(_ kind: Panel, _ title: String, _ name: String) -> some View {
        Button { withAnimation(.easeOut(duration: 0.2)) { panel = panel == kind ? .cover : kind } } label: {
            icon(title, name).font(.title3).foregroundStyle(panel == kind ? Palette.text : Palette.text3).frame(width: 44, height: 44)
        }.accessibilityAddTraits(panel == kind ? .isSelected : [])
    }

    private func titles(_ track: Track) -> some View {
        let liked = app.liked.contains(track.key)
        return HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(track.title).textSize(21, .bold).foregroundStyle(Palette.text)
                artist(track)
            }.lineLimit(1)
            Spacer(minLength: 8)
            Menu { TrackMenu(track: track) } label: { icon("Меню песни", "ellipsis").font(.title2).frame(width: 40, height: 44) }
            Button { app.toggleLike(track) } label: {
                icon(liked ? "Убрать из понравившихся" : "Нравится", liked ? "heart.fill" : "heart").font(.title2).foregroundStyle(liked ? Palette.like : Palette.text)
                    .frame(width: 40, height: 44)
            }
        }.foregroundStyle(Palette.text)
    }

    /// Нажатие открывает страницу исполнителя; если их несколько — спрашивает, кого.
    @ViewBuilder private func artist(_ track: Track) -> some View {
        let links = track.artistLinks
        let label = Text(track.artist).textSize(16).foregroundStyle(Palette.text2)
        if links.count == 1 {
            Button { open(track, links[0]) } label: { label }
        } else {
            Menu {
                ForEach(Array(links.enumerated()), id: \.offset) { _, link in Button(link.name) { open(track, link) } }
            } label: { label }
        }
    }

    private func open(_ track: Track, _ link: (name: String, id: String)) {
        app.open(.artist(source: track.source, id: link.id, name: link.name))
    }

    private var controls: some View {
        HStack {
            Button { player.toggleShuffle() } label: { icon("Вперемешку", "shuffle").font(.title3) }
                .foregroundStyle(player.shuffled ? Palette.text : Palette.text3)
                .accessibilityValue(player.shuffled ? "включено" : "выключено")
            Spacer()
            Button { player.previous() } label: { icon("Предыдущая", "backward.end.fill").font(.title) }
            Spacer()
            Button { player.toggle() } label: {
                PlayIcon(size: 30).foregroundStyle(Palette.bg).tint(Palette.bg).frame(width: 72, height: 72).background(Palette.text, in: Circle())
            }
            Spacer()
            Button { player.next() } label: { icon("Следующая", "forward.end.fill").font(.title) }
            Spacer()
            Button { player.cycleRepeat() } label: { icon("Повтор", player.repeatMode == .one ? "repeat.1" : "repeat").font(.title3) }
                .foregroundStyle(player.repeatMode == .off ? Palette.text3 : Palette.text)
                .accessibilityValue(player.repeatMode == .off ? "выключен" : player.repeatMode == .all ? "вся очередь" : "одна песня")
        }.foregroundStyle(Palette.text)
    }
}

/// Полоса перемотки. Пока палец на ней — показываем его место, а перематываем, когда отпустил.
private struct SeekBar: View {
    @ObservedObject var clock: PlayClock
    @EnvironmentObject private var player: Player
    @State private var wanted: Double?
    @State private var dragging = false

    var body: some View {
        let duration = max(player.duration, 1)
        let shown = min(wanted ?? clock.position, duration)
        VStack(spacing: 2) {
            // VoiceOver двигает ползунок, не «берясь» за него, — тогда перематываем сразу.
            Slider(value: Binding { shown } set: { if dragging { wanted = $0 } else { player.seek($0) } }, in: 0...duration) { editing in
                dragging = editing
                if !editing, let place = wanted {
                    player.seek(place)
                    wanted = nil
                }
            }
            .tint(Palette.accent).disabled(player.duration <= 0)
            .accessibilityLabel("Место в песне").accessibilityValue(timeText(shown))
            HStack {
                Text(timeText(shown))
                Spacer()
                Text(player.duration > 0 ? timeText(player.duration) : "")
            }.font(.caption).monospacedDigit().foregroundStyle(Palette.text2)
        }
    }
}

/// Очередь: что играет и что дальше; нажатие — перейти. Сверху — автоплей.
private struct QueuePanel: View {
    @EnvironmentObject private var player: Player

    var body: some View {
        VStack(spacing: 8) {
            Toggle(isOn: Binding { player.autoplay } set: { player.setAutoplay($0) }) {
                Text("Автоплей").textSize(15).foregroundStyle(Palette.text)
                Text("Похожие треки, когда очередь кончится").textSize(12).foregroundStyle(Palette.text2)
            }.tint(Palette.accent)
            ScrollViewReader { list in
                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(Array(player.queue.enumerated()), id: \.offset) { i, track in row(i, track).id(i) }
                    }
                }.onAppear { list.scrollTo(player.index, anchor: .top) }
            }
        }
    }

    private func row(_ i: Int, _ track: Track) -> some View {
        Button { player.skip(to: i) } label: {
            HStack(spacing: 10) {
                Cover(address: track.thumbnail, size: 40)
                VStack(alignment: .leading, spacing: 2) {
                    Text(track.title).textSize(14).foregroundStyle(i < player.index ? Palette.text3 : Palette.text)
                    if !track.artist.isEmpty { Text(track.artist).textSize(12).foregroundStyle(Palette.text2) }
                }.lineLimit(1)
                Spacer(minLength: 0)
            }
            .padding(6).background(i == player.index ? Palette.selected : .clear, in: RoundedRectangle(cornerRadius: 6))
            .contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
}

/// Текст песни: звучащая строка подсвечена и сама держится в середине; нажать на строку — перемотать туда.
private struct LyricsPanel: View {
    let track: Track
    @ObservedObject var clock: PlayClock
    @EnvironmentObject private var app: AppState
    @EnvironmentObject private var player: Player
    @State private var lyrics: Lyrics?
    @State private var status = "loading"          // loading / ok / none / error
    @State private var shift = 0.0                  // + — текст позже
    @State private var touched = Date.distantPast   // листают сами — на время не прокручиваем

    var body: some View {
        VStack(spacing: 4) {
            if let lyrics, status == "ok" {
                lines(lyrics)
                HStack {
                    Text(lyrics.source).font(.caption2).foregroundStyle(Palette.text3)
                    Spacer()
                    if lyrics.synced { shifter }
                }
            } else if status == "loading" {
                ProgressView()
            } else {
                Text(status == "error" ? "Текст не загрузился — нет сети?" : "Текст этой песни не нашёлся").foregroundStyle(Palette.text2)
            }
        }
        .task {
            do {
                let found = try await app.loadLyrics(track)
                (lyrics, shift) = (found, found?.shift ?? 0)
                status = found?.lines.isEmpty == false ? "ok" : "none"
            } catch { status = "error" }
        }
    }

    private func lines(_ lyrics: Lyrics) -> some View {
        let current = lyrics.synced ? lyrics.lines.lastIndex { ($0.time ?? .infinity) <= clock.position - shift } ?? -1 : -1
        return ScrollViewReader { list in
            ScrollView(showsIndicators: false) {
                LazyVStack(alignment: .leading, spacing: lyrics.synced ? 16 : 6) {
                    ForEach(Array(lyrics.lines.enumerated()), id: \.offset) { i, line in
                        Text(line.text.trimmingCharacters(in: .whitespaces).isEmpty ? "♪" : line.text)
                            .textSize(lyrics.synced ? 22 : 18, lyrics.synced ? .bold : .regular)
                            .foregroundStyle(!lyrics.synced || i == current ? Palette.text : i < current ? Palette.text2 : Palette.text3)
                            .frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                            .onTapGesture {
                                guard let time = line.time else { return }
                                touched = .distantPast
                                player.seek(max(0, time + shift))
                            }
                            .id(i)
                    }
                }.padding(.vertical, 24).animation(.easeOut(duration: 0.3), value: current)
            }
            .simultaneousGesture(DragGesture().onChanged { _ in touched = Date() })
            .onChange(of: current, initial: true) {
                guard current >= 0, Date().timeIntervalSince(touched) > 4 else { return }
                withAnimation(.easeInOut(duration: 0.4)) { list.scrollTo(current, anchor: .center) }
            }
        }
    }

    private var shifter: some View {
        HStack(spacing: 14) {
            Button("−0,5 с") { move(shift - 0.5) }.accessibilityLabel("Текст раньше на полсекунды")
            Button(shift == 0 ? "сдвиг 0" : "сдвиг " + String(format: "%+.1f", shift).replacingOccurrences(of: ".", with: ",")) { move(0) }
                .foregroundStyle(shift == 0 ? Palette.text3 : Palette.text)
            Button("+0,5 с") { move(shift + 0.5) }.accessibilityLabel("Текст позже на полсекунды")
        }.font(.footnote).foregroundStyle(Palette.text2)
    }

    private func move(_ value: Double) {
        let rounded = (value * 10).rounded() / 10
        shift = rounded
        Task { try? await Core.setLyricsShift(track, rounded) }
    }
}
