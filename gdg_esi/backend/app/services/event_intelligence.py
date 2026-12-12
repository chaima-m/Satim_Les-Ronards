"""Transparent, deterministic event suggestions derived from observed transaction data."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AIEventSuggestion, Event, PeakLabel, Transaction
from app.services.forecasting_service import _series, baseline

ALGIERS = timezone(timedelta(hours=1))


def _algiers(value: datetime) -> datetime:
    return value.replace(tzinfo=ALGIERS) if value.tzinfo is None else value.astimezone(ALGIERS)


def generate_rule_suggestions(db: Session, bank_id: int, horizon_hours: int = 168) -> list[AIEventSuggestion]:
    channels = list(db.scalars(select(Transaction.channel).where(
        Transaction.bank_id == bank_id, Transaction.source == "dataset").distinct().order_by(Transaction.channel)))
    active_events = db.scalars(select(Event).where(Event.bank_id == bank_id,
        Event.status.in_(("approved", "confirmed", "estimated")))).all()
    labels = db.scalars(select(PeakLabel).where((PeakLabel.bank_id == bank_id) | (PeakLabel.bank_id.is_(None)))).all()
    candidates: list[tuple[float, AIEventSuggestion]] = []

    for channel in channels:
        values, _ = _series(db, bank_id, channel)
        if len(values) < 24 * 14:
            continue
        ordered = sorted(values.values())
        threshold = ordered[min(len(ordered) - 1, int(.90 * (len(ordered) - 1)))]
        points = baseline(db, bank_id, horizon_hours, channel)
        for point in points:
            stamp = _algiers(datetime.fromisoformat(point["timestamp"]))
            observed_pattern = [value for historic_at, value in values.items()
                if _algiers(historic_at).weekday() == stamp.weekday()
                and _algiers(historic_at).hour == stamp.hour]
            if len(observed_pattern) < 4 or point["predicted_volume"] <= threshold:
                continue
            ends_at = stamp + timedelta(hours=1)
            if any(_algiers(event.starts_at) <= ends_at and _algiers(event.ends_at) >= stamp for event in active_events):
                continue
            related_labels = [label for label in labels if label.channel == channel
                and _algiers(label.starts_at).weekday() == stamp.weekday()
                and _algiers(label.starts_at).hour == stamp.hour]
            evidence_count = len(observed_pattern)
            support_score = min(.95, evidence_count / (evidence_count + 12))
            severity = "high" if point["predicted_volume"] >= threshold * 1.2 else "medium"
            evidence = (f"transactions_hourly_train.csv; {evidence_count} complete matching weekday/hour observations; "
                f"90th percentile threshold {threshold:,} transactions/hour")
            explanation = (f"Rule-based signal: the weekly seasonal-naive forecast is {point['predicted_volume']:,} "
                f"transactions/hour, above the historical 90th percentile ({threshold:,}) for {channel}. "
                f"The matching pattern has {evidence_count} complete observations and {len(related_labels)} "
                f"historical peak labels. Evidence support {support_score:.0%} is a sample-coverage score, not a probability. "
                "This is a transaction-activity watch, not a verified real-world event.")
            fingerprint = sha256(f"{bank_id}|{channel}|{stamp.isoformat()}".encode()).hexdigest()
            existing = db.scalar(select(AIEventSuggestion.id).where(AIEventSuggestion.fingerprint == fingerprint))
            if existing:
                continue
            suggestion = AIEventSuggestion(bank_id=bank_id,
                suggested_title=f"Elevated {channel} transaction window",
                category="transaction_peak_watch", suggested_description=explanation,
                starts_at=stamp, ends_at=ends_at, channels=[channel], estimated_impact=severity,
                expected_uplift_pct=0, confidence=support_score, explanation=explanation,
                evidence_source=evidence, status="suggested", fingerprint=fingerprint)
            candidates.append((float(point["predicted_volume"] / max(1, threshold)), suggestion))

    candidates.sort(key=lambda item: item[0], reverse=True)
    generated = [suggestion for _, suggestion in candidates[:12]]
    db.add_all(generated)
    if generated:
        db.flush()
    return generated
