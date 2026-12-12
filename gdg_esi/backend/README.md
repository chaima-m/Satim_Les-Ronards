# SATIM shared backend

The FastAPI backend is shared by the web and mobile applications. It owns authentication, role and bank authorization, database access, forecasting, alerts, event review, notifications, and the assistant API.

## Run locally with Docker Compose

1. Copy `.env.example` to `.env` if you do not already have a configured environment file. Set a strong `SECRET_KEY`, database settings, and the server-side `LLM_API_KEY`. Keep `.env` private (`chmod 600 .env`).
2. The Compose file mounts the sibling `deploy_final (3)` directory read-only at `/models/deploy_final`.
3. Start the platform from this directory:

   ```sh
   docker compose up --build -d
   ```

   The API applies Alembic migrations before starting on port `8088`. The forecast-alert worker uses the same backend image and database.

## Deployed forecasting model

The backend loads `deploy_final (3)/forecaster.py`, the normal and peak-aware volume artifacts, and the notebook-trained `alert_policies.joblib`; it does not retrain, alter, or write to these model artifacts. The shipped policy artifact selects the `peaks` forecast strategy, so production forecasts use `volume_model_peaks`. The alert policy artifact was serialized with scikit-learn 1.6.1, so `requirements.txt` pins that runtime version. For each request, the backend refreshes the selected bank's hourly channel history from imported `transactions` and applies authorized, approved events. Supported horizons are +1h, +24h, +168h, and +720h.

Forecast outputs, uncertainty bounds, alert probabilities, and event deltas are estimates. Actual results may differ. The evaluation bundle did not include an evaluation report, so the API reports evaluation metrics as unavailable rather than reusing metrics from the previous model. Capacity risk is flagged only when forecast uncertainty bounds are compared with the bank's configured `capacity_tx_per_hour`.

The shipped model contains five bank codes and channel series. Banks/channels not in the artifact, and transaction-type-filtered requests, use the existing database-backed weekly baseline with an explicit model note. A bank with no transaction history has no forecast.

## Forecast alerts and notifications

`forecast-alert-worker` refreshes forecasts and evaluates the notebook-trained alert policies, configured alert rules, and capacity thresholds every `FORECAST_ALERT_INTERVAL_SECONDS` (default 300). Model `Warning` alerts notify users only when the forecast lead is at most 24 hours; longer-lead `Warning` and `Watch` alerts are stored without model-triggered notifications. An explicitly configured alert rule or capacity threshold can still independently trigger a notification. Alerts are persisted and deduplicated by bank, channel, and forecast time. Forecast-alert notifications go only to active users of the affected bank. Pending event-review notifications go only to that bank's administrators; an approval/rejection notification goes to the event submitter.

The clients poll for new notifications, and users can mark them read:

- `GET /api/notifications`
- `POST /api/notifications/{notification_id}/read`
- `POST /api/alerts/generate?bank_id={id}&horizon_hours={1|24|168|720}`

The notification API only returns a user's own rows; the read endpoint also checks ownership.

## AIGrid assistant

The assistant uses the OpenAI-compatible Chat Completions API server-side:

```dotenv
LLM_BASE_URL=https://app.ai-grid.io/v1
LLM_MODEL=Qwen/Qwen3.5-9B
LLM_API_KEY= # set your key locally; never put it in a frontend environment
```

`Satim` is the AIGrid deployment label; `Qwen/Qwen3.5-9B` is the API model identifier. The backend sends tool-calling requests to `/chat/completions`; the key is never sent to either client. Tool queries are filtered using the authenticated user's role and bank association, and the assistant reads persisted forecast snapshots without running or changing the forecasting model. Transaction statistics can be aggregated by month, bank, or payment channel, with monthly periods calculated in Africa/Algiers time.

For another OpenAI-compatible provider, change only `LLM_BASE_URL`, `LLM_MODEL`, and the server-side key. If the provider is unavailable or rejects tool calling, the API reports a provider error instead of inventing an answer.

## API and client integration

- `GET /api/forecasts` returns the selected bank's current forecast and model metadata.
- `GET /api/forecasts/evaluation` reports whether model evaluation metrics were supplied.
- `GET /api/alerts` and `POST /api/alerts/generate` expose persisted forecast alerts.
- `POST /api/assistant/chat` and `GET /api/assistant/conversations/{id}` provide the shared multilingual assistant.
- Both clients use the same authenticated API. Notification polling currently runs every 15 seconds; no external push credentials or live infrastructure telemetry are configured.

## Tests and known limitations

Install test-only dependencies and run the complete backend suite from this directory:

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The web package runs `npm run build`; the mobile package runs `npm test`, `npm run build`, and `npm run android:build` for the native APK. For a live smoke test, start the backend with `docker compose up --build -d`, check `curl http://localhost:8088/health`, then sign in to each client with a seeded account and verify the dashboard, +1h/+24h/+168h/+720h forecast, notification center, and assistant question “Which month had the highest transaction volume?”. The assistant should identify its retrieved monthly source. The model bundle supports only the bank/channel combinations recorded in its metadata; unsupported selections use the explicit baseline path. Capacity data is only as current as the bank configuration. Model evaluation metrics and live CPU/network/latency telemetry are not available in the supplied artifacts.
