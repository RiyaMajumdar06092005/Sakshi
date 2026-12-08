# SAKSHI — Assistive Vision & Voice Navigation

## Production Deployment with Automatic HTTPS (Caddy)

1. Open `.env` (already generated with a 64-character `DJANGO_SECRET_KEY`):
   - For local HTTPS testing, keep `SITE_DOMAIN=localhost`.
   - For a public domain, update `SITE_DOMAIN`, `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, and `CSRF_TRUSTED_ORIGINS` with your domain (e.g. `sakshi.yourdomain.com`).
2. Start all services (`backend` + `frontend` + `caddy` HTTPS reverse proxy on ports `80` and `443`):
   ```bash
   docker compose up -d --build
   ```
   Caddy automatically issues and renews TLS/HTTPS certificates (Let's Encrypt for public domains, internal cert for `localhost`) and sets `Permissions-Policy: camera=(self), microphone=(self)` so browser `getUserMedia` and `SpeechRecognition` work over HTTPS.

---

## Streamlit Cloud Deployment

1. Push this repository to GitHub.
2. In Streamlit Community Cloud, create a new app pointing to:
   - **Main file path**: `streamlit.py`
   - Root `requirements.txt` and `packages.txt` are included automatically.
3. Run locally with:
   ```powershell
   streamlit run streamlit.py
   ```

---

## Local Run (Windows / Dev)

1. **Backend (Django + Waitress)**:
   ```powershell
   cd backend
   python run.py
   ```
2. **Frontend (Next.js)**:
   ```powershell
   cd fronted
   npm run build
   npm run start
   ```
   Open `http://127.0.0.1:3000` (redirects to `/auth` to register/login).
