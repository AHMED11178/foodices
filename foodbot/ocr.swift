// Reads the text in a menu photo with macOS Vision (on the device, no internet or API key).
// Usage: ocr <image> -> JSON [{"t": text, "x": .., "y": .., "w": .., "h": .., "p": pass}], top-left origin, 0..1
// Small images are enlarged first, and a second pass reads an inverted gray copy, which catches
// light text on colored labels (prices in pills) that the first pass misses.
import CoreImage
import Foundation
import Vision

guard CommandLine.arguments.count > 1,
      var image = CIImage(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1])) else {
    FileHandle.standardError.write("cannot read image\n".data(using: .utf8)!)
    exit(2)
}

let longSide = max(image.extent.width, image.extent.height)
if longSide < 2400 {
    let k = min(3, 2600 / longSide)
    image = image.transformed(by: CGAffineTransform(scaleX: k, y: k))
}

func filtered(_ name: String, _ input: CIImage, _ values: [String: Any]) -> CIImage {
    let f = CIFilter(name: name)!
    f.setValue(input, forKey: kCIInputImageKey)
    for (k, v) in values { f.setValue(v, forKey: k) }
    return f.outputImage!
}
let inverted = filtered("CIColorInvert", filtered("CIColorControls", image,
    ["inputSaturation": 0, "inputContrast": 2.2]), [:])

let context = CIContext()
var out: [[String: Any]] = []
for (pass, img) in [image, inverted].enumerated() {
    guard let cg = context.createCGImage(img, from: img.extent) else { continue }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["ar-SA", "en-US"]
    request.usesLanguageCorrection = true
    do {
        try VNImageRequestHandler(cgImage: cg, options: [:]).perform([request])
    } catch {
        FileHandle.standardError.write("\(error)\n".data(using: .utf8)!)
        exit(3)
    }
    for obs in request.results ?? [] {
        guard let best = obs.topCandidates(1).first else { continue }
        let b = obs.boundingBox
        out.append(["t": best.string, "x": b.minX, "y": 1 - b.maxY, "w": b.width, "h": b.height, "p": pass])
    }
}
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: out))
