; ============================================================
;  Автокликер для Minecraft (AutoHotkey v2)
;
;  Бинды по умолчанию:
;    F6  — включить / выключить автокликер
;    F7  — переключить кнопку мыши (ЛКМ / ПКМ / СКМ)
;    F8  — +1 CPS
;    F9  — -1 CPS
;    F10 — выход
;
;  Запуск: откройте файл двойным кликом, нужен AutoHotkey v2
;  (https://www.autohotkey.com/)
; ============================================================
#Requires AutoHotkey v2.0
#SingleInstance Force

; --------------------- настройки ---------------------
global CPS           := 10      ; кликов в секунду (1–200)
global ButtonName    := "Left"  ; Left / Right / Middle
global HoldMode      := true    ; true  — кликать, только пока зажата кнопка мыши
                                ; false — кликать постоянно, пока включено
global Variation     := 15      ; разброс скорости в % (±15 %)
global OnlyMinecraft := false   ; true — кликать только когда активно окно «Minecraft»
global TipShownAt    := 0

global ToggleKey := "F6"
global ButtonKey := "F7"
global IncKey    := "F8"
global DecKey    := "F9"
global QuitKey   := "F10"
; -----------------------------------------------------

global Enabled := false

Hotkey(ToggleKey, ToggleClicker)
Hotkey(ButtonKey, CycleButton)
Hotkey(IncKey, (*) => ChangeCPS(1))
Hotkey(DecKey, (*) => ChangeCPS(-1))
Hotkey(QuitKey, (*) => ExitApp())

ShowTip("Автокликер готов — " ToggleKey ": вкл/выкл")

ToggleClicker(*) {
    global Enabled
    Enabled := !Enabled
    if Enabled {
        SetTimer(ClickTick, -1)  ; запуск цикла кликов
        ShowTip("Автокликер ВКЛ — " CPS " CPS, " ButtonLabel())
    } else {
        SetTimer(ClickTick, 0)   ; остановка цикла
        ShowTip("Автокликер ВЫКЛ")
    }
}

ClickTick() {
    if !Enabled {
        SetTimer(ClickTick, 0)
        return
    }
    allowed := !OnlyMinecraft || WinActive("Minecraft")
    if allowed && (!HoldMode || GetKeyState(ButtonName, "P"))
        MouseClick(ButtonName)

    ; случайная задержка: в среднем 1000/CPS мс с разбросом ±Variation %
    spread := ((Random() * 2 - 1) * Variation / 100)
    delay := (1000 / CPS) * (1 + spread)
    SetTimer(ClickTick, -Max(1, Round(delay)))
}

CycleButton(*) {
    global ButtonName
    static names := ["Left", "Right", "Middle"]
    static labels := ["ЛКМ", "ПКМ", "СКМ"]
    idx := Mod(names.IndexOf(ButtonName), names.Length) + 1
    ButtonName := names[idx]
    ShowTip("Кнопка мыши: " labels[idx])
}

ChangeCPS(delta) {
    global CPS
    CPS := Max(1, Min(200, CPS + delta))
    ShowTip("CPS: " CPS)
}

ButtonLabel() {
    static labels := Map("Left", "ЛКМ", "Right", "ПКМ", "Middle", "СКМ")
    return labels.Get(ButtonName, ButtonName)
}

ShowTip(text) {
    global TipShownAt
    TipShownAt := A_TickCount
    ToolTip(text)
    SetTimer(HideTip, -1500)
}

HideTip() {
    if (A_TickCount - TipShownAt >= 1450)
        ToolTip()
    else
        SetTimer(HideTip, -250)  ; подождать, пока не истечёт пауза
}
