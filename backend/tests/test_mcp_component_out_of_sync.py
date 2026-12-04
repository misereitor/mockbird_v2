"""E2E da regra `component_out_of_sync` no handler `validate_screen`.

Cinco cenários QA (assert sobre REST — JSON-RPC achata o `detail` estruturado):
1. em sincronia — span da tela == fonte canônica com espaçamento diferente -> pass, overall intacto;
2. drift — corpo editado direto na tela -> fail + overall promovido de pass para warn;
3. sem ruído — projeto sem linhas em `project_components` -> chave ausente, 4 checks originais;
4. dois spans — mesmo partial duas vezes, um divergente -> UMA entrada, span_count=2;
5. aninhado — outer/inner -> duas entradas, `inner` comparado só contra a fonte de `inner`.
"""

import os
import secrets

import httpx
import pytest

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8091")


def _stack_is_up() -> bool:
    try:
        return httpx.get(f"{BASE_URL}/api/health", timeout=2.0).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _stack_is_up(), reason=f"stack de homologação indisponível em {BASE_URL}"
)

FOUR_CHECKS = ("dark_mode", "responsiveness", "interactivity", "structural_integrity")

# Tema escuro via CSS: garante `dark_mode: pass` e portanto `overall_status: "pass"`
# ANTES da edição, para o cenário de drift provar a promoção pass -> warn.
THEME_CSS = ":root { --color-primary: #4f46e5; }"

# Corpo com espaçamento/quebras de linha EXTRAS de propósito: a comparação deve
# colapsar espaçamento antes de acusar drift (fonte canônica fica "limpa").
SYNC_SCREEN_HTML = "<!-- PARTIAL:sidebar -->\n  <nav>OLD</nav>\n<!-- /PARTIAL:sidebar -->"
CANONICAL_SIDEBAR = "<nav>OLD</nav>"
DRIFTED_SCREEN_HTML = "<!-- PARTIAL:sidebar -->\n  <nav>CHANGED</nav>\n<!-- /PARTIAL:sidebar -->"

DOUBLE_SCREEN_HTML = (
    "<!-- PARTIAL:sidebar -->\n"
    "  <nav>OLD</nav>\n"
    "<!-- /PARTIAL:sidebar -->\n"
    "<main>meio</main>\n"
    "<!-- PARTIAL:sidebar -->\n"
    "  <nav>CHANGED</nav>\n"
    "<!-- /PARTIAL:sidebar -->"
)

NESTED_SCREEN_HTML = (
    "<!-- PARTIAL:outer -->X"
    "<!-- PARTIAL:inner -->Y<!-- /PARTIAL:inner -->"
    "Z<!-- /PARTIAL:outer -->"
)


async def _register(client) -> None:
    email = f"mcp_oos_{secrets.token_hex(4)}@empresa.com"
    reg = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "name": "Component Out Of Sync Tester",
            "organization_name": f"Org OOS {secrets.token_hex(3)}",
        },
    )
    assert reg.status_code == 200, reg.text
    csrf = client.cookies.get("mockbird_csrf")
    if csrf:
        client.headers["X-CSRF-Token"] = csrf


async def _project(client, label: str) -> str:
    res = await client.post(
        "/api/projects",
        json={"name": f"OOS {label}", "description": "QA component_out_of_sync"},
    )
    assert res.status_code == 200, res.text
    return res.json()["id"]


async def _key(client, project_id: str):
    res = await client.post(
        "/api/mcp/keys",
        json={
            "name": f"Chave OOS {secrets.token_hex(3)}",
            "project_ids": [project_id],
            "scopes": ["project:read", "project:write", "screen:read", "screen:write"],
        },
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['raw_key']}"}


async def _screen(client, project_id: str, name: str, html: str) -> str:
    res = await client.post(
        f"/api/projects/{project_id}/screens",
        json={
            "name": name,
            "html_content": html,
            "viewport": "desktop",
            "css_content": THEME_CSS,
        },
    )
    assert res.status_code == 200, res.text
    return res.json()["id"]


async def _set_source(client, headers, project_id: str, component_id: str, source_html: str) -> None:
    res = await client.post(
        "/mcp/tools/set_component_source",
        headers=headers,
        json={
            "project_id": project_id,
            "component_id": component_id,
            "source_html": source_html,
            "propagate": False,
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "success", res.text


async def _validate(client, headers, screen_id: str):
    res = await client.post(
        "/mcp/tools/validate_screen",
        headers=headers,
        json={"screen_id": screen_id},
    )
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.asyncio
async def test_component_out_of_sync_in_sync():
    """Cenário 1: span em sincronia (espaçamento diferente) -> pass, overall_status intacto."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        await _register(client)
        project_id = await _project(client, "In Sync")
        headers = await _key(client, project_id)
        await _set_source(client, headers, project_id, "sidebar", CANONICAL_SIDEBAR)
        screen_id = await _screen(client, project_id, "Tela Em Sincronia", SYNC_SCREEN_HTML)

        audit = await _validate(client, headers, screen_id)

        checks = audit["checks"]
        for name in FOUR_CHECKS:
            assert name in checks, checks

        check = checks["component_out_of_sync"]
        assert isinstance(check, dict), check
        assert check["rule"] == "component_out_of_sync", check
        assert check["status"] == "pass", check
        assert check["severity"] == "warn", check
        assert check["message"], check

        assert len(check["components"]) == 1, check
        comp = check["components"][0]
        assert comp["component_id"] == "sidebar", comp
        assert comp["screen_id"] == screen_id, comp
        assert comp["status"] == "pass", comp
        assert comp["span_count"] == 1, comp
        assert comp["differing_spans"] == 0, comp
        assert isinstance(comp["source_updated_at"], str) and comp["source_updated_at"], comp

        # Nada em sincronia promove: overall continua o que audit_screen_rules produziu.
        assert audit["overall_status"] == "pass", audit
        # Chaves originais do response preservadas.
        assert audit["screen_id"] == screen_id, audit
        assert audit["screen_name"], audit
        assert "current_revision" in audit, audit


@pytest.mark.asyncio
async def test_component_out_of_sync_drift_promotes_overall_to_warn():
    """Cenário 2: corpo editado direto na tela -> fail, overall pass -> warn (nunca fail)."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        await _register(client)
        project_id = await _project(client, "Drift")
        headers = await _key(client, project_id)
        await _set_source(client, headers, project_id, "sidebar", CANONICAL_SIDEBAR)
        screen_id = await _screen(client, project_id, "Tela Com Drift", SYNC_SCREEN_HTML)

        before = await _validate(client, headers, screen_id)
        # Prova: overall era "pass" imediatamente antes da edição.
        assert before["overall_status"] == "pass", before
        assert before["checks"]["component_out_of_sync"]["status"] == "pass", before

        patch = await client.patch(
            f"/api/screens/{screen_id}",
            json={"html_content": DRIFTED_SCREEN_HTML},
        )
        assert patch.status_code == 200, patch.text

        after = await _validate(client, headers, screen_id)
        checks = after["checks"]
        for name in FOUR_CHECKS:
            assert name in checks, checks

        check = checks["component_out_of_sync"]
        assert isinstance(check, dict), check
        assert check["status"] == "fail", check
        assert check["severity"] == "warn", check
        assert check["message"], check

        assert len(check["components"]) == 1, check
        comp = check["components"][0]
        assert comp["component_id"] == "sidebar", comp
        assert comp["status"] == "fail", comp
        assert comp["span_count"] == 1, comp
        assert comp["differing_spans"] == 1, comp

        # Drift é consultivo: promove pass -> warn e NUNCA vira fail.
        assert after["overall_status"] == "warn", after
        assert after["overall_status"] != "fail", after
        # Os 4 checks originais seguem presentes e não reescritos.
        assert checks["dark_mode"]["status"] == "pass", checks
        assert checks["structural_integrity"]["status"] == "pass", checks


@pytest.mark.asyncio
async def test_component_out_of_sync_no_noise_without_component_rows():
    """Cenário 3: projeto sem linhas em project_components -> chave ausente, 4 checks intactos."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        await _register(client)
        project_id = await _project(client, "Sem Ruído")
        headers = await _key(client, project_id)
        # NENHUMA ferramenta de componente chamada neste projeto: zero linhas.
        screen_id = await _screen(client, project_id, "Tela Sem Componentes", SYNC_SCREEN_HTML)

        audit = await _validate(client, headers, screen_id)

        checks = audit["checks"]
        assert "component_out_of_sync" not in checks, checks
        for name in FOUR_CHECKS:
            assert name in checks, checks


@pytest.mark.asyncio
async def test_component_out_of_sync_two_spans_one_entry():
    """Cenário 4: partial duas vezes, um divergente -> UMA entrada com span_count=2."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        await _register(client)
        project_id = await _project(client, "Dois Spans")
        headers = await _key(client, project_id)
        await _set_source(client, headers, project_id, "sidebar", CANONICAL_SIDEBAR)
        screen_id = await _screen(client, project_id, "Tela Duplo Partial", DOUBLE_SCREEN_HTML)

        audit = await _validate(client, headers, screen_id)

        check = audit["checks"]["component_out_of_sync"]
        assert isinstance(check, dict), check
        assert check["status"] == "fail", check
        assert len(check["components"]) == 1, check
        comp = check["components"][0]
        assert comp["component_id"] == "sidebar", comp
        assert comp["span_count"] == 2, comp
        assert comp["differing_spans"] == 1, comp
        assert comp["status"] == "fail", comp


@pytest.mark.asyncio
async def test_component_out_of_sync_nested_components():
    """Cenário 5: outer/inner aninhados -> uma entrada por component_id, inner só contra inner."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        await _register(client)
        project_id = await _project(client, "Aninhado")
        headers = await _key(client, project_id)
        # Fonte de outer diverge do corpo aninhado; fonte de inner é EXATAMENTE o corpo de inner.
        await _set_source(client, headers, project_id, "outer", "<div>ALL</div>")
        await _set_source(client, headers, project_id, "inner", "Y")
        screen_id = await _screen(client, project_id, "Tela Aninhada", NESTED_SCREEN_HTML)

        audit = await _validate(client, headers, screen_id)

        check = audit["checks"]["component_out_of_sync"]
        assert isinstance(check, dict), check
        assert check["status"] == "fail", check
        assert len(check["components"]) == 2, check
        assert len({c["component_id"] for c in check["components"]}) == 2, check

        by_id = {c["component_id"]: c for c in check["components"]}
        assert set(by_id) == {"outer", "inner"}, by_id

        # inner comparado APENAS contra a fonte de inner (corpo == fonte) -> pass.
        assert by_id["inner"]["status"] == "pass", by_id
        assert by_id["inner"]["span_count"] == 1, by_id
        assert by_id["inner"]["differing_spans"] == 0, by_id

        # outer: corpo com markers aninhados != fonte de outer -> fail.
        assert by_id["outer"]["status"] == "fail", by_id
        assert by_id["outer"]["span_count"] == 1, by_id
        assert by_id["outer"]["differing_spans"] == 1, by_id
