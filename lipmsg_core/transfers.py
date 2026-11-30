from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import socket
import tempfile
import time
import zipfile


@dataclass
class FileAttachmentSpec:
    file_id: int
    name: str
    size: int
    path: Path | None = None
    is_directory: bool = False
    temp_archive: Path | None = None


@dataclass
class IncomingMessageEvent:
    packet_no: int
    user: str
    host: str
    sender_ip: str
    sender_port: int
    group: str
    body: str
    sealed: bool = False
    encrypted: bool = False
    decrypt_ok: bool = True
    auto_reply: bool = False
    attachments: list[FileAttachmentSpec] = None  # type: ignore[assignment]
    timestamp: float = 0.0

    def __post_init__(self) -> None:
        if self.attachments is None:
            self.attachments = []
        if not self.timestamp:
            self.timestamp = time.time()


def prepare_attachment_for_send(path: Path, file_id: int) -> tuple[FileAttachmentSpec, Path | None]:
    if path.is_dir():
        tmp_dir = Path(tempfile.mkdtemp(prefix="lipmsg_dir_"))
        archive_path = tmp_dir / f"{path.name}.zip"
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in path.rglob("*"):
                if item.is_file():
                    zf.write(item, arcname=str(item.relative_to(path.parent)))
        spec = FileAttachmentSpec(
            file_id=file_id,
            name=path.name,
            size=archive_path.stat().st_size,
            path=archive_path,
            is_directory=True,
            temp_archive=archive_path,
        )
        return spec, tmp_dir
    spec = FileAttachmentSpec(
        file_id=file_id,
        name=path.name,
        size=path.stat().st_size,
        path=path,
        is_directory=False,
    )
    return spec, None


def encode_file_attachments(specs: list[FileAttachmentSpec]) -> str:
    items: list[str] = []
    for s in specs:
        safe_name = s.name.replace(":", "_")
        dir_tag = "DIR:" if s.is_directory else "FILE:"
        items.append(f"{s.file_id}:{dir_tag}{safe_name}:{s.size}")
    return "\a".join(items)


def decode_file_attachments(attach_part: str) -> list[FileAttachmentSpec]:
    if not attach_part:
        return []
    specs: list[FileAttachmentSpec] = []
    for entry in attach_part.split("\a"):
        parts = entry.split(":", 3)
        if len(parts) < 4:
            continue
        try:
            fid = int(parts[0])
            kind = parts[1]
            name = parts[2]
            size = int(parts[3])
        except ValueError:
            continue
        specs.append(
            FileAttachmentSpec(
                file_id=fid,
                name=name,
                size=size,
                is_directory=(kind == "DIR"),
            )
        )
    return specs


def download_attachment_over_tcp(
    sender_ip: str,
    sender_port: int,
    packet_no: int,
    spec: FileAttachmentSpec,
    dest_path: Path,
) -> tuple[bool, str]:
    try:
        with socket.create_connection((sender_ip, sender_port), timeout=10.0) as sock:
            req = f"GETFILE:{packet_no}:{spec.file_id}\n".encode("utf-8")
            sock.sendall(req)
            chunks: list[bytes] = []
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                chunks.append(data)
        raw_bytes = b"".join(chunks)
        if spec.is_directory:
            tmp_zip = Path(tempfile.mkdtemp(prefix="lipmsg_dl_")) / f"{spec.name}.zip"
            tmp_zip.write_bytes(raw_bytes)
            dest_path.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(tmp_zip, "r") as zf:
                zf.extractall(dest_path)
            shutil.rmtree(tmp_zip.parent, ignore_errors=True)
            return True, f"フォルダを展開保存しました: {dest_path}"
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(raw_bytes)
        return True, f"保存しました: {dest_path}"
    except Exception as exc:
        return False, f"ダウンロード失敗: {exc}"
