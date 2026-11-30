from __future__ import annotations

from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, Gtk

from lipmsg_core import FileAttachmentSpec, IncomingMessageEvent
from lipmsg.checkbox_state_store import CheckboxStateStore


class ReceiveWindow(Gtk.Window):
    def __init__(
        self,
        *,
        transient_for: Gtk.Window | None,
        event: IncomingMessageEvent,
        on_reply: Callable[[IncomingMessageEvent, bool], None],
        on_ack_close: Callable[[IncomingMessageEvent], None],
        on_download_attachment: Callable[[IncomingMessageEvent, FileAttachmentSpec, Path], None],
        on_open_log_viewer: Callable[[], None] | None = None,
        on_delete_notify: Callable[[IncomingMessageEvent], None] | None = None,
        on_open_seal: Callable[[IncomingMessageEvent], None] | None = None,
        default_download_dir: str = "",
        checkbox_store: CheckboxStateStore | None = None,
    ) -> None:
        super().__init__(transient_for=transient_for, title=f"受信 - {event.user} ({event.host})")
        self._event = event
        self._on_reply = on_reply
        self._on_ack_close = on_ack_close
        self._on_download_attachment = on_download_attachment
        self._on_open_log_viewer = on_open_log_viewer
        self._on_delete_notify = on_delete_notify
        self._on_open_seal = on_open_seal
        self._default_download_dir = default_download_dir.strip()
        self._checkbox_store = checkbox_store if checkbox_store is not None else CheckboxStateStore()

        self.set_default_size(520, 380)

        builder = Gtk.Builder.new_from_file(str(Path(__file__).with_name("receive_window.ui")))
        root = builder.get_object("receive_window_root")
        sender_lbl: Gtk.Label = builder.get_object("sender_label")
        log_btn: Gtk.Button = builder.get_object("log_button")
        meta_lbl: Gtk.Label = builder.get_object("meta_label")
        self._seal_box: Gtk.Box = builder.get_object("seal_box")
        open_seal_btn: Gtk.Button = builder.get_object("open_seal_button")
        self._body_view: Gtk.TextView = builder.get_object("body_view")
        self._attach_box: Gtk.Box = builder.get_object("attach_box")
        self._quote_check: Gtk.CheckButton = builder.get_object("quote_check")
        del_btn: Gtk.Button = builder.get_object("delete_notify_button")
        reply_btn: Gtk.Button = builder.get_object("reply_button")
        close_btn: Gtk.Button = builder.get_object("close_ack_button")

        self._checkbox_store.bind_check_button("receive_window.quote_check", self._quote_check)

        grp = f" [{event.group}]" if event.group else ""
        sender_lbl.set_text(f"送信元: {event.user}{grp}@{event.host} ({event.sender_ip})")

        if self._on_open_log_viewer is not None:
            log_btn.connect("clicked", lambda _b: self._on_open_log_viewer())
        else:
            log_btn.set_visible(False)

        tags: list[str] = [f"Packet #{event.packet_no}"]
        if event.sealed:
            tags.append("封書")
        if event.encrypted:
            tags.append("暗号化(復号済)" if event.decrypt_ok else "暗号化(復号エラー)")
        if event.auto_reply:
            tags.append("自動応答")
        if event.attachments:
            tags.append(f"添付 {len(event.attachments)} 件")
        meta_lbl.set_text(" / ".join(tags))

        open_seal_btn.connect("clicked", self._on_open_seal_clicked)
        if event.sealed:
            self._seal_box.set_visible(True)
            self._set_body("")
        else:
            self._set_body(event.body)

        if event.attachments:
            self._build_attachment_rows(event.attachments)

        if self._on_delete_notify is not None:
            del_btn.connect("clicked", self._on_delete_clicked)
        else:
            del_btn.set_visible(False)

        reply_btn.connect("clicked", self._on_reply_clicked)
        close_btn.connect("clicked", self._on_close_ack_clicked)

        self.set_child(root)

    def _set_body(self, text: str) -> None:
        self._body_view.get_buffer().set_text(text)

    def _on_open_seal_clicked(self, _btn: Gtk.Button) -> None:
        self._seal_box.set_visible(False)
        self._set_body(self._event.body)
        if self._on_open_seal is not None:
            self._on_open_seal(self._event)

    def _on_reply_clicked(self, _btn: Gtk.Button) -> None:
        self._on_reply(self._event, self._quote_check.get_active())
        self.close()

    def _build_attachment_rows(self, specs: list[FileAttachmentSpec]) -> None:
        self._attach_box.set_visible(True)
        title = Gtk.Label(label="添付ファイル / フォルダ", xalign=0.0)
        title.add_css_class("ipmsg-section-label")
        self._attach_box.append(title)

        for spec in specs:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            kind = "[フォルダ] " if spec.is_directory else ""
            lbl = Gtk.Label(
                label=f"{kind}{spec.name} ({spec.size:,} bytes)",
                xalign=0.0,
                hexpand=True,
                ellipsize=3,
            )
            save_btn = Gtk.Button(label="展開保存" if spec.is_directory else "保存")
            save_btn.connect("clicked", lambda _b, s=spec: self._prompt_save(s))
            row.append(lbl)
            row.append(save_btn)
            self._attach_box.append(row)

    def _prompt_save(self, spec: FileAttachmentSpec) -> None:
        if self._default_download_dir:
            base = Path(self._default_download_dir)
            dest = base if spec.is_directory else (base / spec.name)
            self._on_download_attachment(self._event, spec, dest)
            return

        dialog = Gtk.FileDialog.new()
        if spec.is_directory:
            dialog.set_title("フォルダの展開先を選択")
            dialog.select_folder(self, None, lambda d, res: self._on_folder_chosen(d, res, spec))
        else:
            dialog.set_title("添付ファイルの保存先")
            dialog.set_initial_name(spec.name)
            dialog.save(self, None, lambda d, res: self._on_save_chosen(d, res, spec))

    def _on_folder_chosen(
        self,
        dialog: Gtk.FileDialog,
        result: Gio.AsyncResult,
        spec: FileAttachmentSpec,
    ) -> None:
        try:
            gfile = dialog.select_folder_finish(result)
        except Exception:
            return
        if gfile is None:
            return
        dest = gfile.get_path()
        if dest:
            self._on_download_attachment(self._event, spec, Path(dest))

    def _on_save_chosen(
        self,
        dialog: Gtk.FileDialog,
        result: Gio.AsyncResult,
        spec: FileAttachmentSpec,
    ) -> None:
        try:
            gfile = dialog.save_finish(result)
        except Exception:
            return
        if gfile is None:
            return
        dest = gfile.get_path()
        if dest:
            self._on_download_attachment(self._event, spec, Path(dest))

    def _on_delete_clicked(self, _btn: Gtk.Button) -> None:
        if self._on_delete_notify is not None:
            self._on_delete_notify(self._event)
        self.close()

    def _on_close_ack_clicked(self, _btn: Gtk.Button) -> None:
        self._on_ack_close(self._event)
        self.close()
