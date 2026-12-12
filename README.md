# SATIM Transaction Forecast Platform

SATIM is a full-stack transaction forecasting platform with a shared backend, web application, and Android/mobile application. It brings transaction analytics, forecasts, event review, alerts, notifications, and a multilingual AI assistant into one system.

The included transaction dataset is synthetic and anonymized. It is intended for development and demonstrations, not as official SATIM operational data.

## Project layout

| Path | Purpose |
| --- | --- |
| `gdg_esi/backend/` | FastAPI API, database models and migrations, authentication, forecasts, alerts, notifications, and assistant |
| `gdg_esi/frontend/` | React and TypeScript website |
| `app-builder-main/` | Mobile-oriented React application and Android project |
| `deploy_final/` | Read-only deployed forecasting model and artifacts |
| `gdg_esi/student_pack_devFest/` | Synthetic CSV data used to seed the development database |

Both applications use the same authenticated backend and database. PostgreSQL stores application records, events, alerts, notifications, assistant conversations, and saved forecasts.

## Start the platform locally

Requirements: Docker with Compose, Node.js/npm, and Python 3.13 for running backend tests outside Docker.

### 1. Start the backend

```bash
cd gdg_esi/backend
cp .env.example .env
```

Edit the generated `.env` file before starting:

- Set `SECRET_KEY` to a private random value of at least 32 characters.
- Set `LLM_API_KEY` to your AIGrid API key to enable the assistant.
- Keep this file private. Never commit or share a real `.env` file or API key.

Start PostgreSQL, the API, and the forecast-alert worker:

```bash
docker compose up --build -d
```

Load the synthetic sample records and create demo accounts. Choose your own private password:

```bash
docker compose exec -e SEED_DEMO_PASSWORD='Choose-A-Private-Password' api python -m app.seed
```

The API is available at <http://localhost:8088>, its interactive documentation at <http://localhost:8088/docs>, and its health check at <http://localhost:8088/health>.

### 2. Start the website

In another terminal:

```bash
cd gdg_esi/frontend
cp .env.example .env
npm install
npm run dev
```

Open the local URL printed by Vite. In development, the website proxies `/api` requests to the backend on port `8088`.

### 3. Start the mobile application

In another terminal:

```bash
cd app-builder-main
cp .env.example .env
npm install
npm run dev
```

Open the local URL printed by Vite. The Android emulator can reach the host backend through `10.0.2.2:8088`. For a physical device, set `VITE_API_BASE_URL` to the development computer's LAN address, then allow the device origin in `FRONTEND_ORIGINS` in `gdg_esi/backend/.env`.

To build and install the Android debug app, run `npm run android:build` from `app-builder-main`.

## Demo accounts

After seeding, sign in with one of these synthetic accounts and the password supplied as `SEED_DEMO_PASSWORD`:

| Role | Email |
| --- | --- |
| Central administrator | `supervision.centrale@switch-dz.org` |
| Bank 1 administrator | `monetique.admin@bnk01.dz` |
| Bank 1 user | `switch.ops@bnk01.dz` |
| Bank 2 user | `ebanking.ops@bnk02.dz` |

The seed assigns the chosen password to the synthetic accounts. Use unique credentials for any non-demo deployment.

## Platform features

- **Forecasts:** Retrieve saved and newly generated forecasts for +1h, +24h, +168h, and +720h. Forecasts are estimates, not guaranteed outcomes. The forecasting artifacts are read-only; the application does not retrain or modify the model.
- **Dashboard and analytics:** Explore transaction volumes, bank and channel comparisons, historical activity, and forecast summaries.
- **Events:** Submit, review, approve, or reject events, with bank-scoped access and event history.
- **Alerts and notifications:** Persist and deduplicate forecast alerts, route event-review notifications to the appropriate bank administrators, notify submitters of review outcomes, and track read status.
- **AI assistant:** Ask questions in Arabic, French, or English. The backend retrieves permitted application data and saved forecasts; it does not give the model direct database access or expose credentials.
- **Access control:** Authentication and bank/role authorization are enforced by the backend for both clients.

The AI assistant uses the OpenAI-compatible AIGrid API. The example configuration uses `https://app.ai-grid.io/v1` and model `Qwen/Qwen3.5-9B`. Set the key only in the backend `.env`; never place it in either frontend configuration. The deployment label `Satim` is not the model identifier.

## Run tests and builds

Backend tests:

```bash
cd gdg_esi/backend
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Web build:

```bash
cd gdg_esi/frontend
npm install
npm run build
```

Mobile tests and build:

```bash
cd app-builder-main
npm install
npm test
npm run build
```

For a full local smoke test, check `/health`, sign in to each client, view a dashboard and forecast, submit and review an event using the matching roles, check notification read status, and ask the assistant a question that requires database data.

## Configuration and secrets

The repository includes `.env.example` templates for the backend and both clients. Copy a template to `.env` for local use and fill in required values locally. Actual `.env` files, API keys, passwords, database credentials, and signing secrets must stay out of version control.
