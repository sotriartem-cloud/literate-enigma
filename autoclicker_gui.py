#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Minecraft Autoclicker — автокликер с настраиваемыми горячими клавишами.

Одно окно со всеми настройками:
  * включение / выключение кликов (кнопка в окне или горячая клавиша);
  * CPS, кнопка мыши, разброс скорости;
  * режим «пока зажата кнопка мыши» / «постоянно»;
  * клики только в окне Minecraft (опционально);
  * ЛЮБЫЕ горячие клавиши — нажми кнопку бинда и задай свою клавишу.

Настройки сохраняются в config.json рядом с программой.

Сборка exe (Windows):
    pyinstaller --onefile --windowed --name MinecraftAutoclicker autoclicker_gui.py
    (или просто запустите build_exe.bat)
"""

from __future__ import annotations

import json
import random
import sys
import threading
import time
import traceback

APP_TITLE = "Minecraft Autoclicker"
CONFIG_FILE_NAME = "config.json"
LOG_FILE_NAME = "autoclicker.log"

MIN_CPS = 1
MAX_CPS = 50

SELFTEST = "--selftest" in sys.argv

BUTTONS = ("left", "right", "middle")
BUTTON_LABELS = {"left": "ЛКМ", "right": "ПКМ", "middle": "СКМ"}
BUTTON_CYCLE = ("left", "right", "middle")

MODE_LABELS = {"hold": "Пока зажата кнопка мыши", "auto": "Постоянно"}

BIND_LABELS = {
    "toggle": "Вкл / Выкл",
    "cps_up": "+ CPS",
    "cps_down": "− CPS",
    "switch_button": "Смена кнопки",
    "exit": "Выход",
}

DEFAULT_CONFIG = {
    "cps": 10,
    "button": "left",
    "mode": "hold",
    "variation": 15,
    "only_minecraft": False,
    "binds": {
        "toggle": "f6",
        "cps_up": "f8",
        "cps_down": "f9",
        "switch_button": "f7",
        "exit": "f10",
    },
}

# ---------------------------------------------------------------- paths


def app_dir():
    """Каталог, где лежит exe (или скрипт) — туда пишется config.json."""
    if getattr(sys, "frozen", False):
        import os
        return os.path.dirname(os.path.abspath(sys.executable))
    import os
    return os.path.dirname(os.path.abspath(__file__))


def config_path():
    import os
    return os.path.join(app_dir(), CONFIG_FILE_NAME)


def log_path():
    import os
    return os.path.join(app_dir(), LOG_FILE_NAME)


# ---------------------------------------------------------------- config


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # глубокая копия
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return cfg

    if isinstance(saved, dict):
        if isinstance(saved.get("binds"), dict):
            for action in cfg["binds"]:
                token = saved["binds"].get(action)
                if isinstance(token, str):
                    cfg["binds"][action] = token.lower()
        if isinstance(saved.get("cps"), (int, float)):
            cfg["cps"] = int(min(MAX_CPS, max(MIN_CPS, saved["cps"])))
        if saved.get("button") in BUTTONS:
            cfg["button"] = saved["button"]
        if saved.get("mode") in MODE_LABELS:
            cfg["mode"] = saved["mode"]
        if isinstance(saved.get("variation"), (int, float)):
            cfg["variation"] = int(min(50, max(0, saved["variation"])))
        if isinstance(saved.get("only_minecraft"), bool):
            cfg["only_minecraft"] = saved["only_minecraft"]
    return cfg


def save_config(cfg):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- keys

_CHAR_ALIASES = {" ": "space", "\x1b": "esc", "\n": "enter", "\r": "enter", "\t": "tab"}


def key_to_token(key):
    """Клавиша pynput -> имя для GlobalHotKeys ('f6', 'a', 'page_up')."""
    name = getattr(key, "name", None)      # Key.f6 -> 'f6'
    if name:
        return name.lower()
    char = getattr(key, "char", None)      # KeyCode -> 'a'
    if char:
        return _CHAR_ALIASES.get(char, char.lower())
    return None


def pretty_key(token):
    """'page_up' -> 'PageUp', 'f6' -> 'F6'."""
    if not token:
        return "—"
    if len(token) == 1:
        return token.upper()
    return "".join(part.capitalize() for part in token.split("_"))


# ---------------------------------------------------------------- state


class ClickerState:
    """Общее состояние кликера (поток кликов + GUI + хоуткеи)."""

    def __init__(self, cfg):
        self._lock = threading.Lock()
        self._enabled = False
        self._cps = cfg["cps"]
        self._button = cfg["button"]
        self._mode = cfg["mode"]
        self._variation = cfg["variation"]
        self.only_minecraft = cfg["only_minecraft"]

    def snapshot(self):
        with self._lock:
            return self._enabled, self._cps, self._button, self._mode, self._variation

    @property
    def enabled(self):
        with self._lock:
            return self._enabled

    @property
    def cps(self):
        with self._lock:
            return self._cps

    @property
    def button(self):
        with self._lock:
            return self._button

    @property
    def mode(self):
        with self._lock:
            return self._mode

    @property
    def variation(self):
        with self._lock:
            return self._variation

    def set_enabled(self, value):
        with self._lock:
            self._enabled = bool(value)

    def toggle(self):
        with self._lock:
            self._enabled = not self._enabled
            return self._enabled

    def set_cps(self, value):
        with self._lock:
            self._cps = int(min(MAX_CPS, max(MIN_CPS, value)))
            return self._cps

    def adjust_cps(self, delta):
        with self._lock:
            self._cps = int(min(MAX_CPS, max(MIN_CPS, self._cps + delta)))
            return self._cps

    def set_button(self, value):
        if value in BUTTONS:
            with self._lock:
                self._button = value

    def cycle_button(self):
        with self._lock:
            idx = (BUTTON_CYCLE.index(self._button) + 1) % len(BUTTON_CYCLE)
            self._button = BUTTON_CYCLE[idx]
            return self._button

    def set_mode(self, value):
        if value in MODE_LABELS:
            with self._lock:
                self._mode = value

    def set_variation(self, value):
        with self._lock:
            self._variation = int(min(50, max(0, value)))


# ---------------------------------------------------------------- mouse hold tracking


class HeuristicMouseTracker:
    """
    Отслеживает нажатие кнопок мыши через pynput.

    Собственные синтетические клики отфильтровываются по счётчику
    (каждый click() порождает ровно 2 события хука: нажатие + отпускание).
    """

    def __init__(self, mouse_mod):
        self._held = {"left": False, "right": False, "middle": False}
        self._pending_synth = 0
        self._lock = threading.Lock()
        self._listener = mouse_mod.Listener(on_click=self._on_click)
        self._listener.daemon = True
        self._listener.start()

    def note_synthetic(self):
        with self._lock:
            self._pending_synth = min(self._pending_synth + 2, 4)

    def _on_click(self, _x, _y, button, pressed):
        with self._lock:
            if self._pending_synth > 0:
                self._pending_synth -= 1
                return
            name = getattr(button, "name", None)
            if name in self._held:
                self._held[name] = bool(pressed)

    def is_held(self, button):
        with self._lock:
            return self._held.get(button, False)


class WinPhysicalMouseTracker:
    """
    Физическое состояние кнопок мыши через низкоуровневый хук Windows.

    События, созданные программно (LLMHF_INJECTED), игнорируются —
    поэтому собственные клики не ломают определение зажатой кнопки.
    """

    WH_MOUSE_LL = 14
    LLMHF_INJECTED = 0x01 | 0x02

    WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
    WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
    WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208

    _DOWN_TO_BUTTON = {
        WM_LBUTTONDOWN: "left", WM_RBUTTONDOWN: "right", WM_MBUTTONDOWN: "middle",
    }
    _UP_TO_BUTTON = {
        WM_LBUTTONUP: "left", WM_RBUTTONUP: "right", WM_MBUTTONUP: "middle",
    }

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._held = {"left": False, "right": False, "middle": False}
        self._lock = threading.Lock()

        class MSLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("pt", wintypes.POINT),
                ("mouseData", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        self._struct_type = MSLLHOOKSTRUCT
        self._user32 = ctypes.windll.user32

        proc_type = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
        )

        def _proc(n_code, w_param, l_param):
            try:
                if n_code >= 0:
                    struct = self._ctypes.cast(
                        l_param, self._ctypes.POINTER(self._struct_type)
                    ).contents
                    if not (struct.flags & self.LLMHF_INJECTED):
                        button = self._DOWN_TO_BUTTON.get(w_param)
                        pressed = True
                        if button is None:
                            button = self._UP_TO_BUTTON.get(w_param)
                            pressed = False
                        if button is not None:
                            with self._lock:
                                self._held[button] = pressed
            except Exception:  # noqa: BLE001 — хук не должен ронять процесс
                pass
            return self._user32.CallNextHookEx(None, n_code, w_param, l_param)

        self._proc_ref = proc_type(_proc)  # держим ссылку, иначе GC снесёт хук
        self._hook_id = self._user32.SetWindowsHookExW(
            self.WH_MOUSE_LL, self._proc_ref, None, 0
        )
        if not self._hook_id:
            raise OSError("SetWindowsHookExW failed")

        self._thread = threading.Thread(target=self._message_loop, daemon=True)
        self._thread.start()

    def _message_loop(self):
        wintypes = self._ctypes.wintypes
        msg = wintypes.MSG()
        while self._user32.GetMessageW(self._ctypes.byref(msg), None, 0, 0) > 0:
            self._user32.TranslateMessage(self._ctypes.byref(msg))
            self._user32.DispatchMessageW(self._ctypes.byref(msg))

    def note_synthetic(self):
        pass  # инъекции и так отфильтрованы флагом LLMHF_INJECTED

    def is_held(self, button):
        with self._lock:
            return self._held.get(button, False)


def create_mouse_tracker(mouse_mod):
    if sys.platform == "win32":
        try:
            return WinPhysicalMouseTracker()
        except Exception:  # noqa: BLE001 — падение на нестандартной системе
            pass
    return HeuristicMouseTracker(mouse_mod)


# ---------------------------------------------------------------- hotkeys


class HotkeyManager:
    """Глобальные хоуткеи (работают, когда окно утилиты не в фокусе)."""

    def __init__(self, keyboard_mod, dispatch):
        self._keyboard = keyboard_mod
        self._dispatch = dispatch
        self._listener = None

    def update(self, binds):
        self.stop()
        mapping = {}
        for action, token in binds.items():
            if token:
                mapping["<" + token + ">"] = self._make_callback(action)
        if not mapping:
            return
        try:
            self._listener = self._keyboard.GlobalHotKeys(mapping)
            self._listener.daemon = True
            self._listener.start()
        except Exception:  # noqa: BLE001
            self._listener = None

    def _make_callback(self, action):
        def callback():
            self._dispatch(action)
        return callback

    def stop(self):
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:  # noqa: BLE001
                pass
            self._listener = None


# ---------------------------------------------------------------- window filter


class WindowFilter:
    """Проверка активного окна (опционально: только Minecraft, не своё окно)."""

    def __init__(self, app_title):
        self._app_title = app_title
        self._cache = (0.0, None)

    def _active_title(self):
        now = time.monotonic()
        cached_at, cached = self._cache
        if now - cached_at < 0.1:
            return cached
        try:
            import pygetwindow  # noqa: PLC0415
            win = pygetwindow.getActiveWindow()
            title = (win.title or "") if win else ""
        except Exception:  # noqa: BLE001 — нет pygetwindow / Wayland / и т.п.
            title = None
        self._cache = (now, title)
        return title

    def allowed(self, only_minecraft):
        title = self._active_title()
        if title is None:
            return True  # фильтрация недоступна — не мешаем
        if title == self._app_title:
            return False  # не кликать по своему окну
        if only_minecraft and "minecraft" not in title.lower():
            return False
        return True


# ---------------------------------------------------------------- app


def build_app(tk, ttk, messagebox, keyboard_mod, mouse_mod, cfg, state, tracker, hotkeys):
    """Создаёт и настраивает главное окно. Возвращает объект приложения."""

    class App:
        def __init__(self):
            self.cfg = cfg
            self.state = state
            self.tracker = tracker
            self.hotkeys = hotkeys
            self.window_filter = WindowFilter(APP_TITLE)

            self._stop = threading.Event()
            self._actions = []
            self._actions_lock = threading.Lock()
            self._capturing_action = None
            self._capture_listener = None
            self._app_focused = True

            self.root = tk.Tk()
            self.root.title(APP_TITLE)
            self.root.resizable(False, False)
            self.root.protocol("WM_DELETE_WINDOW", self.on_close)
            self.root.bind_all("<FocusIn>", self._on_focus_in, add="+")
            self.root.bind_all("<FocusOut>", self._on_focus_out, add="+")

            self._build_ui()
            self._sync_ui()

            self.hotkeys.update(self.cfg["binds"])
            self._clicker_thread = threading.Thread(
                target=self._clicker_loop, name="clicker", daemon=True
            )
            self._clicker_thread.start()
            self.root.after(50, self._poll_actions)

        # ---------------- UI ----------------

        def _build_ui(self):
            pad = {"padx": 10, "pady": 4}

            # верх: вкл/выкл + индикатор
            top = ttk.Frame(self.root)
            top.pack(fill="x", **pad)
            self.toggle_btn = tk.Button(
                top, text="▶  ВКЛЮЧИТЬ", font=("Segoe UI", 12, "bold"),
                width=16, height=2, command=self.on_toggle,
                bg="#2e7d32", fg="white", activebackground="#388e3c", activeforeground="white",
            )
            self.toggle_btn.pack(side="left")
            self.status_lbl = tk.Label(top, text="●  Остановлен", font=("Segoe UI", 11),
                                       fg="#c62828", width=16, anchor="w")
            self.status_lbl.pack(side="left", padx=12)

            # настройки кликов
            box = ttk.LabelFrame(self.root, text="Настройки кликов")
            box.pack(fill="x", **pad)

            row = ttk.Frame(box)
            row.pack(fill="x", padx=10, pady=(6, 2))
            ttk.Label(row, text="Скорость (CPS):").pack(side="left")
            self.cps_var = tk.IntVar(value=self.cfg["cps"])
            self.cps_scale = ttk.Scale(
                row, from_=MIN_CPS, to=MAX_CPS, variable=self.cps_var,
                command=self._on_cps_slide,
            )
            self.cps_scale.pack(side="left", fill="x", expand=True, padx=8)
            self.cps_val_lbl = ttk.Label(row, text=str(self.cfg["cps"]), width=3)
            self.cps_val_lbl.pack(side="left")

            row = ttk.Frame(box)
            row.pack(fill="x", padx=10, pady=2)
            ttk.Label(row, text="Кнопка мыши:").pack(side="left")
            self.button_var = tk.StringVar(value=self.cfg["button"])
            for value, label in BUTTON_LABELS.items():
                ttk.Radiobutton(
                    row, text=label, value=value, variable=self.button_var,
                    command=self._on_button_change,
                ).pack(side="left", padx=6)

            row = ttk.Frame(box)
            row.pack(fill="x", padx=10, pady=2)
            ttk.Label(row, text="Режим:").pack(side="left")
            self.mode_var = tk.StringVar(value=self.cfg["mode"])
            for value in ("hold", "auto"):
                ttk.Radiobutton(
                    row, text=MODE_LABELS[value], value=value, variable=self.mode_var,
                    command=self._on_mode_change,
                ).pack(side="left", padx=6)

            row = ttk.Frame(box)
            row.pack(fill="x", padx=10, pady=2)
            ttk.Label(row, text="Разброс скорости:").pack(side="left")
            self.var_var = tk.IntVar(value=self.cfg["variation"])
            self.var_spin = tk.Spinbox(
                row, from_=0, to=50, width=5, textvariable=self.var_var,
                command=self._on_variation_change,
            )
            self.var_spin.pack(side="left", padx=6)
            ttk.Label(row, text="%").pack(side="left")
            self.var_spin.bind("<KeyRelease>", lambda _e: self._on_variation_change())

            row = ttk.Frame(box)
            row.pack(fill="x", padx=10, pady=(2, 8))
            self.only_mc_var = tk.BooleanVar(value=self.cfg["only_minecraft"])
            ttk.Checkbutton(
                row, text="Кликать только когда активно окно Minecraft",
                variable=self.only_mc_var, command=self._on_only_mc_change,
            ).pack(side="left")

            # бинды
            box = ttk.LabelFrame(
                self.root,
                text="Горячие клавиши (кликни по кнопке и нажми нужную клавишу; ПКМ — убрать)",
            )
            box.pack(fill="x", **pad)

            self.bind_buttons = {}
            binds_grid = ttk.Frame(box)
            binds_grid.pack(fill="x", padx=10, pady=6)
            for i, (action, label) in enumerate(BIND_LABELS.items()):
                ttk.Label(binds_grid, text=label + ":").grid(row=i, column=0, sticky="w", pady=2)
                btn = tk.Button(
                    binds_grid, width=14, relief="groove",
                    command=lambda a=action: self._start_capture(a),
                )
                btn.grid(row=i, column=1, padx=10, pady=2)
                btn.bind("<Button-3>", lambda _e, a=action: self._clear_bind(a))
                self.bind_buttons[action] = btn

            self.capture_cancel_btn = tk.Button(
                binds_grid, text="Отмена", width=10, state="disabled",
                command=self._cancel_capture,
            )
            self.capture_cancel_btn.grid(row=len(BIND_LABELS), column=1, padx=10, pady=4)

            # статус
            self.msg_lbl = tk.Label(
                self.root, text="Настройки сохраняются автоматически в config.json",
                font=("Segoe UI", 9), fg="#555", anchor="w",
            )
            self.msg_lbl.pack(fill="x", padx=12, pady=(2, 8))

        def _sync_ui(self):
            for action, btn in self.bind_buttons.items():
                token = self.cfg["binds"].get(action, "")
                btn.config(text=pretty_key(token))

        def _set_msg(self, text, color="#555"):
            self.msg_lbl.config(text=text, fg=color)

        # ---------------- callbacks: настройки ----------------

        def _on_cps_slide(self, value):
            cps = int(round(float(value)))
            self.cps_var.set(cps)
            self.cps_val_lbl.config(text=str(cps))
            self.state.set_cps(cps)
            self.cfg["cps"] = cps
            save_config(self.cfg)

        def _on_button_change(self):
            self.state.set_button(self.button_var.get())
            self.cfg["button"] = self.button_var.get()
            save_config(self.cfg)

        def _on_mode_change(self):
            self.state.set_mode(self.mode_var.get())
            self.cfg["mode"] = self.mode_var.get()
            save_config(self.cfg)

        def _on_variation_change(self):
            try:
                value = int(self.var_var.get())
            except (ValueError, tk.TclError):
                return
            self.state.set_variation(value)
            self.cfg["variation"] = value
            save_config(self.cfg)

        def _on_only_mc_change(self):
            self.state.only_minecraft = bool(self.only_mc_var.get())
            self.cfg["only_minecraft"] = self.state.only_minecraft
            save_config(self.cfg)

        # ---------------- горячие клавиши: захват ----------------

        def _start_capture(self, action):
            if self._capturing_action == action:
                self._cancel_capture()
                return
            self._cancel_capture(silent=True)
            self._capturing_action = action
            self.hotkeys.stop()  # нажатие не должно сработать как хоуткей
            for a, btn in self.bind_buttons.items():
                if a == action:
                    btn.config(text="…нажми клавишу", bg="#fff9c4")
            self.capture_cancel_btn.config(state="normal")
            self._set_msg("Нажмите нужную клавишу… (Esc тоже можно назначить)", "#b26a00")

            def on_press(key):
                token = key_to_token(key)
                self.root.after(0, lambda: self._finish_capture(action, token))
                return False  # остановить слушатель

            self._capture_listener = keyboard_mod.Listener(on_press=on_press)
            self._capture_listener.daemon = True
            self._capture_listener.start()

        def _finish_capture(self, action, token):
            self._capture_listener = None
            self._capturing_action = None
            self.capture_cancel_btn.config(state="disabled")
            self.hotkeys.update(self.cfg["binds"])

            if token is None:
                self._sync_ui()
                self._set_msg("Клавиша не распознана — попробуйте другую", "#c62828")
                return

            for other, other_token in self.cfg["binds"].items():
                if other != action and other_token == token:
                    self._sync_ui()
                    self._set_msg(
                        "Клавиша {0} уже занята: «{1}»".format(pretty_key(token), BIND_LABELS[other]),
                        "#c62828",
                    )
                    return

            self.cfg["binds"][action] = token
            save_config(self.cfg)
            self.hotkeys.update(self.cfg["binds"])
            self._sync_ui()
            self._set_msg(
                "«{0}» → {1}".format(BIND_LABELS[action], pretty_key(token)), "#2e7d32"
            )

        def _cancel_capture(self, silent=False):
            if self._capture_listener is not None:
                try:
                    self._capture_listener.stop()
                except Exception:  # noqa: BLE001
                    pass
                self._capture_listener = None
            self._capturing_action = None
            self.capture_cancel_btn.config(state="disabled")
            self.hotkeys.update(self.cfg["binds"])
            self._sync_ui()
            if not silent:
                self._set_msg("Назначение клавиши отменено")

        def _clear_bind(self, action):
            self.cfg["binds"][action] = ""
            save_config(self.cfg)
            self.hotkeys.update(self.cfg["binds"])
            self._sync_ui()
            self._set_msg("Клавиша для «{0}» убрана".format(BIND_LABELS[action]))

        # ---------------- горячие клавиши: действия ----------------

        def push_action(self, action):
            with self._actions_lock:
                self._actions.append(action)

        def _poll_actions(self):
            with self._actions_lock:
                pending = self._actions[:]
                self._actions.clear()
            for action in pending:
                self._handle_action(action)
                if action == "exit":
                    return
            try:
                if self._clicker_thread.is_alive():
                    self.root.after(50, self._poll_actions)
            except Exception:  # noqa: BLE001 — окно уже закрыто
                pass

        def _handle_action(self, action):
            if action == "toggle":
                self.on_toggle()
            elif action == "cps_up":
                self._hotkey_cps(1)
            elif action == "cps_down":
                self._hotkey_cps(-1)
            elif action == "switch_button":
                button = self.state.cycle_button()
                self.button_var.set(button)
                self.cfg["button"] = button
                save_config(self.cfg)
                self._set_msg("Кнопка мыши: {0}".format(BUTTON_LABELS[button]), "#2e7d32")
            elif action == "exit":
                self.on_close()

        def _hotkey_cps(self, delta):
            cps = self.state.adjust_cps(delta)
            self.cps_var.set(cps)
            self.cps_val_lbl.config(text=str(cps))
            self.cfg["cps"] = cps
            save_config(self.cfg)
            self._set_msg("CPS: {0}".format(cps), "#2e7d32")

        # ---------------- вкл/выкл ----------------

        def on_toggle(self):
            enabled = self.state.toggle()
            self._apply_enabled_ui(enabled)
            self._set_msg("Автокликер {0}".format("включён" if enabled else "выключен"),
                          "#2e7d32" if enabled else "#c62828")

        def _apply_enabled_ui(self, enabled):
            if enabled:
                self.toggle_btn.config(text="⏸  ВЫКЛЮЧИТЬ", bg="#c62828",
                                       activebackground="#d32f2f")
                self.status_lbl.config(text="●  Работает", fg="#2e7d32")
            else:
                self.toggle_btn.config(text="▶  ВКЛЮЧИТЬ", bg="#2e7d32",
                                       activebackground="#388e3c")
                self.status_lbl.config(text="●  Остановлен", fg="#c62828")

        # ---------------- фокус ----------------

        def _on_focus_in(self, _event):
            self._app_focused = True

        def _on_focus_out(self, _event):
            self._app_focused = False

        # ---------------- поток кликов ----------------

        def _clicking_allowed(self):
            enabled, _cps, button, mode, _var = self.state.snapshot()
            if not enabled:
                return False
            if self._app_focused:
                return False
            if not self.window_filter.allowed(self.state.only_minecraft):
                return False
            if mode == "hold" and not self.tracker.is_held(button):
                return False
            return True

        def _clicker_loop(self):
            controller = mouse_mod.Controller()
            rng = random.Random()
            while not self._stop.is_set():
                if self._clicking_allowed():
                    _enabled, cps, button, _mode, variation = self.state.snapshot()
                    self.tracker.note_synthetic()
                    controller.click(getattr(mouse_mod.Button, button))
                    base = 1.0 / cps
                    spread = variation / 100.0
                    delay = base * rng.uniform(1.0 - spread, 1.0 + spread)
                    self._stop.wait(max(0.001, delay))
                else:
                    self._stop.wait(0.05)

        # ---------------- закрытие ----------------

        def on_close(self):
            if getattr(self, "_closed", False):
                return
            self._closed = True
            self._stop.set()
            save_config(self.cfg)
            self.hotkeys.stop()
            try:
                self.root.destroy()
            except Exception:  # noqa: BLE001
                pass

    return App()


# ---------------------------------------------------------------- main / selftest


def _write_crash(exc_type, exc, tb):
    try:
        with open(log_path(), "a", encoding="utf-8") as f:
            f.write("".join(traceback.format_exception(exc_type, exc, tb)) + "\n")
    except OSError:
        pass


def run_selftest():
    """Быстрая проверка без GUI (используется при сборке exe)."""
    lines = []

    cfg = load_config()
    cfg["cps"] = 12
    if not save_config(cfg):
        raise RuntimeError("save_config failed")
    if load_config()["cps"] != 12:
        raise RuntimeError("config roundtrip failed")
    if pretty_key("page_up") != "PageUp" or pretty_key("f6") != "F6":
        raise RuntimeError("pretty_key failed")
    lines.append("config OK")

    from pynput import keyboard as _kb, mouse as _ms  # noqa: PLC0415
    if key_to_token(_kb.Key.f6) != "f6":
        raise RuntimeError("key_to_token failed")
    _ms.Controller()  # создание не должно падать
    lines.append("pynput OK")

    try:
        tracker = create_mouse_tracker(_ms)
        lines.append("mouse tracker: " + type(tracker).__name__)
    except Exception as exc:  # noqa: BLE001 — не фатально для selftest
        lines.append("mouse tracker: недоступен ({0})".format(exc))

    lines.append("selftest OK")
    with open(log_path(), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return 0


def main():
    if SELFTEST:
        try:
            code = run_selftest()
        except Exception:
            _write_crash(*sys.exc_info())
            code = 1
        sys.exit(code)

    def excepthook(exc_type, exc, tb):
        _write_crash(exc_type, exc, tb)
        try:
            messagebox.showerror(APP_TITLE, "Ошибка:\n{0}\n\nПодробнее: {1}".format(exc, log_path()))
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = excepthook

    try:
        import tkinter as tk
        from tkinter import ttk, messagebox
    except ImportError:
        sys.exit("Не найден tkinter — установите python3-tk")

    global keyboard, mouse
    try:
        from pynput import keyboard, mouse
    except Exception as exc:  # noqa: BLE001
        try:
            messagebox.showerror(
                APP_TITLE,
                "Не удалось загрузить pynput: {0}\n\nУстановите: pip install -r requirements.txt".format(exc),
            )
        except Exception:  # noqa: BLE001
            pass
        sys.exit(1)

    cfg = load_config()
    state = ClickerState(cfg)
    tracker = create_mouse_tracker(mouse)
    hotkeys = HotkeyManager(keyboard, lambda action: app.push_action(action))

    app = build_app(tk, ttk, messagebox, keyboard, mouse, cfg, state, tracker, hotkeys)
    app.root.mainloop()


if __name__ == "__main__":
    main()
