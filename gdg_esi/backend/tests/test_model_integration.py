from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.ml.model_loader import load_model_bundle, model_metrics
from app.models import Bank, Forecast, Transaction
from app.services.forecasting_service import forecast


def test_supplied_catboost_bundle_runs_supported_horizons_and_has_holdout_metrics():
    bundle = load_model_bundle()
    assert bundle is not None
    assert bundle["metadata"]["last_observation_in_snapshot"].startswith("2026-10-31 23:00:00")
    for horizon in (1, 24, 168, 720):
        aggregate, detail = bundle["pipeline"]("BNK_01", horizon)
        assert len(aggregate) == horizon
        assert len(detail) > 0
        assert aggregate.forecast.notna().all()
        assert (aggregate.lower <= aggregate.forecast).all()
        assert (aggregate.upper >= aggregate.forecast).all()
    report = model_metrics()
    ordinary = {(row["horizon_hours"]): row for row in report if row["model"] == "ordinary"}
    baseline = {(row["horizon_hours"]): row for row in report if row["model"] == "weekly_baseline"}
    for horizon in (1, 24, 168):
        assert ordinary[horizon]["wape"] < baseline[horizon]["wape"]


def test_forecast_api_service_persists_deploy_final_predictions(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with factory() as db:
            bank = Bank(name="Artifact bank", code="BNK_01", details={})
            db.add(bank); db.flush()
            db.add(Transaction(bank_id=bank.id, occurred_at=datetime(2026, 10, 31, 23, tzinfo=timezone(timedelta(hours=1))),
                channel="TPE", tx_type="ACHAT", volume=10, source="dataset"))
            db.commit()
            points, info = forecast(db, bank.id, 720)
            assert info["selected_model"] == "deploy_final CatBoost (peak-aware)"
            assert info["forecast_strategy"] == "peaks"
            assert info["validation"] is None
            assert info["supported_horizons"] == [1, 24, 168, 720]
            assert len(points) == 720
            assert db.scalar(select(func.count(Forecast.id))) == 720
            stored = db.scalar(select(Forecast).order_by(Forecast.forecast_at).limit(1))
            assert stored.model_name == "deploy_final CatBoost (peak-aware)"
            assert stored.forecast_origin is not None
            assert stored.alert_probability is not None
            assert stored.is_demo is False
            channel_points, channel_info = forecast(db, bank.id, 24, channel="TPE")
            assert channel_info["forecast_strategy"] == "peaks"
            assert len(channel_points) == 24
            assert all("alert_level" in point for point in channel_points)
            assert all("alert_should_notify" in point for point in channel_points)
            monkeypatch.setattr(
                "app.services.deployed_forecast._score_alert_policies",
                lambda *_args, **_kwargs: {
                    ("tpe", lead): {
                        "probability": 0.9,
                        "threshold_volume": 100,
                        "level": "Warning",
                        "model_horizon": 24,
                    }
                    for lead in (1, 25)
                },
            )
            warning_points, _ = forecast(db, bank.id, 25, channel="TPE")
            assert warning_points[0]["alert_should_notify"] is True
            assert warning_points[-1]["alert_should_notify"] is False
    finally:
        engine.dispose()
