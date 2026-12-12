from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import create_access_token, hash_password, verify_password
from app.deps import current_user, require_admin
from app.models import User, Role, Bank
from app.schemas.api import UserCreate, UserUpdate, PasswordReset, PasswordChange, UserOut, Login, Token
from app.models import AuditRecord, Event
from datetime import datetime, timezone

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post("/register", response_model=UserOut, status_code=201)
def register(body: UserCreate, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    if actor.role != Role.CENTRAL_ADMIN and (body.role == Role.CENTRAL_ADMIN or body.bank_id != actor.bank_id):
        raise HTTPException(403, "Bank administrators can only create users in their bank")
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "Email is already registered")
    if body.role == Role.CENTRAL_ADMIN and body.bank_id is not None:
        raise HTTPException(422, "Central administrators cannot be assigned to a bank")
    if body.bank_id is not None and not db.get(Bank, body.bank_id):
        raise HTTPException(404, "Bank not found")
    user = User(email=body.email.lower(), password_hash=hash_password(body.password), full_name=body.full_name,
                role=body.role, bank_id=body.bank_id)
    db.add(user); db.flush()
    db.add(AuditRecord(entity_type="user", entity_id=str(user.id), action="CREATE", actor_user_id=str(actor.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit(); db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(body: Login, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not user.active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    return Token(access_token=create_access_token(str(user.id), user.token_version), user=user)


@router.post("/logout")
def logout(user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.token_version += 1
    db.commit()
    return {"message": "Logged out on this device."}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.post("/password", status_code=204)
def change_password(body: PasswordChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash): raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    db.add(AuditRecord(entity_type="user", entity_id=str(user.id), action="PASSWORD_CHANGE", actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit()


def _can_manage(actor: User, target: User):
    return actor.role == Role.CENTRAL_ADMIN or (actor.role == Role.BANK_ADMIN and actor.bank_id == target.bank_id)


@router.get("/users", response_model=list[UserOut])
def users(actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    q = select(User)
    if actor.role != Role.CENTRAL_ADMIN:
        q = q.where(User.bank_id == actor.bank_id)
    return db.scalars(q.order_by(User.full_name)).all()


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target or not _can_manage(actor, target): raise HTTPException(404, "User not found")
    values = body.model_dump(exclude_unset=True)
    if actor.role != Role.CENTRAL_ADMIN and (values.get("role") == Role.CENTRAL_ADMIN or values.get("bank_id", target.bank_id) != actor.bank_id):
        raise HTTPException(403, "Bank administrators can only manage their own bank users")
    if values.get("role", target.role) == Role.CENTRAL_ADMIN and values.get("bank_id", target.bank_id) is not None:
        raise HTTPException(422, "Central administrators cannot be assigned to a bank")
    if values.get("bank_id") is not None and not db.get(Bank, values["bank_id"]):
        raise HTTPException(404, "Bank not found")
    if "email" in values:
        email = values["email"].lower()
        if db.scalar(select(User).where(User.email == email, User.id != target.id)):
            raise HTTPException(409, "Email is already registered")
        values["email"] = email
    for key, value in values.items(): setattr(target, key, value)
    db.add(AuditRecord(entity_type="user", entity_id=str(target.id), action="UPDATE", actor_user_id=str(actor.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit(); db.refresh(target)
    return target


@router.post("/users/{user_id}/password", status_code=204)
def reset_password(user_id: int, body: PasswordReset, actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target or not _can_manage(actor, target): raise HTTPException(404, "User not found")
    target.password_hash = hash_password(body.password)
    target.token_version += 1
    db.add(AuditRecord(entity_type="user", entity_id=str(target.id), action="PASSWORD_RESET", actor_user_id=str(actor.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit()


@router.get("/audit")
def audit_log(actor: User = Depends(require_admin), db: Session = Depends(get_db)):
    q = select(AuditRecord)
    if actor.role != Role.CENTRAL_ADMIN:
        # Only audit records for events belonging to this bank may be exposed.
        event_ids = select(Event.id).where(Event.bank_id == actor.bank_id)
        q = q.where(AuditRecord.entity_type == "event", AuditRecord.entity_id.in_(event_ids))
    return [{"id": row.id, "entity_type": row.entity_type, "entity_id": row.entity_id, "action": row.action,
        "actor_user_id": row.actor_user_id, "action_timestamp": row.action_timestamp, "field_changed": row.field_changed,
        "old_value": row.old_value, "new_value": row.new_value, "comment": row.comment}
        for row in db.scalars(q.order_by(AuditRecord.action_timestamp.desc()).limit(1000)).all()]
