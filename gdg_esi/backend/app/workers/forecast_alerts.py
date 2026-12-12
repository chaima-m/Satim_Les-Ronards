from __future__ import annotations

import logging
import os
import time

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import Bank
from app.services.alert_service import generate_forecast_alerts

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)


def run_once() -> None:
    with SessionLocal() as db:
        bank_ids = list(db.scalars(select(Bank.id).where(Bank.active.is_(True))))
        for bank_id in bank_ids:
            try:
                alerts = generate_forecast_alerts(db, bank_id, actor_id="system")
                if alerts:
                    logger.info("Generated or refreshed %s forecast alerts for bank_id=%s", len(alerts), bank_id)
            except Exception:
                db.rollback()
                logger.exception("Forecast alert refresh failed for bank_id=%s", bank_id)


def main() -> None:
    try:
        interval = int(os.getenv("FORECAST_ALERT_INTERVAL_SECONDS", "300"))
    except ValueError as exc:
        raise RuntimeError("FORECAST_ALERT_INTERVAL_SECONDS must be an integer.") from exc
    if interval < 30:
        raise RuntimeError("FORECAST_ALERT_INTERVAL_SECONDS must be at least 30.")
    while True:
        run_once()
        time.sleep(interval)


if __name__ == "__main__":
    main()
