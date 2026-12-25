import SwiftUI

struct Vehicle: View {
    let data: Dashboard
    let lights: Bool
    var glow: Bool
    var body: some View {
        Color.clear.aspectRatio(680 / 500, contentMode: .fit)
            .overlay {
                GeometryReader { proxy in
                    let w = proxy.size.width
                    let h = proxy.size.height
                    let scale = w / 680
                    ZStack(alignment: .topLeading) {
                        EllipticalGradient(colors: [Color(0x154aa2).opacity(0.62), .clear],
                                           center: .center, startRadiusFraction: 0, endRadiusFraction: 0.5)
                        Canvas { context, size in
                            for x in stride(from: 0, to: size.width, by: 22) {
                                for y in stride(from: 0, to: size.height, by: 22) {
                                    let r = hypot(x / w - 0.5, y / h - 0.5)
                                    let dot = Path(ellipseIn: CGRect(x: x, y: y, width: 2, height: 2))
                                    context.fill(dot, with: .color(.sky.opacity(max(0, 0.50 - r))))
                                }
                            }
                        }
                        CarPhoto().frame(width: w).shadow(color: .black.opacity(0.55), radius: 8, y: 10)
                            .overlay {
                                if lights {
                                    Headlights().stroke(.white, style: StrokeStyle(lineWidth: w / 240, lineCap: .round))
                                        .shadow(color: .white, radius: 2).shadow(color: .sky, radius: 5)
                                        .shadow(color: .sky, radius: 11)
                                }
                            }.offset(y: h * 0.18)
                        Canvas { context, _ in
                            context.scaleBy(x: scale, y: scale)
                            let routes: [[CGPoint]] = [
                                [.init(x: 138, y: 86), .init(x: 138, y: 138), .init(x: 83, y: 193), .init(x: 83, y: 251)],
                                [.init(x: 534, y: 86), .init(x: 534, y: 149), .init(x: 493, y: 190), .init(x: 493, y: 230)],
                                [.init(x: 362, y: 445), .init(x: 362, y: 379), .init(x: 431, y: 310)]
                            ]
                            for route in routes {
                                var path = Path()
                                path.addLines(route)
                                context.stroke(path, with: .color(Color(0x82bfff)), lineWidth: 1.5)
                                guard let end = route.last else { continue }
                                for r: CGFloat in [13, 5] {
                                    let circle = Path(ellipseIn: CGRect(x: end.x - r, y: end.y - r, width: r * 2, height: r * 2))
                                    context.fill(circle, with: .color(Color(0x4189ff).opacity(r == 5 ? 1 : 0.35)))
                                    context.stroke(circle, with: .color(.white.opacity(r == 5 ? 1 : 0.4)), lineWidth: 2)
                                }
                            }
                        }
                        reading("Топливо", "fuel", data.fuelText, data.fuel?.low == true ? "Мало топлива" : nil)
                            .frame(width: w * 0.42, height: h * 0.204, alignment: .bottom)
                        reading("АКБ", "battery-charging", data.batteryText, data.battery?.low == true ? data.battery?.warning : nil)
                            .frame(width: w * 0.44, height: h * 0.20, alignment: .bottom).offset(x: w * 0.56)
                        reading("Пробег", "gauge", data.mileage, nil)
                            .frame(width: w).offset(x: w * 0.032, y: h * 0.86)
                    }
                }
            }
            .padding(.top, 22).padding(.bottom, 32)
    }

    private func reading(_ name: String, _ icon: String, _ value: String, _ warning: String?) -> some View {
        let low = warning != nil
        return HStack(spacing: 7) {
            Glyph(icon, 20).foregroundStyle(low ? Color.warn : .sky)
            VStack(alignment: .leading, spacing: 1) {
                HStack(spacing: 5) {
                    Text(name).font(.carp(12)).foregroundStyle(Color(0xc1ccdf))
                    if icon == "battery-charging" && !low && data.battery != nil {
                        Circle().fill(Color.good).frame(width: 6, height: 6).accessibilityLabel("В норме")
                    }
                }
                Text(value).font(.strong(16)).foregroundStyle(low ? Color.warn : .ink)
                    .shadow(color: glow ? .sky : .clear, radius: 8)
                if let warning { Text(warning).font(.strong(10)).foregroundStyle(Color.warn) }
            }.lineLimit(1).minimumScaleFactor(0.7)
        }
        .dynamicTypeSize(...DynamicTypeSize.large)
        .padding(.horizontal, 9).padding(.vertical, 6)
        .background(LinearGradient(colors: [Color(0x192b46), Color(0x111c2e)],
                                   startPoint: .topLeading, endPoint: .bottomTrailing), in: .rect(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(low ? .warn : Color(0x385783)))
        .accessibilityElement(children: .combine)
    }
}

private struct Headlights: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        func point(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: x * rect.width / 1774, y: y * rect.height / 887)
        }
        path.addLines([point(922, 401), point(1214, 418)])
        path.addLines([point(975, 418), point(1010, 454), point(1078, 456), point(1104, 449)])
        path.addLines([point(1100, 425), point(1136, 458), point(1191, 461), point(1223, 450)])
        path.addLines([point(1623, 419), point(1640, 415)])
        path.addLines([point(1630, 452), point(1640, 457), point(1651, 454)])
        for p in [point(1029, 431), point(1147, 437), point(1636, 437)] {
            path.addEllipse(in: CGRect(x: p.x - 1.5, y: p.y - 1.5, width: 3, height: 3))
        }
        return path
    }
}
