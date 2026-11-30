from __future__ import annotations

from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, Gtk

from lipmsg_core import AppConfig
from lipmsg.checkbox_state_store import CheckboxStateStore


@Gtk.Template(filename=str(Path(__file__).with_name("settings_window.ui")))
class SettingsWindow(Gtk.Window):
    __gtype_name__ = "IpmsgSettingsWindow"

    user_entry: Gtk.Entry = Gtk.Template.Child()
    group_entry: Gtk.Entry = Gtk.Template.Child()
    absence_reply_entry: Gtk.Entry = Gtk.Template.Child()
    cooldown_spin: Gtk.SpinButton = Gtk.Template.Child()
    port_spin: Gtk.SpinButton = Gtk.Template.Child()
    broadcast_entry: Gtk.Entry = Gtk.Template.Child()
    download_dir_entry: Gtk.Entry = Gtk.Template.Child()
    browse_dir_button: Gtk.Button = Gtk.Template.Child()
    encrypt_default_check: Gtk.CheckButton = Gtk.Template.Child()
    encryption_key_entry: Gtk.Entry = Gtk.Template.Child()
    show_self_check: Gtk.CheckButton = Gtk.Template.Child()
    desktop_notify_check: Gtk.CheckButton = Gtk.Template.Child()
    utf8_check: Gtk.CheckButton = Gtk.Template.Child()
    file_server_check: Gtk.CheckButton = Gtk.Template.Child()
    cancel_button: Gtk.Button = Gtk.Template.Child()
    save_button: Gtk.Button = Gtk.Template.Child()

    def __init__(
        self,
        *,
        transient_for: Gtk.Window | None,
        config: AppConfig,
        on_save: Callable[[AppConfig], None],
        checkbox_store: CheckboxStateStore | None = None,
    ) -> None:
        super().__init__(transient_for=transient_for)
        self._on_save = on_save
        self._checkbox_store = checkbox_store if checkbox_store is not None else CheckboxStateStore()

        self.user_entry.set_text(config.user)
        self.group_entry.set_text(config.group)
        self.absence_reply_entry.set_text(config.absence_reply)
        self.cooldown_spin.set_value(float(config.absence_cooldown_sec))
        self.port_spin.set_value(float(config.port))
        self.broadcast_entry.set_text(config.broadcast_target)
        self.download_dir_entry.set_text(config.download_dir)

        self._checkbox_store.bind_check_button(
            "settings_window.encrypt_default_check",
            self.encrypt_default_check,
            initial_override=config.encrypt_default,
        )
        self.encryption_key_entry.set_text(config.encryption_key)
        self._checkbox_store.bind_check_button(
            "settings_window.show_self_check",
            self.show_self_check,
            initial_override=config.show_self_in_peers,
        )
        self._checkbox_store.bind_check_button(
            "settings_window.desktop_notify_check",
            self.desktop_notify_check,
            initial_override=config.desktop_notifications,
        )
        self._checkbox_store.bind_check_button(
            "settings_window.utf8_check",
            self.utf8_check,
            initial_override=config.use_utf8,
        )
        self._checkbox_store.bind_check_button(
            "settings_window.file_server_check",
            self.file_server_check,
            initial_override=config.file_server_enabled,
        )

        self.browse_dir_button.connect("clicked", self._on_browse_dir_clicked)
        self.cancel_button.connect("clicked", lambda _b: self.close())
        self.save_button.connect("clicked", self._on_save_clicked)

    def _on_browse_dir_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog.new()
        dialog.set_title("添付ファイル既定保存先を選択")
        dialog.select_folder(self, None, self._on_folder_chosen)

    def _on_folder_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            folder = dialog.select_folder_finish(result)
        except Exception:
            return
        if isinstance(folder, Gio.File):
            p = folder.get_path()
            if p:
                self.download_dir_entry.set_text(p)

    def _on_save_clicked(self, _btn: Gtk.Button) -> None:
        user = self.user_entry.get_text().strip() or "user"
        group = self.group_entry.get_text().strip()
        absence_reply = self.absence_reply_entry.get_text().strip() or "不在中です。後ほど確認します。"
        cooldown = max(1, int(self.cooldown_spin.get_value()))
        port = int(self.port_spin.get_value())
        broadcast = self.broadcast_entry.get_text().strip() or "255.255.255.255"
        download_dir = self.download_dir_entry.get_text().strip()
        encrypt_default = self.encrypt_default_check.get_active()
        encryption_key = self.encryption_key_entry.get_text()
        show_self = self.show_self_check.get_active()
        desktop_notify = self.desktop_notify_check.get_active()
        use_utf8 = self.utf8_check.get_active()
        file_server = self.file_server_check.get_active()

        self._checkbox_store.set("settings_window.encrypt_default_check", encrypt_default, persist=False)
        self._checkbox_store.set("settings_window.show_self_check", show_self, persist=False)
        self._checkbox_store.set("settings_window.desktop_notify_check", desktop_notify, persist=False)
        self._checkbox_store.set("settings_window.utf8_check", use_utf8, persist=False)
        self._checkbox_store.set("settings_window.file_server_check", file_server, persist=True)

        updated = AppConfig(
            user=user,
            group=group,
            absence_reply=absence_reply,
            absence_cooldown_sec=cooldown,
            port=port,
            broadcast_target=broadcast,
            download_dir=download_dir,
            encrypt_default=encrypt_default,
            encryption_key=encryption_key,
            show_self_in_peers=show_self,
            desktop_notifications=desktop_notify,
            use_utf8=use_utf8,
            file_server_enabled=file_server,
        )
        self._on_save(updated)
        self.close()
