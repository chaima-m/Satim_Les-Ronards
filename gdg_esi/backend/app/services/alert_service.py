from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Alert, AlertRule, AuditRecord, Bank
from app.services.forecasting_service import forecast
from app.services.notification_service import notify_forecast_alert

logger = logging.getLogger(__name__)


def generate_forecast_alerts(
    db: Session,
    bank_id: int,
    horizon_hours: int | None = None,
    actor_id: str | None = None,
) -> list[dict]:
    bank = db.get(Bank, bank_id)
    if bank is None:
        raise ValueError("Bank not found.")
    rule = db.scalar(
        select(AlertRule)
        .where(AlertRule.bank_id == bank_id, AlertRule.active.is_(True))
        .order_by(AlertRule.id.desc())
    )
    if rule is None:
        rule = db.scalar(
            select(AlertRule)
            .where(AlertRule.bank_id.is_(None), AlertRule.active.is_(True))
            .order_by(AlertRule.id.desc())
        )
    effective_horizon = horizon_hours or (rule.horizon_hours if rule else 24)
    points, model_info = forecast(
        db, bank_id, effective_horizon, include_all_channels=True
    )

    capacity = (bank.details or {}).get("capacity_tx_per_hour")
    try:
        capacity = (
            float(capacity)
            if capacity not in (None, "")
            else model_info.get("capacity_tx_per_hour")
        )
    except (TypeError, ValueError):
        logger.warning("Ignoring invalid transaction capacity for bank_id=%s.", bank_id)
        capacity = model_info.get("capacity_tx_per_hour")

    existing = db.scalars(
        select(Alert)
        .where(Alert.bank_id == bank_id, Alert.kind == "expected_volume_peak")
        .order_by(Alert.created_at.desc())
    ).all()
    existing_by_hour_channel = {}
    for alert in existing:
        metrics = alert.metrics if isinstance(alert.metrics, dict) else {}
        key = (metrics.get("forecast_hour"), metrics.get("channel", "all"))
        existing_by_hour_channel.setdefault(key, alert)

    generated = []
    for point in points:
        expected = float(point["predicted_volume"])
        baseline = float(point["baseline_volume"])
        usual = point.get("usual_volume")
        comparison = float(usual) if usual is not None else baseline
        deviation = 100 * (expected - comparison) / max(1.0, comparison)
        upper_bound = float(point["upper_bound"])
        channel = str(point.get("channel") or "all")
        is_bank_total = channel.lower() == "all"
        capacity_risk = is_bank_total and capacity is not None and upper_bound > capacity
        model_flag = bool(point.get("alert", False))
        model_level = point.get("alert_level")
        model_should_notify = bool(point.get("alert_should_notify", model_flag))
        model_watch = model_level == "Watch"
        percent_triggered = deviation >= (rule.threshold_pct if rule else 25)
        absolute_limit = rule.absolute_volume_threshold if rule else None
        absolute_triggered = is_bank_total and absolute_limit is not None and expected >= absolute_limit
        if not (capacity_risk or model_flag or model_watch or percent_triggered or absolute_triggered):
            continue

        should_notify = (
            capacity_risk
            or model_should_notify
            or (
                rule is not None
                and (percent_triggered or absolute_triggered)
            )
        )
        stamp = point["timestamp"]
        severity = (
            "high" if capacity_risk
            else "high" if model_level == "Warning"
            else rule.severity if (rule and (percent_triggered or absolute_triggered))
            else "low" if model_watch
            else "high" if float(point.get("alert_probability") or 0) >= 0.75
            else "medium"
        )
        action = (
            "Compare the forecast range with configured capacity and confirm operational readiness."
            if capacity_risk
            else "Review the estimated peak, uncertainty interval, and any approved events."
        )
        if capacity_risk:
            explanation = (
                f"The forecast estimate is {expected:,.0f} transactions and its upper uncertainty bound "
                f"is {upper_bound:,.0f}, above the configured hourly capacity of {capacity:,.0f}. "
                "This indicates estimated capacity risk, not confirmed overload."
            )
        else:
            explanation = (
                f"The forecast estimate is {deviation:.1f}% above the comparison volume "
                f"({comparison:,.0f} transactions). Model alert probability: "
                f"{float(point.get('alert_probability') or 0):.1%}."
            )

        metrics = {
            "forecast_hour": stamp,
            "forecast_origin": model_info.get("forecast_origin"),
            "forecast_horizon_hours": effective_horizon,
            "channel": channel,
            "expected_volume": expected,
            "baseline_volume": baseline,
            "usual_volume": usual,
            "lower_bound": point.get("lower_bound"),
            "upper_bound": upper_bound,
            "deviation_pct": round(deviation, 2),
            "alert_probability": point.get("alert_probability"),
            "model_alert_level": model_level,
            "alert_model_horizon": point.get("alert_model_horizon"),
            "model_notification_due": model_should_notify,
            "threshold_volume": point.get("threshold_volume"),
            "capacity_tx_per_hour": capacity,
            "capacity_risk_estimate": capacity_risk,
            "event_effect_pct": point.get("event_uplift_pct"),
            "model": point.get("model", model_info["selected_model"]),
            "is_estimate": True,
            "suggested_action": action,
        }
        key = (stamp, channel)
        previous = existing_by_hour_channel.get(key)
        if previous:
            previous_metrics = previous.metrics or {}
            same_result = all(
                previous_metrics.get(field) == metrics.get(field)
                for field in (
                    "expected_volume",
                    "baseline_volume",
                    "alert_probability",
                    "upper_bound",
                    "capacity_risk_estimate",
                    "model_alert_level",
                    "alert_model_horizon",
                    "model_notification_due",
                    "threshold_volume",
                )
            )
            if same_result:
                continue
            if previous.status == "open":
                previous.severity = severity
                previous.explanation = f"{explanation} Suggested verification: {action}"
                previous.metrics = metrics
                alert = previous
                db.add(AuditRecord(
                    entity_type="alert",
                    entity_id=str(alert.id),
                    action="FORECAST_REFRESH",
                    actor_user_id=actor_id or "system",
                    action_timestamp=datetime.now(timezone.utc),
                ))
            else:
                previous = None
        else:
            previous = None
        if previous is None:
            alert = Alert(
                bank_id=bank_id,
                kind="expected_volume_peak",
                severity=severity,
                title="Forecast risk estimate",
                explanation=f"{explanation} Suggested verification: {action}",
                metrics=metrics,
                status="open",
            )
            db.add(alert)
            db.flush()
            db.add(AuditRecord(
                entity_type="alert",
                entity_id=str(alert.id),
                action="CREATE",
                actor_user_id=actor_id or "system",
                action_timestamp=datetime.now(timezone.utc),
            ))
        if should_notify:
            notify_forecast_alert(db, alert)
        generated.append(alert)

    db.commit()
    return [
        {
            "id": alert.id,
            "bank_id": alert.bank_id,
            "kind": alert.kind,
            "severity": alert.severity,
            "title": alert.title,
            "explanation": alert.explanation,
            "metrics": alert.metrics,
            "status": alert.status,
        }
        for alert in generated
    ]
