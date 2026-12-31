# BriefReady FastAPI backend

This is the first backend foundation for the existing React/Vite project. It intentionally does not include the LLM, ML, OCR or hybrid decision engine.

## Local setup

From the repository root:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
$env:JWT_SECRET="replace-with-a-long-random-secret"
uvicorn app.main:app --app-dir backend --reload
```

API docs: http://127.0.0.1:8000/docs  
Health: http://127.0.0.1:8000/health

## Flow

1. Provider registers/signs in and receives a JWT.
2. Provider creates a project. API generates a unique invitation code.
3. Client resolves the invitation, enters a name and receives a token scoped to that one project.
4. Client submits structured brief data; each update is retained as a numbered round.
5. Both project members can read/write project submissions, messages and timeline events.
6. Upload metadata is stored in the database and files are written to local `backend/uploads`.

## Main routes

- POST /api/auth/register, POST /api/auth/login
- POST /api/projects, GET /api/projects, GET /api/projects/{id}
- GET /api/invitations/{code}, POST /api/invitations/{code}/access
- POST/GET /api/projects/{id}/briefs
- POST/GET /api/projects/{id}/submissions
- POST/GET /api/projects/{id}/messages
- GET/POST /api/projects/{id}/timeline
- POST/GET /api/projects/{id}/attachments
- GET /api/projects/{id}/attachments/{attachment_id}/download
- PATCH /api/projects/{id}/status (provider only)

## Run automated API tests

From the repository root:

```powershell
cd backend
pip install -r requirements.txt
pytest -q
```

A GitHub Actions workflow runs these tests for backend branch pushes and relevant pull requests.

## Before production

The React frontend now uses these routes for provider registration/login, project creation, invitation validation and client access, brief submission, attachment upload, project messages, and provider submissions. Set `VITE_API_URL` in the frontend environment when the API is not running at `http://127.0.0.1:8000`. SQLite and local uploads are for development; use PostgreSQL and private object storage in production. Add Alembic migrations, invitation expiry/one-time tokens, client email verification, malware scanning, rate limits, audit logs, refresh-token rotation and automated tests. This phase has no realtime WebSocket updates or AI analysis.
