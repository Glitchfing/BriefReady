# BriefReady

**Turn an informal project idea into a clear, evidence-backed project scope.**

BriefReady is a collaborative project-scoping platform for service providers and clients. It takes an unstructured project request, extracts candidate requirements with source evidence, asks adaptive clarification questions, and helps both sides review and approve a shared scope.

## Live deployments

| Component | Platform | Link |
|---|---|---|
| Frontend | Vercel | [Open BriefReady](https://brief-ready-ok5f.vercel.app/) |
| Backend API | Render | [Open API service](https://briefready-api-ubbo.onrender.com) |

The frontend communicates with the FastAPI backend through the `VITE_API_URL` environment variable. The backend keeps LLM credentials server-side.

## What it does

- **Provider and client access:** Provider registration/login and invitation-based client access.
- **Project workspaces:** Manage project briefs, submissions, messages, attachments and timeline events.
- **AI-assisted requirement extraction:** Convert informal descriptions and documents into structured requirement candidates.
- **Evidence-linked results:** Verify exact source quotations and retain source IDs, text offsets and PDF page references.
- **Adaptive clarification:** Generate follow-up questions based on unresolved details and previously saved client decisions.
- **Collaborative scope review:** Review requirement candidates, inspect suggested dependencies, request approval or changes, and retain approval events.
- **Document processing:** Extract searchable PDF text with PyMuPDF; optionally use Google Cloud Vision OCR for scanned PDFs and image text.
- **Visual-reference assistance:** Optional Gemini multimodal descriptions are labelled as suggestions, not confirmed requirements.

> AI-generated requirements and dependency suggestions are not automatically agreed scope. Human review and mutual approval remain essential.

## AI and machine-learning workflow

BriefReady uses a hybrid LLM and machine-learning approach:

1. **LLM extraction:** A Groq-first adapter, with Gemini fallback, extracts candidate requirements and generates clarification questions. Pydantic validation checks the structured output.
2. **Evidence verification:** Extracted quotations are checked against source text, with source identifiers, offsets and PDF page references retained.
3. **Evidence retrieval:** Gemini embeddings support top-k evidence retrieval, with a TF-IDF fallback for longer source documents.
4. **Adaptive clarification:** Saved client decisions are loaded before the next analysis. Already answered or deferred categories are excluded so the next question can focus on remaining uncertainty.
5. **Decision Tree support:** A task-specific scikit-learn Decision Tree covers seven clarification categories. It is trained and evaluated with grouped validation, hyperparameter tuning and a baseline comparison. It is advisory; requirement categories and unresolved details drive question selection.
6. **Scope review:** Candidate requirements, decision history and approval events are made available to the provider and client.

The starter ML dataset contains 70 manually authored scenarios across seven classes. Its evaluation is prototype validation only and should not be interpreted as evidence of production generalisation.

## Technology stack

| Layer | Technologies |
|---|---|
| Frontend | React, Vite |
| Backend | Python, FastAPI, Pydantic |
| LLM integration | Groq, Gemini |
| ML | scikit-learn, Decision Tree, TF-IDF |
| Document processing | PyMuPDF, optional Google Cloud Vision OCR |
| Retrieval | Gemini embeddings, top-k retrieval |
| Deployment | Vercel, Render |

## Run locally

### Prerequisites

- Node.js and npm
- Python 3.11 recommended

### 1. Clone the repository

```bash
git clone https://github.com/Glitchfing/BriefReady.git
cd BriefReady
```

### 2. Start the frontend

From the repository root:

```bash
npm install
npm run dev
```

For local development, configure the backend URL in the frontend environment file:

```dotenv
VITE_API_URL=http://localhost:8000
```

### 3. Start the backend

From the repository root, in Windows PowerShell:

```powershell
py -3.11 -m venv backend/.venv
backend/.venv/Scripts/Activate.ps1
python -m pip install -r backend/requirements.txt

$env:PYTHONPATH="backend"
$env:JWT_SECRET="replace-with-a-long-random-secret"
$env:GROQ_API_KEY="your-groq-key"

# Optional Gemini fallback and visual analysis
$env:GEMINI_API_KEY="your-gemini-key"

# Optional Google Cloud Vision OCR credentials
$env:GOOGLE_APPLICATION_CREDENTIALS="backend/secrets/google-vision-service-account.json"

python -m app.ai.ml.train
uvicorn app.main:app --app-dir backend --reload
```

The API runs locally at `http://localhost:8000`. Keep real secrets and service-account credentials out of source control.

Training writes the model and evaluation report to `backend/app/ai/ml/artifacts/`.

## API workflow

The adaptive clarification flow uses these endpoints:

- `POST /api/projects/{id}/ai/decisions` — persist a client decision.
- `POST /api/projects/{id}/ai/next` — re-run analysis and generate the next adaptive question.
- `GET /api/projects/{id}/scope` — retrieve requirement candidates, decision history and scope approval events.
- `GET /api/projects/{id}/scope/graph` — retrieve requirement nodes and heuristic dependency suggestions.
- `POST /api/projects/{id}/scope/approval` — request scope approval, approve, or request changes.

See [backend/README.md](backend/README.md) for API details, configuration, training methodology and known limitations.

## Deployment configuration

### Vercel — frontend

- Framework preset: **Vite**
- Root directory: repository root (`./`)
- Build command: `npm run build`
- Output directory: `dist`
- Environment variable:

```dotenv
VITE_API_URL=https://briefready-api-ubbo.onrender.com
```

### Render — backend

The backend service is deployed from the `backend` directory.

- Runtime: **Python 3**
- Root directory: `backend`
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Configure the required database and application environment variables in Render.
- Set `CORS_ORIGINS` to the exact Vercel frontend origin: `https://brief-ready-ok5f.vercel.app`.
- Add at least one server-side LLM key: `GROQ_API_KEY` or `GEMINI_API_KEY`.

Never expose LLM provider keys in frontend or Vercel client-side variables.

## Current limitations

- Embedded-image interpretation inside PDFs and broader document-format support remain areas for improvement.
- Dependency graph edges are heuristic suggestions and need human review.
- Scope approval records requests, approvals and change requests, but does not yet provide a complete immutable signature/version protocol or provider counter-approval.
- Some demonstration dashboard cards and workspace settings still need fully account-wide API-backed data.
- Production hardening still includes malware scanning, production object storage, invitation expiry and production secret management.
- The starter Decision Tree dataset is small and requires a larger, independently reviewed dataset before drawing generalisation conclusions.

## Repository

[Glitchfing/BriefReady](https://github.com/Glitchfing/BriefReady)
