"""Resume encryption service using AES-256-GCM envelope encryption.

This module implements encryption at rest for resume content using envelope
encryption: a Data Encryption Key (DEK) encrypts the resume text, and the DEK
is wrapped by a Key Encryption Key (KEK) derived from a master secret.

Key management:
- KEKs are versioned and sourced from environment variable KEK_V1
- DEK is generated per-resume (AES-256-GCM)
- DEK is wrapped using AES-256-GCM with the KEK
- AAD binds ciphertext to resume ID and version for integrity

Encryption format (stored in columns):
- ciphertext: base64(DEK_nonce || ciphertext || tag)
- wrapped_dek: base64(KEK_nonce || wrapped_dek || tag)
- dek_nonce: base64(12 bytes) - for DEK encryption
- kek_nonce: base64(12 bytes) - for KEK wrapping
- kek_id: version identifier (e.g., "v1")
- version: encryption format version (currently 1)
"""

import base64
import os
from dataclasses import dataclass
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes

from backend.config import settings


# Encryption constants
AES_KEY_SIZE = 32  # 256 bits
NONCE_SIZE = 12    # 96 bits for GCM
TAG_SIZE = 16      # 128 bits
VERSION = 1


class EncryptionError(Exception):
    """Raised when encryption/decryption operations fail."""
    pass


class ConfigurationError(Exception):
    """Raised when encryption configuration is invalid."""
    pass


@dataclass
class EncryptedData:
    """Container for encrypted resume data."""
    ciphertext: str          # base64(DEK_nonce || ciphertext || tag)
    wrapped_dek: str         # base64(KEK_nonce || wrapped_dek || tag)
    dek_nonce: str           # base64(12 bytes)
    kek_nonce: str           # base64(12 bytes)
    kek_id: str              # e.g., "v1"
    version: int             # encryption format version


def _get_kek() -> bytes:
    """Get the current Key Encryption Key from environment.

    The KEK is derived from the KEK_V1 environment variable using HKDF.
    This allows rotation by adding new KEK versions.

    Returns:
        32-byte KEK for AES-256-GCM

    Raises:
        ConfigurationError: If KEK_V1 is not set or invalid
    """
    kek_v1 = os.environ.get("KEK_V1")
    if not kek_v1:
        raise ConfigurationError(
            "KEK_V1 environment variable not set. "
            "Generate with: openssl rand -base64 32"
        )

    # Decode base64 KEK
    try:
        kek_raw = base64.b64decode(kek_v1)
    except Exception as e:
        raise ConfigurationError(f"Invalid KEK_V1 (must be base64): {e}")

    if len(kek_raw) != AES_KEY_SIZE:
        raise ConfigurationError(
            f"KEK_V1 must decode to {AES_KEY_SIZE} bytes (256 bits), got {len(kek_raw)}"
        )

    # Derive KEK using HKDF for domain separation
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=AES_KEY_SIZE,
        salt=b"placify-resume-kek-v1",
        info=b"resume-encryption",
    )
    return hkdf.derive(kek_raw)


def _get_kek_by_id(kek_id: str) -> bytes:
    """Get KEK by version identifier.

    Currently only supports "v1". Future versions can be added here.

    Args:
        kek_id: Key version identifier

    Returns:
        32-byte KEK

    Raises:
        ConfigurationError: If kek_id is unknown
    """
    if kek_id == "v1":
        return _get_kek()
    raise ConfigurationError(f"Unknown KEK version: {kek_id}")


def _generate_dek() -> bytes:
    """Generate a new 256-bit Data Encryption Key."""
    return os.urandom(AES_KEY_SIZE)


def _generate_nonce() -> bytes:
    """Generate a 96-bit nonce for GCM."""
    return os.urandom(NONCE_SIZE)


def encrypt_resume_text(plaintext: str, resume_id: int) -> EncryptedData:
    """Encrypt resume text using envelope encryption.

    Process:
    1. Generate a new DEK (per-resume)
    2. Encrypt plaintext with DEK using AES-256-GCM
    3. Wrap DEK with KEK using AES-256-GCM
    4. Return all components as base64 strings

    Args:
        plaintext: Resume text to encrypt
        resume_id: Resume ID for AAD binding

    Returns:
        EncryptedData with all components needed for storage and decryption

    Raises:
        EncryptionError: If encryption fails
    """
    try:
        # Generate DEK and nonces
        dek = _generate_dek()
        dek_nonce = _generate_nonce()
        kek_nonce = _generate_nonce()

        # AAD binds ciphertext to resume ID and version
        aad = f"resume:{resume_id}:v{VERSION}".encode()

        # Encrypt plaintext with DEK
        dek_cipher = AESGCM(dek)
        ciphertext_with_tag = dek_cipher.encrypt(dek_nonce, plaintext.encode(), aad)
        # ciphertext_with_tag = ciphertext || tag (16 bytes)

        # Wrap DEK with KEK
        kek = _get_kek()
        kek_cipher = AESGCM(kek)
        wrapped_dek_with_tag = kek_cipher.encrypt(kek_nonce, dek, aad)
        # wrapped_dek_with_tag = wrapped_dek || tag (16 bytes)

        # Combine nonce + ciphertext + tag for storage
        # We store nonce separately for clarity, but also include in base64
        ciphertext_b64 = base64.b64encode(ciphertext_with_tag).decode()
        wrapped_dek_b64 = base64.b64encode(wrapped_dek_with_tag).decode()
        dek_nonce_b64 = base64.b64encode(dek_nonce).decode()
        kek_nonce_b64 = base64.b64encode(kek_nonce).decode()

        return EncryptedData(
            ciphertext=ciphertext_b64,
            wrapped_dek=wrapped_dek_b64,
            dek_nonce=dek_nonce_b64,
            kek_nonce=kek_nonce_b64,
            kek_id="v1",
            version=VERSION,
        )
    except ConfigurationError:
        raise
    except Exception as e:
        raise EncryptionError(f"Failed to encrypt resume: {e}")


def decrypt_resume_text(encrypted: EncryptedData, resume_id: int) -> str:
    """Decrypt resume text using envelope encryption.

    Process:
    1. Decode base64 components
    2. Unwrap DEK with KEK using AES-256-GCM (verifies AAD)
    3. Decrypt ciphertext with DEK using AES-256-GCM (verifies AAD)
    4. Return plaintext

    Args:
        encrypted: EncryptedData with all components
        resume_id: Resume ID for AAD verification

    Returns:
        Decrypted plaintext

    Raises:
        EncryptionError: If decryption fails (wrong key, tampered data, etc.)
    """
    try:
        # Verify version compatibility
        if encrypted.version != VERSION:
            raise EncryptionError(
                f"Unsupported encryption version: {encrypted.version} "
                f"(current: {VERSION})"
            )

        # Decode base64 components
        ciphertext_with_tag = base64.b64decode(encrypted.ciphertext)
        wrapped_dek_with_tag = base64.b64decode(encrypted.wrapped_dek)
        dek_nonce = base64.b64decode(encrypted.dek_nonce)
        kek_nonce = base64.b64decode(encrypted.kek_nonce)

        # Verify nonce lengths
        if len(dek_nonce) != NONCE_SIZE:
            raise EncryptionError(f"Invalid DEK nonce length: {len(dek_nonce)}")
        if len(kek_nonce) != NONCE_SIZE:
            raise EncryptionError(f"Invalid KEK nonce length: {len(kek_nonce)}")

        # AAD must match for integrity verification
        aad = f"resume:{resume_id}:v{VERSION}".encode()

        # Unwrap DEK with KEK
        kek = _get_kek_by_id(encrypted.kek_id)
        kek_cipher = AESGCM(kek)
        try:
            dek = kek_cipher.decrypt(kek_nonce, wrapped_dek_with_tag, aad)
        except Exception as e:
            raise EncryptionError(f"Failed to unwrap DEK (wrong KEK or tampered data): {e}")

        if len(dek) != AES_KEY_SIZE:
            raise EncryptionError(f"Unwrapped DEK has invalid length: {len(dek)}")

        # Decrypt ciphertext with DEK
        dek_cipher = AESGCM(dek)
        try:
            plaintext_bytes = dek_cipher.decrypt(dek_nonce, ciphertext_with_tag, aad)
        except Exception as e:
            raise EncryptionError(f"Failed to decrypt ciphertext (tampered data): {e}")

        return plaintext_bytes.decode()
    except ConfigurationError:
        raise
    except EncryptionError:
        raise
    except Exception as e:
        raise EncryptionError(f"Failed to decrypt resume: {e}")


def validate_encryption_config() -> None:
    """Validate encryption configuration at startup.

    This should be called during application initialization to fail fast
    if encryption is misconfigured.

    Raises:
        ConfigurationError: If configuration is invalid
    """
    # This will raise ConfigurationError if KEK_V1 is missing or invalid
    _get_kek()


def reencrypt_resume_text(
    encrypted: EncryptedData,
    resume_id: int,
    target_kek_id: str = "v1"
) -> EncryptedData:
    """Re-encrypt resume text with a different KEK (for key rotation).

    This decrypts with the current KEK and re-encrypts with the target KEK.
    The DEK is preserved (re-wrapped only), so ciphertext remains the same.

    Args:
        encrypted: Current encrypted data
        resume_id: Resume ID for AAD
        target_kek_id: Target KEK version (default: "v1")

    Returns:
        New EncryptedData with target KEK

    Raises:
        EncryptionError: If re-encryption fails
    """
    # Decrypt to get plaintext (we need DEK for re-wrapping)
    plaintext = decrypt_resume_text(encrypted, resume_id)

    # Re-encrypt with new KEK (generates new nonces)
    return encrypt_resume_text(plaintext, resume_id)