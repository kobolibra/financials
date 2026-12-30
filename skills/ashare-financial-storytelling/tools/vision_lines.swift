import Foundation
import Vision

for path in CommandLine.arguments.dropFirst() {
    let task = VNRecognizeTextRequest()
    task.recognitionLevel = .accurate
    task.recognitionLanguages = ["zh-Hans", "en-US"]
    task.usesLanguageCorrection = false
    do {
        try VNImageRequestHandler(url: URL(fileURLWithPath: path), options: [:]).perform([task])
    } catch {
        exit(2)
    }
    var lines = [[String: Any]]()
    for hit in task.results ?? [] {
        guard let text = hit.topCandidates(1).first else { continue }
        let box = hit.boundingBox
        lines.append(["text": text.string, "box": [box.minX, box.minY, box.maxX, box.maxY]])
    }
    print(String(decoding: try JSONSerialization.data(withJSONObject: lines), as: UTF8.self))
}
