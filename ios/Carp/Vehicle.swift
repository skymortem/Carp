import SwiftUI

struct Vehicle: View {
    let data: Dashboard
    let now: Date
    let glow: Bool
    let open: (VehiclePanel) -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var phase
    @State private var greeting = false

    private var fresh: Bool {
        !data.collectionFailed && data.deviceId != nil && data.freshness?.status(at: now) == "ok"
    }
    private var running: Bool { fresh && (data.lightsUntil ?? .distantPast) > now }
    private var automatic: Bool { running && data.automaticRun }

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
                                if running {
                                    EllipticalGradient(colors: [Color.warn.opacity(0.32), .clear],
                                                       center: .center, startRadiusFraction: 0, endRadiusFraction: 0.5)
                                        .frame(width: w * 0.44, height: w * 0.23)
                                        .offset(x: w * 0.23, y: -w * 0.038)
                                        .blendMode(.screen).transition(.opacity)
                                }
                                Headlights().stroke(.white, style: StrokeStyle(lineWidth: w / 240, lineCap: .round))
                                    .shadow(color: .white, radius: 2).shadow(color: .sky, radius: 5)
                                    .shadow(color: .sky, radius: 11)
                                    .opacity(running || (fresh && greeting) ? 1 : 0)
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
                        // The three anchor points on the photo are also touch targets.
                        anchor(.fuel, x: 83, y: 251, scale: scale)
                        anchor(.battery, x: 493, y: 230, scale: scale)
                        anchor(.mileage, x: 431, y: 310, scale: scale)
                        if automatic {
                            Button { open(.engine) } label: {
                                Image(systemName: "power")
                                    .font(.system(size: 16, weight: .semibold))
                                    .foregroundStyle(Color.good).frame(width: 36, height: 36)
                                    .background(Color(0x102e30), in: Circle())
                                    .overlay(Circle().strokeBorder(Color.good.opacity(0.55)))
                                    .shadow(color: Color.good.opacity(0.22), radius: 8)
                                    .frame(width: 44, height: 44).contentShape(Rectangle())
                            }
                            .accessibilityLabel("Работает автозапуск")
                            .frame(width: w, height: h * 0.20, alignment: .center)
                        }
                        reading(.fuel, data.fuelText, data.fuel?.low == true ? "Мало топлива" : nil)
                            .frame(width: w * 0.42, height: h * 0.204, alignment: .bottom)
                        reading(.battery, data.batteryText, data.battery?.low == true ? data.battery?.warning : nil)
                            .frame(width: w * 0.44, height: h * 0.20, alignment: .bottom).offset(x: w * 0.56)
                        reading(.mileage, data.mileage, nil)
                            .frame(width: w).offset(x: w * 0.032, y: h * 0.86)
                    }
                }
            }
            .padding(.top, 22).padding(.bottom, 32)
            .animation(reduceMotion ? nil : .easeInOut(duration: 0.6), value: running)
            .task(id: phase) {
                guard phase == .active, fresh, !reduceMotion else { greeting = false; return }
                withAnimation(.easeOut(duration: 0.55)) { greeting = true }
                do { try await Task.sleep(for: .seconds(1.3)) } catch { return }
                withAnimation(.easeInOut(duration: 0.75)) { greeting = false }
            }
    }

    private func anchor(_ panel: VehiclePanel, x: CGFloat, y: CGFloat, scale: CGFloat) -> some View {
        Button { open(panel) } label: {
            Color.clear.frame(width: 44, height: 44).contentShape(Rectangle())
        }.offset(x: x * scale - 22, y: y * scale - 22)
            .accessibilityHidden(true) // The labelled button exposes the same action.
    }

    private func reading(_ panel: VehiclePanel, _ value: String, _ warning: String?) -> some View {
        let low = warning != nil
        return Button { open(panel) } label: {
            HStack(spacing: 7) {
                Glyph(panel.icon, 20).foregroundStyle(low ? Color.warn : .sky)
                VStack(alignment: .leading, spacing: 1) {
                    HStack(spacing: 5) {
                        Text(panel.title).font(.carp(12)).foregroundStyle(Color(0xc1ccdf))
                        if panel.icon == "battery-charging" && !low && data.battery != nil && fresh {
                            Circle().fill(Color.good).frame(width: 6, height: 6).accessibilityLabel("В норме")
                        }
                    }
                    Text(value).readingTransition(value).font(.strong(16)).foregroundStyle(low ? Color.warn : .ink)
                        .shadow(color: glow ? .sky : .clear, radius: 8)
                    if let warning { Text(warning).font(.strong(10)).foregroundStyle(Color.warn) }
                }.lineLimit(1).minimumScaleFactor(0.7)
            }
            .dynamicTypeSize(...DynamicTypeSize.large)
            .padding(.horizontal, 9).padding(.vertical, 6)
            .background(LinearGradient(colors: [Color(0x192b46), Color(0x111c2e)],
                                       startPoint: .topLeading, endPoint: .bottomTrailing), in: .rect(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(low ? .warn : Color(0x385783)))
            .frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
        .accessibilityHint("Показать подробности")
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

private struct ReadingTransition: ViewModifier {
    let value: String
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        content.contentTransition(.numericText())
            .animation(reduceMotion ? nil : .easeInOut(duration: 0.35), value: value)
    }
}

extension View {
    func readingTransition(_ value: String) -> some View { modifier(ReadingTransition(value: value)) }
}
