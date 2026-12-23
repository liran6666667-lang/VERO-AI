import Foundation
import CoreML
import CoreGraphics

enum Mode: String, CaseIterable, Identifiable {
    case quick, general, light, anime, clean, jpeg, photo, portrait, gfpgan, codeformer
    var id: String { rawValue }
    var label: String {
        switch self {
        case .quick: return "快速增强"
        case .general: return "通用精修"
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
    var side: Int {
        switch self {
        case .light, .clean, .jpeg: return 320
        case .photo: return 192
        case .quick: return 256
        default: return 160
        }
    }
    var margin: Int { side == 160 || self == .quick ? 16 : 32 }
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

final class Processing {
    private let flag = Progress(totalUnitCount: 1)
    func cancel() { flag.cancel() }
    func check() throws { if flag.isCancelled { throw CancellationError() } }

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
        guard let url = Bundle.main.url(forResource: mode.resource, withExtension: "mlmodelc", subdirectory: "Models")
        else { throw Problem("未找到 \(mode.label) 模型，请重新安装 VERO。") }
        report(0, "正在加载 \(mode.label)")
        let config = MLModelConfiguration()
        config.computeUnits = settings.device.units
        let model = try MLModel(contentsOf: url, configuration: config)
        try check()
        let scale = settings.scale
        // In low-memory mode decode only the rows needed for each band.
        let full = try settings.economy ? nil : Raster(source)
        let dest = try Raster(source, source.width * scale, source.height * scale)
        let side = mode.side, margin = mode.margin, tile = side - 2 * margin
        let cols = (source.width + tile - 1) / tile, rows = (source.height + tile - 1) / tile
        let unshuffle = mode == .light ? 2 : 1
        let size = side / unshuffle
        let channels = mode == .clean || mode == .jpeg ? 4 : 3 * unshuffle * unshuffle
        let shape = [1, channels, size, size].map { NSNumber(value: $0) }
        let input = try MLMultiArray(shape: shape, dataType: .float32)
        let data = input.dataPointer.assumingMemoryBound(to: Float.self)
        if channels == 4 {
            data.advanced(by: 3 * size * size).update(repeating: (mode == .jpeg ? 25 : 15) / Float(255), count: size * size)
        }
        let provider = try MLDictionaryFeatureProvider(dictionary: ["input": input])
        let label = settings.device == .cpu ? "CPU" : "Core ML"
        let rawSize = side * mode.nativeScale
        let patch = try Raster(rawSize, rawSize, source.space)
        let strength = Float(min(1, settings.strength))
        report(0, "正在分析图片")
        for row in 0..<rows {
            let first = full == nil ? max(0, min(row * tile - margin, source.height - side)) : 0
            let src: Raster
            if let full { src = full }
            else {
                let last = min(source.height, row * tile + side - margin)
                let area = CGRect(x: 0, y: first, width: source.width, height: last - first)
                guard let band = source.cropping(to: area) else { throw Problem("无法读取图片分块。") }
                src = try Raster(band)
            }
            for col in 0..<cols {
                try check()
                try autoreleasepool {
                    let x = col * tile, y = row * tile
                    Self.fill(src, x - margin, y - margin, side, unshuffle, data,
                              firstRow: first, totalHeight: source.height)
                    let prediction = try model.prediction(from: provider)
                    guard let result = prediction.featureValue(for: "result")?.multiArrayValue,
                          result.dataType == .float32,
                          result.shape.map({ $0.intValue }) == [1, 3, rawSize, rawSize] else {
                        throw Problem("模型返回的图片尺寸异常。")
                    }
                    try check()
                    try Self.unpack(result, patch)
                    // Scale with the overlapping context still attached, then
                    // copy just the center. Never allocate a full 4x float image.
                    let scaled = try scale == mode.nativeScale ? patch :
                        Raster(patch.image(), side * scale, side * scale)
                    Self.blend(scaled, dest, x * scale, y * scale, margin * scale, strength)
                }
                let done = row * cols + col + 1
                report(Double(done) / Double(rows * cols), "\(label)  ·  \(done) / \(rows * cols)")
            }
        }
        try check()
        return try dest.image()
    }

    private static func mirror(_ i: Int, _ limit: Int) -> Int {
        let offset = (i % (2 * limit) + 2 * limit) % (2 * limit)
        return offset < limit ? offset : 2 * limit - offset - 1
    }
    private static func fill(_ src: Raster, _ x0: Int, _ y0: Int, _ side: Int,
                             _ factor: Int, _ dst: UnsafeMutablePointer<Float>, firstRow: Int, totalHeight: Int) {
        let n = side / factor, plane = side * side
        let xs = (0..<side).map { mirror(x0 + $0, src.width) }
        for y in 0..<side {
            let row = src.bytes + 4 * (mirror(y0 + y, totalHeight) - firstRow) * src.width
            for x in 0..<side {
                let p = row + xs[x] * 4
                let inv = 1 / Float(max(1, p[3]))
                let channel = ((y % factor) * factor + x % factor) * n * n
                let offset = channel + (y / factor) * n + x / factor
                dst[offset] = Float(p[0]) * inv
                dst[plane + offset] = Float(p[1]) * inv
                dst[2 * plane + offset] = Float(p[2]) * inv
            }
        }
    }
    private static func unpack(_ array: MLMultiArray, _ dst: Raster) throws {
        let s = array.strides.map { $0.intValue }
        let pixels = array.dataPointer.assumingMemoryBound(to: Float.self)
        for y in 0..<dst.height {
            for x in 0..<dst.width {
                let offset = y * s[2] + x * s[3]
                let p = dst.bytes + (y * dst.width + x) * 4
                for c in 0..<3 {
                    let value = pixels[offset + c * s[1]]
                    guard value.isFinite else { throw Problem("计算结果异常，请尝试 CPU 模式。") }
                    p[c] = UInt8(max(0, min(255, value * 255 + 0.5)))
                }
                p[3] = 255
            }
        }
    }
    private static func blend(_ patch: Raster, _ dest: Raster, _ x0: Int, _ y0: Int,
                              _ margin: Int, _ strength: Float) {
        let edge = patch.width - margin * 2
        for y in 0..<min(edge, dest.height-y0) {
            let start = dest.bytes + ((y0 + y) * dest.width + x0) * 4
            let row = patch.bytes + ((margin + y) * patch.width + margin) * 4
            for x in 0..<min(edge, dest.width-x0) {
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
}
