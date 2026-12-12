import csv
from pathlib import Path
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.seed import DATA, validate_dataset
from app.core.database import Base
from app.models import Bank, User, Transaction, Event, AuditRecord, PeakLabel
from app.seed import ingest


def test_source_dataset_quality_and_reserved_boundary():
    report = validate_dataset(DATA)
    assert report["source_rows"] == 772826
    assert report["exact_duplicate_rows"] == 386
    assert report["missing_measure_rows"] == 2501
    assert report["invalid_rows"] == 0
    assert report["timestamp_offset_errors"] == 0
    assert report["first_timestamp"].startswith("2025-01-01T00:00:00+01:00")
    assert report["last_timestamp"].startswith("2026-10-31T23:00:00+01:00")
    assert "not present in training CSV" in report["reserved_holdout"]


def test_ingestion_is_repeatable_and_imports_all_dataset_families(tmp_path):
    headers = {
        "banks.csv": ["bank_id","bank_name","bank_type","card_network","estimated_active_cards","gab_count","tpe_count","branch_count","capacity_tx_per_hour","primary_regions","launch_TPE","launch_GAB","launch_ECOMMERCE","launch_MOBILE","launch_GUICHET"],
        "users.csv": ["user_id","role","bank_id","full_name","email","created_at"],
        "transactions_hourly_train.csv": ["timestamp_hour","bank_id","channel","tx_type","tx_count","approved_count","declined_count","amount_dzd"],
        "calendar_events.csv": ["event_id","title","category","start_datetime","end_datetime","scope","channels_concerned","expected_impact","description","source","validation_status","confidence_level","responsible_user"],
        "declared_events.csv": ["declared_event_id","bank_id","created_by","title","event_type","start_datetime","end_datetime","channels_concerned","declared_impact","description","declared_at","visibility","validation_status","validated_by","validated_at"],
        "event_audit_log.csv": ["audit_id","entity_type","entity_id","action","actor_user_id","action_timestamp","field_changed","old_value","new_value","comment"],
        "peak_labels_train.csv": ["label_id","start_datetime","end_datetime","bank_id","channel","label_type","linked_event_id"],
    }
    records = {
        "banks.csv": [{"bank_id":"BNK_01","bank_name":"Bank One","bank_type":"publique","card_network":"CIB","capacity_tx_per_hour":"1000"}],
        "users.csv": [
            {"user_id":"USR_C","role":"administrateur_central","full_name":"Central Admin","email":"central@test.invalid","created_at":"2026-01-01T00:00:00+01:00"},
            {"user_id":"USR_01","role":"utilisateur_banque","bank_id":"BNK_01","full_name":"Bank User","email":"user@test.invalid","created_at":"2026-01-01T00:00:00+01:00"}],
        "transactions_hourly_train.csv": [{"timestamp_hour":"2026-10-31T23:00:00+01:00","bank_id":"BNK_01","channel":"TPE","tx_type":"ACHAT","tx_count":"10","approved_count":"9","declined_count":"1","amount_dzd":"1000.00"}],
        "calendar_events.csv": [{"event_id":"EVT_1","title":"National holiday","category":"holiday","start_datetime":"2026-11-01T00:00:00+01:00","end_datetime":"2026-11-01T23:00:00+01:00","scope":"national","channels_concerned":"TPE","expected_impact":"moyen","description":"Fixture","source":"Test source","validation_status":"confirmé","confidence_level":"0.9"}],
        "declared_events.csv": [{"declared_event_id":"DEC_1","bank_id":"BNK_01","created_by":"USR_01","title":"Private maintenance","event_type":"maintenance","start_datetime":"2026-11-02T00:00:00+01:00","end_datetime":"2026-11-02T02:00:00+01:00","channels_concerned":"TPE","declared_impact":"faible","description":"Fixture","declared_at":"2026-10-01T10:00:00+01:00","visibility":"organisation_uniquement","validation_status":"approuvé","validated_by":"USR_C","validated_at":"2026-10-01T11:00:00+01:00"}],
        "event_audit_log.csv": [{"audit_id":"AUD_1","entity_type":"event","entity_id":"DEC_1","action":"CREATE","actor_user_id":"USR_01","action_timestamp":"2026-10-01T10:00:00+01:00"}],
        "peak_labels_train.csv": [{"label_id":"LBL_1","start_datetime":"2026-10-31T23:00:00+01:00","end_datetime":"2026-10-31T23:00:00+01:00","bank_id":"BNK_01","channel":"TPE","label_type":"pic_événement","linked_event_id":"EVT_1"}],
    }
    for filename, columns in headers.items():
        with (tmp_path / filename).open("w", newline="", encoding="utf-8") as stream:
            writer=csv.DictWriter(stream, fieldnames=columns); writer.writeheader(); writer.writerows(records[filename])
    engine=create_engine("sqlite://", connect_args={"check_same_thread":False}, poolclass=StaticPool)
    factory=sessionmaker(bind=engine,expire_on_commit=False)
    first=ingest(tmp_path,engine,factory,"Fixture-Password-2026")
    second=ingest(tmp_path,engine,factory,"Fixture-Password-2026")
    assert first["loaded_transaction_rows"] == second["loaded_transaction_rows"] == 1
    with factory() as db:
        assert db.scalar(select(func.count(Bank.id))) == 1
        assert db.scalar(select(func.count(User.id))) == 2
        assert db.scalar(select(func.count(Transaction.id)).where(Transaction.source=="dataset")) == 1
        assert db.scalar(select(func.count(Event.id)).where(Event.source_id.is_not(None))) == 2
        assert db.scalar(select(func.count(AuditRecord.id))) == 1
        assert db.scalar(select(func.count(PeakLabel.id))) == 1
        private=db.scalar(select(Event).where(Event.source_id=="declared:DEC_1"))
        assert private.visibility=="organization_only" and private.validated_by=="USR_C"
    engine.dispose()
