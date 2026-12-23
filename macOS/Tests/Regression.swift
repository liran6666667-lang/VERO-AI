import AppKit
import ImageIO

func require(_ yes: Bool, _ label: String) throws {
    if !yes { throw Problem("FAIL: " + label) }
    print("PASS", label)
}
func validateImages(_ d: URL) throws {
    let sample = try Picture.read(URL(fileURLWithPath: "tests/fixtures/demo.png"))
    let source = sample.original
    let out = d.appendingPathComponent("checks-\(UUID().uuidString)")
    try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
    print("Test output:", out.path)
    let side = try Raster(231,155,source.space)
    for i in 0..<(231*155) {
        let a = UInt8(i%256)
        let p = side.bytes + i*4
        p[3] = a; p[0] = a; p[1] = i%2 == 0 ? a : 0; p[2] = a/2
    }
    let rgba = try side.image()
    let job = Processing()
    for mode in Mode.allCases where !mode.isFace {
        try autoreleasepool {
            var opt = Options()
            opt.mode = mode
            opt.scale = 2
            var last = 0.0
            let t = Date()
            let result = try job.run(source,opt) { portion,status in
                last = portion
                if status.contains("CPU") { print(status) }
            }
            let data = try Raster(result)
            let base = try Raster(source,640,400)
            var delta = 0
            for i in 0..<(640*400*4) { delta += abs(Int(data.bytes[i]) - Int(base.bytes[i])) }
            try require(last == 1 && result.width == 640 && result.height == 400 && delta > 0,
                        "\(mode.rawValue) delta \(delta) time \(-t.timeIntervalSinceNow)")
            _ = try sample.save(result,folder:out,format:.png,keep:true)
        }
    }
    var opt = Options()
    opt.scale = 1
    opt.strength = 0.5
    let half = try Raster(job.run(rgba,opt) { _,_ in })
    opt.strength = 1
    let full = try Raster(job.run(rgba,opt) { _,_ in })
    var ok = true, changes = 0
    for i in stride(from:0,to:231*155*4,by:4) {
        if half.bytes[i+3] != side.bytes[i+3] || full.bytes[i+3] != side.bytes[i+3] { ok = false }
        let diff = Int(full.bytes[i+1]) - Int(side.bytes[i+1])
        changes += abs(diff)
        if abs(Int(half.bytes[i+1]) - Int(side.bytes[i+1]) - diff/2) > 1 { ok = false }
    }
    try require(ok && changes > 0, "RGBA alpha & actual strength blending")
    opt.strength = 0
    for s in 1...4 {
        opt.scale = s
        let result = try job.run(rgba,opt) { _,_ in }
        try require(result.width == 231*s && result.height == 155*s,"scale \(s)")
    }
    opt.device = .cpu; opt.strength = 0.8; opt.scale = 3
    let tiny = try Raster(1,3,source.space)
    let cpu = try job.run(tiny.image(),opt) { _,_ in }
    try require(cpu.width == 3 && cpu.height == 9,"CPU-only 1×3 mirrored edge")
    let cancel = Processing()
    do {
        _ = try cancel.run(source,Options()) { done,_ in if done > 0 { cancel.cancel() } }
        throw Problem("Cancellation ignored")
    } catch is CancellationError { print("PASS cancel between tiles") }
    do {
        try Picture.checkSize(100000,100000,scale:4)
        throw Problem("FAIL large image")
    } catch { try require(!error.localizedDescription.contains("FAIL"), "memory limit") }
    let tag = kCGImagePropertyExifDictionary as String
    let date = kCGImagePropertyExifDateTimeOriginal as String
    let meta = [tag:[date:"2023:01:01 10:20:30",kCGImagePropertyExifPixelXDimension as String:123] as [String:Any]]
    let test = Picture(url:out.appendingPathComponent("测试 图像.png"),original:rgba,metadata:meta)
    for f in Format.allCases {
        let file = try test.save(rgba,folder:out,format:f,keep:true)
        let reloaded = try Picture.read(file)
        try require(reloaded.original.width == 231 && reloaded.original.height == 155,"export \(f) \(file.lastPathComponent)")
        try require((reloaded.metadata[tag] as? [String:Any])?[date] as? String == "2023:01:01 10:20:30",
                    "\(f) EXIF date")
        if f == .jpeg {
            guard let preview = Picture.outputPreview(file) else { throw Problem("Missing JPEG preview") }
            let encoded = try Raster(preview)
            try require(encoded.bytes[3] == 255 && encoded.bytes[0] > 180, "JPEG white background")
        }
        if f == .png { try require(file.lastPathComponent.contains("_2"),"non-overwrite") }
    }
    do {
        try Format.webp.validate(sample.url,16384,1)
        throw Problem("FAIL WebP")
    } catch { try require(!error.localizedDescription.contains("FAIL"), "WebP preflight") }
    let stripped = try test.save(rgba,folder:out,format:.png,keep:false)
    let clean = try Picture.read(stripped)
    try require((clean.metadata[tag] as? [String:Any])?[date] == nil, "EXIF opt-out")
    let large = try source.resized(1171,801)
    var accelerated = Options()
    accelerated.device = .gpu
    accelerated.scale = 2
    let big = try job.run(large, accelerated) { _,_ in }
    try require(big.width == 2342 && big.height == 1602, "CPU + GPU multi-tile photo")
    accelerated.economy = true
    let compact = try Raster(job.run(large, accelerated) { _,_ in })
    let baseline = try Raster(big)
    try require(memcmp(baseline.bytes, compact.bytes, 2342*1602*4) == 0, "memory saving matches full image")
    let rotated = out.appendingPathComponent("orientation.jpg")
    let dest = CGImageDestinationCreateWithURL(rotated as CFURL, "public.jpeg" as CFString, 1,nil)!
    CGImageDestinationAddImage(dest, source, [kCGImagePropertyOrientation:6] as CFDictionary)
    try require(CGImageDestinationFinalize(dest),"write EXIF fixture")
    let pic = try Picture.read(rotated)
    let again = try pic.save(pic.original,folder:out,format:.jpeg,keep:true)
    let reread = try Picture.read(again)
    try require(pic.original.width == 200 && reread.original.height == 320,"EXIF orientation applied once")
    let mark = try Raster(2,3,source.space)
    mark.bytes[0] = 255; mark.bytes[3] = 255
    let flip = try Raster(mark.image().transformed(.upMirrored))
    let right = try Raster(mark.image().transformed(.right))
    try require(flip.bytes[4] == 255 && right.bytes[8] == 255,"pixel orientation for rotate and mirror")
    let mapping = FaceMapping(FaceMapping.canonical)!
    let same = try Raster(source.resized(512,512))
    let aligned = try mapping.align(same.image())
    try require(memcmp(same.bytes,aligned.bytes,512*512*4) == 0,"identity face alignment")
    do { _ = try PortraitModels.identify(rotated); throw Problem("FAIL model check") }
    catch { try require(!error.localizedDescription.contains("FAIL"),"reject non-model") }
    let faceURL = d.appendingPathComponent("astronaut.png")
    if FileManager.default.fileExists(atPath:faceURL.path) {
        let face = try Picture.read(faceURL)
        var options = Options()
        options.mode = .portrait; options.scale = 1
        let image = try job.run(face.original,options) { _,_ in }
        let input = try Raster(face.original), result = try Raster(image)
        try require(memcmp(input.bytes,result.bytes,512*512*4) != 0 && memcmp(input.bytes,result.bytes,512*4) == 0,"Vision portrait, original background")
        _ = try face.save(image,folder:out,format:.png,keep:false)
    }
    do {
        _ = try sample.save(source,folder:out,format:.png,keep:false,
                            check:{ throw CancellationError() })
        throw Problem("FAIL cancelled save")
    } catch is CancellationError { print("PASS cancelled save") }
}

@main
struct EngineRegression {
    static func main() throws {
        try validateImages(URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true))
        print("ALL ENGINE TESTS PASSED")
    }
}
