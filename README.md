# BriefReady

BriefReady converts informal project requests into evidence-linked requirements and a structured, shared project scope. The current MVP combines a React/Vite client experience, a FastAPI collaboration backend, a hybrid LLM extraction/question-generation layer, deterministic source verification and a task-specific scikit-learn Decision Tree for clarification-category selection.

## Current implementation

- Provider registration/login and invitation-based client access.
- Project workspaces, brief rounds, submissions, messages, attachments and timeline records.
- Groq-first LLM adapter with Gemini fallback (server-side API keys).
- Pydantic-validated requirement extraction.
- Exact source-quote verification against the original request text.
- Supervised Decision Tree classifier for seven clarification categories.
- Weighted priority scoring and adaptive question re-selection after client responses.
- Automated backend tests and frontend production build checks.

## Setup

Frontend:

```bash
npm install
npm run dev
```

Backend (Python 3.11 recommended):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
$env:PYTHONPATH="backend"
$env:JWT_SECRET="replace-with-a-long-random-secret"
$env:GROQ_API_KEY="your-groq-key"
# Optional fallback:
$env:GEMINI_API_KEY="your-gemini-key"
python -m app.ai.ml.train
uvicorn app.main:app --app-dir backend --reload
```

The training command writes the Decision Tree artifact and an evaluation report to `backend/app/ai/ml/artifacts/`. The initial dataset has 42 manually authored scenarios. Its metrics are prototype validation only and must not be represented as production generalisation.

See [backend/README.md](backend/README.md) for API routes, model training, evaluation and current MVP limitations.

## Important boundary

The AI analysis endpoint currently analyses text and additional typed context. PDF extraction, image OCR, multimodal visual interpretation, persisted AI decision-event history and embedding-based retrieval are still integration work. AI-generated requirements remain candidates until a human confirms them.
