import AVFoundation
import Combine
import MediaPlayer
import UIKit

/// Место в песне — отдельно от Player: меняется четыре раза в секунду, и перерисовывать
/// из-за этого все списки, которые смотрят на Player, незачем.
@MainActor
final class PlayClock: ObservableObject {
    @Published fileprivate(set) var position = 0.0
}

/// Проигрыватель: очередь, игра с выключенным экраном, экран блокировки и наушники.
/// Правила — как на Android (PlaybackService.kt): автоплей, повтор после протухшей ссылки,
/// ожидание сети, пропуск не больше трёх песен подряд, запись в историю.
@MainActor
final class Player: ObservableObject {
    enum Repeat { case off, all, one }

    @Published private(set) var queue: [Track] = []
    @Published private(set) var index = -1
    @Published private(set) var playing = false
    @Published private(set) var loading = false
    @Published private(set) var buffering = false     // AVPlayer ждёт данных: песня начинается или связь медленная
    @Published private(set) var wantsToPlay = false   // человек хочет слушать: загрузится, вернётся сеть, кончится звонок — играем
    @Published private(set) var error = ""
    @Published private(set) var repeatMode = Repeat.off
    @Published private(set) var autoplay = true
    @Published private(set) var shuffled = false
    @Published private var stream: SoundStream?       // что сейчас в AVPlayer; nil — ссылка ещё ищется

    var track: Track? { queue.indices.contains(index) ? queue[index] : nil }
    /// Играет или вот-вот заиграет: кнопка — «пауза», а не «играть».
    var active: Bool { wantsToPlay && (playing || loading || buffering) }
    /// Длина самой записи: у песни Spotify она бывает не такой, как написано в Spotify.
    var duration: Double { (stream == nil ? track?.duration : stream?.duration) ?? itemDuration }
    let clock = PlayClock()
    private(set) var position: Double {
        get { clock.position }
        set { clock.position = newValue }
    }

    /// Откуда брать ссылку на звук; самопроверка подставляет свой файл.
    var resolve: (Track) async throws -> SoundStream = Core.resolve

    private let player = AVPlayer()
    private var watching: Set<AnyCancellable> = []
    private var itemWatch: AnyCancellable?
    private var request = 0            // номер запуска: ответы на прежние не нужны
    private var retriedAt: Double?     // место, с которого эту песню уже открывали заново
    private var skipped = 0            // сколько песен подряд не открылось
    private var noted = false          // это прослушивание уже записано в историю
    private var ended = false          // очередь доиграла; придут похожие — продолжим с них
    private var seed: Track?           // для какой песни уже подбирали похожие
    private var original: [Track] = [] // порядок до «вперемешку»
    private var order: [Int] = []      // пока вперемешку: какое место в original у каждой песни очереди
    private var waiting: Task<Void, Never>?      // ждём возвращения сети
    private var watchdog: Task<Void, Never>?     // не застряла ли подгрузка
    private var failedRequest = -1     // о неудаче этого запуска уже знаем: AVPlayer сообщает о ней и дважды
    private var silentSince = Date()   // когда замолчал звук или человек что-то нажал
    private var opening: BackgroundTime?         // песня открывается: звука ещё нет, а засыпать нельзя
    private var artwork: (url: String, image: MPMediaItemArtwork)?
    private var artworkAsked = ""
    private var saving: Task<Void, Never>?
    private var savedQueue: [String] = []   // Track.key того, что уже в базе
    private var savedPosition = 0.0

    init() {
        player.automaticallyWaitsToMinimizeStalling = true
        player.publisher(for: \.timeControlStatus).receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.statusChanged() }.store(in: &watching)
        player.addPeriodicTimeObserver(forInterval: CMTime(value: 1, timescale: 4), queue: .main) { [weak self] time in
            MainActor.assumeIsolated { self?.tick(time.seconds) }
        }
        let center = NotificationCenter.default
        center.publisher(for: AVPlayerItem.didPlayToEndTimeNotification).receive(on: DispatchQueue.main)
            .sink { [weak self] note in
                guard let self, note.object as? AVPlayerItem === self.player.currentItem else { return }
                self.finished()
            }.store(in: &watching)
        center.publisher(for: AVPlayerItem.failedToPlayToEndTimeNotification).receive(on: DispatchQueue.main)
            .sink { [weak self] note in
                guard let self, let item = note.object as? AVPlayerItem, item === self.player.currentItem else { return }
                self.failed(item.error?.localizedDescription ?? "Звук оборвался")
            }.store(in: &watching)
        center.publisher(for: UIApplication.willEnterForegroundNotification).receive(on: DispatchQueue.main)
            .sink { [weak self] _ in
                guard let self else { return }
                if self.wantsToPlay, !self.playing, self.tooLate { self.pause() }
            }.store(in: &watching)
        center.publisher(for: AVAudioSession.interruptionNotification).receive(on: DispatchQueue.main)
            .sink { [weak self] in self?.interrupted($0) }.store(in: &watching)
        center.publisher(for: AVAudioSession.routeChangeNotification).receive(on: DispatchQueue.main)
            .sink { [weak self] in self?.routeChanged($0) }.store(in: &watching)
        setUpRemote()
    }

    // MARK: - Команды

    /// Играть список с песни start; весь список становится очередью.
    func play(_ tracks: [Track], at start: Int) {
        guard tracks.indices.contains(start) else { return }
        (queue, original, order, shuffled, seed, skipped) = (tracks, [], [], false, nil, 0)
        silentSince = Date()
        open(start)
    }

    func toggle() { active ? pause() : resume() }

    func pause() {
        (wantsToPlay, ended) = (false, false)
        if waiting != nil { stopWaiting(); error = "" }
        player.pause()
        settled()
        showNowPlaying()
    }

    func resume() {
        guard track != nil else { return }
        (wantsToPlay, ended, silentSince) = (true, false, Date())
        if loading {   // ссылка ещё ищется — песню запустит load(); уже в плеере — пускаем сами
            if stream != nil { startSound() }
        } else if stream == nil || !error.isEmpty {
            open(index, from: position)
        } else {
            startSound()
        }
    }

    func next() { if let i = following(auto: false) { skip(to: i) } }

    /// Как на ПК: в начале песни — к предыдущей, дальше 3 с — в начало этой.
    func previous() {
        if position > 3 || index <= 0 { seek(0) } else { skip(to: index - 1) }
    }

    /// Пока песня грузится, запоминаем место: load() начнёт с него.
    func seek(_ seconds: Double) {
        position = seconds
        guard stream != nil else { return }
        player.seek(to: CMTime(seconds: seconds, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] _ in
            Task { @MainActor in self?.showNowPlaying() }
        }
    }

    /// Сразу после текущей. Очередь пуста — просто сыграть.
    func playNext(_ track: Track) { insert(track, at: index + 1) }

    /// В конец очереди.
    func addToQueue(_ track: Track) { insert(track, at: queue.count) }

    private func insert(_ track: Track, at place: Int) {
        guard self.track != nil else { play([track], at: 0); return }
        queue.insert(track, at: place)
        if shuffled {
            order.insert(original.count, at: place)
            original.append(track)
        }
        if place == index + 1 { prepareNext() }
        remember()
    }

    /// Песне Spotify выбрали другую запись: если это она — дальше играть новую.
    func reload(_ track: Track) {
        guard self.track == track else { return }
        (retriedAt, silentSince) = (nil, Date())
        open(index, again: true)   // стояла на паузе — откроется, но сама не заиграет
    }

    /// Песня очереди по номеру.
    func skip(to i: Int) {
        guard queue.indices.contains(i) else { return }
        (skipped, silentSince) = (0, Date())
        open(i)
    }

    /// Повтор: выкл -> вся очередь -> одна песня -> выкл.
    func cycleRepeat() { setRepeat(repeatMode == .off ? .all : repeatMode == .all ? .one : .off) }

    func setRepeat(_ mode: Repeat) {
        repeatMode = mode
        if playing { prepareNext() }   // повтор выключили на последней песне — пора искать похожие
    }

    func loadSettings() async { autoplay = await Core.setting("autoplay", as: Bool.self) ?? true }

    func setAutoplay(_ on: Bool) {
        autoplay = on
        Task { await Core.setSetting("autoplay", value: on) }
        if on, playing || ended { seed = nil; prepareNext() }
    }

    /// Вперемешку: играющая остаётся на месте, перемешивается то, что после неё.
    func toggleShuffle() {
        guard track != nil else { return }
        if shuffled {
            // Место берём по номеру, а не ищем песню: она бывает в очереди и дважды.
            (queue, index) = (original, order[index])
            (original, order) = ([], [])
        } else {
            original = queue
            order = Array(0...index) + Array((index + 1)..<queue.count).shuffled()
            queue = order.map { original[$0] }
        }
        shuffled.toggle()
        if playing { prepareNext() }
        remember()
    }

    // MARK: - Продолжить в следующий раз

    private struct Place: Codable { var index: Int; var position_ms: Double }

    /// Очередь и место прошлого раза. Сама не играет — ждёт кнопки.
    func restore() async {
        guard let tracks = try? await Core.loadQueue(), !tracks.isEmpty, queue.isEmpty else { return }
        let place = await Core.setting("queue_position", as: Place.self)
        queue = tracks
        index = min(max(place?.index ?? 0, 0), tracks.count - 1)
        position = max(0, (place?.position_ms ?? 0) / 1000)
        showNowPlaying()
    }

    /// Сохранить чуть погодя: перемен подряд бывает много.
    private func remember() {
        saving?.cancel()
        saving = Task {
            try? await Task.sleep(for: .seconds(1))
            if !Task.isCancelled { await save() }
        }
    }

    func save() async {
        guard track != nil else { return }
        let (tracks, place) = (queue, Place(index: index, position_ms: position * 1000))
        savedPosition = position
        let keys = tracks.map(\.key)
        if keys != savedQueue, (try? await Core.saveQueue(tracks)) != nil { savedQueue = keys }
        await Core.setSetting("queue_position", value: place)
    }

    // MARK: - Запуск песни

    /// again — та же песня ещё раз после сбоя: что нажал человек (пауза!), остаётся в силе.
    private func open(_ i: Int, from start: Double = 0, again: Bool = false) {
        request += 1
        let mine = request
        let track = queue[i]
        stopWaiting()
        unload()   // иначе ▶ с экрана блокировки включила бы прежнюю песню под названием новой
        if !again { (wantsToPlay, retriedAt) = (true, nil) }
        if start == 0 { noted = false }
        (index, position, loading, error, ended) = (i, start, true, "", false)
        let time = BackgroundTime()
        opening?.end()
        opening = time
        remember()
        showNowPlaying()
        Task {
            do {
                let stream = try await resolve(track)
                guard mine == request else { return }  // пока грузилась, включили другую
                try load(stream, mine)
            } catch {
                if mine == request { failed(error.localizedDescription) }
            }
        }
    }

    private func load(_ stream: SoundStream, _ mine: Int) throws {
        guard let url = stream.offline ? URL(fileURLWithPath: stream.uri) : URL(string: stream.uri) else {
            throw CoreError(message: "Площадка прислала негодную ссылку")
        }
        try? AVAudioSession.sharedInstance().setCategory(.playback)
        // Без этих заголовков YouTube может отказать.
        let item = AVPlayerItem(asset: AVURLAsset(url: url, options: ["AVURLAssetHTTPHeaderFieldsKey": stream.headers]))
        itemWatch = item.publisher(for: \.status).receive(on: DispatchQueue.main).sink { [weak self, weak item] status in
            guard let self, let item, mine == self.request else { return }
            if status == .readyToPlay { self.ready(item) }
            if status == .failed { self.failed(item.error?.localizedDescription ?? "Песня не открылась") }
        }
        self.stream = stream
        player.replaceCurrentItem(with: item)
        if position > 0 { player.seek(to: CMTime(seconds: position, preferredTimescale: 600)) }  // перемотать могли, пока грузилась
        if tooLate { wantsToPlay = false }
        if wantsToPlay { startSound() } else { settled() }  // пока грузилась, могли нажать паузу
    }

    /// Больше десяти минут тишины: нас усыпляли или долго не было сети. Сама музыка уже не включится —
    /// она заиграла бы внезапно, когда человек просто открыл плеер.
    private var tooLate: Bool { Date().timeIntervalSince(silentSince) > 600 }

    private func unload() {
        if playing { silentSince = Date() }
        watchdog?.cancel()
        player.pause()
        itemWatch = nil
        stream = nil
        player.replaceCurrentItem(with: nil)
    }

    /// Во время звонка система звук не отдаёт. Это не ошибка песни: кончится — interrupted() продолжит.
    private func startSound() {
        do { try AVAudioSession.sharedInstance().setActive(true) } catch { settled(); return }
        player.play()
    }

    /// Открытие закончилось — играем, стоим или сдались: приложение можно усыплять.
    private func settled() {
        opening?.end()
        opening = nil
    }

    private var itemDuration: Double {
        let seconds = player.currentItem?.duration.seconds ?? 0
        return seconds.isFinite ? seconds : 0
    }

    private func ready(_ item: AVPlayerItem) {
        loading = false
        // У звука YouTube AVPlayer, бывает, считает длину вдвое больше настоящей и потом
        // молчит вторую половину. Настоящую длину знает площадка — на ней и заканчиваем.
        if let real = stream?.duration, real > 0, itemDuration > real * 1.5 {
            item.forwardPlaybackEndTime = CMTime(seconds: real, preferredTimescale: 600)
        }
        showNowPlaying()
    }

    private func failed(_ message: String) {
        print("Песня не открылась: \(message)")
        guard let track, failedRequest != request else { return }
        failedRequest = request
        let (mine, place, local) = (request, position, stream?.offline == true)
        loading = true
        if opening?.expired != false { opening = BackgroundTime() }   // звук оборвался — не дать нас усыпить раньше времени
        Task {
            // Нет связи — песня ни при чём: остаёмся на ней и ждём. Скачанной сеть не нужна.
            if !local {
                let works = await Internet.shared.works()
                guard mine == request else { return }
                if !works { waitForInternet(); return }
            }
            if retriedAt == nil {  // часто виновата протухшая ссылка: берём новую и продолжаем с того же места
                retriedAt = place
                try? await Core.forget(track)
                if mine == request { open(index, from: position, again: true) }
                return
            }
            (loading, error) = (false, message)
            unload()
            settled()
            guard wantsToPlay else { return }
            skipped += 1
            if skipped <= 3, let i = following(auto: true), i != index { open(i) } else { wantsToPlay = false }
        }
    }

    /// Метро, лифт: та же песня с того же места, как только связь вернётся (ждём не дольше 10 минут).
    /// С выключенным экраном iOS может нас усыпить — тогда ждать продолжим, когда плеер откроют.
    private func waitForInternet() {
        (loading, error) = (false, "Нет интернета, жду связь")
        unload()
        showNowPlaying()
        waiting = Task {
            while wantsToPlay, !tooLate {
                try? await Task.sleep(for: .seconds(2))
                guard !Task.isCancelled else { return }
                let works = await Internet.shared.works()
                guard !Task.isCancelled else { return }
                if works, wantsToPlay, !tooLate { open(index, from: position); return }
            }
            (waiting, wantsToPlay, error) = (nil, false, "Нет интернета")
            settled()
        }
    }

    private func stopWaiting() {
        waiting?.cancel()
        waiting = nil
    }

    /// Связь оборвалась, а AVPlayer об этом молчит и ждёт данных вечно. Раз в 20 с смотрим,
    /// прибавилось ли загруженного: медленно, но едет — не мешаем.
    private func watchBuffering() {
        watchdog?.cancel()
        guard buffering, wantsToPlay else { return }
        watchdog = Task {
            var had = loadedEnd
            while true {
                try? await Task.sleep(for: .seconds(20))
                guard !Task.isCancelled, buffering, wantsToPlay else { return }
                if loadedEnd <= had { failed("Звук не приходит"); return }
                had = loadedEnd
            }
        }
    }

    private var loadedEnd: Double { player.currentItem?.loadedTimeRanges.last?.timeRangeValue.end.seconds ?? 0 }

    private func finished() {
        if let i = following(auto: true) { open(i); return }
        // Очередь кончилась. Песню убираем: ▶ начнёт её сначала. Похожие могли ещё не прийти — придут, продолжим с них.
        unload()
        (wantsToPlay, ended, position) = (false, true, 0)
        remember()
        showNowPlaying()
        prepareNext()
    }

    /// Какая песня дальше; auto — эта доиграла сама (тогда «повтор одной» включает её же).
    private func following(auto: Bool) -> Int? {
        if auto && repeatMode == .one { return index }
        if index + 1 < queue.count { return index + 1 }
        return repeatMode == .all && !queue.isEmpty ? 0 : nil
    }

    // MARK: - Что происходит, пока играет

    /// Смотрим на то, что сейчас, а не на пришедшее значение: оно могло быть ещё от прежней песни.
    private func statusChanged() {
        let status = player.timeControlStatus
        if playing, status != .playing { silentSince = Date() }
        playing = status == .playing
        let waits = stream != nil && status == .waitingToPlayAtSpecifiedRate
        if waits != buffering {
            buffering = waits
            watchBuffering()
        }
        if playing {
            (loading, error, skipped) = (false, "", 0)
            settled()
            prepareNext()
        } else if status == .paused { remember() }
        showNowPlaying()
    }

    private func tick(_ seconds: Double) {
        guard !loading, stream != nil, seconds.isFinite else { return }
        position = seconds
        if abs(seconds - savedPosition) > 10 {   // приложение могут закрыть и на середине песни
            savedPosition = seconds
            remember()
        }
        // После сбоя играет уже полминуты — следующий сбой снова заслуживает второй попытки.
        if let place = retriedAt, seconds > place + 30 { retriedAt = nil }
        // Послушали, а не пролистнули — в историю. То же правило, что в player/history.py.
        if playing, !noted, let track, seconds >= min(30, duration > 0 ? duration / 2 : 30) {
            noted = true
            Task { try? await Core.addPlay(track) }
        }
    }

    /// Ссылку на следующую берём заранее — ядро её запомнит; кончается очередь — подбираем похожие.
    private func prepareNext() {
        guard let track else { return }
        if index + 1 < queue.count {
            let next = queue[index + 1]
            Task { _ = try? await resolve(next) }
        } else if repeatMode == .off, autoplay, seed != track {
            seed = track
            Task {
                let time = BackgroundTime()   // песня могла уже кончиться, а с нею и звук
                defer { time.end() }
                do {
                    let found = try await Core.related(track)
                    guard self.track == track, index == queue.count - 1 else { return }  // очередь тем временем сменили
                    append(found)
                    guard index + 1 < queue.count else { return }
                    if ended { open(index + 1) } else { _ = try? await resolve(queue[index + 1]) }
                } catch {
                    if seed == track { seed = nil }   // не вышло — спросим ещё раз
                }
            }
        }
    }

    private func append(_ found: [Track]) {
        let known = Set(queue.map(\.key))
        let fresh = found.filter { !known.contains($0.key) }
        queue += fresh
        if shuffled {
            order += original.count..<(original.count + fresh.count)
            original += fresh
        }
        remember()
    }

    /// Звонок или другая программа забрали звук; вернули — продолжаем, если играли.
    private func interrupted(_ note: Notification) {
        guard let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt,
              AVAudioSession.InterruptionType(rawValue: raw) == .ended else { return }
        let options = AVAudioSession.InterruptionOptions(rawValue: note.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0)
        if wantsToPlay && options.contains(.shouldResume) { resume() }
    }

    /// Наушники отключились — пауза, даже если песня ещё грузится: иначе она включилась бы через динамик.
    private func routeChanged(_ note: Notification) {
        let raw = note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt ?? 0
        if AVAudioSession.RouteChangeReason(rawValue: raw) == .oldDeviceUnavailable { pause() }
    }

    // MARK: - Экран блокировки и наушники

    private func setUpRemote() {
        let remote = MPRemoteCommandCenter.shared()
        func on(_ command: MPRemoteCommand, _ action: @escaping @MainActor (Player) -> Void) {
            command.addTarget { [weak self] _ in
                MainActor.assumeIsolated { if let self { action(self) } }
                return .success
            }
        }
        on(remote.playCommand) { $0.resume() }
        on(remote.pauseCommand) { $0.pause() }
        on(remote.togglePlayPauseCommand) { $0.toggle() }
        on(remote.nextTrackCommand) { $0.next() }
        on(remote.previousTrackCommand) { $0.previous() }
        remote.changePlaybackPositionCommand.addTarget { [weak self] event in
            guard let event = event as? MPChangePlaybackPositionCommandEvent else { return .commandFailed }
            MainActor.assumeIsolated { self?.seek(event.positionTime) }
            return .success
        }
    }

    private func showNowPlaying() {
        guard let track else { MPNowPlayingInfoCenter.default().nowPlayingInfo = nil; return }
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: track.title,
            MPMediaItemPropertyArtist: track.artist,
            MPMediaItemPropertyAlbumTitle: track.album,
            MPMediaItemPropertyPlaybackDuration: duration,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: position,
            MPNowPlayingInfoPropertyPlaybackRate: active ? 1.0 : 0.0,   // по ней iOS рисует ⏸ или ▶
        ]
        if let artwork, artwork.url == track.thumbnail { info[MPMediaItemPropertyArtwork] = artwork.image }
        else { loadArtwork(track.thumbnail) }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    /// Крупная обложка: из списка — всего 120 точек, на экране блокировки она мыльная.
    private func loadArtwork(_ address: String) {
        guard !address.isEmpty, address != artworkAsked else { return }
        artworkAsked = address
        Task {
            let image = await Covers.loadBig(address)
            guard artworkAsked == address else { return }
            guard let image else { artworkAsked = ""; return }   // не вышло — попробуем ещё раз
            artwork = (address, Self.artwork(image))
            showNowPlaying()
        }
    }

    /// Не на главном потоке: картинку система просит из своего.
    private nonisolated static func artwork(_ image: UIImage) -> MPMediaItemArtwork {
        MPMediaItemArtwork(boundsSize: image.size) { _ in image }
    }
}
