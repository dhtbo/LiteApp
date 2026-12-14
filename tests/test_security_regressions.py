"""安全回归：使用隔离目录，不触碰项目 data/ 与 .env。"""
from pathlib import Path
import re
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "test-only-strong-password")
    monkeypatch.setattr(settings, "N8N_API_KEY", "test-secret-not-for-response")
    monkeypatch.setattr(settings, "AGENT_PROXY_ALLOWED_HOSTS", "api.example.com")
    monkeypatch.setattr("app.api.system._update_env_file", lambda *_: None)
    with TestClient(app) as test_client:
        yield test_client


def test_config_requires_admin_and_never_returns_key(client):
    assert client.get("/api/system/config").status_code == 401
    login = client.post("/api/auth/login", json={"password": settings.ADMIN_PASSWORD})
    assert login.status_code == 200
    token = login.json()["token"]
    headers = {"X-Admin-Token": token}
    assert client.get("/api/system/config", headers=headers).json()["n8n_api_key"] == ""
    assert client.post("/api/system/config", json={"n8n_api_key": ""}, headers=headers).status_code == 200
    assert settings.N8N_API_KEY == "test-secret-not-for-response"
    assert client.post("/api/system/config", json={"n8n_api_key": "test-new-secret"}, headers=headers).json()["n8n_api_key"] == ""
    assert client.get("/api/system/config", headers=headers).json()["n8n_api_key"] == ""
    assert client.get("/api/auth/status", headers={"X-Admin-Token": settings.ADMIN_PASSWORD}).json()["authenticated"] is False


def test_proxy_auth_and_target_restrictions(client):
    route = "/api/agent/proxy-call"
    assert client.post(route, json={"url": "https://api.example.com"}).status_code == 401
    token = client.post("/api/auth/login", json={"password": settings.ADMIN_PASSWORD}).json()["token"]
    headers = {"X-Admin-Token": token}
    for target in ("http://api.example.com", "https://localhost", "https://127.0.0.1",
                   "https://api.example.com.evil.test", "https://user:pass@api.example.com",
                   "https://api.example.com:8443", "https://api.example.com:invalid"):
        assert client.post(route, json={"url": target}, headers=headers).status_code == 403


def test_missing_admin_password_disables_login(client, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "")
    assert client.post("/api/auth/login", json={"password": "any-password"}).status_code == 503
    assert client.get("/api/system/config").status_code == 503


def test_remote_mcp_is_not_mounted_by_default(client):
    assert not settings.ENABLE_REMOTE_MCP
    assert client.get("/api/health").json()["mcp_sse"] == "disabled"
    assert client.get("/mcp/sse").status_code == 404


def test_site_html_is_sandboxed(client):
    response = client.get("/s/welcome-timer/")
    assert response.status_code == 200
    assert "sandbox" in response.headers["content-security-policy"]
    assert "allow-same-origin" not in response.headers["content-security-policy"]


def test_public_ui_has_no_embedded_jwt():
    ui = (Path(__file__).resolve().parent.parent / "app/static_ui/index.html").read_text(encoding="utf-8")
    assert not re.search(r"eyJhbGciOi[\w-]+\.eyJ[\w-]+\.[\w-]+", ui)
    assert 'sandbox="allow-scripts allow-modals allow-forms allow-popups"' in ui


def test_generated_page_has_no_server_key(client):
    token = client.post("/api/auth/login", json={"password": settings.ADMIN_PASSWORD}).json()["token"]
    response = client.post("/api/generator/agent", headers={"X-Admin-Token": token}, json={
        "title": "test agent", "tools": [{"name": "example", "label": "example",
        "endpoint": "https://api.example.com", "headers": {"X-Key": "test-private-tool-key"}}]
    })
    assert response.status_code == 200
    html = response.json()["html_content"]
    assert settings.N8N_API_KEY not in html
    assert "test-private-tool-key" not in html
