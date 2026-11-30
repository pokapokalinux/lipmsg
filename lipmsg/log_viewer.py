from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
import logging
from pathlib import Path
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from lipmsg.checkbox_state_store import CheckboxStateStore


@dataclass(frozen=True)
class LogRecordEntry:
    seq: int
    timestamp: float
    level_name: str
    logger_name: str
    message: str


class MemoryLogBuffer(logging.Handler):
    def __init__(self, max_entries: int = 1500) -> None:
        super().__init__(level=logging.DEBUG)
        self._lock = threading.Lock()
        self._seq = 0
        self._entries: deque[LogRecordEntry] = deque(maxlen=max_entries)
        self._listeners: list = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
        except Exception:
            msg = record.getMessage()

        with self._lock:
            self._seq += 1
            entry = LogRecordEntry(
                seq=self._seq,
                timestamp=float(record.created),
                level_name=record.levelname,
                logger_name=record.name,
                message=msg,
            )
            self._entries.append(entry)
            listeners = list(self._listeners)

        for cb in listeners:
            try:
                GLib.idle_add(cb, entry, priority=GLib.PRIORITY_DEFAULT)
            except Exception:
                pass

    def add_listener(self, callback) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def snapshot(self) -> list[LogRecordEntry]:
        with self._lock:
            return list(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


class LogViewerWindow(Gtk.Window):
    LEVEL_RANK = {
        "DEBUG": 10,
        "INFO": 20,
        "WARNING": 30,
        "ERROR": 40,
        "CRITICAL": 50,
    }

    def __init__(
        self,
        *,
        transient_for: Gtk.Window | None,
        log_buffer: MemoryLogBuffer,
        checkbox_store: CheckboxStateStore | None = None,
    ) -> None:
        super().__init__(transient_for=transient_for, title="ログビューア")
        self._log_buffer = log_buffer
        self._checkbox_store = checkbox_store if checkbox_store is not None else CheckboxStateStore()
        self._all_entries: list[LogRecordEntry] = log_buffer.snapshot()
        self._min_level = "INFO"
        self._filter_text = ""

        self.set_default_size(840, 480)

        builder = Gtk.Builder.new_from_file(str(Path(__file__).with_name("log_viewer.ui")))
        root = builder.get_object("log_viewer_root")
        self._level_combo: Gtk.ComboBoxText = builder.get_object("level_combo")
        self._search_entry: Gtk.Entry = builder.get_object("search_entry")
        self._auto_scroll_check: Gtk.CheckButton = builder.get_object("auto_scroll_check")
        save_all_btn: Gtk.Button = builder.get_object("save_all_button")
        save_filtered_btn: Gtk.Button = builder.get_object("save_filtered_button")
        copy_btn: Gtk.Button = builder.get_object("copy_button")
        clear_btn: Gtk.Button = builder.get_object("clear_button")
        self._text_view: Gtk.TextView = builder.get_object("text_view")
        self._count_label: Gtk.Label = builder.get_object("count_label")
        close_btn: Gtk.Button = builder.get_object("close_button")

        self._checkbox_store.bind_check_button("log_viewer.auto_scroll_check", self._auto_scroll_check)

        for lvl in ("DEBUG", "INFO", "WARNING", "ERROR"):
            self._level_combo.append(lvl, lvl)
        self._level_combo.set_active_id(self._min_level)
        self._level_combo.connect("changed", self._on_filter_changed)
        self._search_entry.connect("changed", self._on_filter_changed)

        save_all_btn.connect("clicked", lambda _b: self._prompt_save_logs(only_filtered=False))
        save_filtered_btn.connect("clicked", lambda _b: self._prompt_save_logs(only_filtered=True))
        copy_btn.connect("clicked", self._on_copy_clicked)
        clear_btn.connect("clicked", self._on_clear_clicked)
        close_btn.connect("clicked", lambda _b: self.close())

        self.set_child(root)
        self._log_buffer.add_listener(self._on_new_entry_ui)
        self.connect("destroy", self._on_window_destroy)
        self._rebuild_view()

    def _on_window_destroy(self, _win: Gtk.Window) -> None:
        self._log_buffer.remove_listener(self._on_new_entry_ui)

    def _on_filter_changed(self, _widget: object) -> None:
        active_id = self._level_combo.get_active_id()
        self._min_level = active_id or "INFO"
        self._filter_text = self._search_entry.get_text().strip().lower()
        self._rebuild_view()

    def _matches(self, entry: LogRecordEntry) -> bool:
        min_rank = self.LEVEL_RANK.get(self._min_level, 20)
        entry_rank = self.LEVEL_RANK.get(entry.level_name, 20)
        if entry_rank < min_rank:
            return False
        if self._filter_text:
            haystack = f"{entry.level_name} {entry.logger_name} {entry.message}".lower()
            if self._filter_text not in haystack:
                return False
        return True

    @staticmethod
    def _format_entry(entry: LogRecordEntry) -> str:
        dt = datetime.fromtimestamp(entry.timestamp).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        return f"[{dt}] [{entry.level_name:<7}] {entry.logger_name}: {entry.message}"

    def _collect_lines(self, *, only_filtered: bool) -> list[str]:
        if only_filtered:
            return [self._format_entry(e) for e in self._all_entries if self._matches(e)]
        return [self._format_entry(e) for e in self._all_entries]

    def _prompt_save_logs(self, *, only_filtered: bool) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        suffix = "search_result" if only_filtered else "all"
        dialog = Gtk.FileDialog.new()
        dialog.set_title("検索結果ログを保存" if only_filtered else "全ログを保存")
        dialog.set_initial_name(f"lipmsg_log_{suffix}_{stamp}.txt")
        dialog.save(self, None, lambda d, res: self._on_save_chosen(d, res, only_filtered=only_filtered))

    def _on_save_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult, *, only_filtered: bool) -> None:
        try:
            gfile = dialog.save_finish(result)
        except Exception:
            return
        if gfile is None:
            return
        path_str = gfile.get_path()
        if not path_str:
            return
        lines = self._collect_lines(only_filtered=only_filtered)
        content = "\n".join(lines) + ("\n" if lines else "")
        Path(path_str).write_text(content, encoding="utf-8")
        mode_label = "検索結果" if only_filtered else "全ログ"
        self._count_label.set_text(f"{mode_label}を保存しました（{len(lines)} 行） -> {Path(path_str).name}")

    def _on_new_entry_ui(self, entry: LogRecordEntry) -> int:
        self._all_entries.append(entry)
        if self._matches(entry):
            buf = self._text_view.get_buffer()
            end_iter = buf.get_end_iter()
            line = self._format_entry(entry)
            if buf.get_char_count() > 0:
                buf.insert(end_iter, "\n" + line)
            else:
                buf.set_text(line)
            self._update_count_label()
            if self._auto_scroll_check.get_active():
                mark = buf.create_mark(None, buf.get_end_iter(), False)
                self._text_view.scroll_mark_onscreen(mark)
                buf.delete_mark(mark)
        return GLib.SOURCE_REMOVE

    def _rebuild_view(self) -> None:
        filtered = [self._format_entry(e) for e in self._all_entries if self._matches(e)]
        self._text_view.get_buffer().set_text("\n".join(filtered))
        self._update_count_label(len(filtered))

    def _update_count_label(self, visible_count: int | None = None) -> None:
        if visible_count is None:
            visible_count = sum(1 for e in self._all_entries if self._matches(e))
        self._count_label.set_text(f"表示件数: {visible_count} / 保持: {len(self._all_entries)}")

    def _on_copy_clicked(self, _btn: Gtk.Button) -> None:
        buf = self._text_view.get_buffer()
        start, end = buf.get_bounds()
        text = buf.get_text(start, end, True)
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(text)

    def _on_clear_clicked(self, _btn: Gtk.Button) -> None:
        self._log_buffer.clear()
        self._all_entries.clear()
        self._rebuild_view()
