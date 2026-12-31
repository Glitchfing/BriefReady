"""Project-scope workflow endpoints.

These routes build on the existing AIAnalysis, DecisionEvent, Project and Event
records so existing SQLite databases do not need a destructive migration.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

router = APIRouter()

class ApprovalIn(BaseModel):
    action: str = Field(pattern="^(request_client_approval|approve|request_changes)$")
    note: str = Field(default="", max_length=2000)

@router.post("/api/projects/{pid}/ai/next")
async def next_adaptive_question(pid: int, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                                 s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import AIAnalysis, DecisionEvent, Event, access, event
    from app.ai.schemas import AnalyseRequest
    from app.ai.ingestion import extract_source_file
    from app.main import Attachment, UPLOAD_DIR, ai_pipeline

    access(pid, w, s)
    latest = s.scalar(select(AIAnalysis).where(AIAnalysis.project_id == pid)
                      .order_by(AIAnalysis.created_at.desc()).limit(1))
    if latest is None:
        raise HTTPException(409, "Run the initial project analysis before requesting the next question.")

    decisions = s.scalars(select(DecisionEvent).where(DecisionEvent.project_id == pid)
                          .order_by(DecisionEvent.created_at)).all()
    answered = sorted({d.category for d in decisions if d.decision_state in {"answered", "edited", "rejected"}})
    deferred = sorted({d.category for d in decisions if d.decision_state == "deferred"})
    context = [f"{d.category}: {d.question} -> {d.response} [{d.decision_state}]" for d in decisions]
    segments, warnings = [], []
    for attachment in s.scalars(select(Attachment).where(Attachment.project_id == pid)).all():
        path = UPLOAD_DIR / attachment.stored_name
        if path.is_file():
            extracted, notes = extract_source_file(path, "attachment-" + str(attachment.id), attachment.content_type)
            segments.extend(extracted)
            warnings.extend(notes)
    request = AnalyseRequest(
        project_domain="other",
        request_text=latest.request_text,
        source_id="adaptive-request-" + str(pid),
        decision_context=context,
        answered_categories=answered,
        deferred_categories=deferred,
        question_budget=7,
    )
    try:
        result = await ai_pipeline.analyse(request, segments, warnings)
    except Exception as exc:
        raise HTTPException(503, "Adaptive analysis failed: " + str(exc))
    row = AIAnalysis(project_id=pid, request_text=latest.request_text,
                     result_json=result.model_dump_json(), provider=result.provider, created_by=w["role"])
    s.add(row)
    s.flush()
    result.analysis_id = row.id
    row.result_json = result.model_dump_json()
    event(s, pid, "adaptive_analysis", "Clarification updated",
          f"Re-evaluated after {len(decisions)} recorded decisions; {len(result.questions)} next questions.", w["role"])
    s.commit()
    return result.model_dump(mode="json")

@router.get("/api/projects/{pid}/scope")
def project_scope(pid: int, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                  s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import AIAnalysis, DecisionEvent, Event, access
    access(pid, w, s)
    analysis = s.scalar(select(AIAnalysis).where(AIAnalysis.project_id == pid)
                        .order_by(AIAnalysis.created_at.desc()).limit(1))
    decisions = s.scalars(select(DecisionEvent).where(DecisionEvent.project_id == pid)
                          .order_by(DecisionEvent.created_at)).all()
    events = s.scalars(select(Event).where(Event.project_id == pid, Event.event_type.like("scope_%"))
                       .order_by(Event.created_at)).all()
    extraction = {}
    if analysis:
        import json
        extraction = json.loads(analysis.result_json).get("extraction", {})
    requirements = []
    for item in extraction.get("requirements", []):
        requirements.append({**item, "review_status": item.get("status", "candidate")})
    return {
        "project_id": pid,
        "summary": extraction.get("summary", ""),
        "requirements": requirements,
        "decisions": [{"id": d.id, "category": d.category, "question": d.question,
                       "response": d.response, "state": d.decision_state, "created_by": d.created_by}
                      for d in decisions],
        "approval_events": [{"type": e.event_type, "note": e.description, "actor": e.actor_role,
                             "created_at": e.created_at} for e in events],
    }

@router.get("/api/projects/{pid}/scope/graph")
def scope_graph(pid: int, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import AIAnalysis, access
    import json
    access(pid, w, s)
    analysis = s.scalar(select(AIAnalysis).where(AIAnalysis.project_id == pid)
                        .order_by(AIAnalysis.created_at.desc()).limit(1))
    requirements = json.loads(analysis.result_json).get("extraction", {}).get("requirements", []) if analysis else []
    nodes = [{"id": r.get("requirement_id"), "label": r.get("statement"),
              "category": r.get("category"), "status": r.get("status", "candidate")}
             for r in requirements]
    # Keep inferred links conservative: only create edges where one requirement
    # explicitly names another requirement's key phrase.
    edges = []
    for source in requirements:
        source_text = (source.get("statement", "") + " " + " ".join(source.get("constraints", []))).lower()
        for target in requirements:
            if source is target:
                continue
            target_words = [x for x in target.get("statement", "").lower().split() if len(x) > 5]
            if any(word in source_text for word in target_words[:3]):
                edges.append({"source": source.get("requirement_id"), "target": target.get("requirement_id"),
                              "relationship": "possible_dependency", "inferred": True})
    return {"nodes": nodes, "edges": edges, "note": "Edges are heuristic suggestions and require human review."}

@router.post("/api/projects/{pid}/scope/approval")
def scope_approval(pid: int, x: ApprovalIn, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                   s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import Event, access, event
    access(pid, w, s)
    if x.action == "request_client_approval" and w["role"] != "provider":
        raise HTTPException(403, "Only the provider can request client approval.")
    if x.action in {"approve", "request_changes"} and w["role"] != "client":
        raise HTTPException(403, "Only the client can approve the submitted scope or request changes.")
    kind = "scope_" + x.action
    title = {"request_client_approval": "Scope submitted for client approval",
             "approve": "Client approved the project scope",
             "request_changes": "Client requested scope changes"}[x.action]
    event(s, pid, kind, title, x.note or title, w["role"])
    s.commit()
    return {"project_id": pid, "action": x.action, "status": {
        "request_client_approval": "awaiting_client_approval",
        "approve": "client_approved",
        "request_changes": "changes_requested",
    }[x.action]}
