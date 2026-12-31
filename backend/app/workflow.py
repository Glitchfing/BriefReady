"""Evidence-linked scope, versioning, adaptive clarification and approval routes."""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session

router = APIRouter()


class ApprovalIn(BaseModel):
    action: str = Field(pattern="^(request_client_approval|approve|request_changes)$")
    note: str = Field(default="", max_length=2000)


def _deps():
    from app.main import identity, db
    return Depends(identity), Depends(db)


@router.post("/api/projects/{pid}/ai/next")
async def next_adaptive_question(pid: int, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                                 s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import AIAnalysis, DecisionEvent, Event, Attachment, UPLOAD_DIR, ai_pipeline, access, event
    from app.ai.schemas import AnalyseRequest
    from app.ai.ingestion import extract_source_file

    project = access(pid, w, s)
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
        project_domain=project.category or "other",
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
        raise HTTPException(503, "Adaptive analysis failed: " + type(exc).__name__)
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


def _scope_payload(pid: int, w, s: Session):
    from app.main import AIAnalysis, DecisionEvent, Event, ScopeVersion, access
    access(pid, w, s)
    analysis = s.scalar(select(AIAnalysis).where(AIAnalysis.project_id == pid)
                        .order_by(AIAnalysis.created_at.desc()).limit(1))
    decisions = s.scalars(select(DecisionEvent).where(DecisionEvent.project_id == pid)
                          .order_by(DecisionEvent.created_at)).all()
    events = s.scalars(select(Event).where(Event.project_id == pid, Event.event_type.like("scope_%"))
                       .order_by(Event.created_at)).all()
    extraction = json.loads(analysis.result_json).get("extraction", {}) if analysis else {}
    requirements = [{**item, "review_status": item.get("status", "candidate")}
                    for item in extraction.get("requirements", [])]
    latest_version = s.scalar(select(ScopeVersion).where(ScopeVersion.project_id == pid)
                              .order_by(ScopeVersion.version.desc()).limit(1))
    return {
        "project_id": pid,
        "summary": extraction.get("summary", ""),
        "requirements": requirements,
        "decisions": [{"id": d.id, "category": d.category, "question": d.question,
                       "response": d.response, "state": d.decision_state, "created_by": d.created_by,
                       "created_at": d.created_at} for d in decisions],
        "approval_events": [{"type": e.event_type, "note": e.description, "actor": e.actor_role,
                             "created_at": e.created_at} for e in events],
        "latest_version": latest_version.version if latest_version else None,
    }


@router.get("/api/projects/{pid}/scope")
def project_scope(pid: int, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                  s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    return _scope_payload(pid, w, s)


@router.post("/api/projects/{pid}/scope/versions", status_code=201)
def create_scope_version(pid: int, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                         s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import ScopeVersion, access, event
    access(pid, w, s)
    if w["role"] != "provider":
        raise HTTPException(403, "Only the provider can create a scope version.")
    payload = _scope_payload(pid, w, s)
    if not payload["requirements"]:
        raise HTTPException(409, "Run requirement analysis before creating a scope version.")
    version = (s.scalar(select(func.max(ScopeVersion.version)).where(ScopeVersion.project_id == pid)) or 0) + 1
    snapshot = {
        "project_id": pid, "version": version, "summary": payload["summary"],
        "requirements": payload["requirements"], "decisions": payload["decisions"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    row = ScopeVersion(project_id=pid, version=version,
                       snapshot_json=json.dumps(snapshot, default=str), created_by=w["role"])
    s.add(row)
    event(s, pid, "scope_version_created", f"Scope version {version} created",
          f"Immutable snapshot created by {w['role']}.", w["role"])
    s.commit()
    return {"id": row.id, "version": version, "snapshot": snapshot}


@router.get("/api/projects/{pid}/scope/versions")
def list_scope_versions(pid: int, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                        s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import ScopeVersion, access
    access(pid, w, s)
    rows = s.scalars(select(ScopeVersion).where(ScopeVersion.project_id == pid)
                     .order_by(ScopeVersion.version.desc())).all()
    return [{"id": row.id, "version": row.version, "created_by": row.created_by,
             "created_at": row.created_at, "snapshot": json.loads(row.snapshot_json)} for row in rows]


@router.get("/api/projects/{pid}/scope/export")
def export_scope(pid: int, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                 s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import Project, access
    project = access(pid, w, s)
    payload = _scope_payload(pid, w, s)
    lines = [f"# Project Scope — {project.name}", "", f"Project reference: {project.invite_code}",
             "", "## Summary", payload["summary"] or "No AI summary available.", "",
             "## Requirements"]
    if payload["requirements"]:
        for req in payload["requirements"]:
            lines.extend([f"### {req.get('requirement_id', 'Requirement')} — {req.get('category', 'Uncategorised')}",
                          req.get("statement", ""), f"- Status: {req.get('review_status', 'candidate')}",
                          f"- Ambiguity: {req.get('ambiguity_type', 'unknown')}"])
            for evidence in req.get("evidence", []):
                lines.append(f"- Evidence ({evidence.get('source_id', 'source')}): “{evidence.get('quote', '')}”")
            if req.get("unresolved_details"):
                lines.append("- Unresolved: " + "; ".join(req["unresolved_details"]))
            lines.append("")
    else:
        lines.append("No requirements have been extracted yet.")
    lines.extend(["## Client decisions", ""])
    for decision in payload["decisions"]:
        lines.append(f"- **{decision['category']}** — {decision['question']}  ")
        lines.append(f"  Decision: {decision['response']} ({decision['state']})")
    if not payload["decisions"]:
        lines.append("No clarification decisions recorded.")
    def category_items(category):
        return [req for req in payload["requirements"] if req.get("category") == category]

    lines.extend(["", "## Functional and operational scope", ""])
    for category in ("core_functionality", "user_roles", "payment_fulfilment", "content_assets", "visual_design"):
        items = category_items(category)
        if items:
            lines.append(f"### {category.replace('_', ' ').title()}")
            lines.extend([f"- {item.get('statement', '')} [{item.get('status', 'candidate')}]" for item in items])
            lines.append("")

    lines.extend(["## Deliverables", ""])
    deliverables = category_items("core_functionality") + category_items("content_assets")
    if deliverables:
        lines.extend([f"- {item.get('statement', '')} (candidate; confirm as a deliverable)" for item in deliverables])
    else:
        lines.append("No deliverables have been explicitly agreed yet.")

    lines.extend(["", "## Acceptance criteria", ""])
    acceptance = category_items("acceptance_criteria")
    if acceptance:
        lines.extend([f"- {item.get('statement', '')}" for item in acceptance])
    else:
        lines.append("Acceptance criteria are not yet specified. Agree observable tests or sign-off conditions before delivery.")

    lines.extend(["", "## Timeline and milestones", ""])
    schedule = category_items("schedule")
    if schedule:
        lines.extend([f"- {item.get('statement', '')}" for item in schedule])
    else:
        lines.append("No deadline or milestone schedule has been explicitly agreed.")

    lines.extend(["", "## Exclusions", "",
                  "No exclusions have been explicitly recorded. The parties should list out-of-scope work before approval.",
                  "", "## Open decisions and assumptions", ""])
    open_items = [req for req in payload["requirements"] if req.get("unresolved_details")]
    for req in open_items:
        lines.append(f"- {req.get('requirement_id')}: " + "; ".join(req.get("unresolved_details", [])))
    deferred = [decision for decision in payload["decisions"] if decision.get("state") == "deferred"]
    for decision in deferred:
        lines.append(f"- Deferred {decision['category']}: {decision['question']} — {decision['response']}")
    if not open_items and not deferred:
        lines.append("No unresolved items were recorded in the latest analysis.")

    lines.extend(["", "## Roles and responsibilities", ""])
    roles = category_items("user_roles")
    if roles:
        lines.extend([f"- {item.get('statement', '')}" for item in roles])
    else:
        lines.append("Project roles and responsibilities are not yet explicitly defined.")

    lines.extend(["", "## Approval and version", "",
                  f"Latest saved scope version: {payload['latest_version'] or 'Not versioned'}.",
                  "Only client/provider decisions and source-supported candidate requirements are shown above. "
                  "AI suggestions are not automatically accepted. Timeline, pricing, acceptance criteria and "
                  "exclusions must be agreed where not explicitly specified."])
    return PlainTextResponse("\n".join(lines), media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="briefready-scope-{pid}.md"'})


@router.get("/api/projects/{pid}/scope/graph")
def scope_graph(pid: int, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import AIAnalysis, access
    access(pid, w, s)
    analysis = s.scalar(select(AIAnalysis).where(AIAnalysis.project_id == pid)
                        .order_by(AIAnalysis.created_at.desc()).limit(1))
    requirements = json.loads(analysis.result_json).get("extraction", {}).get("requirements", []) if analysis else []
    nodes = [{"id": r.get("requirement_id"), "label": r.get("statement"),
              "category": r.get("category"), "status": r.get("status", "candidate")} for r in requirements]
    edges = []
    dependency_terms = ("depends on", "requires", "after", "before", "once", "prerequisite")
    for source in requirements:
        text = (source.get("statement", "") + " " + " ".join(source.get("constraints", []))).lower()
        if any(term in text for term in dependency_terms):
            for target in requirements:
                if target is source:
                    continue
                words = [word for word in target.get("statement", "").lower().split() if len(word) > 5]
                if any(word in text for word in words):
                    edges.append({"source": source.get("requirement_id"), "target": target.get("requirement_id"),
                                  "relationship": "possible_dependency", "inferred": True,
                                  "review_required": True})
    return {"nodes": nodes, "edges": edges,
            "note": "Only explicit dependency language is suggested. All edges require human review."}


@router.post("/api/projects/{pid}/scope/approval")
def scope_approval(pid: int, x: ApprovalIn, w=Depends(__import__("app.main", fromlist=["identity"]).identity),
                   s: Session = Depends(__import__("app.main", fromlist=["db"]).db)):
    from app.main import Event, ScopeVersion, access, event
    access(pid, w, s)
    latest_version = s.scalar(select(ScopeVersion).where(ScopeVersion.project_id == pid)
                              .order_by(ScopeVersion.version.desc()).limit(1))
    if x.action == "request_client_approval":
        if w["role"] != "provider":
            raise HTTPException(403, "Only the provider can request client approval.")
        if latest_version is None:
            raise HTTPException(409, "Create a scope version before requesting approval.")
        kind = "scope_request_client_approval"
        title = f"Scope version {latest_version.version} submitted for client approval"
        note = f"version={latest_version.version}; {x.note or title}"
    else:
        if w["role"] != "client":
            raise HTTPException(403, "Only the client can approve the submitted scope or request changes.")
        if latest_version is None:
            raise HTTPException(409, "There is no versioned scope to review.")
        latest_event = s.scalar(select(Event).where(Event.project_id == pid,
                            Event.event_type.in_(["scope_request_client_approval", "scope_approve", "scope_request_changes"]))
                            .order_by(Event.id.desc()).limit(1))
        if latest_event is None or latest_event.event_type != "scope_request_client_approval":
            raise HTTPException(409, "The provider must submit the latest scope version for approval first.")
        if f"version={latest_version.version}" not in latest_event.description:
            raise HTTPException(409, "The submitted scope version is outdated. Ask the provider to submit the latest version.")
        kind = "scope_approve" if x.action == "approve" else "scope_request_changes"
        title = f"Client {'approved' if x.action == 'approve' else 'requested changes to'} scope version {latest_version.version}"
        note = f"version={latest_version.version}; {x.note or title}"
    event(s, pid, kind, title, note, w["role"])
    s.commit()
    return {"project_id": pid, "action": x.action,
            "version": latest_version.version if latest_version else None,
            "status": {"request_client_approval": "awaiting_client_approval",
                       "approve": "client_approved", "request_changes": "changes_requested"}[x.action]}
