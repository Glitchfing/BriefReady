import os, sys, uuid
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ['DATABASE_URL'] = 'sqlite:///./briefready_test.db'
os.environ['JWT_SECRET'] = 'test-secret-only'

from app.main import app  # noqa: E402

@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c

def provider_and_project(client):
    email = 'provider-' + uuid.uuid4().hex + '@example.com'
    r = client.post('/api/auth/register', json={'name':'Test Provider','email':email,'password':'safe-test-password'})
    assert r.status_code == 201, r.text
    headers = {'Authorization':'Bearer ' + r.json()['access_token']}
    p = client.post('/api/projects', headers=headers, json={'name':'Bakery website','category':'Web Development','client_name':'Test Client'})
    assert p.status_code == 201, p.text
    return headers, p.json()

def test_provider_client_brief_and_shared_records(client):
    provider_headers, project = provider_and_project(client)
    code = project['invite_code']
    assert client.get('/api/invitations/' + code).status_code == 200
    joined = client.post('/api/invitations/' + code + '/access', json={'name':'Test Client'})
    assert joined.status_code == 200
    client_headers = {'Authorization':'Bearer ' + joined.json()['access_token']}
    brief = client.post('/api/projects/' + str(project['id']) + '/briefs', headers=client_headers, json={'description':'Build a responsive bakery website with product listings and prices.'})
    assert brief.status_code == 201
    assert brief.json()['round'] == 1
    message = client.post('/api/projects/' + str(project['id']) + '/messages', headers=client_headers, json={'body':'Please include product prices.'})
    assert message.status_code == 201
    messages = client.get('/api/projects/' + str(project['id']) + '/messages', headers=provider_headers)
    assert messages.status_code == 200
    assert messages.json()[0]['body'] == 'Please include product prices.'
    timeline = client.get('/api/projects/' + str(project['id']) + '/timeline', headers=provider_headers)
    assert timeline.status_code == 200
    assert any(row['event_type'] == 'brief_submitted' for row in timeline.json())

def test_client_cannot_access_another_project(client):
    provider_headers, project = provider_and_project(client)
    other = client.post('/api/projects', headers=provider_headers, json={'name':'Second project','category':'Other'})
    assert other.status_code == 201
    joined = client.post('/api/invitations/' + project['invite_code'] + '/access', json={'name':'Client'})
    client_headers = {'Authorization':'Bearer ' + joined.json()['access_token']}
    denied = client.get('/api/projects/' + str(other.json()['id']), headers=client_headers)
    assert denied.status_code == 403


def test_ai_decision_event_is_persisted_and_project_scoped(client):
    provider_headers, project = provider_and_project(client)
    joined = client.post('/api/invitations/' + project['invite_code'] + '/access', json={'name':'Decision Client'})
    client_headers = {'Authorization':'Bearer ' + joined.json()['access_token']}
    saved = client.post(
        '/api/projects/' + str(project['id']) + '/ai/decisions',
        headers=client_headers,
        json={
            'category':'visual_design',
            'question':'Which visual direction should the project follow?',
            'response':'Minimal and modern',
            'decision_state':'answered',
        },
    )
    assert saved.status_code == 201, saved.text
    history = client.get('/api/projects/' + str(project['id']) + '/ai/decisions', headers=provider_headers)
    assert history.status_code == 200
    assert history.json()[0]['response'] == 'Minimal and modern'
    assert history.json()[0]['decision_state'] == 'answered'


def test_provider_can_regenerate_expired_or_shared_invitation(client):
    provider_headers, project = provider_and_project(client)
    original_code = project["invite_code"]
    regenerated = client.post(
        f"/api/projects/{project['id']}/invitation/regenerate",
        headers=provider_headers,
    )
    assert regenerated.status_code == 200
    new_code = regenerated.json()["invite_code"]
    assert new_code != original_code
    assert client.get("/api/invitations/" + original_code).status_code == 404
    assert client.get("/api/invitations/" + new_code).status_code == 200


def test_provider_settings_persist(client):
    email = "settings-" + uuid.uuid4().hex + "@example.com"
    registered = client.post("/api/auth/register", json={
        "name": "Settings Provider", "email": email, "password": "safe-test-password"
    })
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    saved = client.patch("/api/settings", headers=headers, json={
        "name": "Updated Provider", "workspace_name": "Northstar Studio"
    })
    assert saved.status_code == 200
    assert saved.json()["name"] == "Updated Provider"
    assert saved.json()["workspace_name"] == "Northstar Studio"
    restored = client.get("/api/settings", headers=headers)
    assert restored.status_code == 200
    assert restored.json()["workspace_name"] == "Northstar Studio"


def test_upload_rejects_unsupported_and_mismatched_files(client):
    provider_headers, project = provider_and_project(client)
    unsupported = client.post(
        f"/api/projects/{project['id']}/attachments",
        headers=provider_headers,
        files=[("files", ("payload.exe", b"not allowed", "application/octet-stream"))],
    )
    assert unsupported.status_code == 415
    mismatched = client.post(
        f"/api/projects/{project['id']}/attachments",
        headers=provider_headers,
        files=[("files", ("fake.pdf", b"not a pdf", "application/pdf"))],
    )
    assert mismatched.status_code == 415
