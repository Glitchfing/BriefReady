# BriefReady FastAPI backend

FastAPI backend for the BriefReady collaboration workspace and hybrid AI clarification engine.

## Local setup

From the repository root:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
$env:JWT_SECRET="replace-with-a-long-random-secret"
$env:GROQ_API_KEY="your-groq-key"
# Optional fallback provider:
$env:GEMINI_API_KEY="your-gemini-key"
uvicorn app.main:app --app-dir backend --reload
```

API docs: http://127.0.0.1:8000/docs  
Health: http://127.0.0.1:8000/health

## Train the Decision Tree

The classifier is a task-specific supervised multi-class Decision Tree. It predicts the next clarification category from structured requirement features; it does not approve requirements or infer client intent.

From the repository root, with the virtual environment active:

```powershell
python -m app.ai.ml.train --help
```

Run the module with the backend directory on the Python path:

```powershell
$env:PYTHONPATH="backend"
python -m app.ai.ml.train
```

The training command reads `backend/app/ai/ml/data/clarification_scenarios.csv`, performs a scenario-grouped train/test split, tunes tree depth and leaf/split constraints using grouped cross-validation, and writes:

- `backend/app/ai/ml/artifacts/decision_tree.joblib`
- `backend/app/ai/ml/artifacts/evaluation.json`

The initial dataset contains 42 manually authored scenarios (six per target category). It is prototype data, not production user data. Evaluation output must be reported with this limitation. Do not claim production generalisation from this dataset.

## Hybrid AI configuration

- Groq is the primary provider when `GROQ_API_KEY` is configured.
- Gemini is used as a fallback when Groq is unavailable or fails.
- Configure model names through `GROQ_MODEL` and `GEMINI_MODEL`.
- API credentials must remain server-side; never place them in Vite variables or browser code.

## AI analysis endpoint

Authenticated project members can call:

`POST /api/projects/{project_id}/ai/analyse`

Example body:

```json
{
  "project_domain": "website",
  "request_text": "Build a modern bakery website where customers can browse products and order online.",
  "source_id": "request-text",
  "answered_categories": [],
  "deferred_categories": [],
  "not_applicable_categories": [],
  "question_budget": 3
}
```

The response contains validated requirement candidates, verified source quotations, the predicted clarification category, confidence, priority score and generated questions. Unverified LLM quotations are removed from the evidence list and are not treated as source-confirmed requirements.

## Hybrid pipeline responsibilities

1. LLM extraction: proposes structured requirements, ambiguity and unresolved details.
2. Pydantic validation: validates the extraction schema.
3. Evidence verification: checks each quotation against the preserved original request and calculates exact character offsets.
4. Decision Tree: predicts a clarification category from structured features.
5. Eligibility filtering: excludes categories already answered, deferred or marked not applicable.
6. Priority scoring: ranks eligible items using impact, uncertainty, dependency impact and delivery-blocking status.
7. LLM question generation: writes a concise, contextual question; deterministic templates provide a constrained fallback.
8. Human oversight: the client/provider remains responsible for confirming or rejecting requirements.

## Existing collaboration routes

- POST /api/auth/register, POST /api/auth/login
- POST /api/projects, GET /api/projects, GET /api/projects/{id}
- GET /api/invitations/{code}, POST /api/invitations/{code}/access
- POST/GET /api/projects/{id}/briefs
- POST/GET /api/projects/{id}/submissions
- POST/GET /api/projects/{id}/messages
- GET/POST /api/projects/{id}/timeline
- POST/GET /api/projects/{id}/attachments
- PATCH /api/projects/{id}/status

## Run automated API tests

```powershell
cd backend
pytest -q
```

## Known MVP boundaries

The current AI endpoint analyses the submitted text and optional additional text. PDF parsing, image OCR, multimodal visual interpretation, persisted AI decision history and complete document-source provenance are separate integration tasks. SQLite and local uploads are development storage. Before production, add migrations, invitation expiry, email verification, malware scanning, rate limits, audit logs, token rotation, private object storage and a privacy deletion workflow.
