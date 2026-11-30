from __future__ import annotations

from datetime import datetime
import json
import logging
import os
from pathlib import Path
import signal
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib, Gtk

from lipmsg_core import AppConfig, FileAttachmentSpec, IncomingMessageEvent, IpmsgEngine, PeerInfo
from lipmsg.checkbox_state_store import CheckboxStateStore
from lipmsg.history_store import HistoryEntry, HistoryStore
from lipmsg.history_window import HistoryWindow
from lipmsg.log_viewer import LogViewerWindow, MemoryLogBuffer
from lipmsg.receive_window import ReceiveWindow
from lipmsg.send_window import SendWindow
from lipmsg.settings_window import SettingsWindow
from lipmsg.styles import apply_app_css


def _config_path() -> Path:
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else (Path.home() / ".config")
    return base / "lipmsg" / "config.json"


def load_config() -> AppConfig:
    cfg_file = _config_path()
    cfg = AppConfig()
    if not cfg_file.exists():
        return cfg
    try:
        data = json.loads(cfg_file.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for field_name in AppConfig.__dataclass_fields__:
                if field_name in data:
                    setattr(cfg, field_name, data[field_name])
    except Exception:
        pass
    return cfg


def save_config(cfg: AppConfig) -> None:
    cfg_file = _config_path()
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cfg_file.with_suffix(".json.tmp")
    payload = {k: getattr(cfg, k) for k in AppConfig.__dataclass_fields__}
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, cfg_file)


class LipmsgApplication(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id="io.github.lipmsg.gtk4", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self._log_buffer = MemoryLogBuffer(max_entries=2000)
        logging.basicConfig(level=logging.INFO, handlers=[self._log_buffer])
        self._logger = logging.getLogger("lipmsg.app")

        self._config = load_config()
        self._checkbox_store = CheckboxStateStore()
        self._config.encrypt_default = self._checkbox_store.get(
            "settings_window.encrypt_default_check",
            fallback=self._config.encrypt_default,
        )
        self._config.show_self_in_peers = self._checkbox_store.get(
            "settings_window.show_self_check",
            fallback=self._config.show_self_in_peers,
        )
        self._config.desktop_notifications = self._checkbox_store.get(
            "settings_window.desktop_notify_check",
            fallback=self._config.desktop_notifications,
        )
        self._config.use_utf8 = self._checkbox_store.get(
            "settings_window.utf8_check",
            fallback=self._config.use_utf8,
        )
        self._config.file_server_enabled = self._checkbox_store.get(
            "settings_window.file_server_check",
            fallback=self._config.file_server_enabled,
        )

        self._history = HistoryStore()
        self._engine = IpmsgEngine(
            self._config,
            on_peers_changed=self._on_peers_changed_bg,
            on_message_received=self._on_message_received_bg,
            on_status_message=self._on_status_message_bg,
        )
        self._send_window: SendWindow | None = None
        self._receive_windows: list[ReceiveWindow] = []
        self._log_window: LogViewerWindow | None = None
        self._shutting_down = False
        self._startup_error: str | None = None

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        Gtk.Window.set_default_icon_name("io.github.lipmsg.gtk4")
        apply_app_css()
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGINT, self._on_signal_quit)
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, self._on_signal_quit)
        try:
            self._engine.start()
            self._logger.info("IpmsgEngine started on port %d", self._config.port)
        except Exception as exc:
            self._startup_error = f"ポート {self._config.port} の待機に失敗しました: {exc}"
            self._logger.error("Failed to start IpmsgEngine: %s", exc)

    def do_activate(self) -> None:
        if self._send_window is None:
            self._send_window = SendWindow(
                application=self,
                on_send=self._on_send_requested,
                on_refresh=self._engine.broadcast_entry,
                on_toggle_absence=self._on_toggle_absence,
                on_open_history=self._open_history_window,
                on_open_log_viewer=self._open_log_viewer,
                on_open_settings=self._open_settings_window,
                on_request_full_quit=self._request_full_quit,
                on_inspect_peer=self._engine.query_peer_info,
                default_encrypt=self._config.encrypt_default,
                checkbox_store=self._checkbox_store,
            )
            self._send_window.connect("close-request", self._on_send_window_close_request)
            if self._startup_error:
                self._send_window.set_status(self._startup_error)
        self._send_window.present()

    def _on_signal_quit(self) -> bool:
        self._request_full_quit()
        return GLib.SOURCE_REMOVE

    def _on_send_window_close_request(self, _win: Gtk.Window) -> bool:
        if self._shutting_down:
            return False
        self._send_window.set_visible(False)
        return True

    def _request_full_quit(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self._checkbox_store.save()
        try:
            self._engine.stop(send_exit=True)
        except Exception:
            pass
        for w in list(self._receive_windows):
            w.close()
        if self._log_window is not None:
            self._log_window.close()
        if self._send_window is not None:
            self._send_window.destroy()
        self.quit()

    def _on_peers_changed_bg(self, peers: list[PeerInfo]) -> None:
        GLib.idle_add(self._on_peers_changed_ui, peers)

    def _on_peers_changed_ui(self, peers: list[PeerInfo]) -> int:
        if self._send_window is not None:
            self._send_window.update_peers(peers)
        return GLib.SOURCE_REMOVE

    def _on_status_message_bg(self, msg: str) -> None:
        self._logger.info(msg)
        GLib.idle_add(self._on_status_message_ui, msg)

    def _on_status_message_ui(self, msg: str) -> int:
        if self._send_window is not None:
            self._send_window.set_status(msg)
        return GLib.SOURCE_REMOVE

    def _on_toggle_absence(self, absent: bool, preset_text: str | None) -> None:
        self._engine.set_absence(absent, preset_text)
        status = f"不在モード: {'ON' if absent else 'OFF'}"
        self._logger.info(status)
        if self._send_window is not None:
            self._send_window.set_status(status)

    def _on_send_requested(
        self,
        recipients: list[PeerInfo],
        body: str,
        sealed: bool,
        encrypted: bool,
        attachments: list[Path],
    ) -> bool:
        sent_peers = self._engine.send_message(
            recipients,
            body,
            sealed=sealed,
            encrypted=encrypted,
            attachments=attachments,
        )
        if not sent_peers:
            return False
        now = datetime.now().timestamp()
        for peer in sent_peers:
            self._history.append(
                HistoryEntry(
                    timestamp=now,
                    direction="sent",
                    peer_user=peer.user,
                    peer_host=peer.host,
                    peer_ip=peer.ip,
                    body=body,
                    status="送信済",
                    sealed=sealed,
                    encrypted=encrypted,
                    has_attachments=bool(attachments),
                )
            )
        names = ", ".join(p.user for p in sent_peers)
        if self._send_window is not None:
            self._send_window.set_status(f"送信しました -> {names}")
        return True

    def _on_message_received_bg(self, event: IncomingMessageEvent) -> None:
        if not event.body.strip() and not event.attachments:
            return
        self._logger.info("Received packet #%d from %s (%s)", event.packet_no, event.user, event.sender_ip)
        self._history.append(
            HistoryEntry(
                timestamp=event.timestamp,
                direction="received",
                peer_user=event.user,
                peer_host=event.host,
                peer_ip=event.sender_ip,
                body=event.body,
                status="未読",
                sealed=event.sealed,
                encrypted=event.encrypted,
                has_attachments=bool(event.attachments),
            )
        )
        GLib.idle_add(self._on_message_received_ui, event)

    def _on_message_received_ui(self, event: IncomingMessageEvent) -> int:
        if self._config.desktop_notifications:
            notif = Gio.Notification.new(f"新着メッセージ - {event.user}")
            notif.set_body(event.body[:120] if not event.sealed else "封書メッセージが届きました。")
            self.send_notification(f"msg-{event.packet_no}", notif)

        win = ReceiveWindow(
            transient_for=self._send_window,
            event=event,
            on_reply=self._on_reply_from_receive,
            on_ack_close=self._on_ack_close,
            on_download_attachment=self._on_download_attachment,
            on_open_log_viewer=self._open_log_viewer,
            on_delete_notify=self._on_delete_from_receive,
            on_open_seal=self._on_open_seal_from_receive,
            default_download_dir=self._config.download_dir,
            checkbox_store=self._checkbox_store,
        )
        win.connect("destroy", lambda w: self._receive_windows.remove(w) if w in self._receive_windows else None)
        self._receive_windows.append(win)
        win.present()
        return GLib.SOURCE_REMOVE

    def _on_reply_from_receive(self, event: IncomingMessageEvent, quote: bool) -> None:
        self.do_activate()
        if self._send_window is not None:
            self._send_window.select_peer_by_ip(event.sender_ip, event.sender_port)
            if quote:
                self._send_window.insert_quote_text(event.body)

    def _on_open_seal_from_receive(self, event: IncomingMessageEvent) -> None:
        self._history.mark_packet_status(event.packet_no, "開封済")
        self._engine.send_read_notify(event)

    def _on_delete_from_receive(self, event: IncomingMessageEvent) -> None:
        self._history.mark_packet_status(event.packet_no, "破棄")
        self._engine.send_delete_notify(event)

    def _on_ack_close(self, event: IncomingMessageEvent) -> None:
        self._history.mark_packet_status(event.packet_no, "既読")
        self._logger.info("Acknowledged packet #%d from %s", event.packet_no, event.sender_ip)

    def _on_download_attachment(
        self,
        event: IncomingMessageEvent,
        spec: FileAttachmentSpec,
        dest: Path,
    ) -> None:
        ok, msg = self._engine.download_attachment(event, spec, dest)
        self._logger.info(msg)
        if self._send_window is not None:
            self._send_window.set_status(msg)

    def _open_log_viewer(self) -> None:
        if self._log_window is None:
            self._log_window = LogViewerWindow(
                transient_for=None,
                log_buffer=self._log_buffer,
                checkbox_store=self._checkbox_store,
            )
            self._log_window.set_application(self)
            self._log_window.connect("destroy", lambda _w: setattr(self, "_log_window", None))
        self._log_window.present()

    def _open_settings_window(self) -> None:
        win = SettingsWindow(
            transient_for=self._send_window,
            config=self._config,
            on_save=self._on_config_saved,
            checkbox_store=self._checkbox_store,
        )
        win.present()

    def _on_config_saved(self, new_cfg: AppConfig) -> None:
        self._config = new_cfg
        save_config(new_cfg)
        self._engine.update_config(new_cfg)
        if self._send_window is not None:
            self._send_window.set_encrypt_state(new_cfg.encrypt_default)
            self._send_window.set_status("設定を保存しました。")

    def _on_reply_from_history(self, peer_user: str, peer_host: str, peer_ip: str) -> None:
        self.do_activate()
        if self._send_window is not None:
            self._send_window.select_peer_by_ip(peer_ip, self._config.port)
            self._send_window.set_status(f"履歴から宛先を選択しました: {peer_user} ({peer_ip})")

    def _open_history_window(self) -> None:
        win = HistoryWindow(
            transient_for=None,
            history_store=self._history,
            on_reply_peer=self._on_reply_from_history,
        )
        win.set_application(self)
        win.present()

def main(argv: list[str] | None = None) -> int:
    app = LipmsgApplication()
    return app.run(argv if argv is not None else sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
