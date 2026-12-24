import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
import Darwin

// The original Qt window owns the lifecycle. The child exits after one job
// so Core ML's graphs and working memory never outlive the current task.
@main
enum Helper {
    private static let sendLock = NSLock()

    static func send(_ event: [String: Any], to handle: FileHandle = .standardOutput) {
        guard var payload = try? JSONSerialization.data(withJSONObject: event) else { return }
        payload.append(10)
        sendLock.lock()
        handle.write(payload)
        sendLock.unlock()
    }

    static func main() {
        signal(SIGPIPE, SIG_IGN)
        var useStderr = false
        do {
            let argv = Array(CommandLine.arguments.dropFirst())
            if argv.count == 2, argv[0] == "--install-model" {
                let mode = try PortraitModels.install(URL(fileURLWithPath: argv[1]))
                send(["model": mode.rawValue])
                return
            }

            // Raw rgb24 stdin -> unified-memory Core ML + Accelerate -> raw rgb24 stdout (zero PNGs).
            if argv.count == 9, argv[0] == "--video-stream" {
                useStderr = true
                guard let mode = Mode(rawValue: argv[1]),
                      let inW = Int(argv[2]), let inH = Int(argv[3]),
                      let outW = Int(argv[4]), let outH = Int(argv[5]),
                      let strength = Double(argv[6]), strength.isFinite,
                      let tile = Int(argv[8]) else {
                    throw Problem("视频流参数错误。")
                }
                let job = Processing()
                signal(SIGTERM, SIG_IGN)
                let stop = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .global())
                stop.setEventHandler { job.cancel() }
                stop.resume()
                defer { stop.cancel() }
                if tile <= 256 { setpriority(PRIO_PROCESS, 0, tile <= 64 ? 8 : 2) }
                let dev: Device = argv[7] == "cpu" ? .cpu : .auto
                try job.streamVideo(
                    mode: mode, inW: inW, inH: inH, outW: outW, outH: outH,
                    strength: strength, device: dev, economy: tile <= 64,
                    conservative: tile <= 256,
                    inputFD: STDIN_FILENO, outputFD: STDOUT_FILENO
                ) { event in
                    send(event, to: .standardError)
                }
                fflush(stdout)
                _ = Darwin.close(STDOUT_FILENO)
                return
            }

            // Multi-core Accelerate vImage directory frame normalizer (resize + strength blend).
            if argv.count == 7, argv[0] == "--normalize-frames" {
                guard let outW = Int(argv[4]), let outH = Int(argv[5]),
                      let strength = Double(argv[6]), strength.isFinite else {
                    throw Problem("帧合成参数错误。")
                }
                let job = Processing()
                signal(SIGTERM, SIG_IGN)
                let stop = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .global())
                stop.setEventHandler { job.cancel() }
                stop.resume()
                defer { stop.cancel() }
                try Processing.normalizeDirectory(
                    modelDir: URL(fileURLWithPath: argv[1], isDirectory: true),
                    srcDir: URL(fileURLWithPath: argv[2], isDirectory: true),
                    outDir: URL(fileURLWithPath: argv[3], isDirectory: true),
                    outW: outW, outH: outH, strength: strength, job: job
                ) { event in
                    send(event)
                }
                return
            }

            // Directory-based batch Core ML inference (supports 7-arg legacy scale and 9-arg target WxH+strength).
            if (argv.count == 7 || argv.count == 9), argv[0] == "--video-frames" {
                let srcDir = URL(fileURLWithPath: argv[1], isDirectory: true)
                let dstDir = URL(fileURLWithPath: argv[2], isDirectory: true)
                guard let mode = Mode(rawValue: argv[3]) else {
                    throw Problem("视频帧模型参数错误。")
                }
                let targetSize: (Int, Int)?
                let scale: Int
                let strength: Double
                let devArg: String
                let tile: Int
                if argv.count == 9 {
                    guard let outW = Int(argv[4]), let outH = Int(argv[5]), outW > 0, outH > 0,
                          let s = Double(argv[6]), s.isFinite,
                          let t = Int(argv[8]) else {
                        throw Problem("视频帧参数错误。")
                    }
                    targetSize = (outW, outH)
                    scale = 4
                    strength = max(0.0, min(1.0, s))
                    devArg = argv[7]
                    tile = t
                } else {
                    guard let sc = Int(argv[4]), (1...4).contains(sc),
                          let t = Int(argv[6]) else {
                        throw Problem("视频帧参数错误。")
                    }
                    targetSize = nil
                    scale = sc
                    strength = 1.0
                    devArg = argv[5]
                    tile = t
                }

                let fm = FileManager.default
                try fm.createDirectory(at: dstDir, withIntermediateDirectories: true)
                let frames = try fm.contentsOfDirectory(at: srcDir, includingPropertiesForKeys: nil)
                    .filter { $0.pathExtension.lowercased() == "png" }
                    .sorted { $0.lastPathComponent < $1.lastPathComponent }
                guard !frames.isEmpty else { throw Problem("未找到待处理的视频帧。") }

                let job = Processing()
                signal(SIGTERM, SIG_IGN)
                let stop = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .global())
                stop.setEventHandler { job.cancel() }
                stop.resume()
                defer { stop.cancel() }

                var options = Options()
                options.mode = mode
                options.strength = targetSize == nil ? 1.0 : strength
                options.scale = scale
                options.device = devArg == "cpu" ? .cpu : .auto
                options.economy = tile <= 64
                if tile <= 128 { setpriority(PRIO_PROCESS, 0, tile <= 64 ? 8 : 3) }
                var backendLabel = options.device == .cpu ? "CPU" : "Core ML"
                let space = CGColorSpace(name: CGColorSpace.sRGB)!

                for (index, frameURL) in frames.enumerated() {
                    try job.check()
                    try autoreleasepool {
                        let pic = try Picture.read(frameURL)
                        let srcImg = pic.original
                        if let (outW, outH) = targetSize {
                            let exact = (1...4).first { srcImg.width * $0 == outW && srcImg.height * $0 == outH }
                            var frameOpt = options
                            frameOpt.scale = exact ?? ((outW <= srcImg.width * 2 && outH <= srcImg.height * 2) ? 2 : 4)
                            frameOpt.strength = exact != nil ? strength : 1.0
                            let rawOut = try job.run(srcImg, frameOpt) { _, status in
                                if status.contains("切换到 CPU") {
                                    options.device = .cpu
                                    backendLabel = "CPU 回退"
                                }
                            }
                            try job.check()
                            let finalImg: CGImage
                            if exact != nil {
                                finalImg = rawOut
                            } else {
                                let enhR = try Processing.scaleCGImageSIMD(rawOut, toW: outW, toH: outH, space: space)
                                if strength < 0.9999 {
                                    let baseR = try Processing.scaleCGImageSIMD(srcImg, toW: outW, toH: outH, space: space)
                                    let w = Int((Float(strength) * 256.0).rounded())
                                    let invW = 256 - w
                                    for i in stride(from: 0, to: outW * outH * 4, by: 4) {
                                        baseR.bytes[i] = UInt8(clamping: (Int(baseR.bytes[i]) * invW + Int(enhR.bytes[i]) * w + 128) >> 8)
                                        baseR.bytes[i + 1] = UInt8(clamping: (Int(baseR.bytes[i + 1]) * invW + Int(enhR.bytes[i + 1]) * w + 128) >> 8)
                                        baseR.bytes[i + 2] = UInt8(clamping: (Int(baseR.bytes[i + 2]) * invW + Int(enhR.bytes[i + 2]) * w + 128) >> 8)
                                        baseR.bytes[i + 3] = 255
                                    }
                                    finalImg = try baseR.image()
                                } else {
                                    finalImg = try enhR.image()
                                }
                            }
                            let target = dstDir.appendingPathComponent(String(format: "frame_%08d.png", index + 1))
                            try Processing.writeFastPNG(finalImg, to: target)
                        } else {
                            let out = try job.run(srcImg, options) { _, status in
                                if status.contains("切换到 CPU") {
                                    options.device = .cpu
                                    backendLabel = "CPU 回退"
                                }
                            }
                            try job.check()
                            let target = dstDir.appendingPathComponent(String(format: "frame_%08d.png", index + 1))
                            try Processing.writeFastPNG(out, to: target)
                        }
                    }
                    send(["frame": index + 1, "total": frames.count, "backend": backendLabel])
                }
                return
            }

            guard argv.count == 9, let mode = Mode(rawValue: argv[2]), let strength = Double(argv[3]),
                  strength.isFinite, (0...1).contains(strength), let scale = Int(argv[4]),
                  (1...4).contains(scale), let format = Format.allCases.first(where: { $0.ext == argv[5] }),
                  let tile = Int(argv[8]) else { throw Problem("参数错误，请重新选择修复选项。") }
            let job = Processing()
            signal(SIGTERM, SIG_IGN)
            let stop = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .global())
            stop.setEventHandler { job.cancel() }
            stop.resume()
            defer { stop.cancel() }
            var options = Options()
            options.mode = mode
            options.strength = strength
            options.scale = scale
            options.device = argv[6] == "cpu" ? .cpu : .auto
            options.economy = tile <= 64
            if tile < 128 { setpriority(PRIO_PROCESS, 0, tile <= 64 ? 8 : 3) }
            let folder = URL(fileURLWithPath: argv[7], isDirectory: true)
            let original = try Picture.read(URL(fileURLWithPath: argv[0]))
            let input = try argv[1].isEmpty ? original.original : Picture.read(URL(fileURLWithPath: argv[1])).original
            try format.validate(original.url, input.width * scale, input.height * scale)
            let output = try job.run(input, options) { fraction, _ in
                send(["progress": Int(950 * fraction)])
            }
            try job.check()
            send(["progress": 970])
            let file = try original.save(output, folder: folder, format: format, keep: true, check: job.check)
            send(["progress": 1000, "result": file.path])
        } catch is CancellationError {
            send(["cancelled": true], to: useStderr ? .standardError : .standardOutput)
            exit(2)
        } catch {
            send(["error": error.localizedDescription], to: useStderr ? .standardError : .standardOutput)
            exit(1)
        }
    }
}
