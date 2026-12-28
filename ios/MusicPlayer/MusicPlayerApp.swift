import SwiftUI

/// Поиск и игра через общий код на Python; остальные экраны — этап I4 из docs/IOS_PLAN.md.
@main
struct MusicPlayerApp: App {
    var body: some Scene {
        WindowGroup { SearchView() }
    }
}

@MainActor
final class SearchModel: ObservableObject {
    @Published var query = ""
    @Published var source = "ytmusic"
    @Published private(set) var tracks: [Track] = []
    @Published private(set) var busy = true
    @Published private(set) var error = ""
    @Published private(set) var python = ""     // версия; пусто — ещё не запустился

    func start() async {
        do { python = try await Core.start() } catch { self.error = error.localizedDescription }
        busy = false
    }

    func search() async {
        let text = query.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty, !python.isEmpty else { return }
        let asked = source
        (busy, error, tracks) = (true, "", [])
        do {
            let found = try await Core.search(asked, text)
            guard asked == source else { return }
            tracks = found
            if found.isEmpty { error = "Ничего не нашлось" }
        } catch { self.error = error.localizedDescription }
        busy = false
    }
}

struct SearchView: View {
    @StateObject private var model = SearchModel()
    @StateObject private var player = Player()

    var body: some View {
        VStack(spacing: 0) {
            TextField("Песня, исполнитель, альбом", text: $model.query)
                .textFieldStyle(.roundedBorder).submitLabel(.search).autocorrectionDisabled()
                .onSubmit { Task { await model.search() } }
                .padding([.horizontal, .top])
            Picker("", selection: $model.source) {
                Text("YouTube Music").tag("ytmusic")
                Text("SoundCloud").tag("soundcloud")
            }
            .pickerStyle(.segmented).padding()
            .onChange(of: model.source) { if !Probe.wanted { Task { await model.search() } } }
            if model.busy { ProgressView().padding() }
            if !model.error.isEmpty { Text(model.error).foregroundStyle(.secondary).padding() }
            List(Array(model.tracks.enumerated()), id: \.offset) { i, track in
                Button { player.play(model.tracks, at: i) } label: { TrackRow(track: track, current: track == player.track) }
                    .listRowBackground(Color.black)
            }
            .listStyle(.plain)
            if let track = player.track { MiniPlayer(track: track, player: player) }
            else if !model.python.isEmpty { Text("Python \(model.python)").font(.caption).foregroundStyle(.tertiary).padding(8) }
        }
        .background(Color.black.ignoresSafeArea())
        .preferredColorScheme(.dark)
        .task {
            await model.start()
            if Probe.wanted { await Probe.run(model, player) }
        }
    }
}

struct TrackRow: View {
    let track: Track
    let current: Bool

    var body: some View {
        HStack(spacing: 12) {
            AsyncImage(url: URL(string: track.thumbnail)) { $0.resizable().scaledToFill() } placeholder: { Color(white: 0.16) }
                .frame(width: 48, height: 48).clipShape(RoundedRectangle(cornerRadius: 4))
            VStack(alignment: .leading, spacing: 3) {
                Text(track.title).foregroundStyle(current ? .red : .white).lineLimit(1)
                Text(track.artist).font(.footnote).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer()
            if let seconds = track.duration { Text(clock(seconds)).font(.footnote).foregroundStyle(.secondary) }
        }
    }
}

struct MiniPlayer: View {
    let track: Track
    @ObservedObject var player: Player

    var body: some View {
        HStack {
            VStack(alignment: .leading) {
                Text(track.title).lineLimit(1)
                Text(player.error.isEmpty ? "\(track.artist) • \(clock(player.position))" : player.error)
                    .font(.footnote).foregroundStyle(player.error.isEmpty ? Color.secondary : Color.red).lineLimit(2)
            }
            Spacer()
            HStack(spacing: 22) {
                Button { player.previous() } label: { Image(systemName: "backward.fill") }
                if player.loading { ProgressView() }
                else { Button { player.toggle() } label: { Image(systemName: player.playing ? "pause.fill" : "play.fill").font(.title2) } }
                Button { player.next() } label: { Image(systemName: "forward.fill") }
            }.tint(.white)
        }
        .padding().background(Color(white: 0.13))
    }
}

func clock(_ seconds: Double) -> String {
    let s = seconds.isFinite ? Int(seconds) : 0
    return String(format: "%d:%02d", s / 60, s % 60)
}
