from __future__ import annotations

import copy
import importlib.util
import logging
import os
import sys
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Bank, DatasetMissing, Event, Transaction

logger = logging.getLogger(__name__)
ALGIERS = ZoneInfo("Africa/Algiers")
ELIGIBLE_EVENT_STATUSES = ("approved", "confirmed", "estimated")
IMPACT_LEVELS = {"low": "faible", "medium": "moyen", "high": "eleve"}


class UnsupportedDeployedModelSelection(ValueError):
    pass


def _deployment_dir() -> Path:
    configured = os.getenv("DEPLOY_FINAL_DIR")
    if configured:
        return Path(configured)
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "deploy_final"
        if candidate.is_dir():
            return candidate
    return Path("/models/deploy_final")


@lru_cache(maxsize=1)
def _load_deployed_model():
    root = _deployment_dir()
    source = root / "forecaster.py"
    artifacts = root / "volume_model"
    if not source.is_file() or not (artifacts / "meta.json").is_file():
        raise RuntimeError("The deploy_final forecasting source or model artifacts are missing.")

    try:
        spec = importlib.util.spec_from_file_location("satim_deploy_final_forecaster", source)
        if spec is None or spec.loader is None:
            raise ImportError("Could not load the deployed forecasting module.")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        model = module.Forecaster.load(artifacts)
    except Exception as exc:
        logger.exception("Could not load deploy_final forecasting artifacts.")
        raise RuntimeError("The deployed forecasting model could not be loaded.") from exc
    return module, model


def _event_rows(
    db: Session,
    bank: Bank,
    module,
    exclude_event_id: int | None = None,
) -> tuple[pd.DataFrame, list[Event]]:
    query = select(Event).where(
        Event.status.in_(ELIGIBLE_EVENT_STATUSES),
        (Event.bank_id == bank.id)
        | ((Event.bank_id.is_(None)) & (Event.visibility == "published")),
    )
    if exclude_event_id is not None:
        query = query.where(Event.id != exclude_event_id)
    events = db.scalars(query.order_by(Event.starts_at)).all()
    rows = []
    for event in events:
        impact = IMPACT_LEVELS.get((event.impact_level or "").lower(), "moyen")
        rows.append(module.make_event(
            event.id,
            event.title,
            event.category,
            event.starts_at,
            event.ends_at,
            channels=",".join(event.channels or []),
            impact=impact,
            bank_id=bank.code if event.bank_id is not None else None,
            source="dec" if event.bank_id is not None else "cal",
            scope=event.scope or "",
            confidence=event.confidence if event.confidence is not None else 1.0,
            known=event.validated_at or event.created_at,
            private=event.visibility == "organization_only",
        ))
    return pd.DataFrame(rows, columns=module.EVENT_COLS), events


def _refresh_bank_history(db: Session, module, template, bank: Bank):
    model = copy.copy(template)
    data = copy.copy(template.data)
    base = template.data
    bank_code = bank.code
    if bank_code not in data.banks:
        raise UnsupportedDeployedModelSelection(
            "The deployed model does not contain this bank's series."
        )

    rows = db.execute(
        select(
            Transaction.occurred_at,
            Transaction.channel,
            func.sum(Transaction.volume),
        )
        .where(Transaction.bank_id == bank.id, Transaction.source == "dataset")
        .group_by(Transaction.occurred_at, Transaction.channel)
        .order_by(Transaction.occurred_at)
    ).all()
    if not rows:
        raise UnsupportedDeployedModelSelection(
            "No historical transaction data is available for this bank."
        )

    latest = max(module.local_time(row.occurred_at) for row in rows)
    current_hour = pd.Timestamp(datetime.now(ALGIERS).replace(minute=0, second=0, microsecond=0).replace(tzinfo=None))
    origin = max(latest, current_hour)
    origin_index = data.hour(origin)
    new_length = max(base.NT, origin_index + 1)

    series = data.series
    bank_rows = [
        index for index, row in enumerate(series.itertuples(index=False))
        if row.bank_id == bank_code
    ]
    row_by_channel = {
        module.norm(str(series.iloc[index].channel)): index
        for index in bank_rows
    }
    if not row_by_channel:
        raise UnsupportedDeployedModelSelection(
            "The deployed model has no channel series for this bank."
        )

    values = module.np.full((base.Y.shape[0], new_length), module.np.nan, dtype=base.Y.dtype)
    mask = module.np.zeros((base.mask.shape[0], new_length), dtype=bool)
    values[:, :base.NT] = base.Y
    mask[:, :base.NT] = base.mask
    for index in bank_rows:
        values[index, :] = module.np.nan
    total_row = data.NS + data.banks.index(bank_code)
    values[total_row, :] = module.np.nan

    for stamp, channel, volume in rows:
        row_index = row_by_channel.get(module.norm(str(channel)))
        if row_index is None:
            continue
        hour_index = data.hour(module.local_time(stamp))
        if 0 <= hour_index < new_length:
            values[row_index, hour_index] = float(volume or 0)

    missing_rows = db.execute(
        select(DatasetMissing.occurred_at, DatasetMissing.channel)
        .where(DatasetMissing.bank_id == bank.id)
    ).all()
    for stamp, channel in missing_rows:
        row_index = row_by_channel.get(module.norm(str(channel)))
        if row_index is not None:
            hour_index = data.hour(module.local_time(stamp))
            if 0 <= hour_index < new_length:
                values[row_index, hour_index] = module.np.nan

    for hour_index in range(new_length):
        active_rows = [index for index in bank_rows if data.launch[index] <= hour_index]
        if active_rows:
            observed = values[active_rows, hour_index]
            if module.np.isfinite(observed).all():
                values[total_row, hour_index] = observed.sum()

    data.Y = values
    data.mask = mask
    data.NT = new_length
    data.capacity = dict(data.capacity)
    capacity = (bank.details or {}).get("capacity_tx_per_hour")
    try:
        data.capacity[bank_code] = float(capacity) if capacity not in (None, "") else None
    except (TypeError, ValueError):
        data.capacity[bank_code] = None
    model.data = data
    return model, origin, max(stamp for stamp, _, _ in rows)


def _float_or_none(value) -> float | None:
    return float(value) if value is not None and pd.notna(value) else None


def generate_forecast(
    db: Session,
    bank: Bank,
    hours: int,
    channel: str | None = None,
    rise_pct: float = 30.0,
    absolute_threshold: int | None = None,
    exclude_event_id: int | None = None,
) -> tuple[list[dict], dict]:
    if not 1 <= hours <= 720:
        raise ValueError("The deployed model supports forecast horizons from 1 through 720 hours.")
    if not bank.code:
        raise UnsupportedDeployedModelSelection("This bank has no model code.")

    module, template = _load_deployed_model()
    model, origin, data_cutoff = _refresh_bank_history(db, module, template, bank)
    supported_channels = {
        module.norm(str(row.channel)) for row in model.data.series.itertuples(index=False)
        if row.bank_id == bank.code
    }
    if channel and module.norm(channel) not in supported_channels:
        raise UnsupportedDeployedModelSelection(
            "The deployed model does not contain this payment-channel series."
        )

    events, event_records = _event_rows(db, bank, module, exclude_event_id)
    absolute = {bank.code: absolute_threshold} if absolute_threshold is not None else None
    predictions = model.predict(
        events,
        bank.code,
        horizon=hours,
        origin=origin,
        rise_pct=rise_pct,
        absolute=absolute,
        include_private=True,
    )
    no_event_predictions = (
        model.predict(
            pd.DataFrame(columns=module.EVENT_COLS),
            bank.code,
            horizon=hours,
            origin=origin,
            rise_pct=rise_pct,
            absolute=absolute,
            include_private=True,
        )
        if not events.empty
        else predictions
    )
    no_event_by_key = {
        (module.norm(row.channel), int(row.h)): row
        for row in no_event_predictions.itertuples(index=False)
    }
    output = []
    for row in predictions.itertuples(index=False):
        if channel and module.norm(row.channel) != module.norm(channel):
            continue
        if not channel and module.norm(row.channel) != "all":
            continue
        no_event = no_event_by_key[(module.norm(row.channel), int(row.h))]
        predicted = float(row.forecast)
        baseline = float(no_event.forecast)
        event_delta_pct = 100 * (predicted - baseline) / max(abs(baseline), 1.0)
        timestamp = row.target_time
        if hasattr(timestamp, "to_pydatetime"):
            timestamp = timestamp.to_pydatetime()
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=ALGIERS)
        else:
            timestamp = timestamp.astimezone(ALGIERS)
        output.append({
            "timestamp": timestamp.isoformat(),
            "baseline_volume": round(baseline),
            "predicted_volume": round(predicted),
            "lower_bound": round(float(row.lower)),
            "upper_bound": round(float(row.upper)),
            "usual_volume": _float_or_none(row.usual),
            "threshold_volume": _float_or_none(row.threshold),
            "alert_probability": round(float(row.probability), 4),
            "alert": bool(row.alert),
            "event_uplift_pct": round(event_delta_pct, 2),
            "model": "deploy_final_catboost",
            "channel": "all" if module.norm(row.channel) == "all" else row.channel,
            "is_demo": False,
        })

    horizon_start = origin.replace(tzinfo=ALGIERS)
    horizon_end = horizon_start + timedelta(hours=hours)
    eligible_events = [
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
        for event in event_records
        if event.starts_at <= horizon_end and event.ends_at >= horizon_start
        if not channel or not event.channels
        or module.norm(channel) in {module.norm(item) for item in event.channels}
    ]
    latest_local = module.local_time(data_cutoff).to_pydatetime()
    if latest_local.tzinfo is None:
        latest_local = latest_local.replace(tzinfo=ALGIERS)
    else:
        latest_local = latest_local.astimezone(ALGIERS)
    artifact_cutoff = (
        (template.data.T0 + timedelta(hours=template.data.NT - 1))
        .replace(tzinfo=ALGIERS)
        .isoformat()
    )
    model_info = {
        "selected_model": "deploy_final CatBoost",
        "training_performed": False,
        "validation": None,
        "validation_note": "No evaluation report was included with deploy_final.",
        "forecast_origin": origin.replace(tzinfo=ALGIERS).isoformat(),
        "data_cutoff": latest_local.isoformat(),
        "artifact_data_cutoff": artifact_cutoff,
        "supported_horizons": [1, 24, 168, 720],
        "events_considered": eligible_events,
        "note": (
            f"Forecasts use fixed deploy_final parameters with artifact data through {artifact_cutoff}; "
            f"transaction inputs are refreshed through {latest_local.isoformat()}. These are estimates, "
            "and actual outcomes may differ."
        ),
        "event_impact_note": (
            "Event deltas compare model estimates with and without eligible event features; "
            "they are not causal effects or guaranteed outcomes."
        ),
    }
    return output, model_info
