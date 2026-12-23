import Foundation
import CoreGraphics
import ImageIO
import Darwin

// The original Qt window owns the lifecycle. The child exits after one job
// so Core ML's graphs and working memory never outlive the current photo.
@main
enum Helper {
    static func send(_ event: [String:Any]) {
        guard var payload = try? JSONSerialization.data(withJSONObject:event) else { return }
        payload.append(10)
        FileHandle.standardOutput.write(payload)
    }

    static func main() {
        do {
            let argv = Array(CommandLine.arguments.dropFirst())
            if argv.count == 2, argv[0] == "--install-model" {
                let mode = try PortraitModels.install(URL(fileURLWithPath: argv[1]))
                send(["model":mode.rawValue])
                return
            }
            guard argv.count == 9, let mode = Mode(rawValue:argv[2]), let strength = Double(argv[3]),
                  strength.isFinite, (0...1).contains(strength), let scale = Int(argv[4]),
                  (1...4).contains(scale), let format = Format.allCases.first(where:{ $0.ext == argv[5] }),
                  let tile = Int(argv[8]) else { throw Problem("参数错误，请重新选择修复选项。") }
            let job = Processing()
            signal(SIGTERM, SIG_IGN)
            let stop = DispatchSource.makeSignalSource(signal: SIGTERM, queue:.global())
            stop.setEventHandler { job.cancel() }
            stop.resume()
            defer { stop.cancel() }
            var options = Options()
            options.mode = mode
            options.strength = strength
            options.scale = scale
            options.device = argv[6] == "cpu" ? .cpu : .auto
            options.economy = tile <= 64
            if tile <= 128 { setpriority(PRIO_PROCESS, 0, tile <= 64 ? 8 : 3) }
            let folder = URL(fileURLWithPath:argv[7],isDirectory:true)
            let original = try Picture.read(URL(fileURLWithPath:argv[0]))
            let input = try argv[1].isEmpty ? original.original : Picture.read(URL(fileURLWithPath:argv[1])).original
            try format.validate(original.url, input.width * scale, input.height * scale)
            let output = try job.run(input,options) { fraction, _ in
                send(["progress": Int(950*fraction)])
            }
            try job.check()
            send(["progress":970])
            let file = try original.save(output,folder:folder,format:format,keep:true,check:job.check)
            send(["progress":1000, "result":file.path])
        } catch is CancellationError {
            send(["cancelled":true])
            exit(2)
        } catch {
            send(["error":error.localizedDescription])
            exit(1)
        }
    }
}
