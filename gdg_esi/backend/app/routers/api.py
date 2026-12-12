from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from collections import defaultdict
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func, delete, update
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.deps import current_user, require_admin, accessible_bank_id, can_view_event
from app.models import (User, Role, Bank, Event, AIEventSuggestion, Transaction, Alert,
    AuditRecord, PeakLabel, DatasetMissing, AlertRule, EventCategory, SystemSetting, Anomaly,
    Scenario, ModelEvaluation, Notification)
from app.schemas.api import (EventCreate, EventOut, EventDecision, AIEventSuggestionOut, ScenarioInput,
    BankCreate, AlertRuleInput, EventCategoryInput, SystemSettingInput, AssistantChatInput)
from app.services.forecasting_service import forecast
from app.services.alert_service import generate_forecast_alerts
from app.services.event_intelligence import generate_rule_suggestions
from app.services.assistant import chat as assistant_chat, conversation_history
from app.services.notification_service import notify_event_review, notify_event_status

router = APIRouter()
ALGIERS = ZoneInfo("Africa/Algiers")
PAST_EVENT_MESSAGE = "You cannot create an event in the past. Please select the current date or a future date."
CALENDAR_EVENT_STATUSES = ("approved", "confirmed", "estimated", "proposed")
REVIEW_EVENT_STATUSES = ("pending", "submitted")


def _create_review_notifications(db: Session, event: Event) -> None:
    reviewers = db.scalars(select(User).where(
        User.bank_id == event.bank_id,
        User.role == Role.BANK_ADMIN,
        User.active.is_(True),
    )).all()
    if not reviewers:
        raise HTTPException(409, "No active bank administrator is configured to review this event.")
    notify_event_review(db, event, reviewers)


def _event_payload(event: Event, user: User) -> dict:
    payload = EventOut.model_validate(event).model_dump(mode="json")
    if user.role != Role.CENTRAL_ADMIN and event.bank_id != user.bank_id:
        payload.update({
            "created_by": None,
            "creator_name": None,
            "validated_by": None,
            "validated_by_user_id": None,
            "validator_name": None,
            "validation_comment": None,
            "source_reference": None,
        })
    return payload


def _store_model_catalog() -> list[dict]:
    return [
        {
            "model": "deploy_final CatBoost (peak-aware)",
            "horizon_hours": hours,
            "evaluation_available": False,
            "note": "The selected peak-aware artifact bundle does not include machine-readable evaluation metrics.",
        }
        for hours in (1, 24, 168, 720)
    ]


def _as_algiers(value: datetime) -> datetime:
    return value.astimezone(ALGIERS) if value.tzinfo else value.replace(tzinfo=ALGIERS)


def _validate_event_dates(body: EventCreate, existing: Event | None = None) -> None:
    now = datetime.now(ALGIERS)
    start, end = _as_algiers(body.starts_at), _as_algiers(body.ends_at)
    if end <= start:
        raise HTTPException(422, "Event end date and time must be later than its start date and time.")
    if existing is None:
        if start < now:
            raise HTTPException(422, PAST_EVENT_MESSAGE)
        return

    existing_start, existing_end = _as_algiers(existing.starts_at), _as_algiers(existing.ends_at)
    if existing.source != "dataset" and start < now:
        raise HTTPException(422, PAST_EVENT_MESSAGE)
    # Historical imported events remain visible and their dates remain immutable,
    # while authorized users can still correct other metadata.
    if existing_end < now and (start != existing_start or end != existing_end):
        raise HTTPException(422, "Historical event dates cannot be changed.")
    if start != existing_start and start < now:
        raise HTTPException(422, PAST_EVENT_MESSAGE)


def _event_details(db: Session, event: Event, user: User) -> dict:
    result = _event_payload(event, user)
    if user.role != Role.CENTRAL_ADMIN and event.bank_id != user.bank_id:
        return result
    creator = db.get(User, event.created_by) if event.created_by else None
    validator = db.get(User, event.validated_by_user_id) if event.validated_by_user_id else None
    bank = db.get(Bank, event.bank_id) if event.bank_id else None
    result.update({"creator_name": creator.full_name if creator else None,
        "validator_name": validator.full_name if validator else None,
        "bank_name": bank.name if bank else None})
    return result


@router.get("/banks")
def banks(db: Session = Depends(get_db), user: User = Depends(current_user)):
    q = select(Bank)
    if user.role != Role.CENTRAL_ADMIN:
        q = q.where(Bank.id == user.bank_id)
    return [{"id": b.id, "name": b.name, "code": b.code, **(b.details or {})} for b in db.scalars(q).all()]


@router.get("/banks/{bank_id}")
def bank_detail(bank_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bid = accessible_bank_id(bank_id, user)
    bank = db.get(Bank, bid)
    if not bank: raise HTTPException(404, "Bank not found")
    return {"id": bank.id, "name": bank.name, "code": bank.code, **(bank.details or {})}


@router.post("/banks", status_code=201)
def create_bank(body: BankCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != Role.CENTRAL_ADMIN: raise HTTPException(403, "Central administrator role required")
    if db.scalar(select(Bank).where((Bank.code == body.code) | (Bank.name == body.name))): raise HTTPException(409, "Bank name or code already exists")
    bank = Bank(name=body.name, code=body.code, details=body.details); db.add(bank); db.flush()
    db.add(AuditRecord(entity_type="bank", entity_id=str(bank.id), action="CREATE", actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit(); db.refresh(bank)
    return {"id": bank.id, "name": bank.name, "code": bank.code, **bank.details}


@router.patch("/banks/{bank_id}")
def update_bank(bank_id: int, body: BankCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != Role.CENTRAL_ADMIN: raise HTTPException(403, "Central administrator role required")
    bank = db.get(Bank, bank_id)
    if not bank: raise HTTPException(404, "Bank not found")
    duplicate = db.scalar(select(Bank.id).where(Bank.id != bank_id, (Bank.code == body.code) | (Bank.name == body.name)))
    if duplicate: raise HTTPException(409, "Bank name or code already exists")
    bank.name, bank.code, bank.details = body.name, body.code, body.details
    db.add(AuditRecord(entity_type="bank", entity_id=str(bank.id), action="UPDATE", actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit(); db.refresh(bank)
    return {"id": bank.id, "name": bank.name, "code": bank.code, **bank.details}


@router.delete("/banks/{bank_id}", status_code=204)
def delete_bank(bank_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != Role.CENTRAL_ADMIN: raise HTTPException(403, "Central administrator role required")
    bank = db.get(Bank, bank_id)
    if not bank: raise HTTPException(404, "Bank not found")
    db.add(AuditRecord(entity_type="bank", entity_id=str(bank.id), action="DELETE", actor_user_id=str(user.id),
        action_timestamp=datetime.now(timezone.utc), comment=f"Deleted bank {bank.code}"))
    bank_user_ids = select(User.id).where(User.bank_id == bank_id)
    bank_event_ids = select(Event.id).where(Event.bank_id == bank_id)
    db.execute(delete(Notification).where(
        (Notification.user_id.in_(bank_user_ids)) | (Notification.bank_id == bank_id)
        | (Notification.event_id.in_(bank_event_ids))))
    # Remove bank-owned records with restrictive user references before deleting accounts.
    db.execute(delete(Event).where(Event.bank_id == bank_id))
    db.execute(delete(Scenario).where(Scenario.bank_id == bank_id))
    db.execute(delete(AIEventSuggestion).where(AIEventSuggestion.bank_id == bank_id))
    db.execute(update(AIEventSuggestion).where(AIEventSuggestion.reviewed_by.in_(bank_user_ids)).values(reviewed_by=None))
    db.execute(delete(AlertRule).where(AlertRule.bank_id == bank_id))
    db.execute(delete(ModelEvaluation).where(ModelEvaluation.bank_id == bank_id))
    db.execute(update(SystemSetting).where(SystemSetting.updated_by.in_(select(User.id).where(User.bank_id == bank_id))).values(updated_by=None))
    db.execute(delete(User).where(User.bank_id == bank_id))
    db.flush(); db.delete(bank); db.commit()


@router.get("/transactions")
def transactions(bank_id: int | None = None, channel: str | None = None, tx_type: str | None = None,
                 start: datetime | None = None, end: datetime | None = None, limit: int = Query(500, ge=1, le=5000),
                 db: Session = Depends(get_db), user: User = Depends(current_user)):
    bid = accessible_bank_id(bank_id, user)
    q = select(Transaction).where(Transaction.bank_id == bid, Transaction.source == "dataset")
    if channel: q = q.where(Transaction.channel == channel)
    if tx_type: q = q.where(Transaction.tx_type == tx_type)
    if start: q = q.where(Transaction.occurred_at >= start)
    if end: q = q.where(Transaction.occurred_at <= end)
    rows = db.scalars(q.order_by(Transaction.occurred_at.desc()).limit(limit)).all()
    return [{"timestamp": r.occurred_at, "bank_id": bid, "channel": r.channel, "tx_type": r.tx_type,
        "tx_count": r.volume, "approved_count": r.approved_count, "declined_count": r.declined_count,
        "amount_dzd": r.amount_dzd} for r in rows]


@router.get("/data-quality")
def data_quality(bank_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bank_ids = list(db.scalars(select(Bank.id))) if user.role == Role.CENTRAL_ADMIN and bank_id is None else [accessible_bank_id(bank_id, user)]
    row_count = db.scalar(select(func.count(Transaction.id)).where(Transaction.bank_id.in_(bank_ids), Transaction.source == "dataset"))
    missing_count = db.scalar(select(func.count(DatasetMissing.id)).where(DatasetMissing.bank_id.in_(bank_ids)))
    label_count = db.scalar(select(func.count(PeakLabel.id)).where((PeakLabel.bank_id.in_(bank_ids)) | (PeakLabel.bank_id.is_(None))))
    start, end = db.execute(select(func.min(Transaction.occurred_at), func.max(Transaction.occurred_at)).where(
        Transaction.bank_id.in_(bank_ids), Transaction.source == "dataset")).one()
    return {"source": "provided synthetic and anonymized dataset", "loaded_measure_rows": row_count,
        "missing_measure_rows": missing_count, "peak_labels": label_count,
        "first_observation": start, "last_observation": end,
        "training_boundary": "2026-10-31 23:00 Africa/Algiers",
        "holdout": "November 2026 is excluded from training and is not present in transactions_hourly_train.csv"}


@router.get("/event-categories")
def event_categories(db: Session = Depends(get_db), user: User = Depends(current_user)):
    categories = db.scalars(select(EventCategory).order_by(EventCategory.label)).all()
    managed = {row.name: {"id": row.id, "name": row.name, "label": row.label, "active": row.active}
               for row in categories if row.active or user.role == Role.CENTRAL_ADMIN}
    known_names = {row.name for row in categories}
    for name in db.scalars(select(Event.category).distinct().order_by(Event.category)).all():
        if name not in known_names:
            managed[name] = {"id": None, "name": name, "label": name.replace("_", " ").title(), "active": True}
    return list(managed.values())


@router.post("/event-categories", status_code=201)
def create_event_category(body: EventCategoryInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != Role.CENTRAL_ADMIN:
        raise HTTPException(403, "Central administrator role required")
    if db.scalar(select(EventCategory).where(EventCategory.name == body.name)):
        raise HTTPException(409, "Event category already exists")
    category = EventCategory(**body.model_dump())
    db.add(category)
    db.add(AuditRecord(entity_type="event_category", entity_id=body.name, action="CREATE",
        actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit(); db.refresh(category)
    return {"name": category.name, "label": category.label, "active": category.active}


@router.patch("/event-categories/{name:path}")
def update_event_category(name: str, body: EventCategoryInput,
                          db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != Role.CENTRAL_ADMIN:
        raise HTTPException(403, "Central administrator role required")
    category = db.scalar(select(EventCategory).where(EventCategory.name == name))
    if not category:
        raise HTTPException(404, "Event category not found")
    if body.name != name and db.scalar(select(EventCategory).where(EventCategory.name == body.name)):
        raise HTTPException(409, "Event category already exists")
    old = category.name
    category.name, category.label, category.active = body.name, body.label, body.active
    db.add(AuditRecord(entity_type="event_category", entity_id=body.name, action="UPDATE",
        actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc), old_value=old, new_value=body.name))
    db.commit(); db.refresh(category)
    return {"name": category.name, "label": category.label, "active": category.active}


@router.get("/system-settings")
def system_settings(db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != Role.CENTRAL_ADMIN:
        raise HTTPException(403, "Central administrator role required")
    return {row.key: row.value for row in db.scalars(select(SystemSetting).order_by(SystemSetting.key)).all()}


@router.put("/system-settings/{key}")
def update_system_setting(key: str, body: SystemSettingInput,
                          db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != Role.CENTRAL_ADMIN:
        raise HTTPException(403, "Central administrator role required")
    row = db.get(SystemSetting, key)
    action = "UPDATE" if row else "CREATE"
    if row:
        row.value, row.updated_by, row.updated_at = body.value, user.id, datetime.now(timezone.utc)
    else:
        row = SystemSetting(key=key, value=body.value, updated_by=user.id)
        db.add(row)
    db.add(AuditRecord(entity_type="system_setting", entity_id=key, action=action,
        actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit()
    return {"key": key, "value": row.value}


@router.get("/model-metrics")
def model_metric_report(_: User = Depends(current_user)):
    return {"source": "No evaluation report was supplied with deploy_final",
            "metrics": _store_model_catalog()}


@router.get("/event-intelligence/suggestions", response_model=list[AIEventSuggestionOut])
def list_event_suggestions(bank_id: int | None = None, status: str | None = None,
        db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role == Role.CENTRAL_ADMIN:
        q = select(AIEventSuggestion)
        if bank_id is not None:
            q = q.where(AIEventSuggestion.bank_id == bank_id)
    else:
        bid = accessible_bank_id(bank_id, user)
        q = select(AIEventSuggestion).where(AIEventSuggestion.bank_id == bid)
    if status:
        q = q.where(AIEventSuggestion.status == status)
    return db.scalars(q.order_by(AIEventSuggestion.generated_at.desc())).all()


@router.post("/event-intelligence/generate", response_model=list[AIEventSuggestionOut])
def generate_event_suggestions(bank_id: int | None = None, horizon_hours: int = Query(168, ge=1, le=720),
        db: Session = Depends(get_db), user: User = Depends(current_user)):
    bid = accessible_bank_id(bank_id, user)
    suggestions = generate_rule_suggestions(db, bid, horizon_hours)
    for suggestion in suggestions:
        db.add(AuditRecord(entity_type="ai_event_suggestion", entity_id=str(suggestion.id), action="GENERATE",
            actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc), comment=suggestion.evidence_source))
    db.commit()
    return suggestions


def _authorized_suggestion(suggestion_id: int, db: Session, user: User) -> AIEventSuggestion:
    suggestion = db.get(AIEventSuggestion, suggestion_id)
    if not suggestion:
        raise HTTPException(404, "Event suggestion not found")
    if user.role != Role.CENTRAL_ADMIN and suggestion.bank_id != accessible_bank_id(None, user):
        raise HTTPException(404, "Event suggestion not found")
    return suggestion


@router.post("/event-intelligence/suggestions/{suggestion_id}/accept", response_model=AIEventSuggestionOut)
def accept_event_suggestion(suggestion_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    suggestion = _authorized_suggestion(suggestion_id, db, user)
    if suggestion.status != "suggested":
        raise HTTPException(409, "Only new suggestions can be accepted")
    suggestion.status, suggestion.reviewed_by = "accepted", user.id
    db.add(AuditRecord(entity_type="ai_event_suggestion", entity_id=str(suggestion.id), action="ACCEPT",
        actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit(); db.refresh(suggestion)
    return suggestion


@router.post("/event-intelligence/suggestions/{suggestion_id}/dismiss", response_model=AIEventSuggestionOut)
def dismiss_event_suggestion(suggestion_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    suggestion = _authorized_suggestion(suggestion_id, db, user)
    if suggestion.status not in ("suggested", "accepted"):
        raise HTTPException(409, "This suggestion can no longer be dismissed")
    suggestion.status, suggestion.reviewed_by = "dismissed", user.id
    db.add(AuditRecord(entity_type="ai_event_suggestion", entity_id=str(suggestion.id), action="DISMISS",
        actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit(); db.refresh(suggestion)
    return suggestion


@router.post("/event-intelligence/suggestions/{suggestion_id}/convert", response_model=EventOut, status_code=201)
def convert_event_suggestion(suggestion_id: int, body: EventCreate | None = None,
        db: Session = Depends(get_db), user: User = Depends(current_user)):
    suggestion = _authorized_suggestion(suggestion_id, db, user)
    if suggestion.status != "accepted":
        raise HTTPException(409, "Accept this suggestion before submitting it as an event")
    if user.role == Role.CENTRAL_ADMIN:
        raise HTTPException(403, "A bank user must submit the reviewed suggestion for central approval")
    bid = accessible_bank_id(suggestion.bank_id, user)
    event_body = body or EventCreate(bank_id=bid, title=suggestion.suggested_title,
        description=suggestion.suggested_description, category=suggestion.category,
        starts_at=suggestion.starts_at, ends_at=suggestion.ends_at, channels=suggestion.channels,
        impact_level=suggestion.estimated_impact, expected_uplift_pct=suggestion.expected_uplift_pct,
        visibility="submitted", scope="bank", source_reference=suggestion.evidence_source)
    if event_body.bank_id not in (None, bid):
        raise HTTPException(403, "An event suggestion cannot be submitted to another bank")
    _validate_event_dates(event_body)
    event = Event(bank_id=bid, title=event_body.title, description=event_body.description,
        category=event_body.category, starts_at=event_body.starts_at, ends_at=event_body.ends_at,
        expected_uplift_pct=event_body.expected_uplift_pct, status="pending", created_by=user.id,
        visibility="submitted", scope=event_body.scope, channels=event_body.channels,
        impact_level=event_body.impact_level, validation_status="pending", confidence=event_body.confidence,
        source="ai_rule_suggestion", source_reference=event_body.source_reference or suggestion.evidence_source)
    db.add(event); db.flush()
    suggestion.status, suggestion.reviewed_by, suggestion.related_event_id = "converted", user.id, event.id
    now = datetime.now(timezone.utc)
    db.add_all([
        AuditRecord(entity_type="event", entity_id=str(event.id), action="CREATE", actor_user_id=str(user.id),
            action_timestamp=now, comment="Submitted from rule-based event intelligence suggestion"),
        AuditRecord(entity_type="ai_event_suggestion", entity_id=str(suggestion.id), action="CONVERT",
            actor_user_id=str(user.id), action_timestamp=now, new_value=str(event.id)),
    ])
    db.commit(); db.refresh(event)
    return event


@router.get("/dashboard")
def dashboard(
    bank_id: int | None = None,
    include_forecast: bool = True,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    if user.role == Role.CENTRAL_ADMIN and bank_id is None:
        bank_ids = list(db.scalars(select(Bank.id)))
    else:
        bank_ids = [accessible_bank_id(bank_id, user)]
    tx_count = db.scalar(select(func.coalesce(func.sum(Transaction.volume), 0)).where(Transaction.bank_id.in_(bank_ids), Transaction.source == "dataset"))
    open_alerts = db.scalar(select(func.count(Alert.id)).where(Alert.bank_id.in_(bank_ids), Alert.status == "open"))
    training_cutoff = db.scalar(select(func.max(Transaction.occurred_at)).where(Transaction.bank_id.in_(bank_ids), Transaction.source == "dataset"))
    forecast_results = [forecast(db, bid, 24) for bid in bank_ids] if include_forecast else []
    forecasts = [result[0] for result in forecast_results]
    forecast_info = forecast_results[0][1] if forecast_results else {}
    forecast_data = []
    for hour in range(max((len(x) for x in forecasts), default=0)):
        points = [series[hour] for series in forecasts if len(series) > hour]
        forecast_data.append({**points[0], "predicted_volume": sum(x["predicted_volume"] for x in points),
            "baseline_volume": sum(x["baseline_volume"] for x in points),
            "lower_bound": sum(x["lower_bound"] for x in points), "upper_bound": sum(x["upper_bound"] for x in points)})
    channel_rows = db.execute(select(Transaction.channel, func.sum(Transaction.volume)).where(
        Transaction.bank_id.in_(bank_ids), Transaction.source == "dataset").group_by(Transaction.channel)).all()
    channel_total = sum(int(total or 0) for _, total in channel_rows)
    channel_mix = [{"name": name, "transactions": int(total or 0),
                    "share_pct": round(100 * int(total or 0) / channel_total, 1) if channel_total else 0}
                   for name, total in channel_rows]
    upcoming = db.scalars(select(Event).where(Event.starts_at >= datetime.now(timezone.utc),
        Event.status.in_(CALENDAR_EVENT_STATUSES),
        ((Event.bank_id.in_(bank_ids)) | ((Event.bank_id.is_(None)) & (Event.visibility == "published"))))
        .order_by(Event.starts_at).limit(5)).all()
    origin = (datetime.fromisoformat(forecast_data[0]["timestamp"]) - timedelta(hours=1)).isoformat() if forecast_data else None
    data_notice = (
        f"Forecasts are estimates generated from transaction history through {training_cutoff}."
        if forecast_data
        else "Forecast generation was skipped for this dashboard request."
        if not include_forecast
        else "No forecast data is available for this selection."
    )
    return {"bank_id": bank_ids[0] if len(bank_ids) == 1 else None, "transaction_volume": tx_count,
            "open_alerts": open_alerts, "forecast": forecast_data, "forecast_is_demo": False,
            "forecast_origin": origin,
            "training_data_cutoff": training_cutoff,
            "forecast_model": forecast_info.get("selected_model"),
            "forecast_artifact_cutoff": forecast_info.get("artifact_data_cutoff"),
            "forecast_input_cutoff": training_cutoff,
            "channel_mix": channel_mix,
            "upcoming_events": [{"id": e.id, "title": e.title, "starts_at": e.starts_at, "ends_at": e.ends_at,
                "status": e.status, "category": e.category, "impact_level": e.impact_level} for e in upcoming],
            "data_notice": data_notice}


@router.get("/forecasts")
def forecasts(bank_id: int | None = None, channel: str | None = None, tx_type: str | None = None,
              horizon_hours: int = Query(24, ge=1, le=720),
              db: Session = Depends(get_db), user: User = Depends(current_user)):
    bid = accessible_bank_id(bank_id, user)
    data, model_info = forecast(db, bid, horizon_hours, channel, tx_type)
    origin = (datetime.fromisoformat(data[0]["timestamp"]) - timedelta(hours=1)).isoformat() if data else None
    training_cutoff = db.scalar(select(func.max(Transaction.occurred_at)).where(Transaction.bank_id == bid, Transaction.source == "dataset"))
    return {"bank_id": bid, "channel": channel, "tx_type": tx_type, "horizon_hours": horizon_hours, **model_info,
            "forecast_origin": origin,
            "training_data_cutoff": model_info.get("artifact_data_cutoff"),
            "input_data_cutoff": training_cutoff,
            "data": data, "is_demo": False}


@router.get("/forecasts/history")
def history(bank_id: int | None = None, channel: str | None = None, tx_type: str | None = None,
            limit: int = Query(500, ge=1, le=5000),
            db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role == Role.CENTRAL_ADMIN and bank_id is None:
        bank_ids = list(db.scalars(select(Bank.id)))
    else:
        bank_ids = [accessible_bank_id(bank_id, user)]
    query = select(Transaction.occurred_at, func.sum(Transaction.volume).label("volume")).where(
        Transaction.bank_id.in_(bank_ids), Transaction.source == "dataset")
    incomplete = select(DatasetMissing.id).where(
        DatasetMissing.bank_id.in_(bank_ids), DatasetMissing.occurred_at == Transaction.occurred_at)
    if channel:
        query = query.where(Transaction.channel == channel); incomplete = incomplete.where(DatasetMissing.channel == channel)
    if tx_type:
        query = query.where(Transaction.tx_type == tx_type); incomplete = incomplete.where(DatasetMissing.tx_type == tx_type)
    query = query.where(~incomplete.correlate(Transaction).exists())
    rows = db.execute(query.group_by(Transaction.occurred_at).order_by(Transaction.occurred_at.desc()).limit(limit)).all()
    return [{"timestamp": r.occurred_at, "volume": r.volume} for r in rows]


@router.get("/forecasts/evaluation")
def evaluation(bank_id: int | None = None, channel: str | None = None, tx_type: str | None = None,
               horizon_hours: int = Query(24, ge=1, le=720),
               db: Session = Depends(get_db), user: User = Depends(current_user)):
    bid = accessible_bank_id(bank_id, user)
    catalog = _store_model_catalog()
    model_info = catalog[0]
    selected_model = "weekly-seasonal-naive" if tx_type else model_info["model"]
    note = (
        "The deployed model does not provide transaction-type forecasts; evaluation metrics are unavailable for the database-backed weekly baseline."
        if tx_type
        else model_info["note"]
    )
    return {
        "is_demo": False,
        "available": False,
        "bank_id": bid,
        "channel": channel,
        "tx_type": tx_type,
        "horizon_hours": horizon_hours,
        "selected_model": selected_model,
        "validation": None,
        "validation_note": note,
        "note": note,
        "training_performed": False,
        "supported_horizons": [item["horizon_hours"] for item in catalog],
    }


@router.get("/events", response_model=list[EventOut])
def events(bank_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role == Role.CENTRAL_ADMIN:
        q = select(Event)
        if bank_id is not None: q = q.where((Event.bank_id == bank_id) | (Event.bank_id.is_(None)))
    else:
        bid = accessible_bank_id(bank_id, user)
        published_status = Event.status.in_(CALENDAR_EVENT_STATUSES)
        published_events = Event.visibility == "published"
        own_bank_events = Event.bank_id == bid
        if user.role == Role.BANK_USER:
            own_bank_events = own_bank_events & (
                published_status | (Event.created_by == user.id)
            )
        shared_events = (Event.bank_id.is_(None) | (Event.bank_id != bid)) & published_events & published_status
        q = select(Event).where(own_bank_events | shared_events)
    return [_event_payload(event, user) for event in db.scalars(q.order_by(Event.starts_at)).all()]


@router.get("/events/submissions")
def event_submissions(status: str | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    q = select(Event).where(Event.source != "dataset")
    if user.role == Role.CENTRAL_ADMIN:
        pass
    else:
        bid = accessible_bank_id(None, user)
        q = q.where(Event.bank_id == bid)
        if user.role == Role.BANK_USER:
            q = q.where(Event.created_by == user.id)
    if status:
        q = q.where(Event.status == status)
    return db.scalars(q.order_by(Event.created_at.desc())).all()


@router.get("/events/pending")
def pending_events(db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role == Role.BANK_USER:
        raise HTTPException(403, "Only administrators can review pending event submissions")
    q = select(Event, User.full_name, Bank.name).outerjoin(User, Event.created_by == User.id).outerjoin(Bank, Event.bank_id == Bank.id).where(
        Event.status.in_(("pending", "submitted")), Event.source != "dataset")
    if user.role == Role.BANK_ADMIN:
        q = q.where(Event.bank_id == user.bank_id)
    rows = db.execute(q
        .order_by(Event.created_at)).all()
    return [{**EventOut.model_validate(event).model_dump(mode="json"), "creator_name": creator, "bank_name": bank}
        for event, creator, bank in rows]


@router.get("/notifications")
def notifications(unread_only: bool = False, limit: int = Query(50, ge=1, le=200),
                  db: Session = Depends(get_db), user: User = Depends(current_user)):
    query = select(Notification, Event.title, Event.status).outerjoin(Event, Event.id == Notification.event_id).where(
        Notification.user_id == user.id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    rows = db.execute(query.order_by(Notification.created_at.desc()).limit(limit)).all()
    return [{"id": notice.id, "event_id": notice.event_id, "category": notice.category,
        "title": notice.title, "message": notice.message,
        "event_title": title or notice.title, "event_status": status, "created_at": notice.created_at,
        "resource_type": notice.resource_type, "resource_id": notice.resource_id,
        "read_at": notice.read_at} for notice, title, status in rows]


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(notification_id: int, db: Session = Depends(get_db),
                           user: User = Depends(current_user)):
    notification = db.scalar(select(Notification).where(
        Notification.id == notification_id,
        Notification.user_id == user.id,
    ))
    if notification is None:
        raise HTTPException(404, "Notification not found.")
    if notification.read_at is None:
        notification.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(notification)
    return {"id": notification.id, "read_at": notification.read_at}


@router.get("/calendar/events")
def official_calendar_events(bank_id: int | None = None, category: str | None = None,
        channel: str | None = None, start: datetime | None = None, end: datetime | None = None,
        db: Session = Depends(get_db), user: User = Depends(current_user)):
    official = Event.status.in_(CALENDAR_EVENT_STATUSES)
    if user.role == Role.CENTRAL_ADMIN:
        q = select(Event).where(official)
        if bank_id is not None:
            q = q.where((Event.bank_id == bank_id) | (Event.bank_id.is_(None)))
    else:
        bid = accessible_bank_id(bank_id, user)
        own_bank = Event.bank_id == bid
        published_from_other_scope = (Event.bank_id.is_(None) | (Event.bank_id != bid)) & (Event.visibility == "published")
        q = select(Event).where(official, own_bank | published_from_other_scope)
    if category:
        q = q.where(Event.category == category)
    if start:
        q = q.where(Event.ends_at >= start)
    if end:
        q = q.where(Event.starts_at <= end)
    result = db.scalars(q.order_by(Event.starts_at)).all()
    return [_event_payload(event, user) for event in result if not channel or channel in (event.channels or [])]


@router.post("/events", response_model=EventOut, status_code=201)
def create_event(body: EventCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role == Role.CENTRAL_ADMIN and body.bank_id is None:
        bid = None
    else:
        bid = accessible_bank_id(body.bank_id, user)
    if bid is not None and not db.get(Bank, bid): raise HTTPException(404, "Bank not found")
    _validate_event_dates(body)
    overlap = db.scalar(select(Event).where(Event.bank_id == bid, Event.starts_at < body.ends_at, Event.ends_at > body.starts_at))
    visibility = "organization_only" if body.visibility == "organization_only" else "published"
    if user.role == Role.CENTRAL_ADMIN and bid is None:
        visibility, status = "published", "approved"
    elif user.role == Role.BANK_ADMIN:
        status = "approved"
    else:
        status = "pending"
    event = Event(bank_id=bid, title=body.title, description=body.description, category=body.category,
                  starts_at=body.starts_at, ends_at=body.ends_at, expected_uplift_pct=body.expected_uplift_pct,
                  status=status, created_by=user.id, visibility=visibility, scope=body.scope,
                  channels=body.channels, impact_level=body.impact_level, validation_status=status,
                  confidence=body.confidence, source_reference=body.source_reference)
    db.add(event); db.flush()
    db.add(AuditRecord(entity_type="event", entity_id=str(event.id), action="CREATE", actor_user_id=str(user.id),
        action_timestamp=datetime.now(timezone.utc), comment=f"visibility={event.visibility}; source_reference={event.source_reference or ''}"))
    if user.role == Role.BANK_USER:
        _create_review_notifications(db, event)
    db.commit(); db.refresh(event)
    event.__dict__["overlap_detected"] = bool(overlap)
    return event


@router.patch("/events/{event_id}", response_model=EventOut)
def update_event(event_id: int, body: EventCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    event = db.get(Event, event_id)
    if not event or (user.role != Role.CENTRAL_ADMIN and event.bank_id != accessible_bank_id(event.bank_id, user)):
        raise HTTPException(404, "Event not found")
    if user.role == Role.BANK_USER and event.created_by != user.id:
        raise HTTPException(403, "Users can only edit their own event submissions")
    if user.role == Role.BANK_ADMIN and event.bank_id != user.bank_id:
        raise HTTPException(404, "Event not found")
    _validate_event_dates(body, event)
    historical_metadata_edit = (event.source == "dataset" and _as_algiers(event.ends_at) < datetime.now(ALGIERS)
        and _as_algiers(body.starts_at) == _as_algiers(event.starts_at)
        and _as_algiers(body.ends_at) == _as_algiers(event.ends_at)
        and user.role == Role.CENTRAL_ADMIN)
    if event.source != "dataset" and event.status not in ("pending", "submitted") and user.role != Role.BANK_ADMIN and user.role != Role.CENTRAL_ADMIN:
        raise HTTPException(409, "Only pending event submissions can be edited")
    if event.source == "dataset" and event.status == "approved" and not historical_metadata_edit:
        raise HTTPException(409, "Approved historical event dates and approved future events cannot be edited")
    changed_fields = []
    fields = ("title", "description", "category", "starts_at", "ends_at", "expected_uplift_pct",
              "visibility", "scope", "channels", "impact_level", "confidence", "source_reference")
    for field in fields:
        old = getattr(event, field)
        new = ("organization_only" if body.visibility == "organization_only" else "published") if field == "visibility" else getattr(body, field)
        if old != new:
            changed_fields.append((field, old, new))
            setattr(event, field, new)
    if event.source != "dataset" and user.role == Role.BANK_USER:
        event.status = "pending"
        event.validation_status = "pending"
    db.flush()
    for field, old, new in changed_fields:
        db.add(AuditRecord(entity_type="event", entity_id=str(event.id), action="UPDATE", actor_user_id=str(user.id),
            action_timestamp=datetime.now(timezone.utc), field_changed=field, old_value=str(old), new_value=str(new)))
    if event.source != "dataset" and user.role == Role.BANK_USER:
        _create_review_notifications(db, event)
    db.commit(); db.refresh(event)
    return event


@router.delete("/events/{event_id}", status_code=204)
def delete_event(event_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    event = db.get(Event, event_id)
    if not event or (user.role != Role.CENTRAL_ADMIN and event.bank_id != accessible_bank_id(event.bank_id, user)): raise HTTPException(404, "Event not found")
    if event.source != "dataset" and _as_algiers(event.starts_at) < datetime.now(ALGIERS):
        raise HTTPException(422, PAST_EVENT_MESSAGE)
    if event.source == "dataset" or event.status in ("approved", "rejected", "confirmed", "estimated") and user.role not in (Role.BANK_ADMIN, Role.CENTRAL_ADMIN):
        raise HTTPException(409, "Historical events cannot be deleted; only administrators can delete reviewed declarations")
    if user.role == Role.BANK_ADMIN and event.bank_id != user.bank_id: raise HTTPException(404, "Event not found")
    if user.role == Role.BANK_USER and event.created_by != user.id:
        raise HTTPException(403, "Users can only delete their own submissions")
    if event.status not in ("pending", "submitted") and user.role not in (Role.BANK_ADMIN, Role.CENTRAL_ADMIN):
        raise HTTPException(409, "Only pending event submissions can be deleted")
    db.add(AuditRecord(entity_type="event", entity_id=str(event.id), action="DELETE", actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.flush()
    db.delete(event); db.commit()


@router.get("/events/{event_id}", response_model=EventOut)
def event_detail(event_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    event = db.get(Event, event_id)
    if not event or not can_view_event(event, user):
        raise HTTPException(404, "Event not found")
    return _event_details(db, event, user)


@router.get("/events/{event_id}/audit-logs")
@router.get("/events/{event_id}/history")
def event_history(event_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    event = db.get(Event, event_id)
    if not event or not can_view_event(event, user) or (
        user.role != Role.CENTRAL_ADMIN and event.bank_id != user.bank_id
    ):
        raise HTTPException(404, "Event not found")
    ids = [str(event.id)]
    if event.source_id: ids.extend([event.source_id.split(":",1)[-1], event.source_id])
    rows = db.scalars(select(AuditRecord).where(AuditRecord.entity_type.in_(("event", "declared_event", "calendar_event")),
        AuditRecord.entity_id.in_(ids)).order_by(AuditRecord.action_timestamp)).all()
    return [{"action":r.action,"actor_user_id":r.actor_user_id,"actor_name":db.get(User, int(r.actor_user_id)).full_name if r.actor_user_id and r.actor_user_id.isdigit() and db.get(User, int(r.actor_user_id)) else None,"timestamp":r.action_timestamp,"field_changed":r.field_changed,
        "old_value":r.old_value,"new_value":r.new_value,"comment":r.comment} for r in rows]


@router.post("/events/{event_id}/{decision}", response_model=EventOut)
def decide_event(event_id: int, decision: str, body: EventDecision | None = None,
                 db: Session = Depends(get_db), user: User = Depends(require_admin)):
    if decision not in ("approve", "reject"): raise HTTPException(404, "Unknown decision")
    event = db.get(Event, event_id)
    if not event: raise HTTPException(404, "Event not found")
    if user.role not in (Role.CENTRAL_ADMIN, Role.BANK_ADMIN): raise HTTPException(403, "Only administrators can validate submitted events")
    if event.status not in ("pending", "submitted") or event.source == "dataset":
        raise HTTPException(409, "Only pending user submissions can be approved or rejected")
    if event.created_by == user.id:
        raise HTTPException(403, "Users cannot approve or reject their own event submissions")
    if user.role == Role.BANK_ADMIN and event.bank_id != user.bank_id:
        raise HTTPException(404, "Event not found")
    event.status = "approved" if decision == "approve" else "rejected"
    event.validation_status = event.status
    event.validated_by = user.source_id or str(user.id)
    event.validated_by_user_id = user.id
    event.validated_at = datetime.now(timezone.utc)
    event.validation_comment = body.comment.strip() if body and body.comment and body.comment.strip() else None
    db.execute(update(Notification).where(
        Notification.event_id == event.id, Notification.read_at.is_(None)
    ).values(read_at=event.validated_at))
    db.flush()
    notify_event_status(db, event)
    db.add(AuditRecord(entity_type="event", entity_id=str(event.id), action="APPROVE" if decision == "approve" else "REJECT",
        actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc), comment=event.validation_comment))
    db.commit(); db.refresh(event)
    return event


@router.get("/events/{event_id}/impact")
def event_impact(event_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    event = db.get(Event, event_id)
    if not event: raise HTTPException(404, "Event not found")
    if user.role == Role.CENTRAL_ADMIN:
        bid = event.bank_id
        if bid is None: raise HTTPException(422, "Choose a bank to inspect the global event forecast impact")
    else:
        if not can_view_event(event, user):
            raise HTTPException(404, "Event not found")
        bid = accessible_bank_id(None, user)
    data, model_info = forecast(db, bid, 24)
    event_is_eligible = event.status in ("approved", "confirmed", "estimated")
    without_event = (
        forecast(db, bid, 24, exclude_event_id=event.id)[0]
        if event_is_eligible
        else data
    )
    base_by_timestamp = {point["timestamp"]: point for point in without_event}
    base = []
    adjusted = []
    total_effect = 0.0
    total_baseline = 0.0
    for point in data:
        comparison = base_by_timestamp.get(point["timestamp"])
        baseline_volume = float(comparison["predicted_volume"]) if comparison else float(point["predicted_volume"])
        effect = float(point["predicted_volume"]) - baseline_volume
        effect_pct = 100 * effect / max(abs(baseline_volume), 1.0)
        total_effect += effect
        total_baseline += baseline_volume
        base.append({**point, "predicted_volume": baseline_volume, "baseline_volume": baseline_volume})
        adjusted.append({
            **point,
            "baseline_volume": baseline_volume,
            "event_effect_volume": effect,
            "event_effect_pct": round(effect_pct, 2),
        })
    return {"event_id": event.id, "status": event.status, "is_demo": False, **model_info,
            "baseline": base, "event_adjusted": adjusted if event_is_eligible else None,
            "estimated_uplift_pct": round(100 * total_effect / max(abs(total_baseline), 1.0), 2)
            if event_is_eligible else None,
            "impact_note": (
                "This model estimate compares the forecast with and without this approved event while "
                "holding other eligible events constant. It is not a causal effect or guarantee; actual "
                "volumes may differ."
                if event_is_eligible
                else "This event is not approved and is excluded from the shared forecast; its impact estimate is unavailable."
            )}


@router.post("/scenarios")
def simulate(body: ScenarioInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bid = accessible_bank_id(body.bank_id, user)
    base, model_info = forecast(db, bid, body.horizon_hours)
    # Hypothetical uplift is applied in memory only and never saved to the event calendar.
    scenario = [{**point, "predicted_volume": round(point["predicted_volume"] * (1 + body.uplift_pct / 100), 2),
                 "lower_bound": round(point["lower_bound"] * (1 + body.uplift_pct / 100), 2),
                 "upper_bound": round(point["upper_bound"] * (1 + body.uplift_pct / 100), 2)} for point in base]
    return {"name": body.name, "is_demo": False, **model_info, "model": model_info["selected_model"], "baseline": base,
            "scenario": scenario, "delta": [{"timestamp": x["timestamp"], "volume_delta": round(y["predicted_volume"] - x["predicted_volume"], 2)} for x,y in zip(base,scenario)]}


@router.get("/infrastructure")
def infrastructure(bank_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bid = accessible_bank_id(bank_id, user)
    return {"bank_id": bid, "available": False,
            "message": "The supplied dataset contains bank transaction capacity only; it has no live CPU, latency, or error-rate samples."}


@router.get("/alerts")
def alerts(bank_id: int | None = None, status: str | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bank_ids = list(db.scalars(select(Bank.id))) if user.role == Role.CENTRAL_ADMIN and bank_id is None else [accessible_bank_id(bank_id, user)]
    q = select(Alert).where(Alert.bank_id.in_(bank_ids))
    if status: q = q.where(Alert.status == status)
    return [{"id": a.id, "kind": a.kind, "severity": a.severity, "title": a.title, "explanation": a.explanation,
             "metrics": a.metrics, "status": a.status, "created_at": a.created_at} for a in db.scalars(q.order_by(Alert.created_at.desc())).all()]


@router.get("/alert-rules")
def alert_rules(bank_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role == Role.CENTRAL_ADMIN:
        q = select(AlertRule)
        if bank_id is not None: q = q.where((AlertRule.bank_id == bank_id) | (AlertRule.bank_id.is_(None)))
    else:
        bid = accessible_bank_id(bank_id, user)
        q = select(AlertRule).where((AlertRule.bank_id == bid) | (AlertRule.bank_id.is_(None)))
    return [{"id": r.id, "bank_id": r.bank_id, "name": r.name, "threshold_pct": r.threshold_pct,
        "absolute_volume_threshold": r.absolute_volume_threshold, "horizon_hours": r.horizon_hours,
        "severity": r.severity, "active": r.active} for r in db.scalars(q.order_by(AlertRule.bank_id)).all()]


@router.post("/alert-rules", status_code=201)
def create_alert_rule(body: AlertRuleInput, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    if user.role != Role.CENTRAL_ADMIN:
        if body.bank_id not in (None, user.bank_id): raise HTTPException(403, "Cannot configure another bank's alert rules")
        bid = user.bank_id
    else:
        bid = body.bank_id
    if bid is not None and not db.get(Bank, bid): raise HTTPException(404, "Bank not found")
    rule = AlertRule(**{**body.model_dump(exclude={"bank_id"}), "bank_id": bid, "created_by": user.id})
    db.add(rule); db.flush()
    db.add(AuditRecord(entity_type="alert_rule", entity_id=str(rule.id), action="CREATE", actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit(); db.refresh(rule)
    return {"id": rule.id, "bank_id": rule.bank_id, "name": rule.name, "threshold_pct": rule.threshold_pct,
        "absolute_volume_threshold": rule.absolute_volume_threshold, "horizon_hours": rule.horizon_hours,
        "severity": rule.severity, "active": rule.active}


@router.patch("/alert-rules/{rule_id}")
def update_alert_rule(rule_id: int, body: AlertRuleInput, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    rule = db.get(AlertRule, rule_id)
    if not rule or (user.role != Role.CENTRAL_ADMIN and rule.bank_id != user.bank_id): raise HTTPException(404, "Alert rule not found")
    values = body.model_dump(exclude={"bank_id"})
    if user.role == Role.CENTRAL_ADMIN: rule.bank_id = body.bank_id
    elif body.bank_id not in (None, user.bank_id): raise HTTPException(403, "Cannot configure another bank's alert rules")
    for key, value in values.items(): setattr(rule, key, value)
    db.add(AuditRecord(entity_type="alert_rule", entity_id=str(rule.id), action="UPDATE", actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit(); db.refresh(rule)
    return {"id": rule.id, "bank_id": rule.bank_id, "name": rule.name, "threshold_pct": rule.threshold_pct,
        "absolute_volume_threshold": rule.absolute_volume_threshold, "horizon_hours": rule.horizon_hours,
        "severity": rule.severity, "active": rule.active}


@router.post("/alerts/generate")
def generate_alerts(bank_id: int | None = None, horizon_hours: int | None = Query(None, ge=1, le=720),
                    db: Session = Depends(get_db), user: User = Depends(current_user)):
    bid = accessible_bank_id(bank_id, user)
    return generate_forecast_alerts(db, bid, horizon_hours, str(user.id))


@router.post("/alerts/{alert_id}/{action}")
def alert_action(alert_id: int, action: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    alert = db.get(Alert, alert_id)
    if not alert or alert.bank_id != accessible_bank_id(alert.bank_id, user): raise HTTPException(404, "Alert not found")
    if action not in ("acknowledge", "resolve", "dismiss"): raise HTTPException(404, "Unknown action")
    alert.status = {"acknowledge":"acknowledged", "resolve":"resolved", "dismiss":"dismissed"}[action]
    db.execute(update(Notification).where(
        Notification.user_id == user.id,
        Notification.resource_type == "alert",
        Notification.resource_id == str(alert.id),
        Notification.read_at.is_(None),
    ).values(read_at=datetime.now(timezone.utc)))
    db.add(AuditRecord(entity_type="alert", entity_id=str(alert.id), action=action.upper(), actor_user_id=str(user.id), action_timestamp=datetime.now(timezone.utc)))
    db.commit()
    return {"id": alert.id, "status": alert.status}


@router.get("/anomalies")
def anomalies(bank_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bank_ids = list(db.scalars(select(Bank.id))) if user.role == Role.CENTRAL_ADMIN and bank_id is None else [accessible_bank_id(bank_id, user)]
    data = []
    for bid in bank_ids:
        rows = db.execute(select(Transaction.occurred_at, Transaction.channel, func.sum(Transaction.volume).label("volume"))
            .where(Transaction.bank_id == bid, Transaction.source == "dataset")
            .group_by(Transaction.occurred_at, Transaction.channel).order_by(Transaction.occurred_at)).all()
        incomplete = set(db.scalars(select(DatasetMissing.occurred_at).where(DatasetMissing.bank_id == bid)))
        labels = db.scalars(select(PeakLabel).where((PeakLabel.bank_id == bid) | (PeakLabel.bank_id.is_(None)))).all()
        history = defaultdict(list)
        clean_rows = [r for r in rows if r.occurred_at not in incomplete]
        for row in clean_rows:
            stamp = row.occurred_at
            key = (row.channel, stamp.weekday(), stamp.hour)
            previous = history[key][-8:]
            if len(previous) >= 4:
                ordered = sorted(previous); median = ordered[len(ordered)//2]
                deviations = sorted(abs(x-median) for x in previous); mad = deviations[len(deviations)//2]
                delta = float(row.volume or 0) - median
                threshold = max(3 * mad * 1.4826, abs(median) * .30, 1)
                linked = next((label for label in labels if label.channel == row.channel and label.starts_at <= stamp <= label.ends_at), None)
                linked_event = (db.scalar(select(Event).where(Event.source_id == f"calendar:{linked.linked_event_id}"))
                                if linked and linked.linked_event_id else None)
                if abs(delta) > threshold or linked:
                    label_type = linked.label_type if linked else ("unexplained_peak" if delta > 0 else "unexpected_decrease")
                    data.append({"bank_id": bid, "timestamp": stamp, "channel": row.channel, "type": label_type,
                        "severity": "high" if abs(delta) > max(5 * mad * 1.4826, abs(median)*.6, 1) else "medium",
                        "observed_volume": int(row.volume or 0), "expected_volume": round(median),
                        "deviation_pct": round(100*delta/max(1,median), 2),
                        "known_label": linked.label_type if linked else None,
                        "related_event_id": linked_event.id if linked_event else None,
                        "explanation": (f"Supplied historical label: {linked.label_type}." if linked else
                            f"Observed volume deviates from the prior same-weekday/hour median of {median:,.0f}."),
                        "confirmed_fraud": False})
            history[key].append(int(row.volume or 0))
    data.sort(key=lambda x: x["timestamp"], reverse=True)
    visible = data[:500]
    stamps = [row["timestamp"] for row in visible]
    existing = db.scalars(select(Anomaly).where(Anomaly.bank_id.in_(bank_ids), Anomaly.occurred_at.in_(stamps))).all() if stamps else []
    known = {(row.bank_id, _as_algiers(row.occurred_at).isoformat(), row.channel, row.anomaly_type): row for row in existing}
    for item in visible:
        key = (item["bank_id"], _as_algiers(item["timestamp"]).isoformat(), item["channel"], item["type"])
        record = known.get(key)
        metrics = {"observed_volume": item["observed_volume"], "expected_volume": item["expected_volume"],
                   "deviation_pct": item["deviation_pct"], "known_label": item["known_label"],
                   "explanation": item["explanation"]}
        if record is None:
            record = Anomaly(bank_id=item["bank_id"], occurred_at=item["timestamp"], channel=item["channel"],
                anomaly_type=item["type"], severity=item["severity"], metrics=metrics,
                related_event_id=item["related_event_id"], status="active")
            db.add(record)
        else:
            record.severity, record.metrics = item["severity"], metrics
            if record.related_event_id is None:
                record.related_event_id = item["related_event_id"]
        item["status"] = record.status
        item["id"] = record.id
    db.flush()
    for item in visible:
        key = (item["bank_id"], _as_algiers(item["timestamp"]).isoformat(), item["channel"], item["type"])
        item["id"] = known[key].id
    db.commit()
    return {"is_demo": False, "method": "same-weekday/hour rolling median with MAD threshold; labeled periods shown as known context",
            "data": visible}


@router.post("/assistant/chat")
@router.post("/copilot", include_in_schema=False)
def copilot(body: AssistantChatInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
    context = body.context.model_dump(exclude_none=True)
    return assistant_chat(db, user, body.message, body.conversation_id, context, body.source)


@router.get("/assistant/conversations/{conversation_id}")
def assistant_conversation(conversation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return conversation_history(db, user, conversation_id)
