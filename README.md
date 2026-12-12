# Transaction Forecast

A data-driven hackathon prototype for aggregated payment volumes, forecasts, events, anomalies, and operational alerts. The supplied dataset is **synthetic and anonymized**; it is not official SATIM operational data and contains no cardholder-level information.

## Architecture

```text
React + TypeScript + Vite
        │ JWT / JSON API
        ▼
FastAPI ─ SQLAlchemy ─ PostgreSQL
                     ▲
         CSV ingestion pipeline
```

The existing React application is retained in `frontend/`. The API, migrations, ingestion, models, and tests are in `backend/`. The dataset remains unchanged in `student_pack_devFest/`.

## Dataset and quality

The pipeline imports all seven CSV files: banks, user metadata, hourly transaction aggregates, central and declared events, historical event audit records, and peak labels. IDs are mapped to internal database keys while source IDs are retained. Exact duplicate transaction exports are skipped. Rows with missing measures are recorded separately and excluded from complete-hour forecasts; invalid count identities are reported and skipped. Re-running the importer replaces only dataset-owned records and leaves accounts/banks created later through the application intact.

Validated source counts:

- 772,826 transaction rows, including 386 exact duplicate exports and 2,501 rows with all measures missing.
- Zero negative counts, invalid approved/declined/total identities, or timestamps outside the dataset’s fixed UTC+01:00 offset.
- Import result: 769,939 valid transaction rows, 5 banks, 16 account records, 110 calendar events, 50 declared events, 253 audit records, and 152 peak labels.
- Training ends at `2026-10-31 23:00 Africa/Algiers`. November 2026 is reserved for evaluation and is absent from the training transaction file.

Use `GET /api/data-quality` for imported counts. `backend/app/seed.py:validate_dataset()` scans the source files and reports duplicate, missing, invalid, and timestamp counts.

## Run locally on macOS

### Docker Compose (recommended)

1. Ensure Docker Desktop is running, then configure the environment:

   ```bash
   cd backend
   cp .env.example .env
   ```

   Set `SECRET_KEY` to a private random value of at least 32 characters. Ensure `FRONTEND_ORIGINS` includes the exact origins printed by both Vite servers (for example `http://localhost:5174,http://localhost:8086`). The compose file mounts `student_pack_devFest/` read-only into the API container and runs Alembic migrations before starting FastAPI.

2. Start PostgreSQL and the API:

   ```bash
   docker compose up --build -d
   ```

3. Seed the supplied dataset and set a private demo password (12+ characters). All CSV account records receive this hashed password because the CSVs do not include passwords:

   ```bash
   docker compose exec -e SEED_DEMO_PASSWORD='Choose-A-Private-Demo-Password' api python -m app.seed
   ```

4. Configure and start the website in a second terminal:

   ```bash
   cd frontend
   cp .env.example .env
   npm install
   npm run dev
   ```

   Open the URL printed by Vite (normally <http://localhost:5173>). API documentation is at <http://localhost:8088/docs>; health is <http://localhost:8088/health>.

5. Start the mobile application in a third terminal:

   ```bash
   cd ../app-builder-main
   cp .env.example .env
   npm install
   npm run dev
   ```

   Open the URL printed by Vite. Its `VITE_API_BASE_URL` should point to `http://localhost:8088/api`. If either frontend uses a different port, add that exact origin to `FRONTEND_ORIGINS` in `backend/.env` and restart the API with `docker compose up -d --force-recreate api`.

### Run without Docker

Use an existing PostgreSQL service and create a database owned by your local account. From the project root:

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-dev.txt
cd backend
export DATABASE_URL='postgresql+psycopg://YOUR_LOCAL_USER@localhost:5432/transaction_forecast'
export SECRET_KEY='a-private-random-secret-with-at-least-32-characters'
export FRONTEND_ORIGINS='http://localhost:5173'
alembic upgrade head
SEED_DEMO_PASSWORD='Choose-A-Private-Demo-Password' python -m app.seed
uvicorn app.main:app --reload --port 8088
```

In another terminal, use the frontend steps above. If running the API locally, `DATASET_DIR` defaults to the provided `student_pack_devFest/` folder; set it explicitly when your working directory differs.

## Authentication and roles

Passwords use Argon2 hashes. Login issues signed, expiring JWT access tokens. The UI stores the bearer token locally and removes it on logout. Backend checks enforce central administrator, bank administrator, and bank user permissions, including bank isolation for transaction, forecast, event, alert, and anomaly queries. Organization-only events are visible only to their bank. A bank user's pending submission is visible only to its submitter and that bank's administrators; a persisted notification is sent to active administrators of the same bank. Bank administrators can approve/reject those submissions and publish their own bank events without review. Central administrators can manage banks and create global events without review.

The seed requires `SEED_DEMO_PASSWORD` and uses that same password for the CSV’s 16 fictional account records. Example sign-in accounts include:

| Role | Email |
| --- | --- |
| Central administrator | `supervision.centrale@switch-dz.org` |
| Bank 1 administrator | `monetique.admin@bnk01.dz` |
| Bank 1 user | `switch.ops@bnk01.dz` |
| Bank 2 user | `ebanking.ops@bnk02.dz` |

Use the password chosen during seed. These are synthetic identities; change the shared demo password before any public demonstration and never use it outside this prototype.

## Forecasting and monitoring

The backend loads the evaluated CatBoost ordinary-blend pipeline once from `backend/artifacts/forecast_pipeline.pkl`, loads `catboost.cbm`, and checks that both models agree on a sample feature vector. The serialized pipeline supplies the original feature engineering and calendar mapping; immediately before inference, its transaction history and rolling features are refreshed from PostgreSQL. Inference supports bank aggregate and channel/type filtered forecasts, event estimates, and uncertainty ranges; every generated forecast is persisted in PostgreSQL. If the bundle is unavailable or a bank/series is unsupported, the API identifies and uses the weekly seasonal-naive fallback.

The archived `october_evaluation.csv` compares the ordinary blend, a peak-weighted CatBoost variant, and the weekly baseline. Across banks, ordinary-blend mean WAPE/MAE/RMSE is 6.01% / 299 / 453 at +1h, 6.51% / 325 / 492 at +24h, 6.75% / 335 / 511 at +168h, and 7.69% / 372 / 535 at +720h. The corresponding baseline values are 11.28% / 601 / 866 at +1h, +24h, and +168h, and 14.08% / 704 / 990 at +720h. The ordinary blend has the lower reported WAPE at all four horizons. These are archived figures, not a newly run evaluation. The CSV does not include the exact train/test boundary, so the evaluation protocol cannot be independently verified from the delivered artifacts. Peak detection has sparse labels and very low recall; its precision/false-alarm figures should be interpreted accordingly. `GET /api/model-metrics` returns all rows grouped by model and horizon, with this protocol caveat.

The training artifact ends at `2026-10-31 23:00 Africa/Algiers`. It forecasts the reserved November evaluation window (up to 720 hours) and reports target timestamps and the training cutoff. November has no actual observations in the supplied transaction CSV; the bundled evaluation file contains aggregated October scores, not November jury actuals. The frozen artifact is therefore a reproducible challenge replay, not a live December forecast. Approved eligible events are returned with the forecast and their explicit user-entered uplift assumptions are applied; submitted and rejected events do not change forecasts. An event’s numeric uplift is not a learned causal effect.

The supplied CatBoost model is already trained. The original model-training notebook/script and exact October train/test split are not included with the artifacts, so this repository does not claim a reproducible retraining process. Run `cd backend && ../.venv/bin/python -m app.ml.evaluate` to summarize the archived comparison. It reproduces the bundled report and does not retrain or independently validate its split.

Anomaly detection compares each bank/channel/hour with prior same-weekday/hour observations using a rolling median and MAD threshold, and annotates supplied historical labels. Alert generation supports configured percentage and absolute thresholds, forecast horizons, priorities, and bank-specific rules. It compares a prediction with `capacity_tx_per_hour` only for the same bank’s aggregate hour. High transaction volume by itself is labeled **Expected volume peak**. No CPU, latency, memory, error-rate, or live infrastructure telemetry is fabricated; the monitoring page states that these metrics were not supplied.

No November holdout metrics or peak-classification precision/recall are reported as measured results. No reliable event-causality estimate is inferred from the supplied event labels.

## API areas

- Authentication and accounts: login, logout, profile, password change/reset, role-scoped user listing/editing, audit log.
- Banks and data: bank list/detail/create/edit, transaction filters, data quality, dashboard summary.
- Forecasting: 1-hour through 720-hour forecasts, historical aggregates, event impact, persisted predictions, archived model metrics, and scenario comparison.
- Events: list/detail/create/edit/delete, approve/reject, history, database-backed categories, bank-scoped review notifications, and visibility filtering.
- Monitoring: anomaly summaries, alert listing/generation/status changes, configurable alert rules, infrastructure data-availability response.
- AI assistant: multilingual, conversation-aware read-only data assistant shared by the web and mobile applications.

### AI assistant

The web and Capacitor mobile applications call the same authenticated backend endpoints:

- `POST /api/assistant/chat` — accepts `message`, optional `conversation_id`, `source` (`web` or `mobile`), and optional view context (`page`, `selected_bank_id`, `selected_period`, `selected_channel`, `chart_title`, `metric`). Returns `conversation_id`, `answer`, detected `language`, and evidence `sources`.
- `GET /api/assistant/conversations/{conversation_id}` — returns the caller's saved conversation only.
- `POST /api/copilot` remains as a compatibility alias for existing clients.

Example authenticated request:

```json
{
  "message": "Which bank had the highest transaction volume last month?",
  "conversation_id": null,
  "source": "web",
  "context": { "page": "dashboard", "selected_period": "last_month" }
}
```

The response contains `conversation_id`, `answer`, `language` (`ar`, `fr`, or `en`), and `sources` (`type` and `description`). Send the returned conversation ID with subsequent messages to preserve follow-up context. The OpenAPI page at `/docs` includes the request and response schemas.

The assistant uses server-side OpenAI-compatible Chat Completions with function/tool calling. The selected model must support tool calls and Arabic, French, and English. Configure `LLM_BASE_URL`, `LLM_MODEL`, and, for hosted providers, `LLM_API_KEY` in `backend/.env`; no provider credential is read by either frontend. A loopback Ollama endpoint may omit the key if its model supports tools: `LLM_BASE_URL=http://127.0.0.1:11434/v1`. The deployment-specific AIGrid URL and model identifier were not included with this workspace, so use those values only after the actual deployment/model has been confirmed. A missing provider configuration returns `503`; provider, timeout, and invalid-response errors are surfaced as `502`.

The read-only tools query existing database records for aggregate transaction statistics and bank/channel comparisons, authorized events and event audit/actor fields, open alerts, historical peak labels, bank capacity, and already-persisted forecasts. Database queries always derive permitted banks from the authenticated user; frontend bank and page context are only hints and are revalidated. Raw transaction rows, payment-card information, passwords, API keys, and database credentials are not assistant evidence. Card-like number sequences in user/assistant text are redacted before sending or persisting. Event actor names are replaced by opaque references before provider calls, restored only in the current response, and redacted in saved conversation history; audit comments are not sent to the model. Conversations are stored in the shared database, owned by the authenticated user, and only the latest 12 messages are sent as follow-up context.

Forecast retrieval is strictly read-only: the assistant queries `forecasts` rows for +1h, +24h, or +168h and never calls model inference or changes the forecasting pipeline. Only future persisted points are reported; if the existing forecast output does not cover the requested future period, it is explicitly unavailable. Capacity risk is reported only when a configured `capacity_tx_per_hour` value is compared with forecast points. Historical peak labels are never described as live alerts, and event creation is distinct from approval/validation.

Both clients retain the conversation ID and restore its history when the assistant view is reopened. The web dashboard and forecast chart offer an “Explain this chart” action; clients pass the page/chart context, while the backend independently checks the selected bank. Arabic responses/messages use automatic RTL direction.

To enable the assistant, set provider configuration in `backend/.env`, run the existing migration flow (`alembic upgrade head`, or restart the compose API), and sign in to either app. The apps already target the shared API base URL (`VITE_API_BASE_URL`); do not add provider secrets to their `.env` files.

Every protected API call uses `Authorization: Bearer <token>`. The frontend defaults to API mode (`VITE_DATA_MODE=api`) and reports request failures instead of silently substituting mock values. Mock services remain available only when explicitly setting `VITE_DATA_MODE=mock` for isolated UI development.

## Tests and build

```bash
cd backend
python -m pytest -q
cd ../frontend
npm run build
```

The backend suite covers source validation and repeatable CSV ingestion, auth, event review/audit, organization-only event privacy, bank isolation, forecast generation, alert thresholds, deduplication, and status updates. Calendar events with `approved`, `confirmed`, `estimated`, or `proposed` status are displayed; only `approved`, `confirmed`, and `estimated` events affect forecast values. Pending/rejected submissions do not appear in the shared calendar or change forecasts. Forecast inference can be checked with the included artifacts by calling `GET /api/forecasts?bank_id=1&horizon_hours=168`; the production build checks TypeScript and bundles the frontend.

## Live demo walkthrough

1. Sign in as `switch.ops@bnk01.dz` with the password selected during seed. Repeat these checks in both the website and mobile application.
2. Submit a future event for validation. Confirm its status is pending and that it appears only in the submitter's submissions and the matching bank admin's review queue/notifications.
3. Sign in as another user at the same bank and then as a user at a different bank. Confirm neither can see the pending event in the shared event list/calendar or open its detail. The other bank must not see organization-only events even after approval.
4. Sign in as the matching bank administrator, approve one submission and reject another. Confirm the approval notification is marked read, the approved event becomes visible according to its visibility, and the rejected event remains absent from the shared calendar and forecasts.
5. As a bank user, try creating an event with a past start time; the API must reject it. As the bank administrator, create a future event and confirm it is approved/published immediately. As central administrator, create a global event and confirm it is approved without bank review.
6. In central **Bank management**, create a disposable bank, edit its name/details, and delete it. In event category management, add/edit/disable a category and confirm inactive categories are hidden from event forms.
7. Check the calendar/forecast status rules: calendar shows `approved`, `confirmed`, `estimated`, and `proposed`; forecast effects include only `approved`, `confirmed`, and `estimated`. A pending or rejected declaration must not alter shared calendar/forecast results.
8. Request another bank's dashboard/forecast as a bank user and confirm access is denied. A bank user cannot access another bank's confidential event data.

The supplied model is frozen at October 31 and targets November; a live event created outside that replay window will not overlap its forecast. Use the backend status tests for deterministic verification of forecast effects, and do not interpret an explicit event uplift as a learned causal effect.

## Known limitations

- The integrated CatBoost artifact is frozen at October 31, 2026 and its 720-hour maximum covers the November 2026 evaluation window only. There are no supplied observations after the cutoff, so the app does not claim live December model accuracy.
- Event uplift is an explicit assumption. The available historical event labels do not support a causal effect claim.
- Archived October peak-label precision/recall and false-alarm rates are exposed from the evaluation CSV. The sparse labels produce low recall; no November peak-detection score is available.
- Technical infrastructure telemetry and live SATIM/payment network feeds are not included.
- The assistant requires a compatible configured LLM provider. A deployment-specific AIGrid API endpoint/model has not been supplied or verified.
- Function calling quality and language detection depend on the configured model. Forecast questions only use saved future outputs; the assistant will not create a missing forecast. Historical ranges and event names/statuses are limited to records in the database and the user's authorized scope.
- The assistant is read-only and does not approve, create, or modify events, alerts, forecast outputs, or model state. Unsupported operational actions and individual payment/card questions must not be handled by the assistant.
- The optional wall-display layout is not implemented. The mobile supervision application is available; synthetic technical metrics are intentionally not presented as live telemetry.
- Access tokens are stateless; logout removes them from the current browser but does not revoke a copied token before expiry.
- The role account seed applies one configured demo password to all CSV test accounts. Use unique passwords for production accounts.
