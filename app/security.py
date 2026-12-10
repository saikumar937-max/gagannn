"""Security helpers for management tokens, CSRF, staff passcode, and prompt hardening."""

import hashlib
import hmac
import re
import secrets


def generate_management_token(pepper: str) -> tuple[str, str]:
    """Generate an unguessable report management token and its keyed SHA-256 hash."""
    raw_token = secrets.token_urlsafe(24)
    token_hash = hash_management_token(raw_token, pepper)
    return raw_token, token_hash


def hash_management_token(raw_token: str, pepper: str) -> str:
    """Compute a keyed SHA-256 digest of a management token."""
    return hmac.new(
        pepper.encode("utf-8"),
        raw_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_management_token(raw_token: str | None, expected_hash: str, pepper: str) -> bool:
    """Verify a raw management token against the stored hash in constant time."""
    if not raw_token:
        return False
    candidate_hash = hash_management_token(raw_token.strip(), pepper)
    return hmac.compare_digest(candidate_hash, expected_hash)


def generate_csrf_token() -> str:
    """Generate a random CSRF token for double-submit cookie protection."""
    return secrets.token_urlsafe(24)


def verify_csrf_token(cookie_token: str | None, submitted_token: str | None) -> bool:
    """Verify double-submit CSRF tokens in constant time."""
    if not cookie_token or not submitted_token:
        return False
    return hmac.compare_digest(cookie_token.strip(), submitted_token.strip())


def verify_staff_passcode(submitted: str | None, configured: str) -> bool:
    """Verify Security Desk staff passcode in constant time."""
    if not submitted or not configured:
        return False
    return hmac.compare_digest(submitted.strip(), configured.strip())


def generate_pickup_code() -> str:
    """Generate a short human-readable one-time pickup verification code."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    chars = [secrets.choice(alphabet) for _ in range(6)]
    return f"{''.join(chars[:3])}-{''.join(chars[3:])}"


def sanitize_prompt_text(text: str) -> str:
    """Sanitize untrusted user text before embedding it inside structured Gemini data blocks."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    cleaned = cleaned.replace("```", "'''")
    return " ".join(cleaned.split())
