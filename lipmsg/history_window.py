from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gtk, Pango

from lipmsg.history_store import HistoryEntry, HistoryStore


class HistoryWindow(Gtk.Window):
    def __init__(
        self,
        *,
        transient_for: Gtk.Window | None,
        history_store: HistoryStore,
        on_reply_peer: Callable[[str, str, str], None] | None = None,
    ) -> None:
        super().__init__(transient_for=transient_for, title="送受信ログ / 履歴ビューア")
        self._history = history_store
        self._on_reply_peer = on_reply_peer
        self._row_entries: dict[Gtk.ListBoxRow, HistoryEntry] = {}
        self._selected_entry: HistoryEntry | None = None

        self.set_default_size(860, 560)

        builder = Gtk.Builder.new_from_file(str(Path(__file__).with_name("history_window.ui")))
        root = builder.get_object("history_window_root")
        self._dir_combo: Gtk.ComboBoxText = builder.get_object("direction_combo")
        self._peer_combo: Gtk.ComboBoxText = builder.get_object("peer_combo")
        self._unopened_check: Gtk.CheckButton = builder.get_object("unopened_check")
        self._search_entry: Gtk.Entry = builder.get_object("search_entry")
        clear_filter_btn: Gtk.Button = builder.get_object("clear_filter_button")

        self._list_box: Gtk.ListBox = builder.get_object("history_list_box")
        self._detail_header_lbl: Gtk.Label = builder.get_object("detail_header_label")
        self._detail_flags_lbl: Gtk.Label = builder.get_object("detail_flags_label")
        self._detail_view: Gtk.TextView = builder.get_object("history_detail_view")
        self._count_lbl: Gtk.Label = builder.get_object("count_label")

        self._reply_btn: Gtk.Button = builder.get_object("reply_selected_button")
        self._copy_btn: Gtk.Button = builder.get_object("copy_body_button")
        self._delete_btn: Gtk.Button = builder.get_object("delete_selected_button")
        close_btn: Gtk.Button = builder.get_object("close_button")

        self._dir_combo.append("all", "すべて（送受信）")
        self._dir_combo.append("received", "受信のみ")
        self._dir_combo.append("sent", "送信のみ")
        self._dir_combo.set_active_id("all")

        self._populate_peer_combo()

        self._dir_combo.connect("changed", self._refresh_list)
        self._peer_combo.connect("changed", self._refresh_list)
        self._unopened_check.connect("toggled", self._refresh_list)
        self._search_entry.connect("changed", self._refresh_list)
        clear_filter_btn.connect("clicked", self._on_clear_filters)

        self._list_box.connect("row-selected", self._on_row_selected)
        self._reply_btn.connect("clicked", self._on_reply_clicked)
        self._copy_btn.connect("clicked", self._on_copy_clicked)
        self._delete_btn.connect("clicked", self._on_delete_clicked)
        close_btn.connect("clicked", lambda _b: self.close())

        self.set_child(root)
        self._refresh_list()

    def _populate_peer_combo(self) -> None:
        current = self._peer_combo.get_active_id() or "__all__"
        self._peer_combo.remove_all()
        self._peer_combo.append("__all__", "全ユーザ")
        for user in self._history.list_peers():
            self._peer_combo.append(user, user)
        if not self._peer_combo.set_active_id(current):
            self._peer_combo.set_active_id("__all__")

    def _on_clear_filters(self, _btn: Gtk.Button) -> None:
        self._dir_combo.set_active_id("all")
        self._peer_combo.set_active_id("__all__")
        self._unopened_check.set_active(False)
        self._search_entry.set_text("")

    def _build_row(self, entry: HistoryEntry) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.add_css_class("ipmsg-history-row")
        if entry.status == "未読" and entry.direction == "received":
            box.add_css_class("ipmsg-history-unread")

        is_recv = entry.direction == "received"
        dir_lbl = Gtk.Label(
            label="受信" if is_recv else "送信",
            xalign=0.0,
            width_request=64,
        )
        dir_lbl.add_css_class("ipmsg-badge-recv" if is_recv else "ipmsg-badge-sent")

        dt_str = datetime.fromtimestamp(entry.timestamp).strftime("%Y/%m/%d %H:%M")
        dt_lbl = Gtk.Label(label=dt_str, xalign=0.0, width_request=148)

        peer_text = f"{entry.peer_user} ({entry.peer_host or entry.peer_ip})"
        peer_lbl = Gtk.Label(
            label=peer_text,
            xalign=0.0,
            width_request=190,
            ellipsize=Pango.EllipsizeMode.END,
        )

        status_parts: list[str] = [entry.status]
        if entry.sealed:
            status_parts.append("封")
        if entry.has_attachments:
            status_parts.append("添")
        status_lbl = Gtk.Label(
            label=" ".join(status_parts),
            xalign=0.0,
            width_request=74,
            ellipsize=Pango.EllipsizeMode.END,
        )

        one_line_body = " ".join(entry.body.splitlines()).strip()
        if entry.sealed and entry.status == "未読":
            preview_text = "（未開封の封書メッセージ）"
        else:
            preview_text = one_line_body or "（本文なし）"
        preview_lbl = Gtk.Label(
            label=preview_text,
            xalign=0.0,
            hexpand=True,
            ellipsize=Pango.EllipsizeMode.END,
        )

        box.append(dir_lbl)
        box.append(dt_lbl)
        box.append(peer_lbl)
        box.append(status_lbl)
        box.append(preview_lbl)
        row.set_child(box)
        return row

    def _refresh_list(self, *_args: object) -> None:
        dir_val = self._dir_combo.get_active_id() or "all"
        if dir_val == "all":
            dir_val = ""
        peer_val = self._peer_combo.get_active_id() or "__all__"
        if peer_val == "__all__":
            peer_val = ""
        unopened_only = self._unopened_check.get_active()
        query = self._search_entry.get_text()

        entries = self._history.list_entries(
            query=query,
            direction=dir_val,
            peer_user=peer_val,
            unopened_only=unopened_only,
            limit=500,
        )

        while True:
            child = self._list_box.get_first_child()
            if child is None:
                break
            self._list_box.remove(child)
        self._row_entries.clear()

        first_row: Gtk.ListBoxRow | None = None
        for entry in entries:
            row = self._build_row(entry)
            self._row_entries[row] = entry
            self._list_box.append(row)
            if first_row is None:
                first_row = row

        self._count_lbl.set_text(f"表示件数: {len(entries)} 件")
        if first_row is not None:
            self._list_box.select_row(first_row)
        else:
            self._set_selected_entry(None)

    def _on_row_selected(self, _box: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        entry = self._row_entries.get(row) if row is not None else None
        self._set_selected_entry(entry)

    def _set_selected_entry(self, entry: HistoryEntry | None) -> None:
        self._selected_entry = entry
        has_sel = entry is not None
        self._reply_btn.set_sensitive(has_sel and self._on_reply_peer is not None)
        self._copy_btn.set_sensitive(has_sel)
        self._delete_btn.set_sensitive(has_sel)

        if entry is None:
            self._detail_header_lbl.set_text("該当する履歴はありません。")
            self._detail_flags_lbl.set_text("")
            self._detail_view.get_buffer().set_text("")
            return

        dt_full = datetime.fromtimestamp(entry.timestamp).strftime("%Y-%m-%d %H:%M:%S")
        arrow = "受信元" if entry.direction == "received" else "送信先"
        self._detail_header_lbl.set_text(
            f"[{dt_full}] {arrow}: {entry.peer_user}@{entry.peer_host} ({entry.peer_ip})"
        )

        flags: list[str] = [entry.status]
        if entry.sealed:
            flags.append("封書")
        if entry.encrypted:
            flags.append("暗号化")
        if entry.has_attachments:
            flags.append("添付あり")
        if entry.packet_no:
            flags.append(f"Packet #{entry.packet_no}")
        self._detail_flags_lbl.set_text(" / ".join(flags))
        self._detail_view.get_buffer().set_text(entry.body)

    def _on_reply_clicked(self, _btn: Gtk.Button) -> None:
        if self._selected_entry is None or self._on_reply_peer is None:
            return
        e = self._selected_entry
        self._on_reply_peer(e.peer_user, e.peer_host, e.peer_ip)
        self.close()

    def _on_copy_clicked(self, _btn: Gtk.Button) -> None:
        if self._selected_entry is None:
            return
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(self._selected_entry.body)

    def _on_delete_clicked(self, _btn: Gtk.Button) -> None:
        if self._selected_entry is None:
            return
        self._history.delete_entries({self._selected_entry.entry_id})
        self._populate_peer_combo()
        self._refresh_list()
