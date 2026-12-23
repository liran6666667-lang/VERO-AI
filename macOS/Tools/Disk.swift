import AppKit

// Finder uses the same icon positions at both display scales.
let root = URL(fileURLWithPath:CommandLine.arguments[1])
for scale in [1, 2] {
    let w = 600, h = 350
    let out = NSBitmapImageRep(bitmapDataPlanes:nil, pixelsWide:w*scale, pixelsHigh:h*scale, bitsPerSample:8,
                               samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,
                               bytesPerRow:0,bitsPerPixel:0)!
    out.size = NSSize(width:w,height:h)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep:out)!
    NSGradient(starting:NSColor(srgbRed:0.91,green:0.945,blue:1,alpha:1),ending:.white)!
        .draw(in:NSRect(x:0,y:0,width:w,height:h),angle:90)
    let ink = NSColor(srgbRed:0.09,green:0.12,blue:0.19,alpha:1)
    let blue = NSColor(srgbRed:0.19,green:0.41,blue:0.9,alpha:1)
    func text(_ value:String, _ top:CGFloat, _ size:CGFloat, _ weight:NSFont.Weight, _ color:NSColor, _ spacing:CGFloat = 0) {
        let attrs: [NSAttributedString.Key:Any] = [.font:NSFont.systemFont(ofSize:size,weight:weight),
                                                   .foregroundColor:color,.kern:spacing]
        let s = (value as NSString).size(withAttributes:attrs)
        (value as NSString).draw(at:NSPoint(x:300-s.width/2,y:350-top-s.height),withAttributes:attrs)
    }
    text("VERO",31,26,.heavy,ink,4)
    text("1.0   ·   APPLE SILICON",69,10,.semibold,blue,1.5)
    let arrow = NSBezierPath()
    arrow.move(to:NSPoint(x:270,y:178))
    arrow.line(to:NSPoint(x:330,y:178))
    arrow.move(to:NSPoint(x:317,y:191))
    arrow.line(to:NSPoint(x:330,y:178))
    arrow.line(to:NSPoint(x:317,y:165))
    blue.setStroke()
    arrow.lineWidth = 3.5
    arrow.lineCapStyle = .round
    arrow.lineJoinStyle = .round
    arrow.stroke()
    text("将 VERO 拖到右侧的「应用程序」文件夹",282,15,.medium,ink)
    text("内含 CodeFormer · 仅限非商业用途",309,11,.regular,ink)
    NSGraphicsContext.restoreGraphicsState()
    let name = scale == 1 ? "installer.png" : "installer@2x.png"
    try out.representation(using:.png,properties:[:])!.write(to:root.appendingPathComponent(name))
}
