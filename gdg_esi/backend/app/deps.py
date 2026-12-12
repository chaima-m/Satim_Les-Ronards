from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import token_subject, token_version
from app.models import User, Role, Event

oauth2 = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def current_user(token: str | None = Depends(oauth2), db: Session = Depends(get_db)) -> User:
    subject = token_subject(token or "")
    user = db.get(User, int(subject)) if subject and subject.isdigit() else None
    if not user or not user.active or token_version(token or "") != user.token_version:
        raise HTTPException(401, "Valid authentication required", headers={"WWW-Authenticate": "Bearer"})
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role not in (Role.CENTRAL_ADMIN, Role.BANK_ADMIN):
        raise HTTPException(403, "Administrator role required")
    return user


def accessible_bank_id(requested: int | None, user: User) -> int:
    if user.role == Role.CENTRAL_ADMIN:
        if requested is None:
            raise HTTPException(422, "bank_id is required for central administrators")
        return requested
    if user.bank_id is None:
        raise HTTPException(403, "No bank is assigned to this account")
    if requested is not None and requested != user.bank_id:
        raise HTTPException(403, "Bank access denied")
    return user.bank_id


def can_view_event(event: Event, user: User) -> bool:
    if user.role == Role.CENTRAL_ADMIN:
        return True
    if event.bank_id == user.bank_id:
        return not (
            user.role == Role.BANK_USER
            and event.status in ("pending", "submitted", "rejected")
            and event.created_by != user.id
        )
    return event.visibility == "published" and event.status in (
        "approved", "confirmed", "estimated", "proposed"
    )
