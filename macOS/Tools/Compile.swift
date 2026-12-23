import Foundation
import CoreML

let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let output = root.appendingPathComponent("models")
let fm = FileManager.default
try fm.createDirectory(at: output, withIntermediateDirectories: true)
for name in CommandLine.arguments.dropFirst(2) {
    let url = try MLModel.compileModel(at: root.appendingPathComponent(name + ".mlpackage"))
    let dest = output.appendingPathComponent(name + ".mlmodelc")
    let config = MLModelConfiguration()
    config.computeUnits = .all
    let model = try MLModel(contentsOf: url, configuration: config)
    let shape = model.modelDescription.inputDescriptionsByName["input"]!.multiArrayConstraint!.shape
    let array = try MLMultiArray(shape: shape, dataType: .float32)
    let sample = try Data(contentsOf: root.appendingPathComponent(name + ".input"))
    precondition(sample.count == array.count * 4)
    sample.copyBytes(to: array.dataPointer.assumingMemoryBound(to: UInt8.self), count: sample.count)
    let provider = try MLDictionaryFeatureProvider(dictionary: ["input": array])
    let t = Date()
    let result = try model.prediction(from: provider).featureValue(for: "result")!.multiArrayValue!
    let expected = try Data(contentsOf: root.appendingPathComponent(name + ".reference"))
    precondition(expected.count == result.count * 4)
    let diff = expected.withUnsafeBytes { bytes -> Double in
        let p = result.dataPointer.assumingMemoryBound(to: Float.self)
        let ref = bytes.bindMemory(to: Float.self)
        var sum = 0.0
        for i in 0..<result.count { sum += Double(abs(p[i] - ref[i])) }
        return sum / Double(result.count)
    }
    print(name, result.shape, "MAE", diff, "first prediction (s)", -t.timeIntervalSinceNow)
    guard diff < 0.015 else { exit(2) }
    if fm.fileExists(atPath: dest.path) { try fm.removeItem(at: dest) }
    try fm.copyItem(at: url, to: dest)
    try fm.removeItem(at: url)
}
