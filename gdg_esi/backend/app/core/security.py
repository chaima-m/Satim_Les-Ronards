from datetime import datetime, timedelta, timezone
from jose import JWTError, jwt
from pwdlib import PasswordHash

from app.core.config import settings

ALGORITHM = "HS256"
password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def create_access_token(subject: str, token_version: int = 0) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)
    return jwt.encode({"sub": subject, "ver": token_version, "exp": expires}, settings.secret_key, algorithm=ALGORITHM)


def token_subject(token: str) -> str | None:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM]).get("sub")
    except JWTError:
        return None


def token_version(token: str) -> int | None:
    try:
        value = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM]).get("ver", 0)
        return int(value)
    except (JWTError, TypeError, ValueError):
        return None
