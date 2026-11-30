from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import threading
import time
import uuid


@dataclass
class HistoryEntry:
    timestamp: float
    direction: str  # "sent" | "received"
    peer_user: str
    peer_host: str
    peer_ip: str
    body: str
    status: str = "OK"
    sealed: bool = False
    encrypted: bool = False
    has_attachments: bool = False
    packet_no: int = 0
    entry_id: str = ""

    def __post_init__(self) -> None:
        if not self.entry_id:
            self.entry_id = f"{int(self.timestamp * 1000)}-{uuid.uuid4().hex[:8]}"


class HistoryStore:
    def __init__(self, history_path: Path | None = None, max_entries: int = 1000) -> None:
        if history_path is None:
            xdg_data = os.environ.get("XDG_DATA_HOME")
            base = Path(xdg_data) if xdg_data else (Path.home() / ".local" / "share")
            history_path = base / "lipmsg" / "history.jsonl"
        self._path = history_path
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._entries: list[HistoryEntry] = []
        self._load()

    def _serialize(self, entry: HistoryEntry) -> str:
        return json.dumps(
            {
                "entry_id": entry.entry_id,
                "timestamp": entry.timestamp,
                "direction": entry.direction,
                "peer_user": entry.peer_user,
                "peer_host": entry.peer_host,
                "peer_ip": entry.peer_ip,
                "body": entry.body,
                "status": entry.status,
                "sealed": entry.sealed,
                "encrypted": entry.encrypted,
                "has_attachments": entry.has_attachments,
                "packet_no": entry.packet_no,
            },
            ensure_ascii=False,
        )

    def _rewrite_all_locked(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".jsonl.tmp")
        lines = [self._serialize(e) for e in self._entries]
        tmp.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        os.replace(tmp, self._path)

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            loaded: list[HistoryEntry] = []
            for line in self._path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                obj = json.loads(line)
                loaded.append(
                    HistoryEntry(
                        timestamp=float(obj.get("timestamp", time.time())),
                        direction=str(obj.get("direction", "sent")),
                        peer_user=str(obj.get("peer_user", "")),
                        peer_host=str(obj.get("peer_host", "")),
                        peer_ip=str(obj.get("peer_ip", "")),
                        body=str(obj.get("body", "")),
                        status=str(obj.get("status", "OK")),
                        sealed=bool(obj.get("sealed", False)),
                        encrypted=bool(obj.get("encrypted", False)),
                        has_attachments=bool(obj.get("has_attachments", False)),
                        packet_no=int(obj.get("packet_no", 0)),
                        entry_id=str(obj.get("entry_id", "")),
                    )
                )
            self._entries = loaded[-self._max_entries :]
        except Exception:
            self._entries = []

    def append(self, entry: HistoryEntry) -> None:
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > self._max_entries:
                self._entries = self._entries[-self._max_entries :]
                self._rewrite_all_locked()
                return
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as f:
                f.write(self._serialize(entry) + "\n")

    def mark_packet_status(self, packet_no: int, status: str) -> bool:
        if not packet_no:
            return False
        updated = False
        with self._lock:
            for item in reversed(self._entries):
                if item.direction == "received" and item.packet_no == packet_no:
                    if item.status != status:
                        item.status = status
                        updated = True
                    break
            if updated:
                self._rewrite_all_locked()
        return updated

    def delete_entries(self, entry_ids: set[str]) -> int:
        if not entry_ids:
            return 0
        with self._lock:
            before = len(self._entries)
            self._entries = [e for e in self._entries if e.entry_id not in entry_ids]
            removed = before - len(self._entries)
            if removed > 0:
                self._rewrite_all_locked()
            return removed

    def clear_all(self) -> None:
        with self._lock:
            self._entries.clear()
            self._rewrite_all_locked()

    def list_peers(self) -> list[str]:
        with self._lock:
            seen: dict[str, None] = {}
            for item in reversed(self._entries):
                if item.peer_user:
                    seen[item.peer_user] = None
            return sorted(seen.keys(), key=str.lower)

    def list_entries(
        self,
        *,
        query: str = "",
        direction: str = "",
        peer_user: str = "",
        unopened_only: bool = False,
        limit: int = 500,
    ) -> list[HistoryEntry]:
        q = query.strip().lower()
        with self._lock:
            items = list(reversed(self._entries))
        out: list[HistoryEntry] = []
        for item in items:
            if direction and item.direction != direction:
                continue
            if peer_user and item.peer_user != peer_user:
                continue
            if unopened_only and item.status != "未読":
                continue
            if q:
                haystack = f"{item.peer_user} {item.peer_host} {item.peer_ip} {item.body}".lower()
                if q not in haystack:
                    continue
            out.append(item)
            if len(out) >= limit:
                break
        return out
