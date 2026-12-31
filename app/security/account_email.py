"""Login e-mail rules: one normal form, and generated institutional addresses for staff (firstname.lastname.number@domain).

A generated address is only a sign-in name. Nothing is sent to the institutional domain until the operator has confirmed that the
domain belongs to them and has a mail service (MAIL_INSTITUTIONAL_DOMAIN_CONFIRMED)."""
import re
import secrets
import unicodedata

EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$")


def normalize(email: str) -> str:
    return (email or "").strip().lower()


def is_valid(email: str) -> bool:
    return len(email) <= 254 and bool(EMAIL.match(email))


def _latin(word: str) -> str:
    plain = unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z]", "", plain.lower())[:30]


def name_parts(full_name_en: str | None) -> tuple[str, str] | None:
    """(first, last) in plain Latin letters, or None when the name cannot give both."""
    words = [w for w in (_latin(word) for word in (full_name_en or "").split()) if w]
    return (words[0], words[-1]) if len(words) >= 2 else None


def generate(first: str, last: str, domain: str, is_taken) -> str:
    for _ in range(50):
        candidate = f"{first}.{last}.{secrets.randbelow(9000) + 1000}@{domain.strip().lower()}"
        if not is_taken(candidate):
            return candidate
    raise RuntimeError("Could not generate a free e-mail address.")
