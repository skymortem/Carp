import SwiftUI

private enum Editor: Identifiable {
    case add, edit(Plan), complete
    var id: String {
        switch self {
        case .add: "Новая операция ТО"
        case .edit: "Изменить операцию"
        case .complete: "Пройти ТО"
        }
    }
}

struct Maintenance: View {
    let api: Client
    let hasCar: Bool
    @Environment(Store.self) var store
    @State private var plans: [Plan] = []
    @State private var history: [ServiceRecord] = []
    @State private var editor: Editor?
    @State private var removing: Plan?
    @State private var loaded = false
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        Screen {
            Text("План ТО").font(.heading)
            if !hasCar { ConnectNotice() }
            else {
                if let error {
                    Note(error, .danger)
                    Button("Повторить") { Task { await reload() } }.foregroundStyle(Color.sky)
                }
                if loaded {
                    HStack {
                        if !plans.isEmpty {
                            Button("✓ Пройти ТО") { editor = .complete }.buttonStyle(ActionStyle())
                        }
                        Button(plans.isEmpty ? "+ Добавить операцию" : "+ Добавить") { editor = .add }
                            .buttonStyle(ActionStyle(primary: plans.isEmpty))
                    }
                    ForEach(plans) { plan in operation(plan) }
                    if plans.isEmpty {
                        Panel {
                            Glyph("wrench", 27).foregroundStyle(Color.sky)
                            Text("План ТО пуст").font(.strong(20))
                            Note("Добавьте первую операцию, например замену масла. Укажите интервал в километрах, месяцах или моточасах.")
                        }
                    }
                    Panel {
                        Text("История ТО").font(.strong(20))
                        if history.isEmpty { Note("Пока нет выполненных ТО.") }
                        ForEach(history) { item in
                            Divider()
                            HStack(alignment: .firstTextBaseline) {
                                Text(item.planName).font(.strong(14))
                                Spacer()
                                Note(item.doneAt)
                            }
                            Note((item.mileageKm.map { "\($0) км" } ?? "—") + " · " + item.motohours)
                        }
                    }
                } else if error == nil { ProgressView() }
            }
        }
        .disabled(busy)
        .task { await reload() }
        .refreshable { await reload() }
        .sheet(item: $editor) { mode in
            ServiceEditor(mode: mode, api: api, plans: plans) {
                editor = nil
                await reload()
                await store.refresh()
            }
            .carpTheme()
        }
        .alert("Удалить операцию?", isPresented: Binding(get: { removing != nil },
               set: { if !$0 { removing = nil } }), presenting: removing) { plan in
            Button("Удалить", role: .destructive) { Task { await delete(plan) } }
            Button("Отмена", role: .cancel) {}
        } message: { plan in Text("«\(plan.name)» исчезнет из плана. История ТО сохранится.") }
    }

    private func operation(_ plan: Plan) -> some View {
        Panel {
            HStack {
                Text(plan.name).font(.strong(17))
                Spacer()
                Button { editor = .edit(plan) } label: {
                    Image(systemName: "pencil").frame(width: 38, height: 42).foregroundStyle(Color.sky)
                }.accessibilityLabel("Изменить " + plan.name)
                Button { removing = plan } label: {
                    Image(systemName: "trash").frame(width: 38, height: 42).foregroundStyle(Color.danger)
                }.accessibilityLabel("Удалить " + plan.name)
            }
            Note(plan.active ? "Последнее ТО · " + plan.lastInfo : "ТО ещё не проводилось")
            Note("Интервал · " + plan.intervals)
            if let text = plan.notes, !text.isEmpty { Note(text) }
            if plan.active || plan.urgent {
                Divider()
                let heading = plan.overdue ? "ТО требуется" : plan.checkCounter ? "Проверьте счётчик" : plan.urgent ? "Скоро ТО" : "Осталось"
                Text(heading + " · " + plan.status).font(.strong(14))
                    .foregroundStyle(plan.overdue ? Color.danger : plan.urgent ? .warn : .ink)
            }
        }
    }

    private func reload() async {
        guard hasCar, !busy else { return }
        busy = true
        defer { busy = false }
        error = nil
        do {
            let current: [Plan] = try await api.send("/service-plan/plans")
            history = try await api.send("/service-plan/history")
            plans = current
            loaded = true
        } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
    }

    private func delete(_ plan: Plan) async {
        busy = true
        do {
            try await api.change("/service-plan/delete/\(plan.id)")
            busy = false
            await reload()
            await store.refresh()
        } catch {
            busy = false
            self.error = error.localizedDescription
        }
    }
}

private struct ServiceEditor: View {
    let mode: Editor
    let api: Client
    let plans: [Plan]
    let saved: () async -> Void
    @Environment(\.dismiss) var dismiss
    @State private var form: MaintenanceForm
    @State private var busy = false
    @State private var error: String?

    init(mode: Editor, api: Client, plans: [Plan], saved: @escaping () async -> Void) {
        self.mode = mode
        self.api = api
        self.plans = plans
        self.saved = saved
        if case let .edit(plan) = mode { _form = State(initialValue: MaintenanceForm(plan)) }
        else { _form = State(initialValue: MaintenanceForm()) }
    }

    var body: some View {
        Screen {
            Text(mode.id).font(.heading)
            if case .complete = mode {
                Note("Пустые показания берутся из последнего доступного снимка на выбранную дату по UTC.")
                ForEach(plans) { plan in
                    Toggle(plan.name, isOn: Binding(get: { form.selected.contains(plan.id) }, set: { selected in
                        if selected { form.selected.insert(plan.id) } else { form.selected.remove(plan.id) }
                    }))
                }
                DatePicker("Дата (UTC)", selection: $form.date, in: ...Date.now, displayedComponents: .date)
                    .environment(\.timeZone, TimeZone(secondsFromGMT: 0)!)
                Field("Пробег (км)", $form.km, "На дату ТО", kind: .digits)
                Field("Моточасы (ч)", $form.hours, "На дату ТО", kind: .digits)
            } else {
                Note("Задайте хотя бы один интервал. Отсчёт начнётся после первой отметки о прохождении ТО.")
                Field("Название операции", $form.name)
                Field("Интервал (км)", $form.km, kind: .digits)
                Field("Интервал (мес.)", $form.months, kind: .digits)
                Field("Интервал (моточасы)", $form.hours, kind: .digits)
                Field("Заметки", $form.notes)
            }
            if let error { Note(error, .danger) }
            HStack {
                Button("Отмена") { dismiss() }.buttonStyle(ActionStyle(primary: false))
                Button(busy ? "Сохранение…" : "Сохранить") { Task { await save() } }.buttonStyle(ActionStyle())
            }
        }.disabled(busy).interactiveDismissDisabled(busy)
    }

    private func save() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        do {
            switch mode {
            case .complete: try await api.change("/service-plan/complete", body: form.completion())
            case .add: try await api.change("/service-plan/add", body: form.operation())
            case let .edit(plan):
                try await api.change("/service-plan/update/\(plan.id)", method: "PUT", body: form.operation())
            }
            await saved()
        } catch { self.error = error.localizedDescription }
    }
}
