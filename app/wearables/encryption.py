"""Fernet-based token encryption for OAuth credentials."""

import os
import logging

logger = logging.getLogger(__name__)

_fernet = None


def _get_fernet():
    global _fernet
    if _fernet is not None:
        return _fernet
    key = os.getenv("FERNET_KEY", "")
    if not key:
        logger.warning("FERNET_KEY not set — tokens stored in plaintext (dev only)")
        return None
    try:
        from cryptography.fernet import Fernet
        _fernet = Fernet(key.encode() if isinstance(key, str) else key)
    except Exception as exc:
        logger.error("Failed to init Fernet: %s", exc)
        return None
    return _fernet


def encrypt_token(plaintext: str) -> str:
    """Encrypt a token string. Falls back to plaintext if Fernet unavailable."""
    if not plaintext:
        return ""
    f = _get_fernet()
    if f is None:
        return plaintext
    try:
        return f.encrypt(plaintext.encode()).decode()
    except Exception as exc:
        logger.error("encrypt_token failed: %s", exc)
        return plaintext


def decrypt_token(ciphertext: str) -> str:
    """Decrypt a token string. Falls back to returning as-is if Fernet unavailable."""
    if not ciphertext:
        return ""
    f = _get_fernet()
    if f is None:
        return ciphertext
    try:
        return f.decrypt(ciphertext.encode()).decode()
    except Exception as exc:
        logger.error("decrypt_token failed: %s", exc)
        return ciphertext
