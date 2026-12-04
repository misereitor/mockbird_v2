"""E2E da ferramenta MCP `diagnose_screen` com disparo de handlers e console agrupado.

Cobre o atrito A1: um `ReferenceError` lançado dentro de um listener só existe
quando o handler roda. O diagnóstico precisa disparar os handlers por padrão,
expor `js_scope` e manter `console_logs` plano enquanto `console_groups` agrupa.
Também cobre viewport: preset string e objeto `{"width", "height"}` renderizados
de verdade (o tamanho real aparece em `viewport_size`).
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

A1_JS = (
    "(function(){ var $$ = function(){}; })();\n"
    "document.getElementById('go').addEventListener('click', function(){ $$('.x'); });"
)

# `$$` declarado apenas dentro do IIFE e referenciado no topo: um achado de escopo.
IIFE_SCOPE_JS = "(function(){ var $$ = function(){}; })();\n$$('.x');"

# Declaração top-level legítima: o lint não pode acusar falso positivo.
TOPLEVEL_SCOPE_JS = "const $ = 1;\n"

THREE_LOGS_JS = "console.log('x');\nconsole.log('x');\nconsole.log('x');\n"

MIXED_LOGS_JS = "console.log('l1');\nconsole.error('e1');\nconsole.log('l2');\n"


async def _call_diagnose(client, headers, payload):
    return await client.post("/mcp/tools/diagnose_screen", headers=headers, json=payload)


@pytest.mark.asyncio
async def test_mcp_diagnose_handlers_suite():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=90.0) as client:
        email = f"mcp_diag_{secrets.token_hex(4)}@empresa.com"
        reg = await client.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": "Password123!",
                "name": "MCP Diagnose Tester",
                "organization_name": f"Org Diag {secrets.token_hex(3)}",
            },
        )
        assert reg.status_code == 200, reg.text
        csrf = client.cookies.get("mockbird_csrf")
        if csrf:
            client.headers["X-CSRF-Token"] = csrf

        proj_res = await client.post(
            "/api/projects",
            json={"name": "Diagnose Project", "description": "QA do diagnose_screen"},
        )
        assert proj_res.status_code == 200, proj_res.text
        project_id = proj_res.json()["id"]

        async def _screen(name, html, js=""):
            res = await client.post(
                f"/api/projects/{project_id}/screens",
                json={"name": name, "html_content": html, "css_content": "", "js_content": js},
            )
            assert res.status_code == 200, res.text
            return res.json()["id"]

        a1_id = await _screen("A1", "<button id='go'>Go</button>", A1_JS)
        iife_id = await _screen("IIFE", "<div>x</div>", IIFE_SCOPE_JS)
        top_id = await _screen("Top", "<div>x</div>", TOPLEVEL_SCOPE_JS)
        three_id = await _screen("ThreeLogs", "<div>x</div>", THREE_LOGS_JS)
        mixed_id = await _screen("MixedLogs", "<div>x</div>", MIXED_LOGS_JS)

        key_res = await client.post(
            "/api/mcp/keys",
            json={
                "name": "Chave Diagnose",
                "project_ids": [project_id],
                "scopes": ["project:read", "screen:read"],
            },
        )
        assert key_res.status_code == 200, key_res.text
        headers = {"Authorization": f"Bearer {key_res.json()['raw_key']}"}

        # happy: erro de listener aparece em handler_errors, não em page_errors
        happy = await _call_diagnose(client, headers, {"screen_id": a1_id})
        assert happy.status_code == 200, happy.text
        body = happy.json()
        assert body["status"] == "success", body
        assert body["diagnostics"]["page_errors"] == [], body["diagnostics"]
        assert len(body["handler_errors"]) == 1, body["handler_errors"]
        handler_error = body["handler_errors"][0]
        assert handler_error["selector"] == "#go", handler_error
        assert "$$" in handler_error["error"]["message"], handler_error
        assert "ReferenceError" in handler_error["error"]["message"], handler_error

        # o lint de escopo aponta o mesmo problema
        assert any(f["details"]["identifier"] == "$$" for f in body["js_scope"]), body["js_scope"]

        # failure: sem disparo, nenhum erro de handler aparece
        no_dispatch = await _call_diagnose(
            client, headers, {"screen_id": a1_id, "trigger_handlers": False}
        )
        assert no_dispatch.status_code == 200, no_dispatch.text
        assert no_dispatch.json()["handler_errors"] == [], no_dispatch.json()["handler_errors"]

        # js_scope: IIFE declara, topo usa -> um achado
        iife = await _call_diagnose(client, headers, {"screen_id": iife_id})
        assert iife.status_code == 200, iife.text
        iife_scope = [f for f in iife.json()["js_scope"] if f["details"].get("identifier") == "$$"]
        assert len(iife_scope) == 1, iife.json()["js_scope"]

        # js_scope: declaração top-level legítima -> sem falso positivo
        top = await _call_diagnose(client, headers, {"screen_id": top_id})
        assert top.status_code == 200, top.text
        assert top.json()["js_scope"] == [], top.json()["js_scope"]

        # console: três `x` viram um grupo com count 3; console_logs segue plano
        three = await _call_diagnose(client, headers, {"screen_id": three_id})
        assert three.status_code == 200, three.text
        three_body = three.json()
        flat = three_body["diagnostics"]["console_logs"]
        assert isinstance(flat, list), flat
        assert all(set(item) == {"type", "text"} for item in flat), flat
        assert len([i for i in flat if i["type"] == "log" and i["text"] == "x"]) == 3, flat
        assert three_body["console_groups"]["by_level"].get("log") == 3, three_body["console_groups"]
        x_groups = [g for g in three_body["console_groups"]["entries"] if g["text"] == "x"]
        assert len(x_groups) == 1, three_body["console_groups"]
        assert x_groups[0]["count"] == 3, three_body["console_groups"]

        # filtro por nível restringe só `filtered`
        mixed = await _call_diagnose(
            client, headers, {"screen_id": mixed_id, "filter_by_level": "error"}
        )
        assert mixed.status_code == 200, mixed.text
        groups = mixed.json()["console_groups"]
        assert groups["filtered"], groups
        assert all(entry["level"] == "error" for entry in groups["filtered"]), groups
        assert any(entry["text"] == "e1" for entry in groups["filtered"]), groups
        assert any(entry["level"] == "log" for entry in groups["entries"]), groups
        # console_logs continua completo, independente do filtro
        mixed_logs = mixed.json()["diagnostics"]["console_logs"]
        mixed_texts = [item["text"] for item in mixed_logs]
        assert {"l1", "e1", "l2"} <= set(mixed_texts), mixed_logs

        # viewport: o objeto {"width", "height"} é aceito E renderizado, não só validado.
        # A página loga o `window.innerWidth` real do contexto do browser.
        vw_id = await _screen(
            "ViewportProbe",
            "<div>probe</div>",
            "console.log('vw=' + window.innerWidth + 'x' + window.innerHeight);",
        )

        dict_vp = await _call_diagnose(
            client, headers, {"screen_id": vw_id, "viewport": {"width": 375, "height": 812}}
        )
        assert dict_vp.status_code == 200, dict_vp.text
        dict_body = dict_vp.json()
        # N1: `viewport` continua string; o tamanho real vai no aditivo `viewport_size`.
        assert dict_body["viewport"] == "desktop", dict_body
        assert dict_body["viewport_size"] == {"width": 375, "height": 812}, dict_body["viewport_size"]
        dict_logs = [item["text"] for item in dict_body["diagnostics"]["console_logs"]]
        assert "vw=375x812" in dict_logs, dict_logs

        mobile_vp = await _call_diagnose(client, headers, {"screen_id": vw_id, "viewport": "mobile"})
        assert mobile_vp.status_code == 200, mobile_vp.text
        mobile_body = mobile_vp.json()
        assert mobile_body["viewport"] == "mobile", mobile_body
        assert mobile_body["viewport_size"] == {"width": 375, "height": 812}, mobile_body["viewport_size"]
        mobile_logs = [item["text"] for item in mobile_body["diagnostics"]["console_logs"]]
        assert "vw=375x812" in mobile_logs, mobile_logs

        desktop_vp = await _call_diagnose(client, headers, {"screen_id": vw_id, "viewport": "desktop"})
        assert desktop_vp.status_code == 200, desktop_vp.text
        desktop_body = desktop_vp.json()
        assert desktop_body["viewport"] == "desktop", desktop_body
        assert desktop_body["viewport_size"] == {"width": 1440, "height": 900}, desktop_body["viewport_size"]
        desktop_logs = [item["text"] for item in desktop_body["diagnostics"]["console_logs"]]
        assert "vw=1440x900" in desktop_logs, desktop_logs
