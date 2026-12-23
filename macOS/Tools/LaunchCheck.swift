import AppKit

let appURL = URL(fileURLWithPath: CommandLine.arguments[1]).standardizedFileURL
let configuration = NSWorkspace.OpenConfiguration()
configuration.createsNewApplicationInstance = true
configuration.activates = false
configuration.addsToRecentItems = false
let deadline = Date().addingTimeInterval(20)
var current: NSRunningApplication?
NSWorkspace.shared.openApplication(at: appURL, configuration: configuration) { app, error in
    if let error { print(error); exit(1) }
    current = app
}
while current?.isFinishedLaunching != true && deadline > Date() {
    RunLoop.main.run(until:Date().addingTimeInterval(0.15))
}
guard let app = current, app.bundleURL?.resolvingSymlinksInPath().path == appURL.resolvingSymlinksInPath().path,
      app.bundleIdentifier == "com.liran6666667.vero.mac" else {
    print("Unexpected bundle",current as Any)
    exit(1)
}
RunLoop.main.run(until:Date().addingTimeInterval(2))
let launched = app.isFinishedLaunching && !app.isTerminated
print("Launch",appURL.path,app.processIdentifier,launched)
if !app.isTerminated { app.terminate() }
while !app.isTerminated && deadline > Date() { RunLoop.main.run(until:Date().addingTimeInterval(0.1)) }
exit(launched && app.isTerminated ? 0 : 1)
