from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Bank, DatasetMissing, Event, Forecast, Transaction
from app.services.deployed_forecast import (
    UnsupportedDeployedModelSelection,
    generate_forecast,
)

ALGIERS = timezone(timedelta(hours=1))


def _algiers(value: datetime) -> datetime:
    return value.replace(tzinfo=ALGIERS) if value.tzinfo is None else value.astimezone(ALGIERS)


def _target_start(last: datetime) -> datetime:
    current_hour = datetime.now(ALGIERS).replace(minute=0, second=0, microsecond=0)
    return max(last.astimezone(ALGIERS), current_hour)


def _series(
    db: Session,
    bank_id: int,
    channel: str | None = None,
    tx_type: str | None = None,
) -> tuple[dict[datetime, int], datetime]:
    """Aggregate imported observations by hour; missing values stay missing."""
    query = select(Transaction.occurred_at, func.sum(Transaction.volume)).where(
        Transaction.bank_id == bank_id,
        Transaction.source == "dataset",
    )
    if channel:
        query = query.where(Transaction.channel == channel)
    if tx_type:
        query = query.where(Transaction.tx_type == tx_type)
    rows = db.execute(
        query.group_by(Transaction.occurred_at).order_by(Transaction.occurred_at)
    ).all()
    values = {_algiers(stamp): int(volume or 0) for stamp, volume in rows}

    missing_query = select(DatasetMissing.occurred_at).where(DatasetMissing.bank_id == bank_id)
    if channel:
        missing_query = missing_query.where(DatasetMissing.channel == channel)
    if tx_type:
        missing_query = missing_query.where(DatasetMissing.tx_type == tx_type)
    incomplete = {_algiers(stamp) for stamp in db.scalars(missing_query)}
    values = {stamp: volume for stamp, volume in values.items() if stamp not in incomplete}
    if not values:
        return {}, datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return values, max(values)


def baseline(
    db: Session,
    bank_id: int,
    hours: int = 24,
    channel: str | None = None,
    tx_type: str | None = None,
) -> list[dict]:
    """Weekly seasonal-naive estimate from observed history, with residual bands."""
    values, last = _series(db, bank_id, channel, tx_type)
    if not values:
        return []
    residuals = []
    for stamp, observed in values.items():
        previous = values.get(stamp - timedelta(days=7))
        if previous is not None:
            residuals.append(abs(observed - previous))
    residuals.sort()
    error_band = residuals[min(len(residuals) - 1, int(.9 * len(residuals)))] if residuals else 0
    output = []
    work = dict(values)
    target_start = _target_start(last)
    for i in range(1, hours + 1):
        stamp = target_start + timedelta(hours=i)
        reference = stamp - timedelta(days=7)
        value = work.get(reference)
        source = "weekly_seasonal_naive"
        if value is None:
            candidates = [
                volume for observed_at, volume in work.items()
                if observed_at.astimezone(ALGIERS).hour == stamp.hour
                and observed_at.astimezone(ALGIERS).weekday() == stamp.weekday()
            ]
            if not candidates:
                candidates = [
                    volume for observed_at, volume in work.items()
                    if observed_at.astimezone(ALGIERS).hour == stamp.hour
                ]
            value = round(sum(candidates[-4:]) / max(1, len(candidates[-4:]))) if candidates else 0
            source = "hour_of_day_mean_fallback"
        work[stamp] = int(value)
        output.append({
            "timestamp": stamp.isoformat(),
            "baseline_volume": int(value),
            "predicted_volume": int(value),
            "lower_bound": max(0, round(value - error_band)),
            "upper_bound": round(value + error_band),
            "event_uplift_pct": 0,
            "model": source,
            "is_demo": False,
        })
    return output


def _adjust_for_events(
    db: Session,
    bank_id: int,
    points: list[dict],
    channel: str | None = None,
) -> tuple[list[dict], list[dict]]:
    adjusted = []
    events = db.scalars(
        select(Event).where(
            (Event.bank_id == bank_id)
            | ((Event.bank_id.is_(None)) & (Event.visibility == "published")),
            Event.status.in_(("approved", "confirmed", "estimated")),
        )
    ).all()
    if not points:
        return adjusted, []

    start = _algiers(datetime.fromisoformat(points[0]["timestamp"]))
    end = _algiers(datetime.fromisoformat(points[-1]["timestamp"]))
    considered = [
        event for event in events
        if _algiers(event.starts_at) <= end
        and _algiers(event.ends_at) >= start
        and (not channel or not event.channels or channel in event.channels)
    ]
    for point in points:
        row = dict(point)
        stamp = _algiers(datetime.fromisoformat(row["timestamp"]))
        uplift = sum(
            event.expected_uplift_pct
            for event in considered
            if _algiers(event.starts_at) <= stamp <= _algiers(event.ends_at)
        )
        base = float(row["baseline_volume"])
        row.update({
            "predicted_volume": max(0, round(base * (1 + uplift / 100))),
            "lower_bound": max(0, round(float(row["lower_bound"]) * (1 + uplift / 100))),
            "upper_bound": max(0, round(float(row["upper_bound"]) * (1 + uplift / 100))),
            "event_uplift_pct": uplift,
        })
        adjusted.append(row)
    event_summaries = [
        {
            "id": event.id,
            "title": event.title,
            "category": event.category,
            "status": event.status,
            "starts_at": event.starts_at,
            "ends_at": event.ends_at,
            "impact_level": event.impact_level,
            "visibility": event.visibility,
        }
        for event in considered
    ]
    return adjusted, event_summaries


def forecast(
    db: Session,
    bank_id: int,
    hours: int = 24,
    channel: str | None = None,
    tx_type: str | None = None,
    exclude_event_id: int | None = None,
    include_all_channels: bool = False,
) -> tuple[list[dict], dict]:
    """Run deploy_final against refreshed database observations and persist its snapshot."""
    if not 1 <= hours <= 720:
        raise HTTPException(422, "Forecast horizon must be between 1 and 720 hours.")
    if tx_type:
        points, events_considered = _adjust_for_events(
            db, bank_id, baseline(db, bank_id, hours, channel, tx_type), channel
        )
        info = {
            "selected_model": "weekly-seasonal-naive",
            "validation": None,
            "training_performed": False,
            "events_considered": events_considered,
            "note": (
                "The deployed model does not provide transaction-type forecasts; "
                "this request uses the database-backed weekly baseline."
            ),
        }
    else:
        bank = db.get(Bank, bank_id)
        if bank is None:
            raise HTTPException(404, "Bank not found.")
        try:
            points, info = generate_forecast(
                db,
                bank,
                hours,
                channel,
                exclude_event_id=exclude_event_id,
                include_all_channels=include_all_channels,
            )
        except UnsupportedDeployedModelSelection as exc:
            points, events_considered = _adjust_for_events(
                db, bank_id, baseline(db, bank_id, hours, channel), channel
            )
            info = {
                "selected_model": "weekly-seasonal-naive",
                "validation": None,
                "training_performed": False,
                "events_considered": events_considered,
                "note": f"{exc} Serving the database-backed weekly baseline where history is available.",
            }
        except RuntimeError as exc:
            raise HTTPException(503, "The deployed forecasting model is temporarily unavailable.") from exc

    if points and exclude_event_id is None:
        origin = info.get("forecast_origin") or (
            datetime.fromisoformat(points[0]["timestamp"]) - timedelta(hours=1)
        ).isoformat()
        _persist_forecasts(
            db,
            bank_id,
            points,
            hours,
            channel,
            tx_type,
            info["selected_model"],
            datetime.fromisoformat(origin),
        )
    return [dict(point) for point in points], dict(info)


def _persist_forecasts(
    db: Session,
    bank_id: int,
    points: list[dict],
    hours: int,
    channel: str | None,
    tx_type: str | None,
    model_name: str,
    forecast_origin: datetime,
) -> None:
    if not points:
        return
    stamps = [datetime.fromisoformat(point["timestamp"]) for point in points]
    existing = db.scalars(
        select(Forecast).where(
            Forecast.bank_id == bank_id,
            Forecast.forecast_origin == forecast_origin,
            Forecast.horizon_hours == hours,
            Forecast.tx_type == (tx_type or "all"),
            Forecast.forecast_at.in_(stamps),
        )
    ).all()
    by_time = {
        (row.channel, _algiers(row.forecast_at).isoformat()): row
        for row in existing
    }
    for point in points:
        stamp = datetime.fromisoformat(point["timestamp"])
        point_channel = point.get("channel") or channel or "all"
        if point_channel == "ALL":
            point_channel = "all"
        record = by_time.get((point_channel, _algiers(stamp).isoformat()))
        if record is None:
            record = Forecast(
                bank_id=bank_id,
                forecast_at=stamp,
                forecast_origin=forecast_origin,
                channel=point_channel,
                tx_type=tx_type or "all",
                horizon_hours=hours,
                predicted_volume=point["predicted_volume"],
                lower_bound=point["lower_bound"],
                upper_bound=point["upper_bound"],
                baseline_volume=point.get("baseline_volume"),
                threshold_volume=point.get("threshold_volume"),
                alert_probability=point.get("alert_probability"),
                is_alert=bool(point.get("alert", False)),
                model_name=model_name,
                is_demo=False,
            )
            db.add(record)
        else:
            record.horizon_hours = hours
            record.predicted_volume = point["predicted_volume"]
            record.lower_bound = point["lower_bound"]
            record.upper_bound = point["upper_bound"]
            record.baseline_volume = point.get("baseline_volume")
            record.threshold_volume = point.get("threshold_volume")
            record.alert_probability = point.get("alert_probability")
            record.is_alert = bool(point.get("alert", False))
            record.model_name = model_name
            record.is_demo = False
    db.commit()
