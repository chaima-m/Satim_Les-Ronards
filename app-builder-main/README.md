# SATIM Transaction Forecast application

This mobile-oriented application uses the shared FastAPI backend for authentication, events, role-scoped notifications, bank management, forecasts, alerts, and the multilingual assistant. Forecasts are model-generated estimates; the app supports +1h, +24h, +168h, and +720h. The Notifications center supports read/unread state and opens the related event or alert. The Assistant tab calls `POST /api/assistant/chat` with the signed-in user's bearer token; conversation history is owned and retrieved by the backend.

## Run locally

1. Start the backend and seed demo accounts using the [backend run guide](../gdg_esi/backend/README.md).
2. In this directory, create the environment file and start Vite:

   ```sh
   cp .env.example .env
   npm install
   npm run dev
   ```

3. Open the URL printed by Vite and sign in with a seeded account. During local web development, Vite proxies same-origin `/api` requests to the backend on port `8088`. For preview/deployment, configure `VITE_API_BASE_URL` with the reachable backend URL and allow the deployed origin in the backend's `FRONTEND_ORIGINS` setting.

## Android app

The Android package must be synced from the dedicated native client build; the web SSR build is not a Capacitor asset bundle. Build and install it with:

```sh
npm run android:build
```

The Android emulator automatically connects to the host backend through `10.0.2.2:8088`. For a physical device, build with `VITE_API_BASE_URL` set to the development machine's reachable LAN address, for example `http://192.168.1.20:8088/api`, and allow the Capacitor origin (`http://localhost`) in the backend's `FRONTEND_ORIGINS`. The backend must be reachable from the device.

Run `npm run build` for a production build and `npm run test` for the Vitest suite.
