# BriefReady FastAPI backend

FastAPI collaboration backend and hybrid AI clarification pipeline.

## Local setup (Windows PowerShell)

From the repository root:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
$env:PYTHONPATH="backend"
$env:JWT_SECRET="replace-with-a-long-random-secret"
$env:GROQ_API_KEY="your-groq-key"
# Optional Gemini fallback and multimodal visual analysis:
$env:GEMINI_API_KEY="your-gemini-key"
# Optional Google Cloud Vision OCR service-account credentials:
$env:GOOGLE_APPLICATION_CREDENTIALS="backend/secrets/google-vision-service-account.json"
uvicorn app.main:app --app-dir backend --reload
```

If the `py` launcher is also unavailable, install Python 3.11 from python.org, enable the Python launcher and reopen the terminal. Never commit API keys or service-account JSON files.

API docs: http://127.0.0.1:8000/docs  
Health: http://127.0.0.1:8000/health

## Train and evaluate the Decision Tree

The classifier is a supervised multi-class `sklearn.tree.DecisionTreeClassifier`. It is an optional advisory diagnostic only. The current 70-row manually authored dataset is too small to decide which business question should be asked, so the production pipeline maps a question category from the extracted requirement itself and uses explicit ambiguity/unresolved details to decide whether to ask. The tree cannot invent, suppress or approve requirements.

```powershell
$env:PYTHONPATH="backend"
python -m app.ai.ml.train
```

Training reads `backend/app/ai/ml/data/clarification_scenarios.csv`, uses stratified row-level holdout and cross-validation, tunes maximum depth/minimum leaf/split sizes, and writes:

- `backend/app/ai/ml/artifacts/decision_tree.joblib`
- `backend/app/ai/ml/artifacts/evaluation.json`

The current starter dataset contains 70 manually authored scenarios across seven target classes. Its `scenario_group` values are unique per row, so group-level leakage protection cannot be claimed; training now uses stratified row-level splits. It is a small prototype dataset, not production user data. Report held-out metrics and the frequency baseline together; do not claim production generalisation. The classifier is advisory only and does not control question selection. The training workflow also publishes a short-lived GitHub Actions artifact for the model and evaluation report.

## Hybrid AI configuration

- Groq is the primary provider when `GROQ_API_KEY` is configured.
- Gemini is the fallback for text extraction/question generation when Groq is unavailable or fails.
- Gemini multimodal analysis describes visual reference cues from uploaded images. These observations are explicitly marked as suggestions, not confirmed client requirements.
- Google Cloud Vision OCR extracts text from images and scanned PDF pages when `GOOGLE_APPLICATION_CREDENTIALS` is configured.
- Digital PDFs are parsed with PyMuPDF and do not need OCR. Scanned pages use Google Cloud Vision when configured, with Gemini multimodal transcription as a fallback. Embedded PDF images can be OCR'd and visually described; visual descriptions are suggestions, not approved scope.
- Model names are configurable through `GROQ_MODEL`, `GEMINI_MODEL` and `GEMINI_VISION_MODEL`.

All provider credentials must remain server-side; never expose them through Vite/browser environment variables.

## AI analysis endpoint

Authenticated project members can call:

`POST /api/projects/{project_id}/ai/analyse`

Example body:

```json
{
  "project_domain": "website",
  "request_text": "Build a modern bakery website where customers can browse products and order online.",
  "source_id": "request-text",
  "decision_context": [],
  "answered_categories": [],
  "deferred_categories": [],
  "not_applicable_categories": [],
  "question_budget": 3
}
```

The endpoint also processes uploaded project attachments. The response contains validated requirement candidates, source-linked quotations, ambiguity details, priority scores, relevant generated questions and source-processing warnings. If no material uncertainty remains, the client proceeds directly to scope review rather than being forced through generic questions. Unverified quotations are removed; visual-reference observations remain marked as model inference.

## Hybrid pipeline responsibilities

1. Ingestion: direct text, digital PDF text extraction, optional Cloud Vision OCR for scanned PDFs/images and optional Gemini visual-reference description.
2. LLM extraction: proposes structured requirements, ambiguity and unresolved details.
3. Pydantic validation: validates the extraction schema.
4. Evidence verification: checks each quotation against a preserved source segment and records exact character offsets/page references.
5. Decision Tree: predicts the next clarification category from structured features.
6. Eligibility filtering: excludes categories already answered, deferred or marked not applicable.
7. Priority scoring: ranks items using impact, uncertainty, dependency impact and delivery-blocking status.
8. LLM question generation: writes concise contextual questions; deterministic templates provide a constrained fallback.
9. Adaptive loop: client decisions are fed into the next pass; resolved/deferred categories are excluded.
10. Human oversight: clients and providers remain responsible for confirming or rejecting requirements.

## Existing collaboration routes

- POST /api/auth/register, POST /api/auth/login
- POST /api/projects, GET /api/projects, GET /api/projects/{id}
- GET /api/invitations/{code}, POST /api/invitations/{code}/access
- POST/GET /api/projects/{id}/briefs
- POST/GET /api/projects/{id}/submissions
- POST/GET /api/projects/{id}/messages
- GET/POST /api/projects/{id}/timeline
- POST/GET /api/projects/{id}/attachments
- POST /api/projects/{id}/ai/analyse
- POST /api/projects/{id}/ai/next
- GET /api/projects/{id}/scope
- GET /api/projects/{id}/scope/graph
- POST/GET /api/projects/{id}/scope/versions
- GET /api/projects/{id}/scope/export
- POST /api/projects/{id}/scope/approval
- POST /api/projects/{id}/invitation/regenerate
- GET /api/projects/{id}/ai/history
- GET/POST /api/projects/{id}/ai/decisions
- PATCH /api/projects/{id}/status

## Tests

```powershell
cd backend
pytest -q
```

## Remaining MVP/production work

- Multimodal visual interpretation of embedded images on PDF pages and richer document formats.
- More labelled, independently reviewed real-world scenarios and repeated evaluation before making generalisation claims.
- Migrations, invitation expiry, email verification, malware scanning, rate limits, audit logs, token rotation, private object storage and a privacy deletion workflow.
