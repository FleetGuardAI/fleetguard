# The Vahan — Deployment Guide

## 1. Architecture Topology

| Component | Target Platform | Build / Run Entrypoint |
|---|---|---|
| Backend API (`backend/`) | Render (`render.yaml`, service `fleetguard-api`, Python 3.13) | `preDeployCommand: alembic upgrade head`, `uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Database & Storage | Supabase PostgreSQL + Supabase Storage (`fleetguard-uploads`) | Transaction pooler (`:6543`) rewritten dynamically in `backend/database.py` |
| Owner Web Portal (`frontend/`) | Vercel (`vercel.json`) | `npm run build` (`vite build`), rewrites `/api/(.*)` & `/v1/(.*)` to Render backend |
| Admin Portal (`admin-frontend/`) | Vercel / Static Host | `npm run build` (`tsc -b && vite build`), calls `VITE_ADMIN_API_URL` |
| Mobile Apps (`owner_app/`, `driver_app/`) | Android / Play Store (`flutter build apk` / `appbundle`) | Configured via `--dart-define=API_BASE_URL=https://...` |
| Optional Self-Hosted Telematics / Kafka | Docker Compose (`docker-compose.traccar.yml`, `docker-compose.yml`) | Traccar 6.5 forwarding to `/api/v1/tracking/telematics/traccar` |

---

## 2. Backend Deployment (Render / PostgreSQL)

1. Provision PostgreSQL (Supabase) and set all required variables from `docs/ENVIRONMENT_VARIABLES.md` (strictly distinct `SECRET_KEY`, `ADMIN_JWT_SECRET`, and `FIELD_ENCRYPTION_KEY`, minimum 32 chars each).
2. Run database migrations against PostgreSQL before serving traffic:
   ```bash
   cd backend
   alembic upgrade head
   ```
   Render executes this automatically via `preDeployCommand` in `render.yaml`.
3. Configure `CORS_ORIGINS` as a JSON array or comma-separated list containing the exact production Vercel origins for `frontend` and `admin-frontend`.
4. Verify `/health` returns `200 OK` (`render.yaml` health check path).

---

## 3. Web Frontend Deployments (Vercel)

### Owner Web Portal (`frontend/`)
```bash
cd frontend
npm ci
npm run build
```
- Update `vercel.json` destination URL if the Render backend URL changes.
- Supply `VITE_MSG91_WIDGET_ID` and `VITE_MSG91_WIDGET_TOKEN` in Vercel environment variables if client-side OTP widget is enabled.

### Super Admin Portal (`admin-frontend/`)
```bash
cd admin-frontend
npm ci
npm run lint
npm run build
```
- Set `VITE_ADMIN_API_URL` to `https://<your-backend-host>/api/v1/admin` at build time.

---

## 4. Flutter Mobile Builds (`owner_app/` & `driver_app/`)

> **Important Release Security Rule:** Both `owner_app` and `driver_app` enforce HTTPS and non-local host validation on `API_BASE_URL` when `kReleaseMode == true` (`lib/core/config/app_config.dart`) and disable cleartext HTTP in `AndroidManifest.xml` (`android:usesCleartextTraffic="false"`).

```bash
# Owner App
cd owner_app
flutter pub get
flutter build apk --release --dart-define=API_BASE_URL=https://<your-backend-host>

# Driver App
cd driver_app
flutter pub get
flutter build apk --release --dart-define=API_BASE_URL=https://<your-backend-host>
```
- Configure Firebase (`google-services.json`) prior to release builds if push notifications via FCM are required; release builds skip registering mock FCM tokens when Firebase is absent.

---

## 5. Pre-Go-Live Security Checklist

- Rotate any Firebase Admin SDK service-account keys previously committed in Git (`backend/firebase-adminsdk.json` before `git rm --cached`) and purge git history (`git filter-repo`) before external distribution.
- Confirm `OTP_MOCK_MODE=false`, `DEBUG=false`, `PASSWORD_RESET_DEBUG_RETURN_TOKEN=false`, and `COOKIE_SECURE=true` in production.
- Configure `TELEMATICS_WEBHOOK_SECRET` before enabling GPS hardware/Traccar webhooks.
