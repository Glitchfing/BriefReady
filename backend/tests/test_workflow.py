import os, sys, uuid
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ["DATABASE_URL"] = "sqlite:///./briefready_workflow_test.db"
os.environ["JWT_SECRET"] = "workflow-test-secret"

from app.main import app, AIAnalysis, SessionLocal  # noqa: E402

def test_scope_approval_is_role_restricted_and_recorded():
    with TestClient(app) as client:
        email = "provider-" + uuid.uuid4().hex + "@example.com"
        registered = client.post("/api/auth/register", json={
            "name": "Workflow Provider", "email": email, "password": "safe-test-password"
        })
        provider = {"Authorization": "Bearer " + registered.json()["access_token"]}
        project = client.post("/api/projects", headers=provider, json={"name": "Scope workflow test"}).json()
        joined = client.post("/api/invitations/" + project["invite_code"] + "/access",
                             json={"name": "Workflow Client"})
        client_headers = {"Authorization": "Bearer " + joined.json()["access_token"]}
        pid = project["id"]
        with SessionLocal() as session:
            session.add(AIAnalysis(
                project_id=pid,
                request_text="Build a project website with a contact form.",
                result_json='{"extraction":{"summary":"Project website scope","requirements":[{"requirement_id":"REQ-001","statement":"Visitors can submit a contact form.","category":"core_functionality","ambiguity_type":"missing","unresolved_details":["Where should messages be delivered?"],"evidence":[],"status":"candidate"}]}}',
                provider="test", created_by="client",
            ))
            session.commit()
        version = client.post(f"/api/projects/{pid}/scope/versions", headers=provider)
        assert version.status_code == 201
        assert version.json()["version"] == 1
        exported = client.get(f"/api/projects/{pid}/scope/export", headers=provider)
        assert exported.status_code == 200
        assert "## Deliverables" in exported.text
        assert "## Acceptance criteria" in exported.text
        assert "## Timeline and milestones" in exported.text
        assert "## Exclusions" in exported.text

        requested = client.post(f"/api/projects/{pid}/scope/approval", headers=provider,
                                json={"action": "request_client_approval", "note": "Please review."})
        assert requested.status_code == 200
        assert requested.json()["status"] == "awaiting_client_approval"

        forbidden = client.post(f"/api/projects/{pid}/scope/approval", headers=provider,
                                json={"action": "approve"})
        assert forbidden.status_code == 403

        approved = client.post(f"/api/projects/{pid}/scope/approval", headers=client_headers,
                               json={"action": "approve", "note": "Reviewed and approved."})
        assert approved.status_code == 200
        assert approved.json()["status"] == "client_approved"

        scope = client.get(f"/api/projects/{pid}/scope", headers=provider)
        assert scope.status_code == 200
        assert [row["type"] for row in scope.json()["approval_events"]] == [
            "scope_version_created", "scope_request_client_approval", "scope_approve"
        ]

def test_scope_graph_is_available_without_analysis():
    with TestClient(app) as client:
        email = "provider-" + uuid.uuid4().hex + "@example.com"
        registered = client.post("/api/auth/register", json={
            "name": "Graph Provider", "email": email, "password": "safe-test-password"
        })
        headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
        project = client.post("/api/projects", headers=headers, json={"name": "Graph test"}).json()
        graph = client.get(f"/api/projects/{project['id']}/scope/graph", headers=headers)
        assert graph.status_code == 200
        assert graph.json()["nodes"] == []
        assert graph.json()["edges"] == []
