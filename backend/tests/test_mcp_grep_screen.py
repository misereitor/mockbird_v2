"""E2E do `grep_screen`: procurar um trecho em UMA tela sem baixar o documento.

O atrito que a ferramenta fecha: ler uma tela para achar uma string custava um
`get_screen` inteiro (~64k tokens). Aqui a asserção central é a ausência de
`html_content`/`css_content`/`js_content` na resposta — se um dia o handler
começar a anexar o documento, o teste falha antes do custo voltar.

Cenários (todos contra REST, que devolve o dict cru sem o envelope do JSON-RPC):
1. literal — `Beta` acha exatamente 1 ocorrência em html, com linha/coluna certas;
2. regex — `B\\w+` casa;
3. case-insensitive por padrão — `beta` acha `Beta` com `case_sensitive=false`;
4. `include=["css"]` não acha um trecho que só existe no html;
5. sem match — `total: 0`, `truncated: false`, `matches: []`;
6. cap — 5 ocorrências com `max_matches=2` -> `total: 2`, `truncated: true`;
7. regex inválida — 422 com `detail.code == "invalid_regex"`.
"""

import os
import secrets

import httpx
import pytest

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8091")

# Uma linha por tag para a linha/coluna serem previsíveis.
# linha 1: <div ...>, linha 2: <h1 ...>Beta</h1>, linha 3: <p>Beta</p>
SCREEN_HTML = """<div class="wrap">
  <h1 id="x">Beta</h1>
  <p>Beta</p>
</div>"""
SCREEN_CSS = ".wrap { color: #123456; }"
SCREEN_JS = "const marker = 'Beta';"

# O 2º `Beta` está na linha 3: `  <p>` são 5 caracteres antes de `B`, então col 6.
SECOND_BETA_LINE = 3
SECOND_BETA_COL = 6


def _stack_is_up() -> bool:
    try:
        return httpx.get(f"{BASE_URL}/api/health", timeout=2.0).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _stack_is_up(), reason=f"stack de homologação indisponível em {BASE_URL}"
)


async def _fixture(client):
    """Registra usuário, cria projeto + tela e devolve (headers MCP, screen_id)."""
    email = f"mcp_grep_{secrets.token_hex(4)}@empresa.com"
    reg = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "name": "Grep Screen Tester",
            "organization_name": f"Org Grep {secrets.token_hex(3)}",
        },
    )
    assert reg.status_code == 200, reg.text
    csrf = client.cookies.get("mockbird_csrf")
    if csrf:
        client.headers["X-CSRF-Token"] = csrf

    proj = await client.post(
        "/api/projects",
        json={"name": "Projeto Grep", "description": "QA grep_screen"},
    )
    assert proj.status_code == 200, proj.text
    project_id = proj.json()["id"]

    screen = await client.post(
        f"/api/projects/{project_id}/screens",
        json={
            "name": "Tela Grep",
            "html_content": SCREEN_HTML,
            "css_content": SCREEN_CSS,
            "js_content": SCREEN_JS,
            "viewport": "desktop",
        },
    )
    assert screen.status_code == 200, screen.text
    screen_id = screen.json()["id"]

    key = await client.post(
        "/api/mcp/keys",
        json={
            "name": f"Chave Grep {secrets.token_hex(3)}",
            "project_ids": [project_id],
            "scopes": ["project:read", "screen:read"],
        },
    )
    assert key.status_code == 200, key.text
    headers = {"Authorization": f"Bearer {key.json()['raw_key']}"}
    return headers, screen_id


async def _grep(client, headers, **arguments):
    response = await client.post("/mcp/tools/grep_screen", headers=headers, json=arguments)
    return response


def _assert_no_document(body: dict) -> None:
    """Trava dura: a resposta NUNCA carrega o documento da tela."""
    for forbidden in ("html_content", "css_content", "js_content"):
        assert forbidden not in body, (
            f"grep_screen devolveu '{forbidden}' — a ferramenta existe para não mover o documento"
        )


@pytest.mark.asyncio
async def test_literal_match_reports_field_line_and_col():
    """Literal `Beta` -> 3 ocorrências (html x2, js x1) com linha/coluna corretas."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        headers, screen_id = await _fixture(client)
        response = await _grep(client, headers, screen_id=screen_id, pattern="Beta")

    assert response.status_code == 200, response.text
    body = response.json()
    _assert_no_document(body)

    assert body["total"] == 3, body
    assert body["truncated"] is False, body
    assert len(body["matches"]) == 3, body

    html_matches = [m for m in body["matches"] if m["field"] == "html"]
    assert len(html_matches) == 2, body

    first = html_matches[0]
    assert first["match"] == "Beta", first
    assert first["line"] == 2, first
    # `  <h1 id="x">` são 13 caracteres, então `B` está na coluna 14.
    assert first["col"] == 14, first
    assert "<h1" in first["context"] and "</h1>" in first["context"], first

    second = html_matches[1]
    assert second["line"] == SECOND_BETA_LINE, second
    assert second["col"] == SECOND_BETA_COL, second

    js_matches = [m for m in body["matches"] if m["field"] == "js"]
    assert len(js_matches) == 1, body
    assert js_matches[0]["line"] == 1, js_matches


@pytest.mark.asyncio
async def test_regex_pattern_matches():
    """`regex=true` compila o padrão como está: `B\\w+` casa 'Beta' em html e js."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        headers, screen_id = await _fixture(client)
        response = await _grep(
            client, headers, screen_id=screen_id, pattern=r"B\w+", regex=True, include=["html"]
        )

    assert response.status_code == 200, response.text
    body = response.json()
    _assert_no_document(body)
    assert body["total"] == 2, body
    assert {m["match"] for m in body["matches"]} == {"Beta"}, body


@pytest.mark.asyncio
async def test_case_insensitive_by_default():
    """`beta` minúsculo acha `Beta` quando `case_sensitive=false` (default)."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        headers, screen_id = await _fixture(client)
        insensitive = await _grep(client, headers, screen_id=screen_id, pattern="beta", include=["html"])
        sensitive = await _grep(
            client, headers, screen_id=screen_id, pattern="beta", include=["html"], case_sensitive=True
        )

    assert insensitive.status_code == 200, insensitive.text
    body = insensitive.json()
    _assert_no_document(body)
    assert body["total"] == 2, body
    assert all(m["match"] == "Beta" for m in body["matches"]), body

    # Controle: com case_sensitive=true o mesmo padrão não acha nada.
    assert sensitive.status_code == 200, sensitive.text
    assert sensitive.json()["total"] == 0, sensitive.json()


@pytest.mark.asyncio
async def test_include_limits_the_searched_fields():
    """`include=["css"]` não enxerga um trecho que só existe no html."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        headers, screen_id = await _fixture(client)
        only_css = await _grep(client, headers, screen_id=screen_id, pattern="Beta", include=["css"])
        css_hit = await _grep(client, headers, screen_id=screen_id, pattern="#123456", include=["css"])

    assert only_css.status_code == 200, only_css.text
    body = only_css.json()
    _assert_no_document(body)
    assert body["total"] == 0, body
    assert body["matches"] == [], body

    assert css_hit.status_code == 200, css_hit.text
    css_body = css_hit.json()
    _assert_no_document(css_body)
    assert css_body["total"] == 1, css_body
    assert css_body["matches"][0]["field"] == "css", css_body


@pytest.mark.asyncio
async def test_no_match_returns_empty_payload():
    """`ZZZ` -> total 0, truncated false, lista vazia (nunca erro)."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        headers, screen_id = await _fixture(client)
        response = await _grep(client, headers, screen_id=screen_id, pattern="ZZZ")

    assert response.status_code == 200, response.text
    body = response.json()
    _assert_no_document(body)
    assert body == {
        "matches": [],
        "total": 0,
        "total_distinct": 0,
        "distinct_lines": 0,
        "truncated": False,
    }, body


@pytest.mark.asyncio
async def test_max_matches_caps_results_and_flags_truncated():
    """5 ocorrências com `max_matches=2` -> total 2 e truncated true."""
    repeated_html = "<span>Needle</span>\n" * 5
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        headers, screen_id = await _fixture(client)
        patch = await client.patch(
            f"/api/screens/{screen_id}",
            json={"html_content": repeated_html},
        )
        assert patch.status_code == 200, patch.text

        response = await _grep(
            client, headers, screen_id=screen_id, pattern="Needle", include=["html"], max_matches=2
        )

    assert response.status_code == 200, response.text
    body = response.json()
    _assert_no_document(body)
    assert body["total"] == 2, body
    assert len(body["matches"]) == 2, body
    assert body["truncated"] is True, body


@pytest.mark.asyncio
async def test_invalid_regex_returns_422_invalid_regex():
    """Regex malformada -> 422 com detail.code == 'invalid_regex'."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        headers, screen_id = await _fixture(client)
        response = await _grep(
            client, headers, screen_id=screen_id, pattern="[unclosed", regex=True
        )

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_regex", detail
    assert detail["message"], detail


@pytest.mark.asyncio
async def test_grep_screen_deduplicates_duplicate_include_and_reports_distinct_counts():
    """R4: `include` repetido não duplica resultados e expõe `total_distinct` e `distinct_lines`."""
    repeated_html = (
        '<div class="a">@media (max-width: 900px) { .x { color: red; } }</div>\n'
        '<div class="b">@media (max-width: 900px) { .y { color: blue; } }</div>\n'
    )
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        headers, screen_id = await _fixture(client)
        patch = await client.patch(
            f"/api/screens/{screen_id}",
            json={"html_content": repeated_html},
        )
        assert patch.status_code == 200, patch.text

        response = await _grep(
            client,
            headers,
            screen_id=screen_id,
            pattern="@media (max-width: 900px)",
            include=["html", "html", "html"],
        )

    assert response.status_code == 200, response.text
    body = response.json()
    _assert_no_document(body)
    assert body["total"] == 2, body
    assert body["total_distinct"] == 2, body
    assert body["distinct_lines"] == 2, body
