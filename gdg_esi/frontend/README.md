# Transaction Forecast frontend

React, TypeScript, and Vite web client for the DevFest Alger 2026 payment forecasting platform. Forecasts, alerts, events, and assistant responses come from the shared authenticated backend.

## Run against the backend

```bash
cp .env.example .env
npm install
npm run dev
```

Start the backend and seed its accounts first; see the backend [run guide](../backend/README.md). Vite prints the URL to open (normally <http://localhost:5173>). In local development, requests to `/api` are proxied by Vite to the backend on port `8088`, keeping browser requests same-origin. For preview or deployment, set `VITE_API_BASE_URL` to the reachable backend URL (normally `http://localhost:8088/api`) and configure `FRONTEND_ORIGINS` for the deployed web origin.

## Implemented areas

- Login and demo role selection, responsive app shell, bank selector, search, notification/profile menus, collapsible desktop sidebar and mobile drawer.
- Dashboard KPIs, trend chart and interval, channel mix, event preview, peak timeline, recent alerts and synthetic bank comparison.
- Forecast horizon controls (+1h, +24h, +168h, +720h), uncertainty ranges, and explanatory panels.
- Scenario sliders with live baseline comparison, impact cards, reset and save state.
- Event listing, database-backed category filter, submission/review controls, month calendar, and a role-scoped notification center with read state.
- Anomaly list/filters, infrastructure charts and capacity context, alert search/filters/acknowledge/resolve, backend Copilot integration.
- Bank visibility demo role states, report CSV export and print, settings/preferences.

The API is authoritative for authentication, permissions, and bank isolation. Forecasts are estimates from the read-only deployed model and database history; unsupported bank/channel or transaction-type selections report an explicit baseline fallback. They do not connect to live payment-network feeds or live infrastructure telemetry.

## Appearance

Light and dark modes are available from the app header and login page. The choice is stored as `tf_theme` in local storage; first visit follows the operating system preference. A small head script applies the saved/preferred mode before the UI paints, and chart labels, grids, tooltips, and confidence shading follow the active theme.

## SATIM logo asset

The interface uses the transparent SATIM logo supplied in the workspace, stored unmodified at `public/images/satim-logo.png` and displayed by the shared branding component.
