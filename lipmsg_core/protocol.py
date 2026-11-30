from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
import os
import time


IPMSG_VER1 = 1
IPMSG_DEFAULT_PORT = 2425

DEFAULT_ABSENCE_PRESETS: list[tuple[str, str]] = [
    ("離席中", "ただいま離席中です。戻り次第ご連絡します。"),
    ("会議中", "ただいま会議中です。終了後に折り返し連絡します。"),
    ("外出中", "ただいま外出中です。"),
    ("テレワーク", "テレワーク中です。メッセージを残してください。"),
    ("取り込み中", "ただいま取り込み中です。少しお待ちください。"),
]


class Command(IntEnum):
    NOOPERATION = 0x00000000
    BR_ENTRY = 0x00000001
    BR_EXIT = 0x00000002
    ANSENTRY = 0x00000003
    BR_ABSENCE = 0x00000004
    SENDMSG = 0x00000020
    RECVMSG = 0x00000021
    READMSG = 0x00000030
    DELMSG = 0x00000031
    ANSREADMSG = 0x00000032
    GETINFO = 0x00000040
    SENDINFO = 0x00000041
    GETABSENCEINFO = 0x00000050
    SENDABSENCEINFO = 0x00000051
    GETPUBKEY = 0x00000072
    ANSPUBKEY = 0x00000073

    # Option flags (IPMSG protocol compatible)
    ABSENCEOPT = 0x00000100
    SENDCHECKOPT = 0x00000100
    CHECKOPT = 0x00000100
    SECRETOPT = 0x00000200
    BROADCASTOPT = 0x00000400
    MULTICASTOPT = 0x00000800
    NOPOPUPOPT = 0x00001000
    AUTORETOPT = 0x00002000
    ENCRYPTOPT = 0x00400000
    FILEATTACHOPT = 0x00200000
    UTF8OPT = 0x00800000
    CAPUTF8OPT = 0x01000000


@dataclass
class AppConfig:
    user: str = os.environ.get("USER") or os.environ.get("LOGNAME") or "user"
    group: str = ""
    absence_reply: str = DEFAULT_ABSENCE_PRESETS[0][1]
    absence_cooldown_sec: int = 15
    port: int = IPMSG_DEFAULT_PORT
    broadcast_target: str = "255.255.255.255"
    download_dir: str = ""
    encrypt_default: bool = False
    encryption_key: str = "lipmsg-default-key"
    show_self_in_peers: bool = False
    desktop_notifications: bool = True
    use_utf8: bool = True
    file_server_enabled: bool = True


@dataclass
class PeerInfo:
    user: str
    host: str
    ip: str
    port: int = IPMSG_DEFAULT_PORT
    group: str = ""
    absent: bool = False
    absence_text: str = ""
    version_info: str = ""
    supports_utf8: bool = True
    last_seen: float = field(default_factory=time.time)


@dataclass
class Packet:
    version: int
    packet_no: int
    sender_user: str
    sender_host: str
    command: int
    extra: str
    encoding: str = "utf-8"


def base_command(cmd: int) -> int:
    return cmd & 0x000000FF


def has_flag(cmd: int, flag: Command) -> bool:
    return bool(cmd & int(flag))


def _decode_with_command(raw: bytes, command: int, default_utf8: bool = True) -> tuple[str, str]:
    trimmed = raw.rstrip(b"\x00")
    has_utf8_flag = bool(command & (int(Command.UTF8OPT) | int(Command.CAPUTF8OPT)))

    if has_utf8_flag:
        try:
            return trimmed.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            pass

    if trimmed.isascii():
        return trimmed.decode("ascii"), ("utf-8" if has_utf8_flag or default_utf8 else "cp932")

    if not has_utf8_flag:
        try:
            return trimmed.decode("cp932"), "cp932"
        except UnicodeDecodeError:
            pass

    try:
        return trimmed.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        try:
            return trimmed.decode("cp932"), "cp932"
        except UnicodeDecodeError:
            return trimmed.decode("utf-8" if default_utf8 else "cp932", errors="replace"), (
                "utf-8" if default_utf8 else "cp932"
            )


def parse_packet(raw: bytes, use_utf8: bool = True) -> Packet | None:
    header_parts = raw.split(b":", 5)
    if len(header_parts) < 5:
        return None
    try:
        ver_str = header_parts[0].decode("ascii", errors="strict")
        version = int(ver_str.split("_", 1)[0])
        packet_no = int(header_parts[1].decode("ascii", errors="strict"))
        command = int(header_parts[4].decode("ascii", errors="strict"))
    except ValueError:
        return None

    text, detected_enc = _decode_with_command(raw, command, default_utf8=use_utf8)
    parts = text.split(":", 5)
    if len(parts) < 5:
        return None

    sender_user = parts[2]
    sender_host = parts[3]
    extra = parts[5] if len(parts) == 6 else ""
    return Packet(
        version=version,
        packet_no=packet_no,
        sender_user=sender_user,
        sender_host=sender_host,
        command=command,
        extra=extra,
        encoding=detected_enc,
    )


def format_packet(
    packet_no: int,
    sender_user: str,
    sender_host: str,
    command: int,
    extra: str = "",
    use_utf8: bool = True,
) -> bytes:
    enc = "utf-8" if use_utf8 else "cp932"
    payload = f"{IPMSG_VER1}:{packet_no}:{sender_user}:{sender_host}:{command}:{extra}"
    return payload.encode(enc, errors="replace") + b"\x00"
