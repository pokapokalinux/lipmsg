from __future__ import annotations

import hashlib


def _xor_cipher(data: bytes, key: str) -> bytes:
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    out = bytearray(len(data))
    for i, b in enumerate(data):
        out[i] = b ^ digest[i % len(digest)]
    return bytes(out)


def encrypt_payload(plain_text: str, key: str) -> str:
    raw = plain_text.encode("utf-8")
    cipher = _xor_cipher(raw, key or "lipmsg-default-key")
    return "ENC1:" + cipher.hex()


def decrypt_payload(cipher_text: str, key: str) -> tuple[str, bool]:
    if not cipher_text.startswith("ENC1:"):
        return cipher_text, True
    try:
        cipher = bytes.fromhex(cipher_text[5:])
        plain = _xor_cipher(cipher, key or "lipmsg-default-key").decode("utf-8")
        return plain, True
    except Exception:
        return "[復号に失敗しました]", False
