import SwiftUI

struct DashboardView: View {
    let data: Dashboard
    @Environment(Store.self) var store
    @Environment(\.accessibilityReduceMotion) var reduceMotion
    @Environment(\.dynamicTypeSize) var typeSize
    @State private var showCodes = false
    @State private var glow = false
    @State private var detail: VehiclePanel?

    var body: some View {
        ScrollViewReader { reader in
            Screen {
                TimelineView(.periodic(from: .now, by: 15)) { tick in
                    let state = data.freshness?.status(at: tick.date) ?? "never"
                    VStack(alignment: .leading, spacing: 17) {
                        header(state, tick.date)
                        if data.deviceId == nil { ConnectNotice() }
                        if data.carName != nil {
                            summary(state == "stale", tick.date)
                            warnings(state == "stale", reader)
                        }
                        if data.vehicle {
                            Vehicle(data: data, now: tick.date, glow: glow) { detail = $0 }
                                .disabled(data.carName == nil)
                        }
                        if data.carName != nil || data.vehicle { readings(tick.date).disabled(data.carName == nil) }
                    }
                }
                if data.carName != nil {
                    Text("Диагностика").font(.strong(20)).padding(.top, 8).id("diagnostics")
                    diagnostics
                    service
                    fills
                }
            }
            .sheet(item: $detail) { panel in
                VehicleSheet(panel: panel, data: data)
                    .carpTheme()
                    .presentationDetents([.medium, .large])
                    .presentationDragIndicator(.visible)
            }
            .sensoryFeedback(.success, trigger: store.successfulCollections)
            .refreshable { await store.collect() }
            .task {
                while !Task.isCancelled {
                    do { try await Task.sleep(for: .seconds(60)) } catch { return }
                    if !store.collecting { await store.refresh() }
                }
            }
            .onChange(of: data.latest?.id) { _, next in
                guard next != nil, !reduceMotion else { return }
                glow = true
                withAnimation(.easeOut(duration: 0.75).delay(0.12)) { glow = false }
            }
        }
    }

    private func header(_ state: String, _ now: Date) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 7) {
                Text(data.carName ?? "Дашборд").font(.heading).tracking(-0.8)
                if let freshness = data.freshness {
                    let color: Color = state == "ok" ? .good : state == "late" ? .warn : state == "stale" ? .danger : .muted
                    HStack(spacing: 7) {
                        Circle().fill(color).frame(width: 8, height: 8)
                            .background(Circle().fill(color.opacity(0.12)).padding(-4))
                        Note("Снимок · " + age(freshness.lastTs, at: now))
                    }
                }
            }
            Spacer()
            if data.deviceId != nil {
                Button {
                    Task { await store.collect() }
                } label: {
                    Group {
                        if store.collecting { ProgressView().controlSize(.small) }
                        else { Glyph("refresh-cw", 20) }
                    }.foregroundStyle(Color.sky).frame(width: 44, height: 44).background(Color(0x142239), in: Circle())
                }.disabled(store.collecting).accessibilityLabel("Собрать сейчас")
            }
        }
    }

    private func summary(_ stale: Bool, _ now: Date) -> some View {
        let armed = data.latest?.isArmed == true && !stale
        return VStack(spacing: 14) {
            Divider()
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: 11) {
                    securityButton(armed, stale, now).fixedSize(horizontal: true, vertical: false)
                    Divider()
                    nearest.frame(minWidth: 133, maxWidth: .infinity, alignment: .leading)
                }.fixedSize(horizontal: false, vertical: true)
                VStack(alignment: .leading, spacing: 12) {
                    securityButton(armed, stale, now)
                    nearest
                }
            }
            Divider()
        }
    }

    private func securityButton(_ armed: Bool, _ stale: Bool, _ now: Date) -> some View {
        Button { detail = .security } label: {
            security(armed, stale, now).frame(minHeight: 44).contentShape(Rectangle())
        }.accessibilityHint("История охраны")
    }

    private func security(_ armed: Bool, _ stale: Bool, _ now: Date) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            caption(armed ? "shield-check" : "shield", "Охрана по снимку")
            Text(data.security(stale: stale)).font(.strong(14))
                .foregroundStyle(armed ? Color.good : stale || data.latest?.isArmed == nil ? .muted : .ink)
            if let activity = data.activityAt {
                Text("Активность " + age(activity, at: now)).font(.carp(11)).foregroundStyle(Color.muted)
            }
        }
    }

    private var nearest: some View {
        Button {
            if let plan = data.servicePlans.first { detail = .service(plan) }
            else { store.tab = .service }
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                caption("wrench", "Ближайшее ТО →")
                if let plan = data.servicePlans.first, let limit = plan.nearest {
                    Text(plan.name).font(.strong(14))
                    Text(plan.overdue ? "Пора" : "Через " + limit).font(.strong(13))
                        .foregroundStyle(plan.overdue ? Color.danger : plan.soon ? .warn : .ink)
                } else {
                    Text(data.servicePlans.first?.name ?? "Настроить план ТО").font(.strong(14))
                    if !data.servicePlans.isEmpty { Note("Нет срока") }
                }
            }
        }
    }

    @ViewBuilder private func warnings(_ stale: Bool, _ reader: ScrollViewProxy) -> some View {
        let noSnapshot = data.latest == nil && data.deviceId != nil && !data.collectionFailed
        let faults = data.obdErrors
        let unavailable = data.obdChecked && data.obdStatus != nil
        let overdue = data.servicePlans.filter(\.overdue)
        let reset = data.servicePlans.contains(where: \.checkCounter)
        if stale || noSnapshot || data.collectionFailed || !faults.isEmpty || unavailable ||
            data.battery?.low == true || !overdue.isEmpty || reset {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "exclamationmark.triangle")
                VStack(alignment: .leading, spacing: 8) {
                    if data.collectionFailed {
                        Text("Последний сбор не удался" + (data.collectFailedAt.map { " · \(utc($0)) UTC" } ?? ""))
                            .foregroundStyle(Color.danger)
                    }
                    if stale, let ts = data.freshness?.lastTs { Text("Показания устарели. Снимок от \(utc(ts)) UTC.") }
                    if noSnapshot { Text("Снимков пока нет. Потяните экран вниз для обновления.") }
                    if !faults.isEmpty || unavailable {
                        Button {
                            showCodes = true
                            withAnimation(reduceMotion ? nil : .default) { reader.scrollTo("diagnostics", anchor: .top) }
                        } label: {
                            VStack(alignment: .leading) {
                                if !faults.isEmpty {
                                    let title = unavailable ? "Последние ошибки OBD" : "Ошибки OBD"
                                    let codes = faults.prefix(3).map(\.code).joined(separator: ", ")
                                    let extra = faults.count > 3 ? " и ещё \(faults.count - 3)" : ""
                                    Text(title + " · " + codes + extra)
                                        .foregroundStyle(Color.danger)
                                }
                                if unavailable, let status = data.obdStatus { Text("OBD · " + status) }
                            }.underline()
                        }
                    }
                    if let battery = data.battery, battery.low { Text("\(battery.warning) АКБ · \(data.batteryText)") }
                    if let due = overdue.first {
                        Button((due.nearest ?? "Пора пройти ТО") + (overdue.count > 1 ? " · ещё \(overdue.count - 1)" : "")) {
                            store.tab = .service
                        }.foregroundStyle(Color.danger)
                    }
                    if reset { Button("Проверьте показания счётчиков для ТО") { store.tab = .service } }
                }
            }.font(.strong(13)).foregroundStyle(Color.warn).frame(maxWidth: .infinity, alignment: .leading)
                .padding(13).background(Color.warn.opacity(0.06), in: .rect(cornerRadius: 14))
                .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Color.warn.opacity(0.22)))
        }
    }

    private var pair: AnyLayout {
        typeSize >= .xxLarge ? AnyLayout(VStackLayout(spacing: 10)) : AnyLayout(HStackLayout(alignment: .top, spacing: 10))
    }

    private func caption(_ icon: String, _ label: String, _ color: Color = .sky) -> some View {
        HStack(spacing: 5) {
            Glyph(icon, 16).foregroundStyle(color)
            Text(label).font(.carp(12)).foregroundStyle(Color(0xbbc8da))
        }
    }

    private func metric(_ panel: VehiclePanel, _ color: Color, _ value: String,
                        _ note: String? = nil, tint: Color = .ink) -> some View {
        let accent = panel.icon == "gauge"
        return Button { detail = panel } label: {
            VStack(alignment: .leading, spacing: 9) {
                HStack {
                    caption(panel.icon, panel.title, data.vehicle ? .sky : color)
                    Spacer(minLength: 0)
                    Image(systemName: "chevron.right").font(.caption2).foregroundStyle(Color.muted)
                }
                Text(value).readingTransition(value).font(.strong(data.vehicle ? 16 : 19)).tracking(-0.45).foregroundStyle(tint)
                    .lineLimit(1).minimumScaleFactor(0.73).shadow(color: glow ? .sky : .clear, radius: 8)
                if let note { Text(note).font(.carp(11)).foregroundStyle(tint == .warn ? Color.warn : .muted) }
                Spacer(minLength: 0)
            }
            .frame(maxWidth: .infinity, alignment: .topLeading).padding(12)
            .background(LinearGradient(colors: data.vehicle ? [Color(0x192b46), Color(0x111c2e)] :
                                        accent ? [Color(0x183568), Color(0x112447)] : [.panel, .panel],
                                       startPoint: .topLeading, endPoint: .bottomTrailing))
            .clipShape(.rect(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(tint == .warn ? Color.warn.opacity(0.6) :
                data.vehicle || accent ? Color(0x385783) : .line))
        }
    }

    private func readings(_ now: Date) -> some View {
        VStack(spacing: 10) {
            if !data.vehicle {
                let low = data.fuel?.low == true
                pair {
                    metric(.mileage, .sky, data.mileage)
                    metric(.fuel, low ? .warn : .good, data.fuelText, low ? "Мало топлива" : nil,
                           tint: low ? .warn : .ink)
                }.fixedSize(horizontal: false, vertical: true)
            }
            pair {
                metric(.hours, .warn, data.hours, data.source)
                let on = data.latest?.engineOn
                let auto = data.automaticRun && (data.lightsUntil ?? .distantPast) > now
                metric(.engine, Color(0xb296ff), auto ? "Автозапуск" : on.map { $0 ? "Заведён" : "Заглушен" } ?? "—",
                       data.vehicle ? data.latest?.etemperature.map { "Температура \(number($0))°" } : nil,
                       tint: on == true ? .good : .ink)
            }.fixedSize(horizontal: false, vertical: true)
        }
    }

    private func temperature(_ title: String, _ value: Double?) -> some View {
        HStack {
            Text(title).foregroundStyle(Color.muted)
            Spacer()
            Text(value.map { number($0) + "°" } ?? "—").font(.strong(12))
        }.font(.carp(12))
    }

    private var diagnostics: some View {
        VStack(spacing: 10) {
            pair {
                Panel(inset: 13) {
                    caption("thermometer", "Температура")
                    VStack(spacing: 6) {
                        temperature("Салон", data.latest?.ctemperature)
                        temperature("Улица", data.latest?.outsideTemp)
                        temperature("Двигатель", data.latest?.etemperature)
                    }
                    Spacer(minLength: 0)
                }
                if data.vehicle { obd } else {
                    Button { detail = .battery } label: {
                        Panel(inset: 13) {
                            caption("battery-charging", "АКБ →")
                            Text(data.batteryText).readingTransition(data.batteryText).font(.strong(18))
                            if let battery = data.battery {
                                Note(battery.low ? battery.warning : "В норме", battery.low ? .warn : .good)
                            } else { Note("Нет данных") }
                            Spacer(minLength: 0)
                        }
                    }
                }
            }.fixedSize(horizontal: false, vertical: true)
            pair {
                if !data.vehicle { obd }
                Panel(inset: 13) {
                    caption("settings-2", "Автозапуск")
                    if let status = data.startStatus { Note(status, .warn) }
                    if let start = data.start {
                        if data.startStatus != nil { Note("Последние настройки") }
                        else {
                            Text(start.conditions.isEmpty ? "Выключен" : "Включён").font(.strong())
                                .foregroundStyle(start.conditions.isEmpty ? Color.ink : .good)
                            if start.active == true { Note("Двигатель запущен автозапуском", .good) }
                        }
                        if start.conditions.isEmpty { Note("Условия не заданы") }
                        ForEach(start.conditions, id: \.self) { Note($0) }
                    }
                    Spacer(minLength: 0)
                }
            }.fixedSize(horizontal: false, vertical: true)
        }
    }

    private var obd: some View {
        Panel(inset: 13) {
            caption("activity", "Ошибки OBD")
            if !data.obdErrors.isEmpty {
                Button("Ошибки (\(data.obdErrors.count)) " + (showCodes ? "⌃" : "⌄")) { showCodes.toggle() }
                    .font(.strong(15)).foregroundStyle(Color.danger)
                if showCodes {
                    ForEach(data.obdErrors.indices, id: \.self) { index in
                        let fault = data.obdErrors[index]
                        Note(fault.code + " " + (fault.description ?? ""), .danger)
                    }
                }
            } else if data.obdStatus == nil {
                Text("Ошибок нет").font(.strong()).foregroundStyle(Color.good)
                Note("При последней проверке")
            }
            if let status = data.obdStatus { Note(status, .warn) }
            Spacer(minLength: 0)
        }
    }

    private var service: some View {
        Panel {
            Text("План ТО").font(.strong(20))
            if data.servicePlans.isEmpty { Note("Добавьте операции и интервалы обслуживания, чтобы видеть здесь сроки ТО.") }
            ForEach(data.servicePlans.indices, id: \.self) { index in
                let plan = data.servicePlans[index]
                Button { detail = .service(plan) } label: {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(plan.name + " →").font(.strong(14))
                        Note((plan.soon ? "Скоро ТО · " : "") + plan.status,
                             plan.overdue ? .danger : plan.urgent ? .warn : .muted)
                    }.frame(maxWidth: .infinity, minHeight: 44, alignment: .leading).contentShape(Rectangle())
                }
                Divider()
            }
            Button(data.servicePlans.isEmpty ? "Настроить план ТО →" : "Весь план ТО →") { store.tab = .service }
                .foregroundStyle(Color.sky)
        }
    }

    private var fills: some View {
        Panel {
            Text("Заправки").font(.strong(20))
            let totals = data.fuelTotals
            if totals.count > 0 {
                Note("Всего \(number(totals.litres, 1)) л · \(number(totals.cost, 2)) ₽ · заправок с ценой \(totals.count)")
            }
            if data.fuelFills.isEmpty {
                Note("Заправок пока нет. Carp определит объём по изменению уровня топлива.")
                Button("Подключить Telegram-бота →") { store.tab = .settings }.foregroundStyle(Color.sky)
            }
            ForEach(data.fuelFills) { fill in
                Divider()
                HStack {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(number(fill.volumeLitres, 1) + " л").font(.strong())
                        Note(utc(fill.detectedAt) + " UTC")
                    }
                    Spacer()
                    VStack(alignment: .trailing, spacing: 4) {
                        Text(fill.totalCost.map { number($0, 2) + " ₽" } ?? "—").font(.strong())
                        if let price = fill.pricePerLitre { Note(number(price, 2) + " ₽/л") }
                        else if fill.status != "skipped" { Note("Ждёт цену", .warn) }
                    }
                }
            }
            Button("Отчёты о пробеге и расходах →") { store.tab = .reports }.foregroundStyle(Color.sky)
        }
    }
}
