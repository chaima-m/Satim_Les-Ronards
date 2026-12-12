from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import Alert, Event, Notification, Role, User


def notify_once(
    db: Session,
    *,
    user_id: int,
    bank_id: int | None,
    category: str,
    title: str,
    message: str,
    resource_type: str,
    resource_id: str,
    dedupe_key: str,
    event_id: int | None = None,
) -> bool:
    values = {
        "user_id": user_id,
        "bank_id": bank_id,
        "category": category,
        "title": title,
        "message": message,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "dedupe_key": dedupe_key,
        "event_id": event_id,
    }
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        statement = pg_insert(Notification).values(**values).on_conflict_do_nothing(
            index_elements=[Notification.dedupe_key]
        )
        return db.execute(statement).rowcount == 1
    if dialect == "sqlite":
        statement = sqlite_insert(Notification).values(**values).on_conflict_do_nothing(
            index_elements=[Notification.dedupe_key]
        )
        return db.execute(statement).rowcount == 1

    existing = db.scalar(
        select(Notification.id).where(Notification.dedupe_key == dedupe_key)
    )
    if existing is not None:
        return False
    db.add(Notification(**values))
    return True


def notify_event_review(db: Session, event: Event, reviewers: list[User]) -> None:
    changed_at = event.updated_at or event.created_at
    for reviewer in reviewers:
        notify_once(
            db,
            user_id=reviewer.id,
            bank_id=event.bank_id,
            category="event_review",
            title="Event awaiting review",
            message=f"New event submission requires review: {event.title}",
            resource_type="event",
            resource_id=str(event.id),
            event_id=event.id,
            dedupe_key=f"event-review:{event.id}:{reviewer.id}:{changed_at.isoformat()}",
        )


def notify_event_status(db: Session, event: Event) -> None:
    if event.created_by is None:
        return
    user = db.get(User, event.created_by)
    if user is None or not user.active:
        return
    status = event.status
    title = "Event approved" if status == "approved" else "Event rejected"
    message = (
        f'Your event submission "{event.title}" was {status}.'
        if status in ("approved", "rejected")
        else f'Your event submission "{event.title}" changed status to {status}.'
    )
    changed_at = event.validated_at or event.updated_at or event.created_at
    notify_once(
        db,
        user_id=user.id,
        bank_id=event.bank_id,
        category="event_status",
        title=title,
        message=message,
        resource_type="event",
        resource_id=str(event.id),
        event_id=event.id,
        dedupe_key=f"event-status:{event.id}:{user.id}:{status}:{changed_at.isoformat()}",
    )


def notify_forecast_alert(db: Session, alert: Alert) -> None:
    users = db.scalars(
        select(User).where(
            User.bank_id == alert.bank_id,
            User.role.in_((Role.BANK_ADMIN, Role.BANK_USER)),
            User.active.is_(True),
        )
    ).all()
    fingerprint = hashlib.sha256(
        json.dumps(alert.metrics or {}, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    forecast_hour = (alert.metrics or {}).get("forecast_hour", "an upcoming hour")
    for user in users:
        notify_once(
            db,
            user_id=user.id,
            bank_id=alert.bank_id,
            category="forecast_alert",
            title=alert.title,
            message=(
                f"{alert.explanation} Forecast time: {forecast_hour}. "
                "This is a model-generated estimate, not a guaranteed outcome."
            ),
            resource_type="alert",
            resource_id=str(alert.id),
            dedupe_key=f"forecast-alert:{alert.id}:{user.id}:{fingerprint}",
        )
