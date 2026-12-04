"""E2E da ferramenta MCP `set_code_snippet` + hook de normalização do `edit_screen_html`.

Valida o contrato F6/A4: o snippet vira TEXTO com entidade numérica (nunca markup
executável), os erros de selector chegam estruturados no REST com a revisão
intacta, e o hook `normalize_textual_scripts` roda **só** no `edit_screen_html` —
o `update_screen_html` continua gravando byte a byte (garantia D1).
"""

import json
import os
import secrets

import httpx
import pytest

from app.html_escape import escape_for_text

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8091")

SNIPPET = '<script src="https://cdn.example/x.js" async></script>'
P_HTML = '<main data-mb-id="p-root"><p id="pa">alpha</p></main>'
P_HTML_WITH_SCRIPT = '<main data-mb-id="p-root"><p id="pa">alpha<script src=x></script></p></main>'


def _stack_is_up() -> bool:
    try:
        return httpx.get(f"{BASE_URL}/api/health", timeout=2.0).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _stack_is_up(), reason=f"stack de homologação indisponível em {BASE_URL}"
)


async def _call_tool(client, headers, name, arguments):
    return await client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )


def _payload(rpc_response):
    assert rpc_response.status_code == 200, rpc_response.text
    body = rpc_response.json()
    assert "result" in body, body
    return json.loads(body["result"]["content"][0]["text"])


async def _snapshot(client, screen_id):
    res = await client.get(f"/api/screens/{screen_id}")
    assert res.status_code == 200, res.text
    data = res.json()
    revs = await client.get(f"/api/screens/{screen_id}/revisions")
    assert revs.status_code == 200, revs.text
    return data["html_content"], data["current_revision"], len(revs.json())


@pytest.mark.asyncio
async def test_mcp_set_code_snippet_suite():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=120.0) as client:
        email = f"mcp_snippet_{secrets.token_hex(4)}@empresa.com"
        reg = await client.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": "Password123!",
                "name": "MCP Snippet Tester",
                "organization_name": f"Org Snippet {secrets.token_hex(3)}",
            },
        )
        assert reg.status_code == 200, reg.text
        csrf = client.cookies.get("mockbird_csrf")
        if csrf:
            client.headers["X-CSRF-Token"] = csrf

        proj_res = await client.post(
            "/api/projects",
            json={"name": "Snippet Project", "description": "QA do set_code_snippet"},
        )
        assert proj_res.status_code == 200, proj_res.text
        project_id = proj_res.json()["id"]

        happy_html = '<main data-mb-id="snip-root"><pre class="snippet">placeholder</pre></main>'
        happy_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={"name": "Snippet Screen", "html_content": happy_html},
        )
        assert happy_res.status_code == 200, happy_res.text
        happy_id = happy_res.json()["id"]

        dup_html = '<main data-mb-id="dup-root"><pre class="dup">a</pre><pre class="dup">b</pre></main>'
        dup_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={"name": "Dup Selector Screen", "html_content": dup_html},
        )
        assert dup_res.status_code == 200, dup_res.text
        dup_id = dup_res.json()["id"]

        edit_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={"name": "Edit Hook Screen", "html_content": P_HTML},
        )
        assert edit_res.status_code == 200, edit_res.text
        edit_id = edit_res.json()["id"]

        raw_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={"name": "Raw Update Screen", "html_content": P_HTML},
        )
        assert raw_res.status_code == 200, raw_res.text
        raw_id = raw_res.json()["id"]

        key_res = await client.post(
            "/api/mcp/keys",
            json={
                "name": "Chave Snippet",
                "project_ids": [project_id],
                "scopes": ["project:read", "project:write", "screen:read", "screen:write"],
            },
        )
        assert key_res.status_code == 200, key_res.text
        headers = {"Authorization": f"Bearer {key_res.json()['raw_key']}"}

        # ================= happy path =================
        html_before, rev_before, revs_before = await _snapshot(client, happy_id)

        ok = await client.post(
            "/mcp/tools/set_code_snippet",
            headers=headers,
            json={"screen_id": happy_id, "selector": "pre.snippet", "code": SNIPPET},
        )
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["status"] == "success", body
        assert body["screen_id"] == happy_id, body
        assert body["revision"] == rev_before + 1, body
        assert body["selector"] == "pre.snippet", body
        assert body["escaped_length"] == len(escape_for_text(SNIPPET)), body
        # a resposta nunca devolve o documento
        assert "html_content" not in body and "html" not in body, body

        html_after, rev_after, revs_after = await _snapshot(client, happy_id)
        assert rev_after == rev_before + 1, (rev_before, rev_after)
        assert revs_after == revs_before + 1, (revs_before, revs_after)
        # prova de que NENHUMA tag <script> real foi criada no armazenamento
        assert "&#60;script" in html_after, html_after
        assert "<script" not in html_after, html_after
        assert '<pre class="snippet">' in html_after and "</pre>" in html_after, html_after

        # o navegador monta 0 elementos <script> no preview (F6/A4)
        count = _payload(
            await _call_tool(
                client,
                headers,
                "eval_in_page",
                {"screen_id": happy_id, "expression": "document.querySelectorAll('pre.snippet script').length"},
            )
        )
        assert count["ok"] is True, count
        assert count["result"] == 0, count

        # ...mas o texto continua visível (entidade numérica vira caractere)
        visible = _payload(
            await _call_tool(
                client,
                headers,
                "eval_in_page",
                {
                    "screen_id": happy_id,
                    "expression": "document.querySelector('pre.snippet').textContent.startsWith('<script')",
                },
            )
        )
        assert visible["ok"] is True and visible["result"] is True, visible

        # ============ failure (a): selector sem ocorrência ============
        miss = await client.post(
            "/mcp/tools/set_code_snippet",
            headers=headers,
            json={"screen_id": happy_id, "selector": "pre.nao-existe", "code": SNIPPET},
        )
        assert miss.status_code == 404, miss.text
        miss_detail = miss.json()["detail"]
        assert miss_detail["code"] == "selector_not_found", miss_detail
        assert miss_detail["selector"] == "pre.nao-existe", miss_detail

        html_miss, rev_miss, revs_miss = await _snapshot(client, happy_id)
        assert html_miss == html_after, "404 não pode alterar o documento"
        assert rev_miss == rev_after, (rev_after, rev_miss)
        assert revs_miss == revs_after, (revs_after, revs_miss)

        # ===== failure (b): selector ambíguo (duas ocorrências) =====
        dup_html_before, dup_rev_before, dup_revs_before = await _snapshot(client, dup_id)
        amb = await client.post(
            "/mcp/tools/set_code_snippet",
            headers=headers,
            json={"screen_id": dup_id, "selector": "pre.dup", "code": SNIPPET},
        )
        assert amb.status_code == 422, amb.text
        amb_detail = amb.json()["detail"]
        assert amb_detail["code"] == "ambiguous_selector", amb_detail
        assert amb_detail["occurrences"] == 2, amb_detail

        dup_html_after, dup_rev_after, dup_revs_after = await _snapshot(client, dup_id)
        assert dup_html_after == dup_html_before, "422 não pode alterar o documento"
        assert dup_rev_after == dup_rev_before, (dup_rev_before, dup_rev_after)
        assert dup_revs_after == dup_revs_before, (dup_revs_before, dup_revs_after)

        # ============ language é aceito e informativo ============
        lang = await client.post(
            "/mcp/tools/set_code_snippet",
            headers=headers,
            json={"screen_id": happy_id, "selector": "pre.snippet", "code": "x = 1", "language": "python"},
        )
        assert lang.status_code == 200, lang.text
        html_lang, _, _ = await _snapshot(client, happy_id)
        assert ">x = 1<" in html_lang, html_lang
        assert "<code" not in html_lang and "language-python" not in html_lang, html_lang

        # ============ mesmo tool pelo envelope JSON-RPC ============
        rpc = _payload(
            await _call_tool(
                client,
                headers,
                "set_code_snippet",
                {"screen_id": happy_id, "selector": "pre.snippet", "code": "console.log('x')"},
            )
        )
        assert rpc["status"] == "success", rpc
        assert rpc["revision"] == rev_after + 2, rpc
        assert "html_content" not in rpc, rpc

        # JSON-RPC achata o detail do HTTPException em error.message
        rpc_err = await _call_tool(
            client,
            headers,
            "set_code_snippet",
            {"screen_id": happy_id, "selector": "pre.nada", "code": "x"},
        )
        assert rpc_err.status_code == 200, rpc_err.text
        err = rpc_err.json()["error"]
        assert "selector_not_found" in err["message"], err
        assert err["data"]["status_code"] == 404, err

        # ============ guard de escopo: sem screen:write ============
        ro_key = await client.post(
            "/api/mcp/keys",
            json={
                "name": "Chave Snippet Read",
                "project_ids": [project_id],
                "scopes": ["project:read", "screen:read"],
            },
        )
        assert ro_key.status_code == 200, ro_key.text
        ro_headers = {"Authorization": f"Bearer {ro_key.json()['raw_key']}"}
        forbidden = await client.post(
            "/mcp/tools/set_code_snippet",
            headers=ro_headers,
            json={"screen_id": happy_id, "selector": "pre.snippet", "code": "x"},
        )
        assert forbidden.status_code == 403, forbidden.text

        # ===== extra: hook só no edit_screen_html (D1) =====
        edit_before, edit_rev_before, edit_revs_before = await _snapshot(client, edit_id)
        hook = await client.post(
            "/mcp/tools/edit_screen_html",
            headers=headers,
            json={
                "screen_id": edit_id,
                "ops": [{"op": "replace", "find": "alpha", "replace": "alpha<script src=x></script>"}],
            },
        )
        assert hook.status_code == 200, hook.text
        edit_after, edit_rev_after, edit_revs_after = await _snapshot(client, edit_id)
        assert edit_rev_after == edit_rev_before + 1, (edit_rev_before, edit_rev_after)
        assert edit_revs_after == edit_revs_before + 1
        # a sequência textual virou entidade numérica: nenhuma tag real no armazenamento
        assert "&#60;script" in edit_after, edit_after
        assert "<script src=x>" not in edit_after, edit_after
        assert "alpha&#60;script" in edit_after, edit_after
        assert "</script>" not in edit_after, edit_after

        # mesma entrada, via update_screen_html: grava CRUA (sem hook, D1)
        raw_before, raw_rev_before, raw_revs_before = await _snapshot(client, raw_id)
        raw_put = await client.post(
            "/mcp/tools/update_screen_html",
            headers=headers,
            json={"screen_id": raw_id, "html_content": P_HTML_WITH_SCRIPT},
        )
        assert raw_put.status_code == 200, raw_put.text
        raw_after, raw_rev_after, raw_revs_after = await _snapshot(client, raw_id)
        assert raw_rev_after == raw_rev_before + 1, (raw_rev_before, raw_rev_after)
        assert raw_revs_after == raw_revs_before + 1
        assert "<script src=x>" in raw_after, raw_after
        assert raw_after == P_HTML_WITH_SCRIPT, raw_after
