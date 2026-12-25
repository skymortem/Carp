import SwiftUI
import ImageIO
#if os(iOS)
import UIKit
#endif

extension Color {
    init(_ hex: Int) {
        self.init(red: Double(hex >> 16) / 255, green: Double(hex >> 8 & 255) / 255, blue: Double(hex & 255) / 255)
    }

    static let canvas = Color(0x090d14), panel = Color(0x111823), line = Color(0x232e3e)
    static let ink = Color(0xf5f8ff), muted = Color(0xa3b0c4), sky = Color(0x66a7ff)
    static let good = Color(0x41deae), warn = Color(0xffba68), danger = Color(0xff868b)
}

extension Font {
    static func carp(_ size: CGFloat = 14, _ weight: String = "Medium") -> Font {
        .custom("CarpManrope-" + weight, size: size, relativeTo: .body)
    }
    static func strong(_ size: CGFloat = 16) -> Font { .carp(size, "Bold") }
    static let heading = Font.carp(23, "ExtraBold")
}

struct Glyph: View {
    let name: String
    let size: CGFloat
    init(_ name: String, _ size: CGFloat = 18) { self.name = name; self.size = size }
    var body: some View {
        Image(name).resizable().renderingMode(.template).scaledToFit()
            .frame(width: size, height: size).accessibilityHidden(true)
    }
}

struct CarPhoto: View {
    private static let image: CGImage? = {
        guard let url = Bundle.main.url(forResource: "tiguan", withExtension: "webp"),
              let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
        return CGImageSourceCreateImageAtIndex(source, 0, nil)
    }()

    var body: some View {
        if let image = Self.image {
            Image(decorative: image, scale: 1).resizable().scaledToFit()
        }
    }
}

struct Panel<Content: View>: View {
    var inset: CGFloat = 17
    var highlighted = false
    var border: Color = .line
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12, content: content)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(inset)
            .background {
                if highlighted {
                    LinearGradient(colors: [Color(0x192b46), Color(0x111c2e)], startPoint: .topLeading, endPoint: .bottomTrailing)
                } else { Color.panel }
            }
            .clipShape(.rect(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(highlighted ? Color(0x385783) : border))
    }
}

struct ActionStyle: ButtonStyle {
    var primary = true
    @Environment(\.isEnabled) var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.strong(14)).foregroundStyle(Color.ink)
            .frame(maxWidth: .infinity, minHeight: 46)
            .background(primary ? Color(0x286cf2) : Color(0x161e2b), in: .rect(cornerRadius: 11))
            .overlay(RoundedRectangle(cornerRadius: 11).strokeBorder(primary ? .white.opacity(0.13) : Color(0x334054)))
            .opacity(enabled ? (configuration.isPressed ? 0.75 : 1) : 0.5)
    }
}

struct Field: View {
    enum Kind { case plain, email, url, password, newPassword, secret, digits }
    let title: String
    @Binding var value: String
    var hint: String
    var kind: Kind
    @FocusState private var focus: Bool

    #if os(iOS)
    private var keyboard: UIKeyboardType {
        switch kind {
        case .url: .URL
        case .email: .emailAddress
        case .digits: .numberPad
        default: .default
        }
    }

    private var contentType: UITextContentType? {
        switch kind {
        case .email: .username
        case .password: .password
        case .newPassword: .newPassword
        default: nil
        }
    }
    #endif

    init(_ title: String, _ value: Binding<String>, _ hint: String = "", kind: Kind = .plain) {
        self.title = title
        _value = value
        self.hint = hint
        self.kind = kind
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
            Group {
                if [.password, .newPassword, .secret].contains(kind) {
                    SecureField(hint, text: $value)
                } else {
                    TextField(hint, text: $value)
                }
            }
            .accessibilityLabel(title)
            .textFieldStyle(.plain).font(.carp(16)).autocorrectionDisabled()
            #if os(iOS)
            .textInputAutocapitalization(.never)
            .keyboardType(keyboard)
            .textContentType(contentType)
            #endif
            .focused($focus).padding(.horizontal, 12).frame(minHeight: 46)
            .background(Color(0x0c111b), in: .rect(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(focus ? .sky : Color(0x303d51)))
        }
    }
}

struct Note: View {
    var text: String
    var color: Color
    init(_ text: String, _ color: Color = .muted) { self.text = text; self.color = color }
    var body: some View {
        Text(text).foregroundStyle(color).font(.carp(13)).fixedSize(horizontal: false, vertical: true)
    }
}

struct Screen<Content: View>: View {
    @ViewBuilder let content: () -> Content
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18, content: content)
                .frame(maxWidth: 680, alignment: .leading)
                .padding(.horizontal, 18).padding(.vertical, 24)
                .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
    }
}

struct ConnectNotice: View {
    @Environment(Store.self) var store
    var body: some View {
        Panel {
            Text("Подключите StarLine").font(.strong(20))
            Note("Укажите данные приложения и аккаунта StarLine. После подключения здесь появятся показания автомобиля и сроки обслуживания.")
            Button("Настроить подключение →") { store.tab = .settings }.buttonStyle(ActionStyle())
        }
    }
}

extension View {
    func carpTheme() -> some View {
        self.font(.carp()).foregroundStyle(Color.ink).tint(.sky).buttonStyle(.plain)
            .background(Color.canvas.ignoresSafeArea())
            .environment(\.locale, Locale(identifier: "ru_RU"))
            .preferredColorScheme(.dark)
    }
}
