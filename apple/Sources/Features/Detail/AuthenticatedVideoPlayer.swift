@preconcurrency import AVFoundation
import DyVaultCore
import SwiftUI
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

struct AuthenticatedVideoPlayer<Cover: View>: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let slot: AVPlayerSlot
    var pictureInPicture: PlayerPictureInPicture?
    var fillsFrame = false
    @ViewBuilder let cover: Cover
    @State private var frameReady = false

    var body: some View {
        ZStack {
            PlayerSurface(player: slot.player, pictureInPicture: pictureInPicture, fillsFrame: fillsFrame) { ready in
                withAnimation(reduceMotion ? nil : .easeOut(duration: 0.15)) { frameReady = ready }
            }
            cover.opacity(frameReady ? 0 : 1).allowsHitTesting(false)
        }
    }
}

@MainActor
private final class PlayerLayerObserver {
    private var readiness: NSKeyValueObservation?
    private var generation = UUID()
    private weak var pictureInPicture: PlayerPictureInPicture?

    func connect(_ layer: AVPlayerLayer, player: AVPlayer, pictureInPicture: PlayerPictureInPicture?,
                 change: @escaping @MainActor (Bool) -> Void) {
        guard layer.player !== player || self.pictureInPicture !== pictureInPicture else { return }
        self.pictureInPicture?.detach(from: layer)
        invalidate()
        layer.player = player
        self.pictureInPicture = pictureInPicture
        let token = generation
        pictureInPicture?.attach(layer)
        readiness = layer.observe(\.isReadyForDisplay, options: [.initial, .new]) { [weak self] _, update in
            let ready = update.newValue == true
            Task { @MainActor in
                guard self?.generation == token else { return }
                change(ready)
            }
        }
    }

    func invalidate() {
        generation = UUID()
        readiness?.invalidate()
        readiness = nil
    }

    func disconnect(_ layer: AVPlayerLayer) {
        invalidate()
        pictureInPicture?.detach(from: layer)
        pictureInPicture = nil
        layer.player = nil
    }
}

#if os(iOS)
private struct PlayerSurface: UIViewRepresentable {
    let player: AVPlayer
    let pictureInPicture: PlayerPictureInPicture?
    let fillsFrame: Bool
    let ready: @MainActor (Bool) -> Void

    init(player: AVPlayer, pictureInPicture: PlayerPictureInPicture?, fillsFrame: Bool, ready: @escaping @MainActor (Bool) -> Void) {
        self.player = player
        self.pictureInPicture = pictureInPicture
        self.fillsFrame = fillsFrame
        self.ready = ready
    }

    func makeCoordinator() -> PlayerLayerObserver { PlayerLayerObserver() }
    func makeUIView(context: Context) -> Surface {
        let view = Surface()
        view.backgroundColor = .black
        view.isOpaque = true
        return view
    }
    func updateUIView(_ view: Surface, context: Context) {
        guard let layer = view.layer as? AVPlayerLayer else { return }
        layer.backgroundColor = UIColor.black.cgColor
        layer.videoGravity = fillsFrame ? .resizeAspectFill : .resizeAspect
        context.coordinator.connect(layer, player: player, pictureInPicture: pictureInPicture, change: ready)
    }
    static func dismantleUIView(_ view: Surface, coordinator: PlayerLayerObserver) {
        if let layer = view.layer as? AVPlayerLayer { coordinator.disconnect(layer) }
    }

    final class Surface: UIView {
        override class var layerClass: AnyClass { AVPlayerLayer.self }
    }
}
#elseif os(macOS)
private struct PlayerSurface: NSViewRepresentable {
    let player: AVPlayer
    let pictureInPicture: PlayerPictureInPicture?
    let fillsFrame: Bool
    let ready: @MainActor (Bool) -> Void

    init(player: AVPlayer, pictureInPicture: PlayerPictureInPicture?, fillsFrame: Bool, ready: @escaping @MainActor (Bool) -> Void) {
        self.player = player
        self.pictureInPicture = pictureInPicture
        self.fillsFrame = fillsFrame
        self.ready = ready
    }

    func makeCoordinator() -> PlayerLayerObserver { PlayerLayerObserver() }
    func makeNSView(context: Context) -> Surface {
        let view = Surface()
        view.wantsLayer = true
        return view
    }
    func updateNSView(_ view: Surface, context: Context) {
        guard let layer = view.layer as? AVPlayerLayer else { return }
        layer.videoGravity = fillsFrame ? .resizeAspectFill : .resizeAspect
        context.coordinator.connect(layer, player: player, pictureInPicture: pictureInPicture, change: ready)
    }
    static func dismantleNSView(_ view: Surface, coordinator: PlayerLayerObserver) {
        if let layer = view.layer as? AVPlayerLayer { coordinator.disconnect(layer) }
    }

    final class Surface: NSView {
        override func makeBackingLayer() -> CALayer { AVPlayerLayer() }
    }
}
#endif

struct PlayerSeekBar: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let player: AVPlayer
    var immersive = false
    var passive = false
    var editingChanged: (Bool) -> Void = { _ in }
    @State private var position: Double = 0
    @State private var duration: Double = 0
    @State private var buffered: Double = 0
    @State private var seeking = false
    @State private var hovering = false

    var body: some View {
        Group {
            if passive {
                GeometryReader { geometry in
                    Capsule().fill(.white.opacity(0.25))
                        .overlay(alignment: .leading) {
                            Capsule().fill(.white)
                                .frame(width: geometry.size.width * min(position / max(duration, 1), 1))
                        }
                }
                .frame(height: 2)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            } else if immersive {
                GeometryReader { geometry in
                    let range = max(duration, 1)
                    let expanded = seeking || hovering
                    ZStack(alignment: .leading) {
                        Capsule().fill(.white.opacity(0.24))
                        Capsule().fill(.white.opacity(0.36)).frame(width: geometry.size.width * min(buffered / range, 1))
                        Capsule().fill(.white).frame(width: geometry.size.width * min(position / range, 1))
                        if expanded {
                            Circle().fill(.white).frame(width: 12, height: 12)
                                .shadow(color: .black.opacity(0.45), radius: 2, y: 1)
                                .offset(x: min(max(0, geometry.size.width * position / range - 6), max(0, geometry.size.width - 12)))
                        }
                    }
                    .frame(height: expanded ? 5 : 2)
                    .animation(reduceMotion ? nil : VaultMotion.feedback, value: expanded)
                    .frame(maxHeight: .infinity)
                    .contentShape(.rect)
                    .gesture(DragGesture(minimumDistance: 0)
                        .onChanged {
                            guard geometry.size.width > 0 else { return }
                            seeking = true
                            position = min(1, max(0, $0.location.x / geometry.size.width)) * duration
                        }
                        .onEnded { _ in endSeek() })
                }
                .frame(height: 24)
                .onHover { hovering = $0 }
                .overlay(alignment: .top) {
                    if seeking || hovering {
                        Text(timeLabel)
                            .vaultNumber(.caption.weight(.semibold))
                            .foregroundStyle(.white)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 4)
                            .background(Color(red: 0.08, green: 0.08, blue: 0.09, opacity: 0.88), in: .capsule)
                            .overlay(Capsule().strokeBorder(Color.white.opacity(0.12), lineWidth: 0.5))
                            .offset(y: -26)
                            .allowsHitTesting(false)
                    }
                }
                .accessibilityLabel("播放进度")
                .accessibilityValue(timeLabel)
                .accessibilityAdjustableAction { direction in
                    let delta: Double = direction == .increment ? 5 : -5
                    position = min(duration, max(0, position + delta))
                    endSeek()
                }
            } else {
                VStack(spacing: 3) {
                    Slider(value: $position, in: 0...max(1, duration), onEditingChanged: { editing in
                        if editing { seeking = true } else { endSeek() }
                        editingChanged(editing)
                    })
                    .accessibilityLabel("播放进度")
                    .accessibilityValue(timeLabel)
                    Text(timeLabel).vaultNumber(.caption2)
                }
            }
        }
        .disabled(duration <= 0)
        .task(id: ObjectIdentifier(player)) {
            while !Task.isCancelled {
                updateTime()
                do { try await Task.sleep(for: .milliseconds(220)) } catch { return }
            }
        }
    }

    private var timeLabel: String { "\(VaultFormat.mediaTime(position)) / \(VaultFormat.mediaTime(duration))" }

    private func updateTime() {
        let seconds = player.currentItem?.duration.seconds ?? 0
        duration = seconds.isFinite && seconds > 0 ? seconds : 0
        let current = player.currentTime().seconds
        if !seeking { position = current.isFinite ? max(0, min(duration, current)) : 0 }
        let loaded = player.currentItem?.loadedTimeRanges.last?.timeRangeValue.end.seconds ?? 0
        buffered = loaded.isFinite ? max(0, loaded) : 0
    }

    private func endSeek() {
        guard duration > 0 else { seeking = false; return }
        let target = CMTime(seconds: position, preferredTimescale: 600)
        player.seek(to: target, toleranceBefore: .zero, toleranceAfter: .zero)
        seeking = false
    }
}

extension MediaPlaybackFailure {
    var message: String {
        switch self {
        case .authenticationRequired: "登录已过期，请重新连接。"
        case .redirect: "媒体请求收到非预期重定向。"
        case .assetNotReady: "媒体尚未下载完成。"
        case .missingFile: "归档媒体文件缺失。"
        case .restartFromBeginning: "媒体范围已变化，请从头重试。"
        case .decodeFailed: "当前设备无法直接解码此视频编码"
        case .requestFailed: "媒体暂时无法加载，请重试。"
        case .storageOffline: "媒体库存储离线，暂时无法读取媒体。"
        }
    }
}
