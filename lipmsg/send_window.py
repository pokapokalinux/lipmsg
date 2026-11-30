from __future__ import annotations

from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gdk, Gio, GObject, Gtk

from lipmsg_core import DEFAULT_ABSENCE_PRESETS, PeerInfo
from lipmsg.capture import capture_screen_to_png
from lipmsg.checkbox_state_store import CheckboxStateStore


class PeerRowObject(GObject.Object):
    __gtype_name__ = "IpmsgPeerRowObject"

    def __init__(self, peer: PeerInfo) -> None:
        super().__init__()
        self.peer = peer


class SendWindow(Gtk.ApplicationWindow):
    def __init__(
        self,
        *,
        application: Gtk.Application,
        on_send: Callable[[list[PeerInfo], str, bool, bool, list[Path]], bool],
        on_refresh: Callable[[], None],
        on_toggle_absence: Callable[[bool, str | None], None],
        on_open_history: Callable[[], None],
        on_open_log_viewer: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_request_full_quit: Callable[[], None],
        on_inspect_peer: Callable[[PeerInfo], None] | None = None,
        default_encrypt: bool = False,
        absence_presets: list[tuple[str, str]] | None = None,
        checkbox_store: CheckboxStateStore | None = None,
    ) -> None:
        super().__init__(application=application, title="Linux IP Messenger")
        self._on_send = on_send
        self._on_refresh = on_refresh
        self._on_toggle_absence = on_toggle_absence
        self._on_open_history = on_open_history
        self._on_open_log_viewer = on_open_log_viewer
        self._on_open_settings = on_open_settings
        self._on_request_full_quit = on_request_full_quit
        self._on_inspect_peer = on_inspect_peer
        self._presets = list(absence_presets) if absence_presets else list(DEFAULT_ABSENCE_PRESETS)
        self._checkbox_store = checkbox_store if checkbox_store is not None else CheckboxStateStore()

        self.set_default_size(680, 580)

        self._peers: list[PeerInfo] = []
        self._attached_paths: list[Path] = []
        self._store = Gio.ListStore.new(PeerRowObject)
        self._selection = Gtk.MultiSelection.new(self._store)

        builder = Gtk.Builder.new_from_file(str(Path(__file__).with_name("send_window.ui")))
        root_box = builder.get_object("send_window_root")
        self.peer_count_label: Gtk.Label = builder.get_object("peer_count_label")
        self.absence_preset_combo: Gtk.ComboBoxText = builder.get_object("absence_preset_combo")
        self.absence_toggle: Gtk.ToggleButton = builder.get_object("absence_toggle")
        refresh_btn: Gtk.Button = builder.get_object("refresh_button")
        inspect_btn: Gtk.Button = builder.get_object("inspect_button")
        history_btn: Gtk.Button = builder.get_object("history_button")
        log_btn: Gtk.Button = builder.get_object("log_button")
        settings_btn: Gtk.Button = builder.get_object("settings_button")
        quit_btn: Gtk.Button = builder.get_object("quit_button")
        self.peer_column_view: Gtk.ColumnView = builder.get_object("peer_column_view")
        attach_btn: Gtk.Button = builder.get_object("attach_file_button")
        attach_folder_btn: Gtk.Button = builder.get_object("attach_folder_button")
        capture_send_btn: Gtk.Button = builder.get_object("capture_send_button")
        self.clear_attach_button: Gtk.Button = builder.get_object("clear_attach_button")
        self.attach_summary_label: Gtk.Label = builder.get_object("attach_summary_label")
        self.message_text_view: Gtk.TextView = builder.get_object("message_text_view")
        self.secret_check: Gtk.CheckButton = builder.get_object("secret_check")
        self.encrypt_check: Gtk.CheckButton = builder.get_object("encrypt_check")
        self.status_label: Gtk.Label = builder.get_object("status_label")
        self.send_button: Gtk.Button = builder.get_object("send_button")

        for idx, (label, _msg) in enumerate(self._presets):
            self.absence_preset_combo.append(str(idx), label)
        self.absence_preset_combo.set_active(0)
        self.absence_preset_combo.connect("changed", self._on_preset_changed)

        self.absence_toggle.connect("toggled", self._on_absence_toggled)
        refresh_btn.connect("clicked", lambda _b: self._on_refresh())
        inspect_btn.connect("clicked", self._on_inspect_clicked)
        history_btn.connect("clicked", lambda _b: self._on_open_history())
        log_btn.connect("clicked", lambda _b: self._on_open_log_viewer())
        settings_btn.connect("clicked", lambda _b: self._on_open_settings())
        quit_btn.connect("clicked", lambda _b: self._on_request_full_quit())

        self.peer_column_view.set_model(self._selection)
        attach_btn.connect("clicked", self._on_attach_clicked)
        attach_folder_btn.connect("clicked", self._on_attach_folder_clicked)
        capture_send_btn.connect("clicked", self._on_capture_send_clicked)
        self.clear_attach_button.connect("clicked", self._on_clear_attach_clicked)

        self._checkbox_store.bind_check_button("send_window.secret_check", self.secret_check)
        self._checkbox_store.bind_check_button(
            "send_window.encrypt_check",
            self.encrypt_check,
            initial_override=default_encrypt,
        )

        self.send_button.connect("clicked", self._on_send_clicked)

        self.set_child(root_box)
        self._setup_columns()

        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.message_text_view.add_controller(key_ctrl)

    def _setup_columns(self) -> None:
        self._add_text_column("ユーザ", lambda p: p.user, expand=True)
        self._add_text_column("状態", lambda p: "不在" if p.absent else "在席")
        self._add_text_column("グループ", lambda p: p.group or "-")
        self._add_text_column("ホスト", lambda p: p.host)
        self._add_text_column("IP", lambda p: p.ip)

    def _add_text_column(self, title: str, getter: Callable[[PeerInfo], str], *, expand: bool = False) -> None:
        factory = Gtk.SignalListItemFactory()

        def on_setup(_f: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
            lbl = Gtk.Label(xalign=0.0, margin_start=6, margin_end=6)
            list_item.set_child(lbl)

        def on_bind(_f: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
            row = list_item.get_item()
            lbl = list_item.get_child()
            if isinstance(row, PeerRowObject) and isinstance(lbl, Gtk.Label):
                lbl.set_text(getter(row.peer))

        factory.connect("setup", on_setup)
        factory.connect("bind", on_bind)
        col = Gtk.ColumnViewColumn.new(title, factory)
        col.set_expand(expand)
        self.peer_column_view.append_column(col)

    def _selected_preset_text(self) -> str | None:
        active_id = self.absence_preset_combo.get_active_id()
        if active_id is not None:
            idx = int(active_id)
            if 0 <= idx < len(self._presets):
                return self._presets[idx][1]
        return None

    def _on_preset_changed(self, _combo: Gtk.ComboBoxText) -> None:
        if self.absence_toggle.get_active():
            self._on_toggle_absence(True, self._selected_preset_text())

    def _on_absence_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._on_toggle_absence(btn.get_active(), self._selected_preset_text())

    def _on_key_pressed(self, _ctrl, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
        if (state & Gdk.ModifierType.CONTROL_MASK) and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._on_send_clicked(self.send_button)
            return True
        return False

    def set_absence_state(self, absent: bool) -> None:
        if self.absence_toggle.get_active() != absent:
            self.absence_toggle.set_active(absent)

    def set_encrypt_state(self, enabled: bool) -> None:
        self.encrypt_check.set_active(enabled)
        self._checkbox_store.set("send_window.encrypt_check", enabled)

    def set_status(self, text: str) -> None:
        self.status_label.set_text(text)

    def insert_quote_text(self, quote_source: str) -> None:
        quoted_lines = [f"> {line}" for line in quote_source.splitlines()]
        prefix = "\n".join(quoted_lines) + "\n\n" if quoted_lines else ""
        buf = self.message_text_view.get_buffer()
        buf.set_text(prefix)
        end_iter = buf.get_end_iter()
        buf.place_cursor(end_iter)

    def update_peers(self, peers: list[PeerInfo]) -> None:
        selected_keys = {(p.ip, p.port) for p in self.get_selected_peers()}
        self._peers = list(peers)
        self._store.remove_all()
        to_select: list[int] = []
        for idx, peer in enumerate(self._peers):
            self._store.append(PeerRowObject(peer))
            if (peer.ip, peer.port) in selected_keys:
                to_select.append(idx)
        self.peer_count_label.set_text(f"ユーザ数: {len(self._peers)}")
        for idx in to_select:
            self._selection.select_item(idx, False)

    def select_peer_by_ip(self, ip: str, port: int | None = None) -> None:
        for idx, peer in enumerate(self._peers):
            if peer.ip == ip and (port is None or peer.port == port):
                self._selection.unselect_all()
                self._selection.select_item(idx, True)
                self.peer_column_view.scroll_to(idx, None, Gtk.ListScrollFlags.NONE, None)
                break

    def get_selected_peers(self) -> list[PeerInfo]:
        result: list[PeerInfo] = []
        for i in range(self._store.get_n_items()):
            if self._selection.is_selected(i):
                item = self._store.get_item(i)
                if isinstance(item, PeerRowObject):
                    result.append(item.peer)
        return result

    def _on_inspect_clicked(self, _btn: Gtk.Button) -> None:
        selected = self.get_selected_peers()
        if not selected:
            self.set_status("詳細照会するユーザを選択してください。")
            return
        if self._on_inspect_peer is not None:
            self._on_inspect_peer(selected[0])

    def _on_attach_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog.new()
        dialog.set_title("添付ファイルを選択")
        dialog.open_multiple(self, None, self._on_files_chosen)

    def _on_files_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            files = dialog.open_multiple_finish(result)
        except Exception:
            return
        if files is None:
            return
        for i in range(files.get_n_items()):
            gfile = files.get_item(i)
            if isinstance(gfile, Gio.File):
                p = gfile.get_path()
                if p:
                    path_obj = Path(p)
                    if path_obj.exists() and path_obj not in self._attached_paths:
                        self._attached_paths.append(path_obj)
        self._refresh_attachment_label()

    def _on_attach_folder_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog.new()
        dialog.set_title("添付するフォルダを選択")
        dialog.select_folder(self, None, self._on_folder_chosen)

    def _on_folder_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            folder = dialog.select_folder_finish(result)
        except Exception:
            return
        if isinstance(folder, Gio.File):
            p = folder.get_path()
            if p:
                path_obj = Path(p)
                if path_obj.is_dir() and path_obj not in self._attached_paths:
                    self._attached_paths.append(path_obj)
                    self._refresh_attachment_label()

    def _on_capture_send_clicked(self, _btn: Gtk.Button) -> None:
        recipients = self.get_selected_peers()
        if not recipients:
            self.set_status("キャプチャを送信する宛先を選択してください。")
            return
        try:
            png_path = capture_screen_to_png()
        except Exception as exc:
            self.set_status(f"キャプチャ失敗: {exc}")
            return
        buf = self.message_text_view.get_buffer()
        start, end = buf.get_bounds()
        body = buf.get_text(start, end, True).strip() or f"[画面キャプチャ] {png_path.name}"
        sealed = self.secret_check.get_active()
        encrypted = self.encrypt_check.get_active()
        self._checkbox_store.set("send_window.secret_check", sealed)
        self._checkbox_store.set("send_window.encrypt_check", encrypted)
        if self._on_send(recipients, body, sealed, encrypted, [png_path]):
            buf.set_text("")

    def _on_clear_attach_clicked(self, _btn: Gtk.Button) -> None:
        self._attached_paths.clear()
        self._refresh_attachment_label()

    def _refresh_attachment_label(self) -> None:
        count = len(self._attached_paths)
        self.clear_attach_button.set_sensitive(count > 0)
        if count == 0:
            self.attach_summary_label.set_text("添付なし")
        elif count == 1:
            p = self._attached_paths[0]
            prefix = "[フォルダ] " if p.is_dir() else ""
            self.attach_summary_label.set_text(f"添付: {prefix}{p.name}")
        else:
            self.attach_summary_label.set_text(f"添付 {count} 件: {self._attached_paths[0].name} ほか")

    def _on_send_clicked(self, _btn: Gtk.Button) -> None:
        recipients = self.get_selected_peers()
        buf = self.message_text_view.get_buffer()
        start, end = buf.get_bounds()
        body = buf.get_text(start, end, True)

        if not recipients:
            self.set_status("送信先を1人以上選択してください。")
            return
        if not body.strip() and not self._attached_paths:
            self.set_status("メッセージまたは添付ファイルを指定してください。")
            return

        sealed = self.secret_check.get_active()
        encrypted = self.encrypt_check.get_active()
        self._checkbox_store.set("send_window.secret_check", sealed)
        self._checkbox_store.set("send_window.encrypt_check", encrypted)
        attachments = list(self._attached_paths)
        if self._on_send(recipients, body, sealed, encrypted, attachments):
            buf.set_text("")
            self._attached_paths.clear()
            self._refresh_attachment_label()
