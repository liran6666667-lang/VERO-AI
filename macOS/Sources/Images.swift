import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
import CoreImage

struct Problem: LocalizedError {
    let text: String
    init(_ text: String) { self.text = text }
    var errorDescription: String? { text }
}

enum Format: String, CaseIterable, Identifiable {
    case auto = "跟随原图", png = "PNG", jpeg = "JPEG", heic = "HEIC", webp = "WebP", tiff = "TIFF"
    var id: String { rawValue }
    var ext: String {
        switch self {
        case .jpeg: return "jpg"
        case .tiff: return "tif"
        default: return rawValue.lowercased()
        }
    }
    func resolved(_ url: URL) -> Format {
        if self != .auto { return self }
        switch url.pathExtension.lowercased() {
        case "jpeg", "jpg": return .jpeg
        case "heic", "heif": return .heic
        case "webp": return .webp
        case "tif", "tiff": return .tiff
        default: return .png
        }
    }
    static let inputs: [UTType] = [.png, .jpeg, .heic, .heif, .webP, .tiff, .bmp]
    func validate(_ source: URL, _ w: Int, _ h: Int) throws {
        if resolved(source) == .webp && max(w,h) > 16383 {
            throw Problem("WebP 单边最多 16383 像素，请改用 PNG 或 TIFF。")
        }
    }
}

extension CGImage {
    var pixels: String { "\(width) × \(height)" }
    var space: CGColorSpace {
        if let colorSpace, colorSpace.model == .rgb, colorSpace.supportsOutput { return colorSpace }
        return CGColorSpace(name: CGColorSpace.sRGB)!
    }
    func transformed(_ orientation: CGImagePropertyOrientation) throws -> CGImage {
        let ci = CIImage(cgImage: self).oriented(orientation)
        guard let out = Picture.context.createCGImage(ci, from: ci.extent, format: .RGBA8,
                                                       colorSpace: space) else { throw Problem("无法变换这张图片。") }
        return out
    }
    func resized(_ w: Int, _ h: Int) throws -> CGImage {
        if w == width && h == height { return self }
        return try Raster(self, w, h).image()
    }
    func preview() throws -> CGImage {
        let ratio = min(1.0, 3584 / Double(max(width, height)))
        return try resized(max(1, Int((Double(width) * ratio).rounded())),
                           max(1, Int((Double(height) * ratio).rounded())))
    }
}

// Tightly packed, premultiplied RGBA. Rows run from top to bottom.
final class Raster {
    let ctx: CGContext
    let bytes: UnsafeMutablePointer<UInt8>
    let width: Int
    let height: Int

    init(_ w: Int, _ h: Int, _ space: CGColorSpace) throws {
        let info = CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.premultipliedLast.rawValue
        guard w > 0, h > 0, let c = CGContext(data: nil, width: w, height: h,
            bitsPerComponent: 8, bytesPerRow: w * 4, space: space, bitmapInfo: info),
            let ptr = c.data else { throw Problem("内存不足，或图片颜色空间不受支持。请降低倍率后重试。") }
        ctx = c
        width = w
        height = h
        bytes = ptr.assumingMemoryBound(to: UInt8.self)
    }
    convenience init(_ image: CGImage, _ w: Int? = nil, _ h: Int? = nil, white: Bool = false) throws {
        try self.init(w ?? image.width, h ?? image.height, image.space)
        let rect = CGRect(x: 0, y: 0, width: width, height: height)
        if white {
            ctx.setFillColor(gray: 1, alpha: 1)
            ctx.fill(rect)
        } else { ctx.setBlendMode(.copy) }
        ctx.interpolationQuality = .high
        ctx.draw(image, in: rect)
    }
    func image() throws -> CGImage {
        guard let result = ctx.makeImage() else { throw Problem("图像处理失败，请降低输出倍率。") }
        return result
    }

    func unpremultiply() {
        for i in stride(from: 0, to: width * height * 4, by: 4) {
            let a = Int(bytes[i + 3])
            if a > 0 && a < 255 {
                for c in 0..<3 { bytes[i+c] = UInt8(clamping: (Int(bytes[i+c]) * 255 + a/2) / a) }
            }
        }
    }
}

struct Picture {
    let url: URL
    let original: CGImage
    let metadata: [String: Any]
    var firstFrameOnly = false
    static let context = CIContext(options: [.cacheIntermediates: false])

    static func outputPreview(_ url: URL) -> CGImage? {
        guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
        let options: [CFString:Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                                      kCGImageSourceCreateThumbnailWithTransform: true,
                                      kCGImageSourceThumbnailMaxPixelSize: 3584,
                                      kCGImageSourceShouldCacheImmediately: true]
        return CGImageSourceCreateThumbnailAtIndex(src, 0, options as CFDictionary)
    }
    static func checkSize(_ w: Int, _ h: Int, scale: Int) throws {
        let budget = min(320_000_000, Int(ProcessInfo.processInfo.physicalMemory / 52))
        guard (1...4).contains(scale), (1...100_000).contains(w), (1...100_000).contains(h),
              w * h * scale * scale <= budget else {
            throw Problem("图片超出当前内存预算。请裁剪图片或降低输出倍率后重试。")
        }
    }
    static func read(_ url: URL) throws -> Picture {
        guard url.isFileURL, let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [String: Any],
              let w = props[kCGImagePropertyPixelWidth as String] as? Int,
              let h = props[kCGImagePropertyPixelHeight as String] as? Int else {
            throw Problem("无法读取图片，请选择有效的照片或插画文件。")
        }
        try checkSize(w, h, scale: 1)
        let opts: [CFString: Any] = [kCGImageSourceShouldCacheImmediately: true]
        guard let raw = CGImageSourceCreateImageAtIndex(source, 0, opts as CFDictionary),
              CGImageSourceGetStatusAtIndex(source, 0) == .statusComplete else {
            throw Problem("图片损坏或格式不支持。")
        }
        let direction = CGImagePropertyOrientation(rawValue: (props[kCGImagePropertyOrientation as String] as? NSNumber)?.uint32Value ?? 1) ?? .up
        let image = try direction == .up ? raw : raw.transformed(direction)
        var meta: [String: Any] = [:]
        for key in [kCGImagePropertyExifDictionary, kCGImagePropertyGPSDictionary, kCGImagePropertyTIFFDictionary,
                    kCGImagePropertyIPTCDictionary, kCGImagePropertyDPIWidth, kCGImagePropertyDPIHeight] {
            meta[key as String] = props[key as String]
        }
        return Picture(url: url, original: image, metadata: meta, firstFrameOnly: CGImageSourceGetCount(source) > 1)
    }

    func properties(_ image: CGImage, keep: Bool) -> [String: Any] {
        var props = keep ? metadata : [:]
        let tag = kCGImagePropertyExifDictionary as String
        if var exif = props[tag] as? [String: Any] {
            exif[kCGImagePropertyExifPixelXDimension as String] = image.width
            exif[kCGImagePropertyExifPixelYDimension as String] = image.height
            props[tag] = exif
        }
        if var tiff = props[kCGImagePropertyTIFFDictionary as String] as? [String: Any] {
            tiff[kCGImagePropertyTIFFOrientation as String] = 1
            props[kCGImagePropertyTIFFDictionary as String] = tiff
        }
        props[kCGImagePropertyOrientation as String] = 1
        return props
    }

    func save(_ result: CGImage, folder: URL?, format: Format, keep: Bool,
              check: () throws -> Void = {}) throws -> URL {
        let fmt = format.resolved(url)
        let dir = folder ?? url.deletingLastPathComponent()
        let tmp = dir.appendingPathComponent(".vero-\(UUID().uuidString).\(fmt.ext)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        try check()
        var props = properties(result, keep: keep)
        if fmt == .webp {
            try Self.webP(result, properties: keep ? props : [:]).write(to: tmp)
        } else {
            let type: UTType = fmt == .jpeg ? .jpeg : fmt == .heic ? .heic : fmt == .tiff ? .tiff : .png
            guard let destination = CGImageDestinationCreateWithURL(tmp as CFURL, type.identifier as CFString, 1, nil)
            else { throw Problem("无法创建文件，请选择可写入的保存位置。") }
            if fmt == .jpeg || fmt == .heic { props[kCGImageDestinationLossyCompressionQuality as String] = 0.95 }
            let encoded = try fmt == .jpeg ? Raster(result, white: true).image() : result
            CGImageDestinationAddImage(destination, encoded, props as CFDictionary)
            guard CGImageDestinationFinalize(destination) else {
                throw Problem("写入失败，请检查可用空间、目录权限或更换文件格式。")
            }
        }
        try check()
        let stem = url.deletingPathExtension().lastPathComponent + "_vero"
        for n in 1...10000 {
            let dest = dir.appendingPathComponent(stem + (n == 1 ? "" : "_\(n)") + "." + fmt.ext)
            if FileManager.default.fileExists(atPath: dest.path) { continue }
            // Publish only a finished image. Never replace an existing file.
            do { try FileManager.default.moveItem(at: tmp, to: dest); return dest }
            catch let e as CocoaError where e.code == .fileWriteFileExists { continue }
        }
        throw Problem("重名文件过多，请更换保存目录。")
    }

    // ImageIO can read WebP but cannot write it. Use a tiny JPEG container to
    // serialize ImageIO's sanitized metadata as an EXIF APP1 block for libwebp.
    private static func exifBlock(_ props: [String: Any], _ image: CGImage) -> Data {
        let data = NSMutableData()
        guard !props.isEmpty, let dest = CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString, 1, nil),
              let pixel = image.cropping(to: CGRect(x: 0, y: 0, width: 1, height: 1)) else { return Data() }
        CGImageDestinationAddImage(dest, pixel, props as CFDictionary)
        guard CGImageDestinationFinalize(dest) else { return Data() }
        let d = data as Data
        var offset = 2
        while offset + 10 <= d.count && d[offset] == 255 {
            let size = Int(d[offset+2]) * 256 + Int(d[offset+3])
            guard size >= 2, offset+2+size <= d.count else { break }
            if d[offset+1] == 225 && size >= 8 && d[(offset+4)..<(offset+10)] == Data("Exif\0\0".utf8) {
                var block = Data(d[(offset+10)..<(offset+2+size)])
                fixExifSize(&block, width: image.width, height: image.height)
                return block
            }
            offset += 2 + size
        }
        return Data()
    }

    // The JPEG writer always stamps its own dimensions. Patch only scalar
    // SHORT/LONG dimensions inside the TIFF directory it just generated.
    private static func fixExifSize(_ block: inout Data, width: Int, height: Int) {
        guard block.count >= 8 else { return }
        let little = block[0] == 0x49
        func read(_ offset: Int, _ length: Int) -> Int {
            guard offset >= 0, offset+length <= block.count else { return 0 }
            var value = 0
            for i in 0..<length {
                let position = little ? i : length-1-i
                value |= Int(block[offset+i]) << (position*8)
            }
            return value
        }
        func entries(_ start: Int) -> [Int] {
            let count = read(start,2)
            guard start >= 8 && start+2+count*12 <= block.count else { return [] }
            return (0..<count).map { start+2+$0*12 }
        }
        let root = entries(read(4,4))
        var tags = root
        if let pointer = root.first(where: { read($0,2) == 0x8769 }) {
            tags += entries(read(pointer+8,4))
        }
        for entry in tags {
            let key = read(entry,2), kind = read(entry+2,2)
            guard [0x0100,0x0101,0xa002,0xa003].contains(key), [3,4].contains(kind),
                  read(entry+4,4) == 1 else { continue }
            let length = kind == 3 ? 2 : 4
            let value = [0x0100,0xa002].contains(key) ? width : height
            for i in 0..<length {
                let shift = (little ? i : length-1-i) * 8
                block[entry+8+i] = UInt8(truncatingIfNeeded: value >> shift)
            }
        }
    }
    private static func webP(_ image: CGImage, properties: [String: Any]) throws -> Data {
        guard max(image.width, image.height) <= 16383 else { throw Problem("WebP 单边最多 16383 像素，请改用 PNG 或 TIFF。") }
        let rgb = try Raster(image)
        rgb.unpremultiply()
        let icc = image.space.copyICCData() as Data? ?? Data()
        let exif = exifBlock(properties, image)
        var bytes: UnsafeMutablePointer<UInt8>?
        let length = icc.withUnsafeBytes { profile in
            exif.withUnsafeBytes { metadata in
                encodeWebP(rgb.bytes, Int32(image.width), Int32(image.height), 95,
                           profile.bindMemory(to: UInt8.self).baseAddress, profile.count,
                           metadata.bindMemory(to: UInt8.self).baseAddress, metadata.count, &bytes)
            }
        }
        guard let bytes, length > 0 else { throw Problem("WebP 编码失败。") }
        defer { releaseWebP(bytes) }
        return Data(bytes: bytes, count: length)
    }
}
