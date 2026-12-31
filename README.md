# BriefReady

BriefReady converts informal project requests into evidence-linked requirements and a structured, shared project scope. The MVP combines a React/Vite client experience, FastAPI collaboration backend, hybrid LLM extraction/question generation, deterministic evidence verification and a task-specific scikit-learn Decision Tree.

## Implemented foundation

- Provider registration/login and invitation-based client access.
- Project workspaces, brief rounds, submissions, messages, attachments and timeline records.
- Groq-first LLM adapter with Gemini fallback; credentials remain server-side.
- Pydantic-validated requirement extraction.
- Exact quotation verification with source IDs, offsets and PDF page references.
- Digital PDF parsing through PyMuPDF.
- Optional Google Cloud Vision OCR for scanned PDFs and image text.
- Optional Gemini multimodal visual-reference descriptions, labelled as suggestions rather than confirmed requirements.
- Gemini embedding-based top-k evidence retrieval with TF-IDF fallback for longer source documents.
- Persisted AI analysis history and client DecisionEvent records.
- Supervised Decision Tree for seven clarification categories, with grouped validation, hyperparameter tuning, baseline comparison and evaluation report.
- Weighted priority scoring and adaptive question re-selection after client responses.
- Automated backend tests and frontend production build checks.

## Setup

Frontend:

```bash
npm install
npm run dev
```

Backend (Windows PowerShell, Python 3.11 recommended):

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
$env:PYTHONPATH="backend"
$env:JWT_SECRET="replace-with-a-long-random-secret"
$env:GROQ_API_KEY="your-groq-key"
# Optional Gemini fallback and visual analysis:
$env:GEMINI_API_KEY="your-gemini-key"
# Optional scanned-document OCR:
$env:GOOGLE_APPLICATION_CREDENTIALS="backend/secrets/google-vision-service-account.json"
python -m app.ai.ml.train
uvicorn app.main:app --app-dir backend --reload
```

Training writes the model and evaluation report to `backend/app/ai/ml/artifacts/`. The starter dataset contains 70 manually authored scenarios across seven classes. Its evaluation is prototype validation only—not evidence of production generalisation.

See [backend/README.md](backend/README.md) for API details, training methodology, configuration and known limitations.

## Remaining MVP work

Embedded-image visual interpretation inside PDFs, broader document-format support and a larger independently reviewed dataset remain to be completed. AI-generated requirements are candidates until a human confirms them.


## Adaptive clarification and scope workflow

The project now exposes an adaptive follow-up endpoint. After a client answer is
persisted with `POST /api/projects/{id}/ai/decisions`, the frontend calls
`POST /api/projects/{id}/ai/next`. The API loads the latest analysis and all
saved decisions, excludes answered/deferred categories, re-runs the existing
LLM + Decision Tree pipeline, and persists the next analysis. This replaces
advancing only through the original pre-generated question batch.

Additional scope endpoints:

- `GET /api/projects/{id}/scope` — latest extracted requirement candidates,
  decision history and scope approval events.
- `GET /api/projects/{id}/scope/graph` — requirement nodes and conservative,
  heuristic dependency suggestions. Suggested edges are not authoritative and
  require human review.
- `POST /api/projects/{id}/scope/approval` — provider requests client approval;
  client can approve or request changes. Events are retained in the project
  timeline.

The frontend now uses adaptive re-analysis after each answer, loads extracted
requirements for the scope views, and connects provider/client approval actions
to the backend. Candidate requirements remain candidates: source evidence or
an answer does not automatically constitute mutual scope approval.

### Current limitations

- Dependency edges are heuristic suggestions, not a semantic dependency model.
  Review them before relying on them for delivery planning.
- Scope approval is event-backed. It records requests, approvals and change
  requests, but does not yet implement a full immutable signature/version
  protocol or provider counter-approval.
- Existing demonstration dashboard cards and sample workspace settings still
  need to be replaced with fully account-wide API-backed data.
- The requirement graph is exposed as an API; a dedicated interactive graph
  editor/visualisation is still a frontend enhancement.
- Embedded PDF image understanding, malware scanning, production object storage,
  invitation expiry and production secret management remain deployment hardening
  work.

## Hosted deployment

The repository includes a Render Blueprint and Vercel SPA configuration:

- **Backend:** Render web service, rooted at `backend`, running FastAPI with `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
- **Database:** Render PostgreSQL, configured through `DATABASE_URL`.
- **Uploads:** Render persistent disk mounted at `/var/data`; uploaded files are stored under `/var/data/uploads`.
- **Frontend:** Import the repository into Vercel with the repository root as the project root, framework preset Vite, build command `npm run build`, output directory `dist`.
- **Frontend environment:** Set `VITE_API_URL` to the deployed Render API URL.
- **Backend environment:** Set `CORS_ORIGINS` to the exact deployed Vercel origin and add at least one server-side LLM key (`GROQ_API_KEY` or `GEMINI_API_KEY`). Do not put provider keys in Vercel.

The Render Blueprint creates a PostgreSQL database and persistent upload disk. Review the plan and cost before applying it. The live demo is not deployed automatically by GitHub; create the Render Blueprint and Vercel project, supply API credentials, then verify `/health` and the full provider/client flow.

## AI and document-processing decisions

- Digital/searchable PDFs use PyMuPDF; OCR is not required for their text layer.
- Scanned PDFs and screenshots need OCR. Google Cloud Vision is optional; Gemini multimodal transcription is the fallback when its API key is configured.
- Gemini visual interpretation of embedded PDF images is treated as a suggestion, never a confirmed requirement.
- Requirement categories and explicit unresolved details drive clarification selection. The 70-row Decision Tree is advisory only and does not choose or suppress questions.
- Scope export includes requirements, decisions, deliverables, acceptance criteria, milestones, exclusions, roles and unresolved items. Missing project terms are labelled as not yet agreed rather than invented.
