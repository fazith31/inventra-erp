"""Fernet encryption helpers for tenant MySQL credentials.

Tenant database passwords are encrypted at rest inside the central database
and decrypted only in memory when registering a tenant database connection.
"""
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _get_fernet() -> Fernet:
    key = getattr(settings, "TENANT_DB_ENCRYPTION_KEY", "")
    if not key:
        raise ImproperlyConfigured(
            "TENANT_DB_ENCRYPTION_KEY is not configured. Generate one with: "
            "python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    if isinstance(key, str):
        key = key.encode("utf-8")
    try:
        return Fernet(key)
    except Exception as exc:
        raise ImproperlyConfigured("TENANT_DB_ENCRYPTION_KEY is invalid.") from exc


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a plaintext secret string into a UTF-8 Fernet token."""
    if plaintext is None:
        raise ValueError("Cannot encrypt None.")
    token = _get_fernet().encrypt(plaintext.encode("utf-8"))
    return token.decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a stored Fernet token back to plaintext."""
    if not ciphertext:
        return ""
    try:
        plaintext = _get_fernet().decrypt(ciphertext.encode("utf-8"))
        return plaintext.decode("utf-8")
    except InvalidToken as exc:
        raise ImproperlyConfigured(
            "Failed to decrypt tenant database credential. Verify TENANT_DB_ENCRYPTION_KEY."
        ) from exc
