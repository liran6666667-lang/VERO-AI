import AppKit
import ImageIO
import UniformTypeIdentifiers

// Fit two symmetric cubic segments per corner to the reference silhouette.
// The first three control points are collinear at the edge, giving zero
// initial curvature. The diagonal tangent matches the reflected segment.
func iconOutline(_ rect: CGRect) -> CGPath {
    let path = CGMutablePath()
    let edge: CGFloat = 0.3584, control: CGFloat = 0.1902, diagonal: CGFloat = 0.06594
    for quadrant in 0..<4 {
        func point(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            let rotation = CGAffineTransform(rotationAngle: CGFloat(quadrant) * .pi / 2)
            let offset = CGPoint(x:(x - 0.5) * rect.width, y:(y - 0.5) * rect.height).applying(rotation)
            return CGPoint(x:rect.midX + offset.x, y:rect.midY + offset.y)
        }
        let start = point(0, edge)
        if quadrant == 0 { path.move(to:start) } else { path.addLine(to:start) }
        path.addCurve(to:point(diagonal,diagonal), control1:point(0,control), control2:point(0,2*diagonal))
        path.addCurve(to:point(edge,0), control1:point(2*diagonal,0), control2:point(control,0))
    }
    path.closeSubpath()
    return path
}

// Keep the existing VERO artwork and the standard macOS icon safe area.
let out = URL(fileURLWithPath: CommandLine.arguments[1])
let art = URL(fileURLWithPath: "app/assets/logo.png")
let source = CGImageSourceCreateWithURL(art as CFURL, nil)!
let logo = CGImageSourceCreateImageAtIndex(source, 0, nil)!
try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
for n in [16,32,128,256,512] {
    for scale in [1,2] {
        let side = n * scale
        let ctx = CGContext(data:nil,width:side,height:side,bitsPerComponent:8,bytesPerRow:side*4,
                            space:CGColorSpace(name:CGColorSpace.sRGB)!,
                            bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
        let ratio = CGFloat(side)/1024
        ctx.scaleBy(x:ratio,y:ratio)
        let rect = CGRect(x:100,y:100,width:824,height:824)
        let path = iconOutline(rect)
        ctx.saveGState()
        ctx.setShadow(offset:CGSize(width:0,height:-10*ratio),blur:18*ratio)
        ctx.addPath(path)
        ctx.fillPath()
        ctx.restoreGState()
        ctx.addPath(path)
        ctx.clip()
        ctx.interpolationQuality = .high
        ctx.draw(logo,in:rect)
        let name = "icon_\(n)x\(n)" + (scale == 2 ? "@2x" : "") + ".png"
        let dest = CGImageDestinationCreateWithURL(out.appendingPathComponent(name) as CFURL,
                                                    UTType.png.identifier as CFString,1,nil)!
        CGImageDestinationAddImage(dest,ctx.makeImage()!,nil)
        precondition(CGImageDestinationFinalize(dest))
    }
}
