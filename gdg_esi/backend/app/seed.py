"""Idempotently import the supplied synthetic DevFest dataset into the configured DB.

Run with SEED_DEMO_PASSWORD set to a private 12+ character password. The CSVs contain
account metadata only and never contain passwords.
"""
import csv
import os
from datetime import datetime
from pathlib import Path
from sqlalchemy import delete, select
from app.core.database import Base, engine, SessionLocal
from app.core.security import hash_password
from app.models import (Bank, User, Role, Transaction, Event, AuditRecord, PeakLabel, DatasetMissing, EventCategory)

DATA = Path(os.getenv("DATASET_DIR", str(Path(__file__).resolve().parents[2] / "student_pack_devFest"))).resolve()
ROLE_MAP = {"administrateur_central": Role.CENTRAL_ADMIN,
            "administrateur_banque": Role.BANK_ADMIN,
            "utilisateur_banque": Role.BANK_USER}
STATUS_MAP = {"approuvé": "approved", "approuve": "approved", "rejeté": "rejected",
              "rejete": "rejected", "en_attente": "submitted", "confirmé": "confirmed",
              "confirme": "confirmed", "estimé": "estimated", "estime": "estimated", "proposé": "proposed"}
VISIBILITY_MAP = {"publié_immédiatement": "published", "soumis_validation": "submitted",
                  "organisation_uniquement": "organization_only"}


def rows(name, data_dir=DATA):
    with (Path(data_dir) / name).open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def dt(value):
    return datetime.fromisoformat(value) if value else None


def validate_dataset(data_dir=DATA):
    """Scan the transaction source and return reproducible quality counts."""
    total = duplicates = missing = invalid = offset_errors = 0
    first = last = None
    seen = {}
    with (Path(data_dir) / "transactions_hourly_train.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            total += 1
            stamp = dt(row["timestamp_hour"])
            if first is None or stamp < first: first = stamp
            if last is None or stamp > last: last = stamp
            if stamp.utcoffset().total_seconds() != 3600: offset_errors += 1
            key = (row["timestamp_hour"], row["bank_id"], row["channel"], row["tx_type"])
            if key in seen:
                duplicates += 1
                if seen[key] != tuple(row.values()): invalid += 1
                continue
            seen[key] = tuple(row.values())
            if not row["tx_count"]:
                missing += 1; continue
            try:
                count, approved, declined = (int(row[k]) for k in ("tx_count", "approved_count", "declined_count"))
                amount = float(row["amount_dzd"])
                if min(count, approved, declined) < 0 or approved + declined != count or amount < 0: invalid += 1
            except (ValueError, TypeError): invalid += 1
    return {"source_rows": total, "exact_duplicate_rows": duplicates, "missing_measure_rows": missing,
        "invalid_rows": invalid, "timestamp_offset_errors": offset_errors, "unique_series_hours": len(seen),
        "first_timestamp": first.isoformat() if first else None, "last_timestamp": last.isoformat() if last else None,
        "reserved_holdout": "2026-11-01 through 2026-11-30; not present in training CSV"}


def ingest(data_dir=DATA, database_engine=engine, session_factory=SessionLocal, password=None):
    data_dir = Path(data_dir)
    password = password if password is not None else os.getenv("SEED_DEMO_PASSWORD", "")
    if len(password) < 12:
        raise SystemExit("Set SEED_DEMO_PASSWORD to a private value of at least 12 characters.")
    for filename in ("banks.csv", "users.csv", "transactions_hourly_train.csv", "calendar_events.csv",
                     "declared_events.csv", "event_audit_log.csv", "peak_labels_train.csv"):
        if not (data_dir / filename).is_file():
            raise SystemExit(f"Dataset file is missing: {data_dir / filename}")
    Base.metadata.create_all(database_engine)
    password_digest = hash_password(password)
    report = {"duplicate_rows": 0, "missing_measure_rows": 0, "invalid_identity_rows": 0,
              "loaded_transaction_rows": 0}
    with session_factory() as db:
        # Replace only rows imported by this pipeline, preserving user-created records.
        db.execute(delete(DatasetMissing))
        for model in (Transaction, PeakLabel, AuditRecord, Event, User, Bank):
            if model is Transaction:
                db.execute(delete(model).where(model.source == "dataset"))
            elif hasattr(model, "source_id"):
                db.execute(delete(model).where(model.source_id.is_not(None)))
        db.flush()
        bank_ids = {}
        for row in rows("banks.csv", data_dir):
            details = {k: v for k, v in row.items() if k not in ("bank_id", "bank_name")}
            bank = Bank(name=row["bank_name"], code=row["bank_id"], source_id=row["bank_id"], details=details)
            db.add(bank); db.flush(); bank_ids[row["bank_id"]] = bank.id
        user_ids = {}
        for row in rows("users.csv", data_dir):
            user = User(email=row["email"].lower(), password_hash=password_digest, full_name=row["full_name"],
                role=ROLE_MAP[row["role"]], bank_id=bank_ids.get(row["bank_id"]) if row["bank_id"] else None,
                active=True, created_at=dt(row["created_at"]), source_id=row["user_id"])
            db.add(user); db.flush(); user_ids[row["user_id"]] = user.id

        # Exact duplicate export rows are dropped once; incomplete measurements remain
        # absent (and are counted) rather than being misrepresented as zero activity.
        seen = set(); batch = []
        for row in rows("transactions_hourly_train.csv", data_dir):
            key = (row["timestamp_hour"], row["bank_id"], row["channel"], row["tx_type"])
            if key in seen:
                report["duplicate_rows"] += 1; continue
            seen.add(key)
            if not row["tx_count"]:
                report["missing_measure_rows"] += 1
                db.add(DatasetMissing(bank_id=bank_ids[row["bank_id"]], occurred_at=dt(row["timestamp_hour"]),
                    channel=row["channel"], tx_type=row["tx_type"]))
                continue
            try:
                total, approved, declined = (int(row[k]) for k in ("tx_count", "approved_count", "declined_count"))
                amount = float(row["amount_dzd"])
                if min(total, approved, declined) < 0 or approved + declined != total or amount < 0:
                    report["invalid_identity_rows"] += 1; continue
                bid = bank_ids[row["bank_id"]]
            except (ValueError, KeyError):
                report["invalid_identity_rows"] += 1; continue
            batch.append({"bank_id": bid, "occurred_at": dt(row["timestamp_hour"]), "channel": row["channel"],
                "tx_type": row["tx_type"], "volume": total, "source": "dataset", "approved_count": approved,
                "declined_count": declined, "amount_dzd": amount})
            if len(batch) == 5000:
                db.bulk_insert_mappings(Transaction, batch); report["loaded_transaction_rows"] += len(batch); batch = []
        if batch:
            db.bulk_insert_mappings(Transaction, batch); report["loaded_transaction_rows"] += len(batch)

        for row in rows("calendar_events.csv", data_dir):
            db.add(Event(source_id=f"calendar:{row['event_id']}", bank_id=None, title=row["title"],
                description=row["description"], category=row["category"], starts_at=dt(row["start_datetime"]),
                ends_at=dt(row["end_datetime"]), expected_uplift_pct=0, created_by=None,
                status=STATUS_MAP.get(row["validation_status"].lower(), row["validation_status"]), validation_status=row["validation_status"],
                visibility="published", scope=row["scope"], channels=[x.strip() for x in row["channels_concerned"].split(",") if x.strip()],
                impact_level=row["expected_impact"], source=row["source"], confidence=float(row["confidence_level"] or 0)))
        for row in rows("declared_events.csv", data_dir):
            db.add(Event(source_id=f"declared:{row['declared_event_id']}", bank_id=bank_ids[row["bank_id"]],
                title=row["title"], description=row["description"], category=row["event_type"],
                starts_at=dt(row["start_datetime"]), ends_at=dt(row["end_datetime"]), expected_uplift_pct=0,
                created_by=user_ids.get(row["created_by"]), status=STATUS_MAP.get(row["validation_status"].lower(), row["validation_status"]),
                validation_status=row["validation_status"], visibility=VISIBILITY_MAP.get(row["visibility"], row["visibility"]), scope="bank",
                channels=[x.strip() for x in row["channels_concerned"].split(",") if x.strip()],
                impact_level=row["declared_impact"], source="declared", created_at=dt(row["declared_at"]),
                validated_by=row["validated_by"] or None, validated_at=dt(row["validated_at"])))
        for row in rows("event_audit_log.csv", data_dir):
            db.add(AuditRecord(source_id=row["audit_id"], entity_type=row["entity_type"], entity_id=row["entity_id"],
                action=row["action"], actor_user_id=row["actor_user_id"] or None,
                action_timestamp=dt(row["action_timestamp"]), field_changed=row["field_changed"] or None,
                old_value=row["old_value"] or None, new_value=row["new_value"] or None, comment=row["comment"] or None))
        for row in rows("peak_labels_train.csv", data_dir):
            db.add(PeakLabel(source_id=row["label_id"], bank_id=bank_ids.get(row["bank_id"]) if row["bank_id"] else None,
                starts_at=dt(row["start_datetime"]), ends_at=dt(row["end_datetime"]), channel=row["channel"],
                label_type=row["label_type"], linked_event_id=row["linked_event_id"] or None))
        db.flush()
        known_categories = set(db.scalars(select(EventCategory.name)))
        for name in db.scalars(select(Event.category).where(Event.category.is_not(None)).distinct()):
            if name not in known_categories:
                db.add(EventCategory(name=name, label=name, active=True))
        db.commit()
    summary = {**report, "banks": len(bank_ids), "accounts": len(user_ids),
               "note": "Source data is synthetic; passwords are set from SEED_DEMO_PASSWORD."}
    print(summary)
    return summary


if __name__ == "__main__":
    ingest()
