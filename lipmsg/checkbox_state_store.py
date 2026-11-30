from __future__ import annotations

import json
import os
from pathlib import Path
import threading
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk


DEFAULT_CHECKBOX_STATES: dict[str, bool] = {
    "send_window.secret_check": False,
    "send_window.encrypt_check": False,
    "receive_window.quote_check": True,
    "log_viewer.auto_scroll_check": True,
    "settings_window.encrypt_default_check": False,
    "settings_window.show_self_check": False,
    "settings_window.desktop_notify_check": True,
    "settings_window.utf8_check": True,
    "settings_window.file_server_check": True,
}


class CheckboxStateStore:
    def __init__(self, state_path: Path | None = None) -> None:
        if state_path is None:
            xdg_config = os.environ.get("XDG_CONFIG_HOME")
            base = Path(xdg_config) if xdg_config else (Path.home() / ".config")
            state_path = base / "lipmsg" / "checkbox_states.json"
        self._path = state_path
        self._lock = threading.Lock()
        self._states: dict[str, bool] = dict(DEFAULT_CHECKBOX_STATES)
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(k, str) and isinstance(v, bool):
                        self._states[k] = v
        except Exception:
            pass

    def save(self) -> None:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(self._states, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, self._path)

    def get(self, key: str, fallback: bool | None = None) -> bool:
        with self._lock:
            if key in self._states:
                return bool(self._states[key])
            if fallback is not None:
                return bool(fallback)
            return bool(DEFAULT_CHECKBOX_STATES.get(key, False))

    def set(self, key: str, active: bool, *, persist: bool = True) -> None:
        with self._lock:
            self._states[key] = bool(active)
        if persist:
            self.save()

    def bind_check_button(
        self,
        key: str,
        check_button: Gtk.CheckButton | None,
        *,
        initial_override: bool | None = None,
        on_toggled: Any = None,
    ) -> None:
        if check_button is None:
            return
        desired = self.get(key, fallback=initial_override)
        if check_button.get_active() != desired:
            check_button.set_active(desired)
        self.set(key, check_button.get_active(), persist=True)

        def _handle_toggled(btn: Gtk.CheckButton) -> None:
            self.set(key, btn.get_active(), persist=True)
            if callable(on_toggled):
                on_toggled(btn.get_active())

        check_button.connect("toggled", _handle_toggled)
