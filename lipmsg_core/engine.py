from __future__ import annotations

from pathlib import Path
import shutil
import socket
import threading
import time
from typing import Callable

from lipmsg_core.crypto import decrypt_payload, encrypt_payload
from lipmsg_core.protocol import (
    AppConfig,
    Command,
    Packet,
    PeerInfo,
    base_command,
    format_packet,
    has_flag,
    parse_packet,
)
from lipmsg_core.transfers import (
    FileAttachmentSpec,
    IncomingMessageEvent,
    decode_file_attachments,
    download_attachment_over_tcp,
    encode_file_attachments,
    prepare_attachment_for_send,
)


class IpmsgEngine:
    def __init__(
        self,
        config: AppConfig,
        *,
        on_peers_changed: Callable[[list[PeerInfo]], None] | None = None,
        on_message_received: Callable[[IncomingMessageEvent], None] | None = None,
        on_status_message: Callable[[str], None] | None = None,
    ) -> None:
        self._config = config
        self._on_peers_changed = on_peers_changed
        self._on_message_received = on_message_received
        self._on_status_message = on_status_message

        self._lock = threading.Lock()
        self._running = False
        self._packet_seq = int(time.time() * 1000) & 0x7FFFFFFF
        self._absent = False
        self._absence_text = config.absence_reply
        self._last_auto_reply_at: dict[str, float] = {}
        self._peers: dict[tuple[str, int], PeerInfo] = {}
        self._shared_files: dict[int, FileAttachmentSpec] = {}
        self._temp_dirs: list[Path] = []
        self._seen_packets: dict[tuple[str, int, int], float] = {}

        self._udp_sock: socket.socket | None = None
        self._tcp_sock: socket.socket | None = None
        self._rx_thread: threading.Thread | None = None
        self._tcp_thread: threading.Thread | None = None
        self._local_host = socket.gethostname() or "localhost"
        self._local_ips = self._detect_local_ips()

    @staticmethod
    def _detect_local_ips() -> set[str]:
        ips = {"127.0.0.1", "::1"}
        try:
            hostname = socket.gethostname()
            for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
                addr = info[4][0]
                if isinstance(addr, str):
                    ips.add(addr)
        except Exception:
            pass
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                ips.add(s.getsockname()[0])
        except Exception:
            pass
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.168.0.1", 80))
                ips.add(s.getsockname()[0])
        except Exception:
            pass
        return ips

    def next_packet_no(self) -> int:
        with self._lock:
            self._packet_seq = (self._packet_seq + 1) & 0x7FFFFFFF
            if self._packet_seq == 0:
                self._packet_seq = 1
            return self._packet_seq

    def update_config(self, new_config: AppConfig) -> None:
        with self._lock:
            self._config = new_config
            if not self._absent:
                self._absence_text = new_config.absence_reply
            self._local_ips = self._detect_local_ips()
        self.broadcast_entry()
        self._notify_peers()

    def _utf8_flags(self) -> int:
        return (int(Command.UTF8OPT) | int(Command.CAPUTF8OPT)) if self._config.use_utf8 else 0

    def set_absence(self, absent: bool, absence_text: str | None = None) -> None:
        with self._lock:
            self._absent = bool(absent)
            if absence_text:
                self._absence_text = absence_text
            elif not self._absence_text:
                self._absence_text = self._config.absence_reply
        cmd = int(Command.BR_ABSENCE) | (int(Command.ABSENCEOPT) if absent else 0) | self._utf8_flags()
        extra = f"{self._config.user}\x00{self._config.group}\x00{self._absence_text if absent else ''}"
        self._send_udp(self._config.broadcast_target, self._config.port, cmd, extra)

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True

        self._local_ips = self._detect_local_ips()

        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        except Exception:
            pass
        udp.bind(("", self._config.port))
        udp.settimeout(0.5)
        self._udp_sock = udp

        self._rx_thread = threading.Thread(target=self._udp_loop, name="lipmsg-udp-rx", daemon=True)
        self._rx_thread.start()

        if self._config.file_server_enabled:
            tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            tcp.bind(("", self._config.port))
            tcp.listen(16)
            tcp.settimeout(0.5)
            self._tcp_sock = tcp
            self._tcp_thread = threading.Thread(target=self._tcp_loop, name="lipmsg-tcp-srv", daemon=True)
            self._tcp_thread.start()

        self.broadcast_entry()

    def stop(self, *, send_exit: bool = False) -> None:
        if send_exit:
            try:
                self.broadcast_exit()
            except Exception:
                pass
        with self._lock:
            self._running = False
        for sock in (self._udp_sock, self._tcp_sock):
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
        self._udp_sock = None
        self._tcp_sock = None
        for tmp_dir in self._temp_dirs:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        self._temp_dirs.clear()

    def _send_udp(
        self,
        ip: str,
        port: int,
        command: int,
        extra: str = "",
        *,
        use_utf8: bool | None = None,
    ) -> bool:
        sock = self._udp_sock
        if sock is None:
            if self._on_status_message:
                self._on_status_message("UDPソケットが未起動のため送信できません（ポート競合を確認してください）")
            return False
        effective_utf8 = self._config.use_utf8 if use_utf8 is None else use_utf8
        pkt_no = self.next_packet_no()
        raw = format_packet(
            pkt_no,
            self._config.user,
            self._local_host,
            command,
            extra=extra,
            use_utf8=effective_utf8,
        )
        try:
            sock.sendto(raw, (ip, port))
            return True
        except Exception as exc:
            if self._on_status_message:
                self._on_status_message(f"UDP送信エラー ({ip}:{port}): {exc}")
            return False

    def broadcast_entry(self) -> None:
        with self._lock:
            absent = self._absent
            abs_text = self._absence_text
        cmd = int(Command.BR_ENTRY) | (int(Command.ABSENCEOPT) if absent else 0) | self._utf8_flags()
        extra = f"{self._config.user}\x00{self._config.group}\x00{abs_text if absent else ''}"
        self._send_udp(self._config.broadcast_target, self._config.port, cmd, extra)

    def broadcast_exit(self) -> None:
        cmd = int(Command.BR_EXIT) | self._utf8_flags()
        extra = f"{self._config.user}\x00{self._config.group}"
        self._send_udp(self._config.broadcast_target, self._config.port, cmd, extra)

    def query_peer_info(self, peer: PeerInfo) -> None:
        self._send_udp(peer.ip, peer.port, int(Command.GETINFO), "")
        self._send_udp(peer.ip, peer.port, int(Command.GETABSENCEINFO), "")

    def send_read_notify(self, event: IncomingMessageEvent) -> None:
        with self._lock:
            peer = self._peers.get((event.sender_ip, event.sender_port))
            peer_utf8 = peer.supports_utf8 if peer is not None else True
        use_utf8 = self._config.use_utf8 and peer_utf8
        cmd = int(Command.READMSG) | (int(Command.UTF8OPT) if use_utf8 else 0)
        self._send_udp(event.sender_ip, event.sender_port, cmd, str(event.packet_no), use_utf8=use_utf8)

    def send_delete_notify(self, event: IncomingMessageEvent) -> None:
        with self._lock:
            peer = self._peers.get((event.sender_ip, event.sender_port))
            peer_utf8 = peer.supports_utf8 if peer is not None else True
        use_utf8 = self._config.use_utf8 and peer_utf8
        cmd = int(Command.DELMSG) | (int(Command.UTF8OPT) if use_utf8 else 0)
        self._send_udp(event.sender_ip, event.sender_port, cmd, str(event.packet_no), use_utf8=use_utf8)

    def send_message(
        self,
        recipients: list[PeerInfo],
        body: str,
        *,
        sealed: bool = False,
        encrypted: bool = False,
        attachments: list[Path] | None = None,
    ) -> list[PeerInfo]:
        prepared_specs: list[FileAttachmentSpec] = []
        if attachments:
            for idx, p in enumerate(attachments, start=1):
                if not p.exists():
                    continue
                fid = (self.next_packet_no() << 8) + idx
                spec, tmp_dir = prepare_attachment_for_send(p, fid)
                prepared_specs.append(spec)
                with self._lock:
                    self._shared_files[fid] = spec
                    if tmp_dir is not None:
                        self._temp_dirs.append(tmp_dir)

        payload_body = encrypt_payload(body, self._config.encryption_key) if encrypted else body
        if prepared_specs:
            payload_body = f"{payload_body}\x00{encode_file_attachments(prepared_specs)}"

        base_cmd = int(Command.SENDMSG) | int(Command.SENDCHECKOPT)
        if sealed:
            base_cmd |= int(Command.SECRETOPT)
        if encrypted:
            base_cmd |= int(Command.ENCRYPTOPT)
        if prepared_specs:
            base_cmd |= int(Command.FILEATTACHOPT)

        sent_peers: list[PeerInfo] = []
        for peer in recipients:
            use_utf8 = self._config.use_utf8 and peer.supports_utf8
            cmd = base_cmd | (int(Command.UTF8OPT) if use_utf8 else 0)
            if self._send_udp(peer.ip, peer.port, cmd, payload_body, use_utf8=use_utf8):
                sent_peers.append(peer)
        return sent_peers

    def download_attachment(
        self,
        event: IncomingMessageEvent,
        spec: FileAttachmentSpec,
        dest_path: Path,
    ) -> tuple[bool, str]:
        return download_attachment_over_tcp(
            event.sender_ip,
            event.sender_port,
            event.packet_no,
            spec,
            dest_path,
        )

    def _tcp_loop(self) -> None:
        while True:
            with self._lock:
                if not self._running:
                    break
                srv = self._tcp_sock
            if srv is None:
                break
            try:
                conn, _addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_tcp_client, args=(conn,), daemon=True).start()

    def _handle_tcp_client(self, conn: socket.socket) -> None:
        with conn:
            try:
                conn.settimeout(10.0)
                line = b""
                while not line.endswith(b"\n") and not line.endswith(b"\x00"):
                    ch = conn.recv(1)
                    if not ch:
                        return
                    line += ch
                    if len(line) > 4096:
                        return
                text = line.rstrip(b"\r\n\x00").decode("utf-8", errors="replace").strip()
                parts = text.split(":")
                fid: int | None = None
                if len(parts) >= 3 and parts[0] == "GETFILE":
                    fid = int(parts[2])
                elif len(parts) >= 7:
                    try:
                        fid = int(parts[6], 16)
                    except ValueError:
                        fid = int(parts[6])
                if fid is not None:
                    with self._lock:
                        spec = self._shared_files.get(fid)
                    if spec and spec.path and spec.path.exists():
                        with spec.path.open("rb") as f:
                            while True:
                                chunk = f.read(65536)
                                if not chunk:
                                    break
                                conn.sendall(chunk)
            except Exception:
                pass

    def _udp_loop(self) -> None:
        while True:
            with self._lock:
                if not self._running:
                    break
                sock = self._udp_sock
            if sock is None:
                break
            try:
                raw, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            self._handle_udp_packet(raw, addr[0], addr[1])

    def _check_or_record_packet(self, ip: str, port: int, packet_no: int, *, record: bool) -> bool:
        now = time.time()
        key = (ip, port, packet_no)
        with self._lock:
            expired = [k for k, ts in self._seen_packets.items() if now - ts > 30.0]
            for k in expired:
                del self._seen_packets[k]
            if key in self._seen_packets:
                return True
            if record:
                self._seen_packets[key] = now
            return False

    def _handle_udp_packet(self, raw: bytes, ip: str, port: int) -> None:
        pkt: Packet | None = parse_packet(raw, use_utf8=self._config.use_utf8)
        if pkt is None:
            return
        cmd_base = base_command(pkt.command)
        is_self = (ip in self._local_ips and port == self._config.port) or (
            pkt.sender_host == self._local_host and pkt.sender_user == self._config.user and port == self._config.port
        )
        peer_supports_utf8 = has_flag(pkt.command, Command.UTF8OPT) or has_flag(pkt.command, Command.CAPUTF8OPT)

        if cmd_base == int(Command.NOOPERATION):
            return

        if cmd_base in (int(Command.BR_ENTRY), int(Command.ANSENTRY), int(Command.BR_ABSENCE)):
            segments = pkt.extra.split("\x00")
            user = segments[0] if len(segments) > 0 and segments[0] else pkt.sender_user
            group = segments[1] if len(segments) > 1 else ""
            abs_text = segments[2] if len(segments) > 2 else ""
            absent = has_flag(pkt.command, Command.ABSENCEOPT)
            if not is_self or self._config.show_self_in_peers:
                with self._lock:
                    existing = self._peers.get((ip, port))
                    self._peers[(ip, port)] = PeerInfo(
                        user=user,
                        host=pkt.sender_host,
                        ip=ip,
                        port=port,
                        group=group,
                        absent=absent,
                        absence_text=abs_text,
                        version_info=existing.version_info if existing else "",
                        supports_utf8=peer_supports_utf8,
                        last_seen=time.time(),
                    )
                self._notify_peers()
            if cmd_base == int(Command.BR_ENTRY) and not is_self:
                ans_utf8 = self._config.use_utf8 and peer_supports_utf8
                ans_cmd = int(Command.ANSENTRY) | (int(Command.ABSENCEOPT) if self._absent else 0)
                if ans_utf8:
                    ans_cmd |= int(Command.UTF8OPT) | int(Command.CAPUTF8OPT)
                ans_extra = f"{self._config.user}\x00{self._config.group}\x00{self._absence_text if self._absent else ''}"
                self._send_udp(ip, port, ans_cmd, ans_extra, use_utf8=ans_utf8)

        elif cmd_base == int(Command.BR_EXIT):
            with self._lock:
                self._peers.pop((ip, port), None)
            self._notify_peers()

        elif cmd_base == int(Command.RECVMSG):
            if self._on_status_message:
                self._on_status_message(f"配信確認を受信 ({pkt.sender_host} / {ip}): Packet #{pkt.extra.strip()}")

        elif cmd_base == int(Command.READMSG):
            if has_flag(pkt.command, Command.SENDCHECKOPT):
                self._send_udp(ip, port, int(Command.ANSREADMSG), str(pkt.packet_no))
            if self._on_status_message:
                self._on_status_message(f"開封通知 ({pkt.sender_host} / {ip}): Packet #{pkt.extra.strip()}")

        elif cmd_base == int(Command.ANSREADMSG):
            pass

        elif cmd_base == int(Command.GETINFO):
            info_str = f"Linux IPMSG (Python/GTK4) - {self._local_host}"
            self._send_udp(ip, port, int(Command.SENDINFO), info_str)

        elif cmd_base == int(Command.SENDINFO):
            with self._lock:
                peer = self._peers.get((ip, port))
                if peer:
                    peer.version_info = pkt.extra
            if self._on_status_message:
                self._on_status_message(f"詳細情報 ({pkt.sender_host} / {ip}): {pkt.extra}")

        elif cmd_base == int(Command.GETABSENCEINFO):
            with self._lock:
                msg = self._absence_text if self._absent else "在席中"
                peer = self._peers.get((ip, port))
                peer_utf8 = peer.supports_utf8 if peer else True
            use_utf8 = self._config.use_utf8 and peer_utf8
            cmd = int(Command.SENDABSENCEINFO) | (int(Command.UTF8OPT) if use_utf8 else 0)
            self._send_udp(ip, port, cmd, msg, use_utf8=use_utf8)

        elif cmd_base == int(Command.SENDABSENCEINFO):
            with self._lock:
                peer = self._peers.get((ip, port))
                if peer:
                    peer.absence_text = pkt.extra
            if self._on_status_message:
                self._on_status_message(f"不在情報 ({pkt.sender_host} / {ip}): {pkt.extra}")

        elif cmd_base == int(Command.DELMSG):
            if self._on_status_message:
                self._on_status_message(f"受信者 ({pkt.sender_host} / {ip}) がパケット #{pkt.extra} を破棄しました。")

        elif cmd_base in (int(Command.GETPUBKEY), int(Command.ANSPUBKEY)):
            pass

        elif cmd_base == int(Command.SENDMSG):
            if has_flag(pkt.command, Command.SENDCHECKOPT):
                self._send_udp(ip, port, int(Command.RECVMSG), str(pkt.packet_no))

            if self._check_or_record_packet(ip, port, pkt.packet_no, record=False):
                return

            extra_parts = pkt.extra.split("\x00", 1)
            msg_part = extra_parts[0]
            attach_part = extra_parts[1] if len(extra_parts) > 1 else ""

            encrypted = has_flag(pkt.command, Command.ENCRYPTOPT)
            sealed = has_flag(pkt.command, Command.SECRETOPT)
            auto_ret = has_flag(pkt.command, Command.AUTORETOPT)

            if encrypted:
                body, decrypt_ok = decrypt_payload(msg_part, self._config.encryption_key)
            else:
                body, decrypt_ok = msg_part, True

            attachments = decode_file_attachments(attach_part) if has_flag(pkt.command, Command.FILEATTACHOPT) else []

            if not body.strip() and not attachments:
                return

            self._check_or_record_packet(ip, port, pkt.packet_no, record=True)

            with self._lock:
                peer = self._peers.get((ip, port))
                if peer is not None:
                    peer.supports_utf8 = peer_supports_utf8
                else:
                    if not is_self or self._config.show_self_in_peers:
                        self._peers[(ip, port)] = PeerInfo(
                            user=pkt.sender_user,
                            host=pkt.sender_host,
                            ip=ip,
                            port=port,
                            supports_utf8=peer_supports_utf8,
                            last_seen=time.time(),
                        )
                        peer = self._peers[(ip, port)]
                user = peer.user if peer else pkt.sender_user
                group = peer.group if peer else ""
                absent = self._absent
                abs_reply = self._absence_text
                cooldown = self._config.absence_cooldown_sec
                now = time.time()
                last_sent = self._last_auto_reply_at.get(ip, 0.0)
                should_auto_reply = absent and not auto_ret and not is_self and (now - last_sent >= cooldown)
                if should_auto_reply:
                    self._last_auto_reply_at[ip] = now

            self._notify_peers()

            event = IncomingMessageEvent(
                packet_no=pkt.packet_no,
                user=user,
                host=pkt.sender_host,
                sender_ip=ip,
                sender_port=port,
                group=group,
                body=body,
                sealed=sealed,
                encrypted=encrypted,
                decrypt_ok=decrypt_ok,
                auto_reply=auto_ret,
                attachments=attachments,
            )
            if self._on_message_received:
                self._on_message_received(event)

            if should_auto_reply:
                ret_utf8 = self._config.use_utf8 and peer_supports_utf8
                ret_cmd = int(Command.SENDMSG) | int(Command.AUTORETOPT) | (int(Command.UTF8OPT) if ret_utf8 else 0)
                self._send_udp(ip, port, ret_cmd, abs_reply, use_utf8=ret_utf8)

    def _notify_peers(self) -> None:
        if not self._on_peers_changed:
            return
        with self._lock:
            peers_copy = sorted(self._peers.values(), key=lambda p: (p.user.lower(), p.ip))
        self._on_peers_changed(peers_copy)
