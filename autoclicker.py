#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Автокликер для Minecraft с горячими клавишами (кроссплатформенный).

Возможности:
  * включение / выключение одной клавишей (по умолчанию F6);
  * изменение CPS «на лету» (по умолчанию F8 / F9);
  * случайный разброс интервала между кликами — ритм выглядит естественнее;
  * переключение кнопки мыши: ЛКМ / ПКМ / СКМ (по умолчанию F7);
  * опционально — кликать только когда активно окно с нужным заголовком
    (например, Minecraft), чтобы не щёлкать в меню или в чате.

Установка и запуск:
    pip install -r requirements.txt
    python autoclicker.py

Примеры:
    python autoclicker.py --cps 12
    python autoclicker.py --button right --cps 8
    python autoclicker.py --require-window Minecraft
    python autoclicker.py --toggle-key f4 --start-enabled

Горячие клавиши по умолчанию:
    F6  — включить / выключить автокликер
    F7  — переключить кнопку мыши (ЛКМ -> ПКМ -> СКМ -> ЛКМ)
    F8  — увеличить CPS на 1
    F9  — уменьшить CPS на 1
    F10 — выход

Примечания:
  * Linux: нужен X11 (под Wayland pynput не работает).
  * macOS: выдайте разрешение «Универсальный доступ» (Системные настройки).
  * Имена клавиш для --*-key — как в pynput: f6, f7, esc, a, num_lock и т.п.
"""

from __future__ import annotations

import argparse
import random
import sys
import threading
import time

if sys.version_info < (3, 8):
    sys.exit("Нужен Python 3.8 или новее.")

MIN_CPS = 1.0
MAX_CPS = 200.0

BUTTON_LABELS = {"left": "ЛКМ", "right": "ПКМ", "middle": "СКМ"}
BUTTON_CYCLE = ("left", "right", "middle")


class ClickerState:
    """Общее состояние: пишется из потока клавиш, читается из потока кликов."""

    def __init__(self, *, enabled: bool, button: str, cps: float, variation: float) -> None:
        self._lock = threading.Lock()
        self._enabled = enabled
        self._button = button
        self._cps = cps
        self.variation = variation  # доля разброса: 0.15 = ±15 %

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def button(self) -> str:
        with self._lock:
            return self._button

    @property
    def cps(self) -> float:
        with self._lock:
            return self._cps

    def toggle(self) -> bool:
        with self._lock:
            self._enabled = not self._enabled
            return self._enabled

    def cycle_button(self) -> str:
        with self._lock:
            idx = (BUTTON_CYCLE.index(self._button) + 1) % len(BUTTON_CYCLE)
            self._button = BUTTON_CYCLE[idx]
            return self._button

    def adjust_cps(self, delta: float) -> float:
        with self._lock:
            self._cps = min(MAX_CPS, max(MIN_CPS, self._cps + delta))
            return self._cps


def load_pynput():
    """Импорт pynput с понятным сообщением об ошибке."""
    try:
        from pynput import keyboard, mouse  # noqa: PLC0415
    except ImportError as exc:
        sys.exit(
            "Не удалось импортировать pynput ({exc}).\n"
            "  1) Установите зависимости:  pip install -r requirements.txt\n"
            "  2) Если pynput уже установлен — проверьте, что есть доступ к дисплею:\n"
            "     под Wayland pynput не работает, нужен X11.".format(exc=exc)
        )
    return keyboard, mouse


def make_window_checker(title: str, keyboard, mouse):
    """
    Возвращает функцию window_allowed() — True, если кликать можно.

    Если заголовок не задан или pygetwindow недоступен — разрешает всегда.
    """
    if not title:
        return lambda: True

    try:
        import pygetwindow  # noqa: PLC0415
    except ImportError:
        print(
            "[!] pygetwindow не установлен — проверка активного окна отключена.\n"
            "    Установите её, чтобы включить:  pip install pygetwindow",
            file=sys.stderr,
        )
        return lambda: True

    needle = title.lower()

    def window_allowed() -> bool:
        try:
            win = pygetwindow.getActiveWindow()
        except Exception:  # noqa: BLE001 — Wayland/ограничения ОС
            return True
        if win is None:
            return False
        return needle in (win.title or "").lower()

    return window_allowed


def clicker_loop(state: ClickerState, window_allowed, stop: threading.Event, mouse) -> None:
    """Поток кликов: жмёт кнопку, пока включено и разрешено окно."""
    controller = mouse.Controller()
    rng = random.Random()

    while not stop.is_set():
        if state.enabled and window_allowed():
            controller.click(getattr(mouse.Button, state.button))
            base_delay = 1.0 / state.cps
            delay = base_delay * rng.uniform(1.0 - state.variation, 1.0 + state.variation)
            stop.wait(max(0.001, delay))
        else:
            stop.wait(0.05)


def hotkey_token(name: str) -> str:
    """'f6' -> '<f6>' — формат клавиш для pynput.GlobalHotKeys."""
    return "<" + name.strip().lower() + ">"


def print_banner(state: ClickerState, args: argparse.Namespace) -> None:
    line = "=" * 56
    print(line)
    print("  Автокликер для Minecraft")
    print(line)
    print("  CPS: {cps:g}   Кнопка: {btn}   Разброс: ±{var:g} %".format(
        cps=state.cps, btn=BUTTON_LABELS[state.button], var=args.variation))
    if args.require_window:
        print("  Окно: только с «{0}» в заголовке".format(args.require_window))
    print()
    print("  {0:<5} — включить / выключить".format(args.toggle_key.upper()))
    print("  {0:<5} — сменить кнопку мыши (ЛКМ/ПКМ/СКМ)".format(args.button_key.upper()))
    print("  {0:<5} — +1 CPS".format(args.inc_key.upper()))
    print("  {0:<5} — -1 CPS".format(args.dec_key.upper()))
    print("  {0:<5} — выход".format(args.quit_key.upper()))
    print(line)
    state_name = "ВКЛ" if state.enabled else "ВЫКЛ"
    print("Состояние: {0}. Нажмите {1}, чтобы переключить.".format(
        state_name, args.toggle_key.upper()))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Автокликер для Minecraft с горячими клавишами вкл/выкл.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--cps", type=float, default=10.0,
                        help="кликов в секунду (1–200)")
    parser.add_argument("--button", choices=BUTTON_CYCLE, default="left",
                        help="кнопка мыши: left (ЛКМ), right (ПКМ), middle (СКМ)")
    parser.add_argument("--variation", type=float, default=15.0,
                        help="разброс скорости в процентах (±%%), 0 — ровный ритм")
    parser.add_argument("--require-window", metavar="TITLE", default="",
                        help="кликать только когда активно окно, в заголовке "
                             "которого есть TITLE (например, Minecraft)")
    parser.add_argument("--start-enabled", action="store_true",
                        help="сразу начать кликать после запуска")
    parser.add_argument("--toggle-key", default="f6",
                        help="клавиша включения/выключения")
    parser.add_argument("--button-key", default="f7",
                        help="клавиша смены кнопки мыши")
    parser.add_argument("--inc-key", default="f8",
                        help="клавиша увеличения CPS")
    parser.add_argument("--dec-key", default="f9",
                        help="клавиша уменьшения CPS")
    parser.add_argument("--quit-key", default="f10",
                        help="клавиша выхода")
    args = parser.parse_args()

    args.cps = min(MAX_CPS, max(MIN_CPS, args.cps))
    args.variation = min(50.0, max(0.0, args.variation))
    return args


def main() -> None:
    args = parse_args()
    keyboard, mouse = load_pynput()

    state = ClickerState(
        enabled=args.start_enabled,
        button=args.button,
        cps=args.cps,
        variation=args.variation / 100.0,
    )
    window_allowed = make_window_checker(args.require_window, keyboard, mouse)

    stop = threading.Event()
    clicker = threading.Thread(
        target=clicker_loop, args=(state, window_allowed, stop, mouse),
        name="clicker", daemon=True,
    )
    clicker.start()

    def on_toggle() -> None:
        enabled = state.toggle()
        print("[{0}] {1:g} CPS, кнопка: {2}".format(
            "ВКЛ" if enabled else "ВЫКЛ", state.cps, BUTTON_LABELS[state.button]))

    def on_cycle_button() -> None:
        button = state.cycle_button()
        print("[кнопка] {0}".format(BUTTON_LABELS[button]))

    def on_cps_up() -> None:
        print("[CPS] {0:g}".format(state.adjust_cps(1)))

    def on_cps_down() -> None:
        print("[CPS] {0:g}".format(state.adjust_cps(-1)))

    def on_quit() -> None:
        print("[выход] Останавливаю автокликер...")
        stop.set()

    hotkeys = keyboard.GlobalHotKeys({
        hotkey_token(args.toggle_key): on_toggle,
        hotkey_token(args.button_key): on_cycle_button,
        hotkey_token(args.inc_key): on_cps_up,
        hotkey_token(args.dec_key): on_cps_down,
        hotkey_token(args.quit_key): on_quit,
    })

    print_banner(state, args)

    hotkeys.start()
    try:
        while hotkeys.running and not stop.is_set():
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\n[выход] Ctrl+C")
    finally:
        stop.set()
        hotkeys.stop()
        clicker.join(timeout=1.0)


if __name__ == "__main__":
    main()
