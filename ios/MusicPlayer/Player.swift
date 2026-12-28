import AVFoundation
import Combine

/// Проигрыватель: пока одна песня, без очереди (очередь и экран блокировки — этап I3).
@MainActor
final class Player: ObservableObject {
    @Published private(set) var track: Track?
    @Published private(set) var playing = false
    @Published private(set) var loading = false
    @Published private(set) var position = 0.0
    @Published private(set) var error = ""

    private let player = AVPlayer()
    private var watching: Set<AnyCancellable> = []
    private var request = 0

    init() {
        player.publisher(for: \.timeControlStatus).receive(on: DispatchQueue.main)
            .sink { [weak self] in self?.playing = $0 == .playing }.store(in: &watching)
        player.addPeriodicTimeObserver(forInterval: CMTime(value: 1, timescale: 2), queue: .main) { [weak self] time in
            MainActor.assumeIsolated { self?.position = time.seconds }
        }
    }

    func play(_ track: Track) async {
        request += 1
        let mine = request
        player.pause()
        (self.track, error, position, loading) = (track, "", 0, true)
        do {
            let stream = try await Core.resolve(track)
            guard mine == request else { return }  // пока грузилась, включили другую
            guard let url = stream.offline ? URL(fileURLWithPath: stream.uri) : URL(string: stream.uri) else {
                throw CoreError(message: "Площадка прислала негодную ссылку")
            }
            try AVAudioSession.sharedInstance().setCategory(.playback)
            try AVAudioSession.sharedInstance().setActive(true)
            // Без этих заголовков YouTube может отказать.
            let item = AVPlayerItem(asset: AVURLAsset(url: url, options: ["AVURLAssetHTTPHeaderFieldsKey": stream.headers]))
            item.publisher(for: \.status).receive(on: DispatchQueue.main).sink { [weak self, weak item] status in
                guard let self, mine == self.request, status != .unknown else { return }
                self.loading = false
                if status == .failed { self.error = item?.error?.localizedDescription ?? "Песня не открылась" }
            }.store(in: &watching)
            player.replaceCurrentItem(with: item)
            player.play()
        } catch {
            guard mine == request else { return }
            (loading, self.error) = (false, error.localizedDescription)
        }
    }

    func toggle() { playing ? player.pause() : player.play() }
}
