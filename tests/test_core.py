from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from lipmsg_core import (
    AppConfig,
    Command,
    IncomingMessageEvent,
    IpmsgEngine,
    PeerInfo,
    decrypt_payload,
    encrypt_payload,
    format_packet,
    parse_packet,
)
from lipmsg.history_store import HistoryEntry, HistoryStore

try:
    from lipmsg.checkbox_state_store import CheckboxStateStore
    HAS_GI = True
except Exception:
    HAS_GI = False


class CoreProtocolTests(unittest.TestCase):
    def test_packet_format_and_parse(self) -> None:
        raw = format_packet(
            12345,
            "alice",
            "hostA",
            int(Command.SENDMSG) | int(Command.UTF8OPT),
            "hello\x00world",
            use_utf8=True,
        )
        pkt = parse_packet(raw, use_utf8=True)
        self.assertIsNotNone(pkt)
        assert pkt is not None
        self.assertEqual(pkt.packet_no, 12345)
        self.assertEqual(pkt.sender_user, "alice")
        self.assertEqual(pkt.sender_host, "hostA")
        self.assertEqual(pkt.extra, "hello\x00world")

    def test_cp932_windows_packet_decode(self) -> None:
        raw = format_packet(
            54321,
            "aruga",
            "ノートPC-01",
            int(Command.SENDMSG) | int(Command.SECRETOPT),
            "テスト送信",
            use_utf8=False,
        )
        pkt = parse_packet(raw, use_utf8=True)
        self.assertIsNotNone(pkt)
        assert pkt is not None
        self.assertEqual(pkt.encoding, "cp932")
        self.assertEqual(pkt.sender_host, "ノートPC-01")
        self.assertEqual(pkt.extra, "テスト送信")

    def test_deduplication_and_empty_message_filtering(self) -> None:
        received: list[IncomingMessageEvent] = []
        peers_snapshots: list[list[PeerInfo]] = []
        engine = IpmsgEngine(
            AppConfig(user="bob", port=2425, show_self_in_peers=False),
            on_peers_changed=peers_snapshots.append,
            on_message_received=received.append,
        )

        for pkt in [
            format_packet(101, "aruga", "win-pc", int(Command.BR_ENTRY), "aruga\x00dev\x00", use_utf8=False),
            format_packet(102, "aruga", "win-pc", int(Command.ANSENTRY), "aruga\x00dev\x00", use_utf8=False),
            format_packet(103, "aruga", "win-pc", int(Command.BR_ABSENCE) | int(Command.ABSENCEOPT), "aruga\x00dev\x00離席中", use_utf8=False),
            format_packet(104, "aruga", "win-pc", int(Command.NOOPERATION), "", use_utf8=False),
            format_packet(105, "aruga", "win-pc", int(Command.GETPUBKEY), "10003", use_utf8=False),
            format_packet(106, "aruga", "win-pc", int(Command.RECVMSG), "999", use_utf8=False),
            format_packet(107, "aruga", "win-pc", int(Command.SENDMSG) | int(Command.SECRETOPT), "", use_utf8=False),
            format_packet(108, "aruga", "win-pc", int(Command.SENDMSG) | int(Command.SECRETOPT), "   \r\n ", use_utf8=False),
        ]:
            engine._handle_udp_packet(pkt, "192.168.3.13", 2425)

        self.assertEqual(len(received), 0)
        self.assertEqual(len(peers_snapshots[-1]), 1)
        self.assertFalse(peers_snapshots[-1][0].supports_utf8)

        msg_pkt = format_packet(
            200,
            "aruga",
            "win-pc",
            int(Command.SENDMSG) | int(Command.SECRETOPT) | int(Command.SENDCHECKOPT),
            "こんにちは",
            use_utf8=False,
        )
        engine._handle_udp_packet(msg_pkt, "192.168.3.13", 2425)
        engine._handle_udp_packet(msg_pkt, "192.168.3.13", 2425)
        engine._handle_udp_packet(msg_pkt, "192.168.3.13", 2425)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0].body, "こんにちは")

    def test_send_message_encodes_according_to_peer_utf8_support(self) -> None:
        sent_packets: list[tuple[bytes, tuple[str, int]]] = []

        class DummySock:
            def sendto(self, data: bytes, addr: tuple[str, int]) -> int:
                sent_packets.append((data, addr))
                return len(data)

        engine = IpmsgEngine(AppConfig(user="bob", port=2425, use_utf8=True))
        engine._udp_sock = DummySock()  # type: ignore[assignment]

        cp932_peer = PeerInfo(user="aruga", host="win-pc", ip="192.168.3.13", port=2425, supports_utf8=False)
        ok_peers = engine.send_message([cp932_peer], "テスト送信", sealed=True)
        self.assertEqual(len(ok_peers), 1)
        self.assertEqual(len(sent_packets), 1)
        raw, addr = sent_packets[0]
        self.assertEqual(addr, ("192.168.3.13", 2425))
        pkt = parse_packet(raw, use_utf8=True)
        assert pkt is not None
        self.assertEqual(pkt.encoding, "cp932")
        self.assertEqual(pkt.extra, "テスト送信")

    def test_encrypt_and_decrypt(self) -> None:
        secret = "my-shared-key"
        enc = encrypt_payload("秘密メッセージ日本語", secret)
        self.assertTrue(enc.startswith("ENC1:"))
        dec, ok = decrypt_payload(enc, secret)
        self.assertTrue(ok)
        self.assertEqual(dec, "秘密メッセージ日本語")

        _wrong, ok_wrong = decrypt_payload(enc, "wrong-key")
        self.assertFalse(ok_wrong)

    def test_history_store_persistence_and_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist_path = Path(tmp) / "history.jsonl"
            hist = HistoryStore(hist_path)
            e1 = HistoryEntry(timestamp=1.0, direction="sent", peer_user="bob", peer_host="h1", peer_ip="192.168.3.10", body="hello")
            e2 = HistoryEntry(
                timestamp=2.0,
                direction="received",
                peer_user="aruga",
                peer_host="win-pc",
                peer_ip="192.168.3.13",
                body="封書テスト",
                status="未読",
                sealed=True,
                packet_no=777,
            )
            hist.append(e1)
            hist.append(e2)

            self.assertEqual(hist.list_peers(), ["aruga", "bob"])
            self.assertEqual(len(hist.list_entries(unopened_only=True)), 1)
            self.assertEqual(len(hist.list_entries(peer_user="aruga")), 1)

            self.assertTrue(hist.mark_packet_status(777, "開封済"))
            self.assertEqual(len(hist.list_entries(unopened_only=True)), 0)

            hist2 = HistoryStore(hist_path)
            self.assertEqual(len(hist2.list_entries()), 2)
            self.assertEqual(hist2.list_entries(peer_user="aruga")[0].status, "開封済")

            removed = hist2.delete_entries({e1.entry_id})
            self.assertEqual(removed, 1)
            self.assertEqual(len(hist2.list_entries()), 1)

    @unittest.skipUnless(HAS_GI, "PyGObject (gi) is not installed")
    def test_checkbox_store_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cb_path = Path(tmp) / "checkbox_states.json"
            store = CheckboxStateStore(cb_path)
            store.set("send_window.secret_check", True)
            store2 = CheckboxStateStore(cb_path)
            self.assertTrue(store2.get("send_window.secret_check"))


if __name__ == "__main__":
    unittest.main()
