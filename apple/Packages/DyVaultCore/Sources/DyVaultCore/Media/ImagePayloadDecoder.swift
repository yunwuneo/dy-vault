import CoreGraphics
import Foundation
import ImageIO

enum ImagePayloadDecoder {
    @concurrent
    static func readImageBytes(_ bytes: URLSession.AsyncBytes, limit: Int) async throws -> Data {
        var data = Data()
        for try await byte in bytes {
            guard data.count < limit else { throw ImageCacheError.tooLarge }
            data.append(byte)
        }
        try Task.checkCancellation()
        _ = try imageSource(data)
        return data
    }

    private static func imageSource(_ bytes: Data) throws -> (CGImageSource, Int, Int) {
        let options = [kCGImageSourceShouldCache: false] as CFDictionary
        guard let source = CGImageSourceCreateWithData(bytes as CFData, options),
              let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, options) as? [CFString: Any],
              let width = properties[kCGImagePropertyPixelWidth] as? Int,
              let height = properties[kCGImagePropertyPixelHeight] as? Int, width > 0, height > 0,
              width <= 100_000_000 / height else { throw ImageCacheError.invalidImage }
        return (source, width, height)
    }

    static func decode(_ bytes: Data, bucket: ImageSizeBucket, stale: Bool) throws -> DecodedImage {
        let (source, width, height) = try imageSource(bytes)
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: min(bucket.maxPixel ?? max(width, height), max(width, height)),
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
            throw ImageCacheError.invalidImage
        }
        return .init(image, isAnimated: CGImageSourceGetCount(source) > 1, isStale: stale)
    }
}
