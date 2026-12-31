"""Password policy for staff and platform accounts (P2-08) and the temporary-password generator.

Rules: at least MIN_PASSWORD_LENGTH characters (12 or more), at most 72 bytes (the bcrypt limit), at least three of four character
classes, no run of one repeated character, not made of the e-mail name, and not one of a short list of very common passwords.
Messages never repeat the password."""
import re
import secrets
import string

MAX_BYTES = 72
_COMMON = frozenset(
    {
        "password1234", "password12345", "123456789012", "qwertyuiop12", "administrator1", "welcome12345", "letmein123456",
        "changeme1234", "medmind12345", "iloveyou1234", "admin1234567", "p@ssw0rd1234", "passw0rd1234",
    }
)


def password_problems(password: str, *, email: str | None = None, min_length: int = 12) -> list[str]:
    problems: list[str] = []
    if not isinstance(password, str) or not password:
        return ["Password is required."]
    if len(password) < min_length:
        problems.append(f"Password must have at least {min_length} characters.")
    if len(password.encode("utf-8")) > MAX_BYTES:
        problems.append("Password is too long (72 bytes at most).")
    classes = sum(
        bool(re.search(pattern, password)) for pattern in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]")
    )
    if classes < 3:
        problems.append("Password must mix at least three of: lower case, upper case, digits, symbols.")
    if re.search(r"(.)\1{3,}", password):
        problems.append("Password must not repeat one character four or more times in a row.")
    if password.lower() in _COMMON:
        problems.append("Password is too common.")
    if email:
        local = email.split("@", 1)[0].strip().lower()
        if len(local) >= 4 and local in password.lower():
            problems.append("Password must not contain the e-mail name.")
    return problems


def generate_temporary_password(length: int = 16) -> str:
    """Random password that satisfies the policy. Shown once to the Platform Admin; never logged, never stored in clear."""
    length = max(length, 14)
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*-_=+"
    for _ in range(100):
        candidate = "".join(secrets.choice(alphabet) for _ in range(length))
        if not password_problems(candidate):
            return candidate
    raise RuntimeError("Could not generate a temporary password.")  # practically unreachable