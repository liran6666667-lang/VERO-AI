import Vision
import CryptoKit
import Foundation

enum PortraitModels {
    static let directory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("VERO/Models", isDirectory: true)
    static let hashes: [Mode: String] = [
        .gfpgan: "6548e54cbcf248af385248f0c1193b359c37a0f98b836282b09cf48af4fd2b73",
        .codeformer: "91e7e881c5001fea4a535e8f96eaeaa672d30c963a678a3e27f0429a6620f57a"
    ]
    static func path(_ mode: Mode) -> URL { directory.appendingPathComponent(mode.rawValue + ".onnx") }
    // Imports always write to Application Support. A signed, bundled model
    // can run directly from a read-only install, including the mounted DMG.
    static func inferencePath(_ mode: Mode) -> URL {
        Bundle.main.url(forResource: mode.rawValue, withExtension: "onnx", subdirectory: "Models")
            ?? path(mode)
    }
    static func identify(_ url: URL) throws -> Mode {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var sha = SHA256()
        while let data = try handle.read(upToCount: 1 << 20), !data.isEmpty { sha.update(data: data) }
        let digest = sha.finalize().map { String(format: "%02x", $0) }.joined()
        guard let match = hashes.first(where: { $0.value == digest }) else {
            throw Problem("模型校验未通过。请选择与 VERO 1.0 的 MODELS.md 中 SHA256 一致的 gfpgan.onnx 或 codeformer.onnx。")
        }
        return match.key
    }
    static func install(_ source: URL) throws -> Mode {
        let fm = FileManager.default
        try fm.createDirectory(at: directory, withIntermediateDirectories: true)
        let temp = directory.appendingPathComponent(UUID().uuidString)
        defer { try? fm.removeItem(at: temp) }
        try fm.copyItem(at: source, to: temp)
        let mode = try identify(temp)
        let dest = path(mode)
        if fm.fileExists(atPath: dest.path) { _ = try fm.replaceItemAt(dest, withItemAt: temp) }
        else { try fm.moveItem(at: temp, to: dest) }
        return mode
    }
}

private final class PortraitSession {
    let handle: UnsafeMutableRawPointer
    init(_ url: URL, _ device: Device) throws {
        var message = [CChar](repeating: 0, count: 512)
        guard let ptr = loadFace(url.path, device != .cpu, device == .gpu, &message, 512) else { throw Problem(String(cString: message)) }
        handle = ptr
    }
    deinit { releaseFace(handle) }

    func predict(_ image: Raster, strength: Double) throws -> Raster {
        let n = 512 * 512
        var tensor = [Float](repeating: 0, count: 3*n)
        for i in 0..<n {
            for c in 0..<3 { tensor[c*n+i] = Float(image.bytes[4*i+c]) / 127.5 - 1 }
        }
        var message = [CChar](repeating: 0, count: 512)
        guard restoreFace(handle, &tensor, 1 - 0.7 * strength, &message, 512) else {
            throw Problem(String(cString: message))
        }
        let result = try Raster(512, 512, image.ctx.colorSpace!)
        for i in 0..<n {
            for c in 0..<3 {
                let value = tensor[c*n+i]
                guard value.isFinite else { throw Problem("人像修复输出无效。") }
                result.bytes[4*i+c] = UInt8(min(255, max(0, value * 127.5 + 128)))
            }
            result.bytes[4*i+3] = 255
        }
        return result
    }
}

struct FaceMapping {
    // Top-left coordinates in the aligned 512-pixel face. Fit a similarity
    // transform by least squares so the crop cannot shear the face.
    static let canonical = [CGPoint(x: 192.981, y: 239.947), CGPoint(x: 318.903, y: 240.194),
                            CGPoint(x: 256.634, y: 314.019), CGPoint(x: 201.261, y: 371.410),
                            CGPoint(x: 313.089, y: 371.151)]
    let toSource: CGAffineTransform
    init?(_ points: [CGPoint]) {
        guard points.count == 5 else { return nil }
        func mean(_ pts: [CGPoint]) -> CGPoint {
            CGPoint(x: pts.map(\.x).reduce(0,+)/5, y: pts.map(\.y).reduce(0,+)/5)
        }
        let a = mean(Self.canonical), b = mean(points)
        var dot = 0.0, cross = 0.0, sum = 0.0
        for (p, q) in zip(Self.canonical, points) {
            let x = p.x-a.x, y = p.y-a.y, u = q.x-b.x, v = q.y-b.y
            dot += x*u + y*v
            cross += x*v - y*u
            sum += x*x + y*y
        }
        let c = dot/sum, s = cross/sum
        guard c*c + s*s > 0.0001 else { return nil }
        toSource = CGAffineTransform(a: c, b: s, c: -s, d: c,
                                     tx: b.x - c*a.x + s*a.y, ty: b.y - s*a.x - c*a.y)
    }

    static func detect(_ image: CGImage, cpu: Bool) throws -> [FaceMapping] {
        let request = VNDetectFaceLandmarksRequest()
        request.usesCPUOnly = cpu
        try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
        let size = CGSize(width: image.width, height: image.height)
        func center(_ eye: [CGPoint]) -> CGPoint {
            var sum = CGPoint.zero
            for point in eye { sum.x += point.x; sum.y += point.y }
            return CGPoint(x: sum.x / CGFloat(eye.count), y: sum.y / CGFloat(eye.count))
        }
        var result = [FaceMapping]()
        for face in request.results ?? [] {
            guard let lm = face.landmarks, let l = lm.leftEye?.pointsInImage(imageSize: size),
                  let r = lm.rightEye?.pointsInImage(imageSize: size),
                  let nose = lm.noseCrest?.pointsInImage(imageSize: size).last,
                  let mouth = lm.outerLips?.pointsInImage(imageSize: size),
                  let left = mouth.min(by: { $0.x < $1.x }), let right = mouth.max(by: { $0.x < $1.x }),
                  !l.isEmpty, !r.isEmpty else { continue }
            let eyes = [center(l), center(r)].sorted { $0.x < $1.x }
            let points = eyes + [nose,left,right]
            let flipped = points.map { CGPoint(x: $0.x, y: size.height-$0.y) }
            if let mapping = FaceMapping(flipped) { result.append(mapping) }
        }
        return result
    }

    func align(_ image: CGImage) throws -> Raster {
        let patch = try Raster(512, 512, image.space)
        patch.ctx.translateBy(x: 0, y: 512)
        patch.ctx.scaleBy(x: 1, y: -1)
        patch.ctx.concatenate(toSource.inverted())
        patch.ctx.translateBy(x: 0, y: CGFloat(image.height))
        patch.ctx.scaleBy(x: 1, y: -1)
        patch.ctx.interpolationQuality = .high
        patch.ctx.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        return patch
    }

    func composite(_ patch: Raster, into image: Raster, scale: Int, strength: Double) {
        let dst = toSource.concatenating(CGAffineTransform(scaleX: CGFloat(scale), y: CGFloat(scale)))
        let rect = CGRect(x: 0, y: 0, width: 512, height: 512).applying(dst)
            .intersection(CGRect(x: 0, y: 0, width: image.width, height: image.height)).integral
        guard !rect.isNull else { return }
        let inverse = dst.inverted()
        for y in Int(rect.minY)..<Int(rect.maxY) {
            for x in Int(rect.minX)..<Int(rect.maxX) {
                let p = CGPoint(x: Double(x)+0.5, y: Double(y)+0.5).applying(inverse)
                let u = (p.x-256)/182, v = (p.y-263)/213
                let weight = Double(min(1, max(0, (1-u*u-v*v)*3))) * strength
                if weight == 0 { continue }
                let fx = p.x - 0.5, fy = p.y - 0.5
                let ix = Int(fx), iy = Int(fy)
                let tx = Double(fx) - Double(ix), ty = Double(fy) - Double(iy)
                let a = patch.bytes + 4*(iy*512+ix), b = a + 2048
                let out = image.bytes + 4*(y*image.width+x)
                for c in 0..<3 {
                    let top = Double(a[c]) * (1-tx) + Double(a[c+4]) * tx
                    let bottom = Double(b[c]) * (1-tx) + Double(b[c+4]) * tx
                    let corrected = (top * (1-ty) + bottom * ty) * Double(out[3]) / 255
                    out[c] = UInt8(clamping: Int((Double(out[c]) * (1-weight) + corrected * weight).rounded()))
                }
            }
        }
    }
}

extension Processing {
    func faces(_ image: CGImage, _ opt: Options, report: Report) throws -> CGImage {
        report(0, "正在定位面部特征")
        let found = try FaceMapping.detect(image, cpu: opt.device == .cpu)
        try check()
        guard !found.isEmpty else { throw Problem("未检测到清晰的面部特征，请换一张正面人像或选择通用精修。") }
        let out = try Raster(image, image.width * opt.scale, image.height * opt.scale)
        var session: PortraitSession?
        let url = PortraitModels.inferencePath(opt.mode)
        if opt.mode.external {
            guard try PortraitModels.identify(url) == opt.mode else { throw Problem("模型不匹配。") }
            if opt.device != .cpu { session = try? PortraitSession(url, opt.device) }
            if session == nil { session = try PortraitSession(url, .cpu) }
        }
        for (i, face) in found.enumerated() {
            try check()
            try autoreleasepool {
                let status = "正在增强人像  \(i+1) / \(found.count)"
                report(Double(i)/Double(found.count), status)
                let patch = try face.align(image)
                let result: Raster
                if let active = session {
                    do { result = try active.predict(patch, strength: opt.strength) }
                    catch {
                        try check()
                        let fallback = try PortraitSession(url, .cpu)
                        session = fallback
                        result = try fallback.predict(patch, strength: opt.strength)
                    }
                } else {
                    var options = opt
                    options.mode = .light
                    options.scale = 1
                    options.strength = 1
                    let enhanced = try run(patch.image(), options) { portion, _ in
                        report((Double(i) + portion) / Double(found.count), status)
                    }
                    result = try Raster(enhanced)
                }
                try check()
                face.composite(result, into: out, scale: opt.scale, strength: opt.strength)
            }
        }
        return try out.image()
    }
}
