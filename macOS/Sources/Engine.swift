import Foundation
import CoreML
import CoreGraphics
import Accelerate
import Metal
import ImageIO
import UniformTypeIdentifiers
import Darwin

enum Mode: String, CaseIterable, Identifiable {
    case quick, general, animevideo, light, anime, clean, jpeg, photo, portrait, gfpgan, codeformer
    var id: String { rawValue }
    var label: String {
        switch self {
        case .quick: return "快速增强"
        case .general: return "通用精修"
        case .animevideo: return "动漫视频轻量"
        case .light: return "轻量放大"
        case .anime: return "动漫插画"
        case .clean: return "智能去噪"
        case .jpeg: return "去压缩痕迹"
        case .photo: return "实拍降噪"
        case .portrait: return "人像增强"
        case .gfpgan: return "GFPGAN"
        case .codeformer: return "CodeFormer"
        }
    }
    var symbol: String {
        switch self {
        case .quick: return "bolt.fill"
        case .general: return "wand.and.stars"
        case .animevideo: return "film"
        case .light: return "arrow.up.left.and.arrow.down.right"
        case .anime: return "paintbrush.pointed"
        case .clean: return "sparkles"
        case .jpeg: return "square.grid.3x3.middle.filled"
        case .photo: return "camera"
        case .portrait, .gfpgan, .codeformer: return "person.crop.square"
        }
    }
    var detail: String {
        switch self {
        case .quick: return "Real-ESRGAN v3 · 适合日常照片和截图"
        case .general: return "Real-ESRGAN x4+ · 重建纹理与细节"
        case .animevideo: return "AnimeVideo v3 · 面向动漫与游戏视频的轻量增强"
        case .light: return "Real-ESRGAN x2+ · 适合两倍放大"
        case .anime: return "Anime 6B · 细化线条与色块边缘"
        case .clean: return "DRUNet · 减少画面中的细小噪点"
        case .jpeg: return "DRUNet · 柔化 JPEG 压缩产生的色块"
        case .photo: return "SCUNet · 适合暗光和高感光度照片"
        case .portrait: return "Vision + Real-ESRGAN · 局部增强面部"
        case .gfpgan, .codeformer: return "Vision + \(label) · 本地 ONNX 人像修复"
        }
    }
    var isFace: Bool { self == .portrait || external }
    var external: Bool { self == .gfpgan || self == .codeformer }
    var resource: String { self == .jpeg ? "clean" : rawValue }
    var tileWidth: Int {
        switch self {
        case .light, .clean, .jpeg: return 704
        case .photo: return 192
        default: return 672
        }
    }
    var tileHeight: Int {
        switch self {
        case .light, .clean, .jpeg: return 424
        case .photo: return 192
        default: return 392
        }
    }
    var margin: Int {
        switch self {
        case .light, .clean, .jpeg, .photo: return 32
        default: return 16
        }
    }
    var nativeScale: Int {
        switch self {
        case .light: return 2
        case .photo, .clean, .jpeg: return 1
        default: return 4
        }
    }
}

enum Device: String, CaseIterable, Identifiable {
    case auto = "自动 · Core ML", gpu = "CPU + GPU", cpu = "仅 CPU"
    var id: String { rawValue }
    var units: MLComputeUnits {
        switch self { case .auto: return .all; case .gpu: return .cpuAndGPU; case .cpu: return .cpuOnly }
    }
}

struct Options {
    var mode: Mode = .quick
    var strength = 0.75
    var scale = 2
    var device: Device = .auto
    var format: Format = .auto
    var folder: URL?
    var keepMetadata = true
    var economy = false
}

typealias Report = (Double, String) -> Void

struct AppleSiliconProfile {
    let gpuName: String
    let physicalMemory: UInt64
    let maxWorkingSet: UInt64
    let cpuCores: Int

    static let current: AppleSiliconProfile = {
        let mtl = MTLCreateSystemDefaultDevice()
        return AppleSiliconProfile(
            gpuName: mtl?.name ?? "Apple GPU",
            physicalMemory: ProcessInfo.processInfo.physicalMemory,
            maxWorkingSet: UInt64(mtl?.recommendedMaxWorkingSetSize ?? 0),
            cpuCores: max(1, ProcessInfo.processInfo.activeProcessorCount)
        )
    }()

    var allowsDualHeterogeneous: Bool {
        physicalMemory >= 11 * 1024 * 1024 * 1024
    }

    var isProMaxUltraClass: Bool {
        cpuCores >= 11 || physicalMemory >= 24 * 1024 * 1024 * 1024
    }

    var cacheHardwareKey: String {
        let memGB = physicalMemory / (1024 * 1024 * 1024)
        return "\(gpuName)|\(memGB)GB|\(cpuCores)c"
    }
}

private enum HardwareScheduleStore {
    private static let lock = NSLock()
    private static var url: URL? {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent("VERO/hw_schedule_v2.json")
    }

    static func load(key: String) -> (tANE: Double, tGPU: Double)? {
        lock.lock()
        defer { lock.unlock() }
        guard let url, let data = try? Data(contentsOf: url),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: [String: Double]],
              let entry = root[key],
              let tANE = entry["tANE"], let tGPU = entry["tGPU"],
              tANE > 0, tGPU > 0 else { return nil }
        return (tANE, tGPU)
    }

    static func save(key: String, tANE: Double, tGPU: Double) {
        guard tANE > 0, tGPU > 0, let url else { return }
        lock.lock()
        defer { lock.unlock() }
        let fm = FileManager.default
        let dir = url.deletingLastPathComponent()
        try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
        var root: [String: [String: Double]] = [:]
        if let data = try? Data(contentsOf: url),
           let existing = try? JSONSerialization.jsonObject(with: data) as? [String: [String: Double]] {
            root = existing
        }
        root[key] = ["tANE": tANE, "tGPU": tGPU]
        if let out = try? JSONSerialization.data(withJSONObject: root, options: [.sortedKeys]) {
            let tmp = dir.appendingPathComponent(".hw-\(UUID().uuidString).json")
            if (try? out.write(to: tmp, options: .atomic)) != nil {
                _ = try? fm.replaceItemAt(url, withItemAt: tmp)
            } else {
                try? fm.removeItem(at: tmp)
            }
        }
    }

    static func optimalK(totalTiles: Int, tANE: Double, tGPU: Double, contention: Double = 1.08) -> Int {
        guard totalTiles >= 2, tANE > 0, tGPU > 0 else { return 0 }
        var bestK = 0
        var bestCost = Double(totalTiles) * tANE
        for k in 1..<totalTiles {
            let cost = contention * max(Double(totalTiles - k) * tANE, Double(k) * tGPU)
            if cost < bestCost * 0.96 {
                bestCost = cost
                bestK = k
            }
        }
        return bestK
    }
}

private final class TileWorkspace {
    let input: MLMultiArray
    let provider: MLDictionaryFeatureProvider
    let data: UnsafeMutablePointer<Float>
    let rawW: Int
    let rawH: Int
    let scaledW: Int
    let scaledH: Int
    let rawBytes: UnsafeMutablePointer<UInt8>
    let scaledBytes: UnsafeMutablePointer<UInt8>?
    let planeR8: UnsafeMutablePointer<UInt8>
    let planeG8: UnsafeMutablePointer<UInt8>
    let planeB8: UnsafeMutablePointer<UInt8>
    let planeA8: UnsafeMutablePointer<UInt8>
    let inR8: UnsafeMutablePointer<UInt8>
    let inG8: UnsafeMutablePointer<UInt8>
    let inB8: UnsafeMutablePointer<UInt8>
    let inA8: UnsafeMutablePointer<UInt8>
    let scaleTemp: UnsafeMutableRawPointer?

    init(mode: Mode, outTileScale: Int) throws {
        let sideW = mode.tileWidth, sideH = mode.tileHeight
        let unshuffle = mode == .light ? 2 : 1
        let tensorW = sideW / unshuffle, tensorH = sideH / unshuffle
        let channels = (mode == .clean || mode == .jpeg) ? 4 : 3 * unshuffle * unshuffle
        let shape = [1, channels, tensorH, tensorW].map { NSNumber(value: $0) }
        input = try MLMultiArray(shape: shape, dataType: .float32)
        data = input.dataPointer.assumingMemoryBound(to: Float.self)
        if channels == 4 {
            let noise = (mode == .jpeg ? Float(25) : Float(15)) / Float(255)
            data.advanced(by: 3 * tensorW * tensorH).update(repeating: noise, count: tensorW * tensorH)
        }
        provider = try MLDictionaryFeatureProvider(dictionary: ["input": input])

        rawW = sideW * mode.nativeScale
        rawH = sideH * mode.nativeScale
        let rawPixels = rawW * rawH
        rawBytes = .allocate(capacity: rawPixels * 4)
        planeR8 = .allocate(capacity: rawPixels)
        planeG8 = .allocate(capacity: rawPixels)
        planeB8 = .allocate(capacity: rawPixels)
        planeA8 = .allocate(capacity: rawPixels)
        planeA8.initialize(repeating: 255, count: rawPixels)

        let inPixels = sideW * sideH
        inR8 = .allocate(capacity: inPixels)
        inG8 = .allocate(capacity: inPixels)
        inB8 = .allocate(capacity: inPixels)
        inA8 = .allocate(capacity: inPixels)

        scaledW = sideW * outTileScale
        scaledH = sideH * outTileScale
        if outTileScale != mode.nativeScale {
            let scBytes = UnsafeMutablePointer<UInt8>.allocate(capacity: scaledW * scaledH * 4)
            scaledBytes = scBytes
            var srcBuf = vImage_Buffer(data: rawBytes, height: vImagePixelCount(rawH),
                                       width: vImagePixelCount(rawW), rowBytes: rawW * 4)
            var dstBuf = vImage_Buffer(data: scBytes, height: vImagePixelCount(scaledH),
                                       width: vImagePixelCount(scaledW), rowBytes: scaledW * 4)
            let needed = vImageScale_ARGB8888(&srcBuf, &dstBuf, nil,
                                              vImage_Flags(kvImageHighQualityResampling | kvImageGetTempBufferSize))
            scaleTemp = needed > 0 ? UnsafeMutableRawPointer.allocate(byteCount: needed, alignment: 64) : nil
        } else {
            scaledBytes = nil
            scaleTemp = nil
        }
    }

    deinit {
        rawBytes.deallocate()
        planeR8.deallocate()
        planeG8.deallocate()
        planeB8.deallocate()
        planeA8.deallocate()
        inR8.deallocate()
        inG8.deallocate()
        inB8.deallocate()
        inA8.deallocate()
        scaledBytes?.deallocate()
        scaleTemp?.deallocate()
    }
}

final class Processing {
    private static let invAlpha: [Float] = (0..<256).map { $0 == 0 ? 1.0 : 1.0 / Float($0) }
    private let flag = Progress(totalUnitCount: 1)
    private var modelCache: [String: MLModel] = [:]
    private var splitCache: [String: (kGPU: Int, detail: String)] = [:]

    func cancel() { flag.cancel() }
    func check() throws { if flag.isCancelled { throw CancellationError() } }

    private func modelURL(_ mode: Mode) throws -> URL {
        guard let url = Bundle.main.url(forResource: mode.resource, withExtension: "mlmodelc", subdirectory: "Models")
        else { throw Problem("未找到 \(mode.label) 模型，请重新安装 VERO。") }
        return url
    }

    private func loadedModel(_ mode: Mode, units: MLComputeUnits, report: Report = { _, _ in }) throws -> MLModel {
        let key = "\(mode.resource):\(units.rawValue)"
        if let hit = modelCache[key] { return hit }
        report(0, "正在加载 \(mode.label)")
        let config = MLModelConfiguration()
        config.computeUnits = units
        let model = try MLModel(contentsOf: try modelURL(mode), configuration: config)
        modelCache[key] = model
        return model
    }

    private func releaseCached(_ mode: Mode, units: MLComputeUnits) {
        modelCache.removeValue(forKey: "\(mode.resource):\(units.rawValue)")
    }

    private func scheduleStoreKey(_ mode: Mode) -> String {
        "\(AppleSiliconProfile.current.cacheHardwareKey)|\(mode.resource)|\(mode.tileWidth)x\(mode.tileHeight)"
    }

    private func prepareSchedule(mode: Mode, device: Device, economy: Bool, totalTiles: Int,
                                 outTileScale: Int, isStreaming: Bool = false,
                                 report: Report = { _, _ in }) throws
        -> (primary: MLModel, secondary: MLModel?, kGPU: Int, calibrating: Bool, label: String, detail: String)
    {
        if device == .cpu {
            let m = try loadedModel(mode, units: .cpuOnly, report: report)
            return (m, nil, 0, false, "CPU", "CPU")
        }
        if device == .gpu {
            let m = try loadedModel(mode, units: .cpuAndGPU, report: report)
            return (m, nil, 0, false, "Core ML", "Core ML (\(AppleSiliconProfile.current.gpuName) GPU)")
        }
        let profile = AppleSiliconProfile.current
        let thermal = ProcessInfo.processInfo.thermalState
        let aneDetail = "Core ML (ANE · \(profile.gpuName))"
        let dualDetail = "Core ML (ANE + \(profile.gpuName) GPU)"

        guard !economy, totalTiles >= 4, profile.allowsDualHeterogeneous,
              thermal != .serious, thermal != .critical else {
            let aneModel = try loadedModel(mode, units: .all, report: report)
            return (aneModel, nil, 0, false, "Core ML (ANE)", aneDetail)
        }

        let storeKey = scheduleStoreKey(mode)
        if let saved = HardwareScheduleStore.load(key: storeKey) {
            let bestK = HardwareScheduleStore.optimalK(
                totalTiles: totalTiles, tANE: saved.tANE, tGPU: saved.tGPU
            )
            if bestK == 0 {
                let aneModel = try loadedModel(mode, units: .all, report: report)
                return (aneModel, nil, 0, false, "Core ML (ANE)", aneDetail)
            }
            var aneM: MLModel?, gpuM: MLModel?
            DispatchQueue.concurrentPerform(iterations: 2) { idx in
                if idx == 0 { aneM = try? self.loadedModel(mode, units: .all, report: report) }
                else { gpuM = try? self.loadedModel(mode, units: .cpuAndGPU) }
            }
            guard let aneModel = try aneM ?? loadedModel(mode, units: .all, report: report) as MLModel? else {
                throw Problem("无法加载 \(mode.label) 模型。")
            }
            if let gpuModel = gpuM {
                return (aneModel, gpuModel, bestK, false, "Core ML (ANE+GPU)", dualDetail)
            }
            return (aneModel, nil, 0, false, "Core ML (ANE)", aneDetail)
        }

        // Uncalibrated first run: never burn time on throwaway dummy predictions!
        // On Base 8-10 core M-chips, 23-block RRDBNet (general/light) is heavily ANE-favored,
        // so skip loading a duplicate GPU model on 1-shot photos; calibrate live on real tiles otherwise.
        let heavyRRDB = (mode == .general || mode == .light)
        if heavyRRDB && !profile.isProMaxUltraClass && !isStreaming && totalTiles < 18 {
            let aneModel = try loadedModel(mode, units: .all, report: report)
            return (aneModel, nil, 0, false, "Core ML (ANE)", aneDetail)
        }

        var aneM: MLModel?, gpuM: MLModel?
        DispatchQueue.concurrentPerform(iterations: 2) { idx in
            if idx == 0 { aneM = try? self.loadedModel(mode, units: .all, report: report) }
            else { gpuM = try? self.loadedModel(mode, units: .cpuAndGPU) }
        }
        let aneModel = try aneM ?? loadedModel(mode, units: .all, report: report)
        guard let gpuModel = gpuM else {
            return (aneModel, nil, 0, false, "Core ML (ANE)", aneDetail)
        }
        let initialK = heavyRRDB ? 1 : max(1, min(2, totalTiles / 5))
        return (aneModel, gpuModel, initialK, true, "Core ML (ANE+GPU)", dualDetail)
    }

    func run(_ source: CGImage, _ options: Options, report: Report) throws -> CGImage {
        try check()
        try Picture.checkSize(source.width, source.height, scale: options.scale)
        let w = source.width * options.scale, h = source.height * options.scale
        if options.strength <= 0 { return try source.resized(w, h) }
        if options.mode.isFace {
            return try faces(source, options, report: report)
        }
        do {
            return try tiles(source, options, report: report)
        } catch is CancellationError { throw CancellationError() }
        catch {
            guard options.device != .cpu else { throw error }
            try check()
            var fallback = options
            fallback.device = .cpu
            report(0, "加速不可用，切换到 CPU")
            return try tiles(source, fallback, report: report)
        }
    }

    private func tiles(_ source: CGImage, _ settings: Options, report: Report) throws -> CGImage {
        let mode = settings.mode
        let scale = settings.scale
        let sideW = mode.tileWidth, sideH = mode.tileHeight, margin = mode.margin
        let tileW = sideW - 2 * margin, tileH = sideH - 2 * margin
        let cols = (source.width + tileW - 1) / tileW
        let rows = (source.height + tileH - 1) / tileH
        let totalTiles = rows * cols

        let schedule = try prepareSchedule(
            mode: mode, device: settings.device, economy: settings.economy,
            totalTiles: totalTiles, outTileScale: scale, report: report
        )
        try check()

        let full = try settings.economy ? nil : Raster(source)
        let dest = try Raster(source, source.width * scale, source.height * scale)
        let unshuffle = mode == .light ? 2 : 1
        let strength = Float(min(1, settings.strength))
        let label = schedule.label
        report(0, "正在分析图片")

        let thermal = ProcessInfo.processInfo.thermalState
        let activeK = (full != nil && schedule.secondary != nil && thermal != .serious && thermal != .critical)
            ? schedule.kGPU : 0

        if activeK > 0, let src = full, let gpuModel = schedule.secondary {
            let splitIndex = totalTiles - activeK
            let wsANE = try TileWorkspace(mode: mode, outTileScale: scale)
            let wsGPU = try TileWorkspace(mode: mode, outTileScale: scale)
            let lock = NSLock()
            var completed = 0
            var workerError: Error?
            var dtANE = 0.0, dtGPU = 0.0

            DispatchQueue.concurrentPerform(iterations: 2) { worker in
                let wStart = CFAbsoluteTimeGetCurrent()
                let startIdx = worker == 0 ? 0 : splitIndex
                let endIdx = worker == 0 ? splitIndex : totalTiles
                let model = worker == 0 ? schedule.primary : gpuModel
                let ws = worker == 0 ? wsANE : wsGPU
                for idx in startIdx..<endIdx {
                    if flag.isCancelled { return }
                    lock.lock()
                    let failed = workerError != nil
                    lock.unlock()
                    if failed { return }
                    do {
                        try autoreleasepool {
                            let row = idx / cols, col = idx % cols
                            let x = col * tileW, y = row * tileH
                            Self.fillGeneral(src.bytes, srcW: src.width, x0: x - margin, y0: y - margin,
                                             sideW: sideW, sideH: sideH, factor: unshuffle, dst: ws.data,
                                             firstRow: 0, totalHeight: source.height)
                            try Self.predictAndPlace(model: model, ws: ws, mode: mode, destBytes: dest.bytes,
                                                     destW: dest.width, destH: dest.height,
                                                     dstX: x * scale, dstY: y * scale,
                                                     outTileScale: scale, strength: strength, opaqueDest: false)
                        }
                        lock.lock()
                        completed += 1
                        let done = completed
                        lock.unlock()
                        report(Double(done) / Double(totalTiles), "\(label)  ·  \(done) / \(totalTiles)")
                    } catch {
                        lock.lock()
                        if workerError == nil { workerError = error }
                        lock.unlock()
                        return
                    }
                }
                let elapsed = CFAbsoluteTimeGetCurrent() - wStart
                lock.lock()
                if worker == 0 { dtANE = elapsed } else { dtGPU = elapsed }
                lock.unlock()
            }
            if let err = workerError { throw err }
            try check()
            if splitIndex > 0 && activeK > 0 && dtANE > 0 && dtGPU > 0 {
                HardwareScheduleStore.save(
                    key: scheduleStoreKey(mode),
                    tANE: dtANE / Double(splitIndex),
                    tGPU: dtGPU / Double(activeK)
                )
            }
            return try dest.image()
        }

        let ws = try TileWorkspace(mode: mode, outTileScale: scale)
        for row in 0..<rows {
            let first = full == nil ? max(0, min(row * tileH - margin, source.height - sideH)) : 0
            let src: Raster
            if let full { src = full }
            else {
                let last = min(source.height, row * tileH + sideH - margin)
                let area = CGRect(x: 0, y: first, width: source.width, height: last - first)
                guard let band = source.cropping(to: area) else { throw Problem("无法读取图片分块。") }
                src = try Raster(band)
            }
            for col in 0..<cols {
                try check()
                try autoreleasepool {
                    let x = col * tileW, y = row * tileH
                    Self.fillGeneral(src.bytes, srcW: src.width, x0: x - margin, y0: y - margin,
                                     sideW: sideW, sideH: sideH, factor: unshuffle, dst: ws.data,
                                     firstRow: first, totalHeight: source.height)
                    try check()
                    try Self.predictAndPlace(model: schedule.primary, ws: ws, mode: mode, destBytes: dest.bytes,
                                             destW: dest.width, destH: dest.height,
                                             dstX: x * scale, dstY: y * scale,
                                             outTileScale: scale, strength: strength, opaqueDest: false)
                }
                let done = row * cols + col + 1
                report(Double(done) / Double(totalTiles), "\(label)  ·  \(done) / \(totalTiles)")
            }
        }
        try check()
        return try dest.image()
    }

    // Stream raw rgb24 frames from inputFD to outputFD using unified-memory ring buffers (zero PNG files).
    func streamVideo(mode: Mode, inW: Int, inH: Int, outW: Int, outH: Int,
                     strength: Double, device: Device, economy: Bool,
                     conservative: Bool = false,
                     inputFD: Int32, outputFD: Int32,
                     emit: @escaping ([String: Any]) -> Void) throws
    {
        guard inW > 0, inH > 0, outW > 0, outH > 0 else {
            throw Problem("视频尺寸参数无效。")
        }
        let clampedStrength = Float(max(0.0, min(1.0, strength)))
        let sideW = mode.tileWidth, sideH = mode.tileHeight, margin = mode.margin
        let tileW = sideW - 2 * margin, tileH = sideH - 2 * margin
        let cols = (inW + tileW - 1) / tileW
        let rows = (inH + tileH - 1) / tileH
        let totalTiles = rows * cols
        let unshuffle = mode == .light ? 2 : 1

        // Determine direct integer tile scale (e.g. 1080p -> 4K is exact 2x!) vs fractional stage scale.
        let exactScale: Int? = (1...4).first { inW * $0 == outW && inH * $0 == outH }
        let tileScale = exactScale ?? ((outW <= inW * 2 && outH <= inH * 2) ? 2 : 4)
        let stageW = inW * tileScale, stageH = inH * tileScale

        var activeDevice = device
        let schedule: (primary: MLModel, secondary: MLModel?, kGPU: Int, calibrating: Bool, label: String, detail: String)
        if clampedStrength <= 0.0001 {
            let dummy = try loadedModel(mode, units: .cpuOnly)
            schedule = (dummy, nil, 0, false, "CPU", "CPU（原画缩放）")
        } else {
            do {
                schedule = try prepareSchedule(
                    mode: mode, device: activeDevice, economy: economy,
                    totalTiles: totalTiles, outTileScale: tileScale, isStreaming: true
                )
            } catch {
                guard activeDevice != .cpu else { throw error }
                activeDevice = .cpu
                let cpuModel = try loadedModel(mode, units: .cpuOnly)
                schedule = (cpuModel, nil, 0, false, "CPU 回退", "CPU 回退")
            }
        }
        nonisolated(unsafe) var liveLabel = schedule.label
        nonisolated(unsafe) var liveDetail = schedule.detail
        var liveGPUModel: MLModel? = schedule.secondary
        var dynamicK = schedule.kGPU
        var emaTileANE = 0.0
        var emaTileGPU = 0.0
        var zeroKStreak = 0
        let profileName = AppleSiliconProfile.current.gpuName

        emit([
            "backend": liveLabel,
            "detail": liveDetail,
            "k_gpu": dynamicK,
            "tiles": totalTiles
        ])

        let ringCount = (economy || conservative || !AppleSiliconProfile.current.allowsDualHeterogeneous) ? 2 : 3
        let padW = max(inW + 2 * margin, (cols - 1) * tileW + sideW)
        let padH = max(inH + 2 * margin, (rows - 1) * tileH + sideH)
        let inFrameRGBBytes = inW * inH * 3
        let outFrameRGBBytes = outW * outH * 3

        // Pre-allocate unified-memory ring buffers once for the entire video stream.
        let inRGBSlots: [UnsafeMutablePointer<UInt8>] = (0..<ringCount).map { _ in
            .allocate(capacity: inFrameRGBBytes)
        }
        let inPadRGBASlots: [UnsafeMutablePointer<UInt8>] = (0..<ringCount).map { _ in
            let pad = UnsafeMutablePointer<UInt8>.allocate(capacity: padW * padH * 4)
            pad.initialize(repeating: 255, count: padW * padH * 4)
            return pad
        }
        let outRGBASlots: [UnsafeMutablePointer<UInt8>] = (0..<ringCount).map { _ in
            let outSlot = UnsafeMutablePointer<UInt8>.allocate(capacity: outW * outH * 4)
            outSlot.initialize(repeating: 255, count: outW * outH * 4)
            return outSlot
        }
        let stageBuffer: UnsafeMutablePointer<UInt8>? = (exactScale == nil)
            ? .allocate(capacity: stageW * stageH * 4) : nil
        stageBuffer?.initialize(repeating: 255, count: stageW * stageH * 4)
        let outRGBScratch = UnsafeMutablePointer<UInt8>.allocate(capacity: outFrameRGBBytes)

        // Pre-allocate vImage resample scratch buffers for base strength scaling & fractional frame scaling.
        var baseScaleTemp: UnsafeMutableRawPointer?
        if clampedStrength < 0.9999 {
            var sBuf = vImage_Buffer(data: inPadRGBASlots[0], height: vImagePixelCount(inH),
                                     width: vImagePixelCount(inW), rowBytes: padW * 4)
            var dBuf = vImage_Buffer(data: outRGBASlots[0], height: vImagePixelCount(outH),
                                     width: vImagePixelCount(outW), rowBytes: outW * 4)
            let sz = vImageScale_ARGB8888(&sBuf, &dBuf, nil,
                                          vImage_Flags(kvImageHighQualityResampling | kvImageGetTempBufferSize))
            if sz > 0 { baseScaleTemp = .allocate(byteCount: sz, alignment: 64) }
        }
        var stageScaleTemp: UnsafeMutableRawPointer?
        if let stagePtr = stageBuffer {
            var sBuf = vImage_Buffer(data: stagePtr, height: vImagePixelCount(stageH),
                                     width: vImagePixelCount(stageW), rowBytes: stageW * 4)
            var dBuf = vImage_Buffer(data: outRGBASlots[0], height: vImagePixelCount(outH),
                                     width: vImagePixelCount(outW), rowBytes: outW * 4)
            let sz = vImageScale_ARGB8888(&sBuf, &dBuf, nil,
                                          vImage_Flags(kvImageHighQualityResampling | kvImageGetTempBufferSize))
            if sz > 0 { stageScaleTemp = .allocate(byteCount: sz, alignment: 64) }
        }

        defer {
            for ptr in inRGBSlots { ptr.deallocate() }
            for ptr in inPadRGBASlots { ptr.deallocate() }
            for ptr in outRGBASlots { ptr.deallocate() }
            stageBuffer?.deallocate()
            outRGBScratch.deallocate()
            baseScaleTemp?.deallocate()
            stageScaleTemp?.deallocate()
        }

        let wsANE = try TileWorkspace(mode: mode, outTileScale: tileScale)
        var wsGPU = liveGPUModel != nil ? try TileWorkspace(mode: mode, outTileScale: tileScale) : nil

        // Create semaphores with orig=0 and pre-signal ringCount slots so libdispatch
        // never triggers _dispatch_semaphore_dispose SIGTRAP when slots are consumed at EOF/cancel.
        let inFree = DispatchSemaphore(value: 0)
        let inReady = DispatchSemaphore(value: 0)
        let outFree = DispatchSemaphore(value: 0)
        let outReady = DispatchSemaphore(value: 0)
        for _ in 0..<ringCount {
            inFree.signal()
            outFree.signal()
        }

        let stateLock = NSLock()
        nonisolated(unsafe) var sharedError: Error?
        nonisolated(unsafe) var inputEOF = false
        nonisolated(unsafe) var readFrames = 0
        nonisolated(unsafe) var inferredEOF = false
        nonisolated(unsafe) var inferredFrames = 0
        nonisolated(unsafe) var outInferMs = [Double](repeating: 0, count: ringCount)
        nonisolated(unsafe) var outThermal = [Int](repeating: 0, count: ringCount)

        func setFailure(_ err: Error) {
            stateLock.lock()
            if sharedError == nil { sharedError = err }
            stateLock.unlock()
        }
        func currentFailure() -> Error? {
            stateLock.lock()
            defer { stateLock.unlock() }
            return sharedError
        }
        func waitInterruptible(_ sem: DispatchSemaphore) throws {
            while sem.wait(timeout: .now() + .milliseconds(40)) == .timedOut {
                try check()
                if let err = currentFailure() { throw err }
            }
            try check()
            if let err = currentFailure() { throw err }
        }

        var readWaitMs = 0.0
        var writeWaitMs = 0.0
        var totalInferMs = 0.0
        var totalANETiles = 0
        var totalGPUTiles = 0
        var peakThermal = 0

        let ioGroup = DispatchGroup()

        // Stage 1: Asynchronous Reader Thread (reads raw rgb24 from FFmpeg pipe + unpacks & mirror-pads into RGBA slot)
        ioGroup.enter()
        DispatchQueue.global(qos: .userInitiated).async {
            defer { ioGroup.leave() }
            var slot = 0
            while true {
                do {
                    try waitInterruptible(inFree)
                    let rgbPtr = inRGBSlots[slot]
                    let ok = try Self.readExactFrame(fd: inputFD, into: rgbPtr, count: inFrameRGBBytes)
                    if !ok {
                        inFree.signal()
                        stateLock.lock()
                        inputEOF = true
                        stateLock.unlock()
                        inReady.signal()
                        return
                    }
                    Self.unpackRGB24AndMirrorPad(srcRGB: rgbPtr, inW: inW, inH: inH,
                                                 dstPadRGBA: inPadRGBASlots[slot],
                                                 padW: padW, padH: padH, margin: margin)
                    stateLock.lock()
                    readFrames += 1
                    stateLock.unlock()
                    slot = (slot + 1) % ringCount
                    inReady.signal()
                } catch {
                    setFailure(error)
                    inReady.signal()
                    return
                }
            }
        }

        // Stage 3: Asynchronous Writer Thread (converts RGBA slot -> RGB24 and writes to FFmpeg encoder pipe)
        ioGroup.enter()
        DispatchQueue.global(qos: .userInitiated).async {
            defer { ioGroup.leave() }
            var slot = 0
            var written = 0
            while true {
                do {
                    try waitInterruptible(outReady)
                    stateLock.lock()
                    let done = inferredEOF && written >= inferredFrames
                    let ms = outInferMs[slot]
                    let therm = outThermal[slot]
                    stateLock.unlock()
                    if done { return }

                    Self.packRGBA32ToRGB24(srcRGBA: outRGBASlots[slot], dstRGB: outRGBScratch, width: outW, height: outH)
                    try Self.writeExactFrame(fd: outputFD, from: outRGBScratch, count: outFrameRGBBytes)
                    written += 1
                    slot = (slot + 1) % ringCount
                    outFree.signal()
                    emit([
                        "frame": written,
                        "backend": liveLabel,
                        "detail": liveDetail,
                        "infer_ms": round(ms * 10) / 10,
                        "thermal": therm
                    ])
                } catch {
                    setFailure(error)
                    outFree.signal()
                    return
                }
            }
        }

        // Stage 2: Resident Core ML + Accelerate vImage Inference Loop
        var inSlot = 0
        var outSlot = 0
        do {
            while true {
                let rw0 = CFAbsoluteTimeGetCurrent()
                try waitInterruptible(inReady)
                readWaitMs += (CFAbsoluteTimeGetCurrent() - rw0) * 1000.0

                stateLock.lock()
                let isDone = inputEOF && inferredFrames >= readFrames
                stateLock.unlock()
                if isDone { break }

                let ww0 = CFAbsoluteTimeGetCurrent()
                try waitInterruptible(outFree)
                writeWaitMs += (CFAbsoluteTimeGetCurrent() - ww0) * 1000.0

                let inf0 = CFAbsoluteTimeGetCurrent()
                nonisolated(unsafe) let padSrc = inPadRGBASlots[inSlot]
                nonisolated(unsafe) let outDst = outRGBASlots[outSlot]
                let thermState = ProcessInfo.processInfo.thermalState
                let thermVal = Self.thermalInt(thermState)
                if thermVal > peakThermal { peakThermal = thermVal }

                // Pre-populate Lanczos-upscaled base image in outDst if strength < 1.0
                if clampedStrength < 0.9999 {
                    let centerPtr = padSrc + (margin * padW + margin) * 4
                    var sBuf = vImage_Buffer(data: centerPtr, height: vImagePixelCount(inH),
                                             width: vImagePixelCount(inW), rowBytes: padW * 4)
                    var dBuf = vImage_Buffer(data: outDst, height: vImagePixelCount(outH),
                                             width: vImagePixelCount(outW), rowBytes: outW * 4)
                    let err = vImageScale_ARGB8888(&sBuf, &dBuf, baseScaleTemp,
                                                   vImage_Flags(kvImageHighQualityResampling))
                    guard err == kvImageNoError else { throw Problem("视频帧缩放失败（\(err)）。") }
                }

                if clampedStrength > 0.0001 {
                    nonisolated(unsafe) let targetPtr = stageBuffer ?? outDst
                    let targetW = stageBuffer != nil ? stageW : outW
                    let targetH = stageBuffer != nil ? stageH : outH
                    let tileBlendStrength: Float = stageBuffer != nil ? 1.0 : clampedStrength

                    let coolEnough = conservative
                        ? (thermState == .nominal)
                        : (thermState != .serious && thermState != .critical)
                    let activeK = (liveGPUModel != nil && coolEnough) ? dynamicK : 0

                    if activeK > 0, let gpuModel = liveGPUModel, let wsG = wsGPU {
                        let splitIdx = totalTiles - activeK
                        let errLock = NSLock()
                        var tileErr: Error?
                        var dtANE = 0.0, dtGPU = 0.0
                        DispatchQueue.concurrentPerform(iterations: 2) { worker in
                            let w0 = CFAbsoluteTimeGetCurrent()
                            let sIdx = worker == 0 ? 0 : splitIdx
                            let eIdx = worker == 0 ? splitIdx : totalTiles
                            let m = worker == 0 ? schedule.primary : gpuModel
                            let ws = worker == 0 ? wsANE : wsG
                            for idx in sIdx..<eIdx {
                                if flag.isCancelled { return }
                                errLock.lock()
                                let bad = tileErr != nil
                                errLock.unlock()
                                if bad { return }
                                do {
                                    try autoreleasepool {
                                        let row = idx / cols, col = idx % cols
                                        let x = col * tileW, y = row * tileH
                                        if unshuffle == 1 {
                                            Self.fillPaddedSIMD(padSrc, padW: padW, x: x, y: y,
                                                                sideW: sideW, sideH: sideH, ws: ws)
                                        } else {
                                            Self.fillGeneral(padSrc, srcW: padW, x0: x, y0: y,
                                                             sideW: sideW, sideH: sideH, factor: unshuffle,
                                                             dst: ws.data, firstRow: 0, totalHeight: padH)
                                        }
                                        try Self.predictAndPlace(
                                            model: m, ws: ws, mode: mode, destBytes: targetPtr,
                                            destW: targetW, destH: targetH,
                                            dstX: x * tileScale, dstY: y * tileScale,
                                            outTileScale: tileScale, strength: tileBlendStrength, opaqueDest: true
                                        )
                                    }
                                } catch {
                                    errLock.lock()
                                    if tileErr == nil { tileErr = error }
                                    errLock.unlock()
                                    return
                                }
                            }
                            let elapsed = CFAbsoluteTimeGetCurrent() - w0
                            errLock.lock()
                            if worker == 0 { dtANE = elapsed } else { dtGPU = elapsed }
                            errLock.unlock()
                        }
                        if let tileErr { throw tileErr }
                        totalANETiles += splitIdx
                        totalGPUTiles += activeK

                        // Closed-loop live unified-memory load balancer: adapt dynamicK from actual ANE vs GPU tile times.
                        if splitIdx > 0 && activeK > 0 && dtANE > 0 && dtGPU > 0 {
                            let obsANE = dtANE / Double(splitIdx)
                            let obsGPU = dtGPU / Double(activeK)
                            emaTileANE = emaTileANE == 0 ? obsANE : (0.6 * emaTileANE + 0.4 * obsANE)
                            emaTileGPU = emaTileGPU == 0 ? obsGPU : (0.6 * emaTileGPU + 0.4 * obsGPU)
                            let targetK = HardwareScheduleStore.optimalK(
                                totalTiles: totalTiles, tANE: emaTileANE, tGPU: emaTileGPU, contention: 1.06
                            )
                            if targetK == 0 {
                                zeroKStreak += 1
                                if zeroKStreak >= 2 {
                                    dynamicK = 0
                                    liveGPUModel = nil
                                    wsGPU = nil
                                    releaseCached(mode, units: .cpuAndGPU)
                                    stateLock.lock()
                                    liveLabel = "Core ML (ANE)"
                                    liveDetail = "Core ML (ANE · \(profileName))"
                                    stateLock.unlock()
                                    HardwareScheduleStore.save(key: scheduleStoreKey(mode), tANE: emaTileANE, tGPU: emaTileGPU)
                                }
                            } else {
                                zeroKStreak = 0
                                if targetK < dynamicK { dynamicK -= 1 }
                                else if targetK > dynamicK { dynamicK += 1 }
                            }
                        }
                    } else {
                        for idx in 0..<totalTiles {
                            try check()
                            try autoreleasepool {
                                let row = idx / cols, col = idx % cols
                                let x = col * tileW, y = row * tileH
                                if unshuffle == 1 {
                                    Self.fillPaddedSIMD(padSrc, padW: padW, x: x, y: y,
                                                        sideW: sideW, sideH: sideH, ws: wsANE)
                                } else {
                                    Self.fillGeneral(padSrc, srcW: padW, x0: x, y0: y,
                                                     sideW: sideW, sideH: sideH, factor: unshuffle,
                                                     dst: wsANE.data, firstRow: 0, totalHeight: padH)
                                }
                                try Self.predictAndPlace(
                                    model: schedule.primary, ws: wsANE, mode: mode, destBytes: targetPtr,
                                    destW: targetW, destH: targetH,
                                    dstX: x * tileScale, dstY: y * tileScale,
                                    outTileScale: tileScale, strength: tileBlendStrength, opaqueDest: true
                                )
                            }
                        }
                        totalANETiles += totalTiles
                    }

                    // For fractional ratios (e.g. 1080p -> 1440p), downsample stageBuffer -> outDst and blend strength.
                    if let stagePtr = stageBuffer {
                        if clampedStrength >= 0.9999 {
                            var sBuf = vImage_Buffer(data: stagePtr, height: vImagePixelCount(stageH),
                                                     width: vImagePixelCount(stageW), rowBytes: stageW * 4)
                            var dBuf = vImage_Buffer(data: outDst, height: vImagePixelCount(outH),
                                                     width: vImagePixelCount(outW), rowBytes: outW * 4)
                            let err = vImageScale_ARGB8888(&sBuf, &dBuf, stageScaleTemp,
                                                           vImage_Flags(kvImageHighQualityResampling))
                            guard err == kvImageNoError else { throw Problem("目标分辨率缩放失败。") }
                        } else {
                            let scaledEnh = UnsafeMutablePointer<UInt8>.allocate(capacity: outW * outH * 4)
                            defer { scaledEnh.deallocate() }
                            var sBuf = vImage_Buffer(data: stagePtr, height: vImagePixelCount(stageH),
                                                     width: vImagePixelCount(stageW), rowBytes: stageW * 4)
                            var dBuf = vImage_Buffer(data: scaledEnh, height: vImagePixelCount(outH),
                                                     width: vImagePixelCount(outW), rowBytes: outW * 4)
                            let err = vImageScale_ARGB8888(&sBuf, &dBuf, stageScaleTemp,
                                                           vImage_Flags(kvImageHighQualityResampling))
                            guard err == kvImageNoError else { throw Problem("目标分辨率缩放失败。") }
                            Self.blendFullOpaque(src: scaledEnh, dst: outDst, pixels: outW * outH, strength: clampedStrength)
                        }
                    }
                }

                let frameInferMs = (CFAbsoluteTimeGetCurrent() - inf0) * 1000.0
                totalInferMs += frameInferMs

                inSlot = (inSlot + 1) % ringCount
                inFree.signal()

                stateLock.lock()
                outInferMs[outSlot] = frameInferMs
                outThermal[outSlot] = thermVal
                inferredFrames += 1
                stateLock.unlock()

                outSlot = (outSlot + 1) % ringCount
                outReady.signal()
            }

            stateLock.lock()
            inferredEOF = true
            stateLock.unlock()
            outReady.signal()
            ioGroup.wait()
            if let err = currentFailure() { throw err }
        } catch {
            setFailure(error)
            inFree.signal()
            outReady.signal()
            ioGroup.wait()
            throw error
        }

        if emaTileANE > 0 && emaTileGPU > 0 {
            HardwareScheduleStore.save(key: scheduleStoreKey(mode), tANE: emaTileANE, tGPU: emaTileGPU)
        }
        let avgMs = inferredFrames > 0 ? totalInferMs / Double(inferredFrames) : 0.0
        emit([
            "done": inferredFrames,
            "backend": liveLabel,
            "detail": liveDetail,
            "avg_infer_ms": round(avgMs * 10) / 10,
            "read_wait_ms": round(readWaitMs * 10) / 10,
            "write_wait_ms": round(writeWaitMs * 10) / 10,
            "ane_tiles": totalANETiles,
            "gpu_tiles": totalGPUTiles,
            "peak_thermal": peakThermal
        ])
    }

    // Multi-core Accelerate vImage frame normalizer for directory-based video engines (e.g. Real-CUGAN).
    static func normalizeDirectory(modelDir: URL, srcDir: URL, outDir: URL,
                                   outW: Int, outH: Int, strength: Double,
                                   job: Processing, emit: @escaping ([String: Any]) -> Void) throws
    {
        let fm = FileManager.default
        try fm.createDirectory(at: outDir, withIntermediateDirectories: true)
        let modelFrames = try fm.contentsOfDirectory(at: modelDir, includingPropertiesForKeys: nil)
            .filter { $0.pathExtension.lowercased() == "png" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
        let srcFrames = try fm.contentsOfDirectory(at: srcDir, includingPropertiesForKeys: nil)
            .filter { $0.pathExtension.lowercased() == "png" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
        let count = min(modelFrames.count, srcFrames.count)
        guard count > 0 else { throw Problem("超分帧为空。") }
        let s = Float(max(0.0, min(1.0, strength)))
        let space = CGColorSpace(name: CGColorSpace.sRGB)!
        let workers = min(count, max(2, min(8, AppleSiliconProfile.current.cpuCores)))
        let lock = NSLock()
        var next = 0, doneCount = 0
        var firstErr: Error?

        DispatchQueue.concurrentPerform(iterations: workers) { _ in
            while true {
                if job.flag.isCancelled { return }
                lock.lock()
                if firstErr != nil || next >= count { lock.unlock(); return }
                let idx = next
                next += 1
                lock.unlock()

                do {
                    try autoreleasepool {
                        let enhImg = try Picture.read(modelFrames[idx]).original
                        let enhRaster = try Self.scaleCGImageSIMD(enhImg, toW: outW, toH: outH, space: space)
                        let finalRaster: Raster
                        if s < 0.9999 {
                            let origImg = try Picture.read(srcFrames[idx]).original
                            let baseRaster = try Self.scaleCGImageSIMD(origImg, toW: outW, toH: outH, space: space)
                            if s > 0.0001 {
                                Self.blendFullOpaque(src: enhRaster.bytes, dst: baseRaster.bytes,
                                                     pixels: outW * outH, strength: s)
                            }
                            finalRaster = baseRaster
                        } else {
                            finalRaster = enhRaster
                        }
                        let target = outDir.appendingPathComponent(String(format: "frame_%08d.png", idx + 1))
                        try Self.writeFastPNG(try finalRaster.image(), to: target)
                    }
                    lock.lock()
                    doneCount += 1
                    let cur = doneCount
                    lock.unlock()
                    emit(["frame": cur, "total": count])
                } catch {
                    lock.lock()
                    if firstErr == nil { firstErr = error }
                    lock.unlock()
                    return
                }
            }
        }
        try job.check()
        if let err = firstErr { throw err }
    }

    static func scaleCGImageSIMD(_ img: CGImage, toW: Int, toH: Int, space: CGColorSpace) throws -> Raster {
        if img.width == toW && img.height == toH {
            return try Raster(img)
        }
        let src = try Raster(img)
        let dst = try Raster(toW, toH, space)
        var sBuf = vImage_Buffer(data: src.bytes, height: vImagePixelCount(src.height),
                                 width: vImagePixelCount(src.width), rowBytes: src.width * 4)
        var dBuf = vImage_Buffer(data: dst.bytes, height: vImagePixelCount(toH),
                                 width: vImagePixelCount(toW), rowBytes: toW * 4)
        let err = vImageScale_ARGB8888(&sBuf, &dBuf, nil, vImage_Flags(kvImageHighQualityResampling))
        guard err == kvImageNoError else { throw Problem("图像缩放失败。") }
        return dst
    }

    static func writeFastPNG(_ image: CGImage, to target: URL) throws {
        let fm = FileManager.default
        let tmp = target.deletingLastPathComponent().appendingPathComponent(".vero-\(UUID().uuidString).png")
        defer { try? fm.removeItem(at: tmp) }
        guard let dest = CGImageDestinationCreateWithURL(tmp as CFURL, UTType.png.identifier as CFString, 1, nil) else {
            throw Problem("无法写入视频帧。")
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else { throw Problem("视频帧编码失败。") }
        if fm.fileExists(atPath: target.path) { try fm.removeItem(at: target) }
        try fm.moveItem(at: tmp, to: target)
    }

    private static func thermalInt(_ state: ProcessInfo.ThermalState) -> Int {
        switch state {
        case .nominal: return 0
        case .fair: return 1
        case .serious: return 2
        case .critical: return 3
        @unknown default: return 0
        }
    }

    private static func readExactFrame(fd: Int32, into buf: UnsafeMutablePointer<UInt8>, count: Int) throws -> Bool {
        var offset = 0
        while offset < count {
            let n = Darwin.read(fd, buf + offset, count - offset)
            if n == 0 {
                if offset == 0 { return false }
                throw Problem("视频解码输入流意外中断。")
            }
            if n < 0 {
                if errno == EINTR { continue }
                throw Problem("读取视频帧流失败（errno=\(errno)）。")
            }
            offset += n
        }
        return true
    }

    private static func writeExactFrame(fd: Int32, from buf: UnsafePointer<UInt8>, count: Int) throws {
        var offset = 0
        while offset < count {
            let n = Darwin.write(fd, buf + offset, count - offset)
            if n < 0 {
                if errno == EINTR { continue }
                throw Problem("写入视频编码流失败（errno=\(errno)）。")
            }
            offset += n
        }
    }

    private static func unpackRGB24AndMirrorPad(srcRGB: UnsafeMutablePointer<UInt8>, inW: Int, inH: Int,
                                                dstPadRGBA: UnsafeMutablePointer<UInt8>,
                                                padW: Int, padH: Int, margin: Int)
    {
        let centerPtr = dstPadRGBA + (margin * padW + margin) * 4
        var srcBuf = vImage_Buffer(data: srcRGB, height: vImagePixelCount(inH),
                                   width: vImagePixelCount(inW), rowBytes: inW * 3)
        var dstBuf = vImage_Buffer(data: centerPtr, height: vImagePixelCount(inH),
                                   width: vImagePixelCount(inW), rowBytes: padW * 4)
        _ = vImageConvert_RGB888toRGBA8888(&srcBuf, nil, 255, &dstBuf, false, vImage_Flags(kvImageNoFlags))

        let rightPad = padW - margin - inW
        let bottomPad = padH - margin - inH
        // Mirror left and right margins (including trailing tile padding when frame < tile size).
        for y in 0..<inH {
            let rowPtr = dstPadRGBA + (y + margin) * padW * 4
            let innerPtr = rowPtr + margin * 4
            for m in 0..<margin {
                let leftSrc = mirror(m - margin, inW)
                memcpy(rowPtr + m * 4, innerPtr + leftSrc * 4, 4)
            }
            for m in 0..<rightPad {
                let rightSrc = mirror(inW + m, inW)
                memcpy(innerPtr + (inW + m) * 4, innerPtr + rightSrc * 4, 4)
            }
        }
        // Mirror top and bottom margin rows across full padW width.
        let rowBytes = padW * 4
        for m in 0..<margin {
            let topSrcY = margin + mirror(m - margin, inH)
            memcpy(dstPadRGBA + m * rowBytes, dstPadRGBA + topSrcY * rowBytes, rowBytes)
        }
        for m in 0..<bottomPad {
            let botSrcY = margin + mirror(inH + m, inH)
            memcpy(dstPadRGBA + (margin + inH + m) * rowBytes, dstPadRGBA + botSrcY * rowBytes, rowBytes)
        }
    }

    private static func packRGBA32ToRGB24(srcRGBA: UnsafeMutablePointer<UInt8>,
                                          dstRGB: UnsafeMutablePointer<UInt8>, width: Int, height: Int)
    {
        var sBuf = vImage_Buffer(data: srcRGBA, height: vImagePixelCount(height),
                                 width: vImagePixelCount(width), rowBytes: width * 4)
        var dBuf = vImage_Buffer(data: dstRGB, height: vImagePixelCount(height),
                                 width: vImagePixelCount(width), rowBytes: width * 3)
        _ = vImageConvert_RGBA8888toRGB888(&sBuf, &dBuf, vImage_Flags(kvImageNoFlags))
    }

    private static func mirror(_ i: Int, _ limit: Int) -> Int {
        let offset = (i % (2 * limit) + 2 * limit) % (2 * limit)
        return offset < limit ? offset : 2 * limit - offset - 1
    }

    // SIMD planar float32 pack for pre-padded opaque frames when side fits within padded dimensions.
    private static func fillPaddedSIMD(_ padRGBA: UnsafeMutablePointer<UInt8>, padW: Int,
                                       x: Int, y: Int, sideW: Int, sideH: Int, ws: TileWorkspace)
    {
        let start = padRGBA + (y * padW + x) * 4
        var srcBuf = vImage_Buffer(data: start, height: vImagePixelCount(sideH),
                                   width: vImagePixelCount(sideW), rowBytes: padW * 4)
        var r8 = vImage_Buffer(data: ws.inR8, height: vImagePixelCount(sideH),
                               width: vImagePixelCount(sideW), rowBytes: sideW)
        var g8 = vImage_Buffer(data: ws.inG8, height: vImagePixelCount(sideH),
                               width: vImagePixelCount(sideW), rowBytes: sideW)
        var b8 = vImage_Buffer(data: ws.inB8, height: vImagePixelCount(sideH),
                               width: vImagePixelCount(sideW), rowBytes: sideW)
        var a8 = vImage_Buffer(data: ws.inA8, height: vImagePixelCount(sideH),
                               width: vImagePixelCount(sideW), rowBytes: sideW)
        // ARGB8888toPlanar8 maps byte 0 -> arg1 (r8), byte 1 -> arg2 (g8), byte 2 -> arg3 (b8), byte 3 -> arg4 (a8).
        _ = vImageConvert_ARGB8888toPlanar8(&srcBuf, &r8, &g8, &b8, &a8, vImage_Flags(kvImageNoFlags))

        let planeCount = sideW * sideH
        var rf = vImage_Buffer(data: ws.data, height: vImagePixelCount(sideH),
                               width: vImagePixelCount(sideW), rowBytes: sideW * 4)
        var gf = vImage_Buffer(data: ws.data.advanced(by: planeCount), height: vImagePixelCount(sideH),
                               width: vImagePixelCount(sideW), rowBytes: sideW * 4)
        var bf = vImage_Buffer(data: ws.data.advanced(by: 2 * planeCount), height: vImagePixelCount(sideH),
                               width: vImagePixelCount(sideW), rowBytes: sideW * 4)
        _ = vImageConvert_Planar8toPlanarF(&r8, &rf, 1.0, 0.0, vImage_Flags(kvImageNoFlags))
        _ = vImageConvert_Planar8toPlanarF(&g8, &gf, 1.0, 0.0, vImage_Flags(kvImageNoFlags))
        _ = vImageConvert_Planar8toPlanarF(&b8, &bf, 1.0, 0.0, vImage_Flags(kvImageNoFlags))
    }

    private static func fillGeneral(_ srcBytes: UnsafeMutablePointer<UInt8>, srcW: Int,
                                    x0: Int, y0: Int, sideW: Int, sideH: Int,
                                    factor: Int, dst: UnsafeMutablePointer<Float>,
                                    firstRow: Int, totalHeight: Int)
    {
        let nW = sideW / factor, nH = sideH / factor
        let subPlane = nW * nH
        let xs = (0..<sideW).map { mirror(x0 + $0, srcW) * 4 }
        let table = invAlpha
        if factor == 1 {
            let rDst = dst, gDst = dst + subPlane, bDst = dst + 2 * subPlane
            for y in 0..<sideH {
                let row = srcBytes + 4 * (mirror(y0 + y, totalHeight) - firstRow) * srcW
                let base = y * sideW
                for x in 0..<sideW {
                    let p = row + xs[x]
                    let inv = table[Int(p[3])]
                    let idx = base + x
                    rDst[idx] = Float(p[0]) * inv
                    gDst[idx] = Float(p[1]) * inv
                    bDst[idx] = Float(p[2]) * inv
                }
            }
        } else {
            for y in 0..<sideH {
                let row = srcBytes + 4 * (mirror(y0 + y, totalHeight) - firstRow) * srcW
                let ym = (y % factor) * factor
                let yd = (y / factor) * nW
                for x in 0..<sideW {
                    let p = row + xs[x]
                    let inv = table[Int(p[3])]
                    let channel = (ym + (x % factor)) * subPlane
                    let offset = channel + yd + (x / factor)
                    dst[offset] = Float(p[0]) * inv
                    dst[4 * subPlane + offset] = Float(p[1]) * inv
                    dst[8 * subPlane + offset] = Float(p[2]) * inv
                }
            }
        }
    }

    private static func predictAndPlace(model: MLModel, ws: TileWorkspace, mode: Mode,
                                        destBytes: UnsafeMutablePointer<UInt8>, destW: Int, destH: Int,
                                        dstX: Int, dstY: Int, outTileScale: Int,
                                        strength: Float, opaqueDest: Bool) throws
    {
        let prediction = try model.prediction(from: ws.provider)
        guard let result = prediction.featureValue(for: "result")?.multiArrayValue,
              result.dataType == .float32,
              result.shape.map({ $0.intValue }) == [1, 3, ws.rawH, ws.rawW] else {
            throw Problem("模型返回的图片尺寸异常。")
        }
        try unpackSIMD(result, into: ws)

        let patchPtr: UnsafeMutablePointer<UInt8>
        let patchW: Int, patchH: Int
        if let scPtr = ws.scaledBytes {
            var sBuf = vImage_Buffer(data: ws.rawBytes, height: vImagePixelCount(ws.rawH),
                                     width: vImagePixelCount(ws.rawW), rowBytes: ws.rawW * 4)
            var dBuf = vImage_Buffer(data: scPtr, height: vImagePixelCount(ws.scaledH),
                                     width: vImagePixelCount(ws.scaledW), rowBytes: ws.scaledW * 4)
            let err = vImageScale_ARGB8888(&sBuf, &dBuf, ws.scaleTemp,
                                           vImage_Flags(kvImageHighQualityResampling))
            guard err == kvImageNoError else { throw Problem("分块重采样失败。") }
            patchPtr = scPtr
            patchW = ws.scaledW
            patchH = ws.scaledH
        } else {
            patchPtr = ws.rawBytes
            patchW = ws.rawW
            patchH = ws.rawH
        }

        let scaledMargin = mode.margin * outTileScale
        blendTile(patchPtr: patchPtr, patchW: patchW, patchH: patchH,
                  destPtr: destBytes, destW: destW, destH: destH,
                  x0: dstX, y0: dstY, margin: scaledMargin,
                  strength: strength, opaqueDest: opaqueDest)
    }

    private static func unpackSIMD(_ array: MLMultiArray, into ws: TileWorkspace) throws {
        let s = array.strides.map { $0.intValue }
        let pixels = array.dataPointer.assumingMemoryBound(to: Float.self)
        let w = ws.rawW, h = ws.rawH
        if s[3] == 1 {
            if s[2] == w && s[1] == h * w {
                var totalSum: Float = 0
                vDSP_sve(pixels, 1, &totalSum, vDSP_Length(3 * h * w))
                guard totalSum.isFinite else { throw Problem("计算结果异常，请尝试 CPU 模式。") }
            } else {
                for c in 0..<3 {
                    let planeBase = pixels.advanced(by: c * s[1])
                    for y in 0..<h {
                        var rowSum: Float = 0
                        vDSP_sve(planeBase.advanced(by: y * s[2]), 1, &rowSum, vDSP_Length(w))
                        guard rowSum.isFinite else { throw Problem("计算结果异常，请尝试 CPU 模式。") }
                    }
                }
            }
            var rf = vImage_Buffer(data: UnsafeMutableRawPointer(mutating: pixels),
                                   height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: s[2] * 4)
            var gf = vImage_Buffer(data: UnsafeMutableRawPointer(mutating: pixels.advanced(by: s[1])),
                                   height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: s[2] * 4)
            var bf = vImage_Buffer(data: UnsafeMutableRawPointer(mutating: pixels.advanced(by: 2 * s[1])),
                                   height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: s[2] * 4)
            var r8 = vImage_Buffer(data: ws.planeR8, height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w)
            var g8 = vImage_Buffer(data: ws.planeG8, height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w)
            var b8 = vImage_Buffer(data: ws.planeB8, height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w)
            var a8 = vImage_Buffer(data: ws.planeA8, height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w)
            var dst = vImage_Buffer(data: ws.rawBytes, height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w * 4)
            _ = vImageConvert_PlanarFtoPlanar8(&rf, &r8, 1.0, 0.0, vImage_Flags(kvImageNoFlags))
            _ = vImageConvert_PlanarFtoPlanar8(&gf, &g8, 1.0, 0.0, vImage_Flags(kvImageNoFlags))
            _ = vImageConvert_PlanarFtoPlanar8(&bf, &b8, 1.0, 0.0, vImage_Flags(kvImageNoFlags))
            _ = vImageConvert_Planar8toARGB8888(&r8, &g8, &b8, &a8, &dst, vImage_Flags(kvImageNoFlags))
            return
        }
        for y in 0..<h {
            for x in 0..<w {
                let offset = y * s[2] + x * s[3]
                let p = ws.rawBytes + (y * w + x) * 4
                for c in 0..<3 {
                    let value = pixels[offset + c * s[1]]
                    guard value.isFinite else { throw Problem("计算结果异常，请尝试 CPU 模式。") }
                    p[c] = UInt8(max(0, min(255, value * 255 + 0.5)))
                }
                p[3] = 255
            }
        }
    }

    private static func blendTile(patchPtr: UnsafePointer<UInt8>, patchW: Int, patchH: Int,
                                  destPtr: UnsafeMutablePointer<UInt8>, destW: Int, destH: Int,
                                  x0: Int, y0: Int, margin: Int, strength: Float, opaqueDest: Bool)
    {
        let copyW = min(patchW - margin * 2, destW - x0)
        let copyH = min(patchH - margin * 2, destH - y0)
        guard copyW > 0, copyH > 0 else { return }

        if opaqueDest && strength >= 0.9999 {
            let rowBytes = copyW * 4
            for y in 0..<copyH {
                let dstRow = destPtr + ((y0 + y) * destW + x0) * 4
                let srcRow = patchPtr + ((margin + y) * patchW + margin) * 4
                memcpy(dstRow, srcRow, rowBytes)
            }
            return
        }
        if opaqueDest {
            let w = Int((strength * 256.0).rounded())
            let invW = 256 - w
            for y in 0..<copyH {
                let dstRow = destPtr + ((y0 + y) * destW + x0) * 4
                let srcRow = patchPtr + ((margin + y) * patchW + margin) * 4
                for i in stride(from: 0, to: copyW * 4, by: 4) {
                    dstRow[i] = UInt8(clamping: (Int(dstRow[i]) * invW + Int(srcRow[i]) * w + 128) >> 8)
                    dstRow[i + 1] = UInt8(clamping: (Int(dstRow[i + 1]) * invW + Int(srcRow[i + 1]) * w + 128) >> 8)
                    dstRow[i + 2] = UInt8(clamping: (Int(dstRow[i + 2]) * invW + Int(srcRow[i + 2]) * w + 128) >> 8)
                    dstRow[i + 3] = 255
                }
            }
            return
        }
        for y in 0..<copyH {
            let start = destPtr + ((y0 + y) * destW + x0) * 4
            let row = patchPtr + ((margin + y) * patchW + margin) * 4
            for x in 0..<copyW {
                let p = start + 4 * x, src = row + 4 * x
                let a = Float(p[3]) / 255
                for c in 0..<3 {
                    let original = Float(p[c])
                    let value = original + (Float(src[c]) * a - original) * strength
                    p[c] = min(p[3], UInt8(clamping: Int(value + 0.5)))
                }
            }
        }
    }

    private static func blendFullOpaque(src: UnsafePointer<UInt8>, dst: UnsafeMutablePointer<UInt8>,
                                        pixels: Int, strength: Float)
    {
        let w = Int((strength * 256.0).rounded())
        let invW = 256 - w
        for i in stride(from: 0, to: pixels * 4, by: 4) {
            dst[i] = UInt8(clamping: (Int(dst[i]) * invW + Int(src[i]) * w + 128) >> 8)
            dst[i + 1] = UInt8(clamping: (Int(dst[i + 1]) * invW + Int(src[i + 1]) * w + 128) >> 8)
            dst[i + 2] = UInt8(clamping: (Int(dst[i + 2]) * invW + Int(src[i + 2]) * w + 128) >> 8)
            dst[i + 3] = 255
        }
    }
}
