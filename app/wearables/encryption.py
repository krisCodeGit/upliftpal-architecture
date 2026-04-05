"""Fernet-based token encryption for OAuth credentials."""

import os
import logging
import hashlib

logger = logging.getLogger(__name__)

_fernet = None
_logged_decrypt_failures = set()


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


def _looks_like_fernet_token(value: str) -> bool:
    """Best-effort check for Fernet ciphertext without logging on legacy plaintext tokens."""
    return isinstance(value, str) and value.startswith("gAAAA") and len(value) > 80


def _token_fingerprint(value: str) -> str:
    """Short stable fingerprint so repeated prod failures do not spam logs with secrets."""
    return hashlib.sha256(value.encode()).hexdigest()[:10]


def decrypt_token(ciphertext: str) -> str:
    """Decrypt a token string.

    Returns legacy plaintext tokens as-is. If Fernet ciphertext cannot be decrypted,
    logs once per token fingerprint and returns an empty string so callers do not
    send invalid ciphertext to upstream APIs as bearer tokens.
    """
    if not ciphertext:
        return ""
    f = _get_fernet()
    if f is None:
        return ciphertext
    if not _looks_like_fernet_token(ciphertext):
        return ciphertext
    try:
        return f.decrypt(ciphertext.encode()).decode()
    except Exception as exc:
        fingerprint = _token_fingerprint(ciphertext)
        if fingerprint not in _logged_decrypt_failures:
            _logged_decrypt_failures.add(fingerprint)
            logger.warning(
                "decrypt_token failed for fernet token fp=%s type=%s",
                fingerprint,
                exc.__class__.__name__,
            )
        return ""
