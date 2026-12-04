"""E2E da barreira `validate` nas ferramentas legadas `update_screen_html` e `patch_screen_element`.

Cenários:
- default-off: `update_screen_html` sem `validate` grava HTML com `id` duplicado (byte idêntico ao de hoje);
- failure (a): `validate: true` recusa o mesmo HTML com 422 `{"code": "duplicate_id", "ids": [...]}` e a tela não muda;
- failure (b): `patch_screen_element` com `validate: true` que produz `id` duplicado também recusa;
- extra: `validate_screen_html` reporta `duplicate_id_count` sem perder o warning legado.
"""

import os
import secrets

import httpx
import pytest

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8091")

CLEAN_HTML = "<div id='alpha'>Alpha</div><div id='beta'>Beta</div>"
DUP_HTML = "<div id='x'>Um</div><div id='x'>Dois</div>"
DUP_HTML_OTHER = "<div id='y'>Um</div><div id='y'>Dois</div>"


def _stack_is_up() -> bool:
    try:
        return httpx.get(f"{BASE_URL}/api/health", timeout=2.0).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _stack_is_up(), reason=f"stack de homologação indisponível em {BASE_URL}"
)


async def _setup(client, html_content=CLEAN_HTML):
    """Registra usuário, cria projeto+tela e devolve (headers MCP, screen_id)."""
    email = f"mcp_dupgate_{secrets.token_hex(4)}@empresa.com"
    reg = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "name": "Dup Gate Tester",
            "organization_name": f"Org DupGate {secrets.token_hex(3)}",
        },
    )
    assert reg.status_code == 200, reg.text
    csrf = client.cookies.get("mockbird_csrf")
    if csrf:
        client.headers["X-CSRF-Token"] = csrf

    proj_res = await client.post(
        "/api/projects",
        json={"name": "Projeto Dup Gate", "description": "Cenários da barreira duplicate_id"},
    )
    assert proj_res.status_code == 200, proj_res.text
    project_id = proj_res.json()["id"]

    scr_res = await client.post(
        f"/api/projects/{project_id}/screens",
        json={"name": "Tela Dup Gate", "html_content": html_content, "viewport": "desktop"},
    )
    assert scr_res.status_code == 200, scr_res.text
    screen_id = scr_res.json()["id"]

    key_res = await client.post(
        "/api/mcp/keys",
        json={
            "name": "Chave Dup Gate",
            "project_ids": [project_id],
            "scopes": ["project:read", "project:write", "screen:read", "screen:write", "export:read"],
        },
    )
    assert key_res.status_code == 200, key_res.text
    headers = {"Authorization": f"Bearer {key_res.json()['raw_key']}"}
    return headers, screen_id


async def _get_screen(client, headers, screen_id):
    res = await client.post(
        "/mcp/tools/get_screen",
        headers=headers,
        json={"screen_id": screen_id, "include_html": True},
    )
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.asyncio
async def test_update_screen_html_default_off_stores_duplicate_id():
    """Sem `validate` o comportamento continua o de hoje: grava HTML com `id` duplicado."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        headers, screen_id = await _setup(client)

        res = await client.post(
            "/mcp/tools/update_screen_html",
            headers=headers,
            json={"screen_id": screen_id, "html_content": DUP_HTML, "change_summary": "dup sem gate"},
        )
        assert res.status_code == 200, res.text
        assert res.json()["status"] == "success"

        stored = await _get_screen(client, headers, screen_id)
        assert stored["html_content"] == DUP_HTML


@pytest.mark.asyncio
async def test_update_screen_html_validate_rejects_duplicate_id():
    """`validate: true` devolve 422 `duplicate_id` sobre REST e a tela permanece intacta."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        headers, screen_id = await _setup(client)

        baseline = await client.post(
            "/mcp/tools/update_screen_html",
            headers=headers,
            json={"screen_id": screen_id, "html_content": CLEAN_HTML, "change_summary": "baseline"},
        )
        assert baseline.status_code == 200, baseline.text
        before = await _get_screen(client, headers, screen_id)
        assert before["html_content"] == CLEAN_HTML

        res = await client.post(
            "/mcp/tools/update_screen_html",
            headers=headers,
            json={
                "screen_id": screen_id,
                "html_content": DUP_HTML_OTHER,
                "change_summary": "dup com gate",
                "validate": True,
            },
        )
        assert res.status_code == 422, res.text
        detail = res.json()["detail"]
        assert detail["code"] == "duplicate_id", detail
        assert detail["ids"] == ["y"], detail

        after = await _get_screen(client, headers, screen_id)
        assert after["html_content"] == CLEAN_HTML, "tela não pode mudar quando o gate recusa"
        assert after["current_revision"] == before["current_revision"]


@pytest.mark.asyncio
async def test_patch_screen_element_validate_rejects_duplicate_id():
    """Patch que resulta em `id` duplicado é recusado com 422 quando `validate: true`."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        headers, screen_id = await _setup(client)

        res = await client.post(
            "/mcp/tools/patch_screen_element",
            headers=headers,
            json={
                "screen_id": screen_id,
                "element_mb_id": "beta",
                "new_html_snippet": "<span id='alpha'>colisão</span>",
                "change_summary": "patch com colisao de id",
                "validate": True,
            },
        )
        assert res.status_code == 422, res.text
        detail = res.json()["detail"]
        assert detail["code"] == "duplicate_id", detail
        assert detail["ids"] == ["alpha"], detail

        stored = await _get_screen(client, headers, screen_id)
        assert stored["html_content"] == CLEAN_HTML, "patch recusado não pode ser persistido"
        assert stored["html_content"].count("id='alpha'") == 1


@pytest.mark.asyncio
async def test_validate_screen_html_reports_duplicate_id_count():
    """`duplicate_id_count` é aditivo: o warning legado continua verbatim."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        headers, _screen_id = await _setup(client)

        res = await client.post(
            "/mcp/tools/validate_screen_html",
            headers=headers,
            json={"html_content": DUP_HTML},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["duplicate_id_count"] == 1, data
        assert "Identificador duplicado encontrado: 'x'" in data["warnings"], data["warnings"]
        assert data["valid"] is True
        assert data["total_tags"] == 2
