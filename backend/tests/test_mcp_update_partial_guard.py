"""E2E do guarda de partials em `update_screen_html` (plano M6/N1, IS-11).

O guarda é uma COMPARAÇÃO DE CORPO entre o HTML armazenado e o incoming —
presença de marcador sozinha não recusa. Cenários:
- happy: update que muda só o texto FORA do partial → 200 e o corpo do partial
  fica byte idêntico em armazenamento;
- failure: update que muda o corpo do partial → 409 `partials: ["sb"]`, tela e
  revisão intocadas;
- bypass: o mesmo payload com `allow_component_edit: true` → 200 grava o novo corpo;
- bypass: o mesmo payload com `protect_component_html: false` → 200;
- sem marcadores: documento sem partials → 200 com os flags no default.
"""

import os
import secrets

import httpx
import pytest

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8091")

STORED_HTML = (
    "<!-- PARTIAL:sb -->OLD<!-- /PARTIAL:sb -->"
    "<main><h1>Titulo</h1></main>"
)
OUTSIDE_ONLY_HTML = STORED_HTML.replace("Titulo", "Titulo Novo")
BODY_CHANGED_HTML = STORED_HTML.replace("<!-- PARTIAL:sb -->OLD", "<!-- PARTIAL:sb -->NEW")
NO_PARTIAL_HTML = "<main><h1>Sem parcial</h1></main>"
EXPECTED_409_DETAIL = (
    "Edição recusada: as ops tocam a região do partial 'sb'. "
    "Use set_component_source ou allow_component_edit=true."
)


def _stack_is_up() -> bool:
    try:
        return httpx.get(f"{BASE_URL}/api/health", timeout=2.0).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _stack_is_up(), reason=f"stack de homologação indisponível em {BASE_URL}"
)


async def _setup(client, html_content=STORED_HTML):
    """Registra usuário, cria projeto+tela e devolve (headers MCP, screen_id)."""
    email = f"mcp_partial_{secrets.token_hex(4)}@empresa.com"
    reg = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "name": "Partial Guard Tester",
            "organization_name": f"Org Partial {secrets.token_hex(3)}",
        },
    )
    assert reg.status_code == 200, reg.text
    csrf = client.cookies.get("mockbird_csrf")
    if csrf:
        client.headers["X-CSRF-Token"] = csrf

    proj_res = await client.post(
        "/api/projects",
        json={"name": "Projeto Guarda Partial", "description": "Cenários do guarda de partials"},
    )
    assert proj_res.status_code == 200, proj_res.text
    project_id = proj_res.json()["id"]

    scr_res = await client.post(
        f"/api/projects/{project_id}/screens",
        json={"name": "Tela Guarda Partial", "html_content": html_content, "viewport": "desktop"},
    )
    assert scr_res.status_code == 200, scr_res.text
    screen_id = scr_res.json()["id"]

    key_res = await client.post(
        "/api/mcp/keys",
        json={
            "name": "Chave Guarda Partial",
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


async def _update(client, headers, screen_id, html_content, **extra):
    payload = {"screen_id": screen_id, "html_content": html_content, "change_summary": "guarda partial"}
    payload.update(extra)
    return await client.post("/mcp/tools/update_screen_html", headers=headers, json=payload)


@pytest.mark.asyncio
async def test_update_outside_partial_keeps_body_and_returns_200():
    """Happy path: só o texto de fora muda → 200, corpo do partial verbatim."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        headers, screen_id = await _setup(client)
        before = await _get_screen(client, headers, screen_id)

        res = await _update(client, headers, screen_id, OUTSIDE_ONLY_HTML)
        assert res.status_code == 200, res.text

        after = await _get_screen(client, headers, screen_id)
        assert after["current_revision"] == before["current_revision"] + 1
        assert "Titulo Novo" in after["html_content"]
        assert "<!-- PARTIAL:sb -->OLD<!-- /PARTIAL:sb -->" in after["html_content"]


@pytest.mark.asyncio
async def test_update_changed_partial_body_refused_409_no_write():
    """Failure path: corpo do partial muda → 409 nomeando o partial, nada gravado."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        headers, screen_id = await _setup(client)
        before = await _get_screen(client, headers, screen_id)

        res = await _update(client, headers, screen_id, BODY_CHANGED_HTML)
        assert res.status_code == 409, res.text
        detail = res.json()["detail"]
        assert detail["detail"] == EXPECTED_409_DETAIL, detail
        assert detail["partials"] == ["sb"], detail

        after = await _get_screen(client, headers, screen_id)
        assert after["html_content"] == before["html_content"], "tela não pode mudar quando o guarda recusa"
        assert after["current_revision"] == before["current_revision"]


@pytest.mark.asyncio
async def test_update_changed_partial_body_allowed_with_allow_component_edit():
    """Bypass: allow_component_edit: true → 200 e o novo corpo é gravado."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        headers, screen_id = await _setup(client)

        res = await _update(
            client, headers, screen_id, BODY_CHANGED_HTML, allow_component_edit=True
        )
        assert res.status_code == 200, res.text

        after = await _get_screen(client, headers, screen_id)
        assert "<!-- PARTIAL:sb -->NEW<!-- /PARTIAL:sb -->" in after["html_content"]


@pytest.mark.asyncio
async def test_update_protect_false_writes_changed_partial_body():
    """Bypass: protect_component_html: false → 200 gravando o corpo alterado."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        headers, screen_id = await _setup(client)

        res = await _update(
            client, headers, screen_id, BODY_CHANGED_HTML, protect_component_html=False
        )
        assert res.status_code == 200, res.text

        after = await _get_screen(client, headers, screen_id)
        assert "<!-- PARTIAL:sb -->NEW<!-- /PARTIAL:sb -->" in after["html_content"]


@pytest.mark.asyncio
async def test_update_without_partial_markers_always_200():
    """Documento sem marcadores de partial → 200 com os flags no default."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        headers, screen_id = await _setup(client)

        res = await _update(client, headers, screen_id, NO_PARTIAL_HTML)
        assert res.status_code == 200, res.text

        after = await _get_screen(client, headers, screen_id)
        assert after["html_content"] == NO_PARTIAL_HTML
