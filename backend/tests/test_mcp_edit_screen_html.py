"""E2E da ferramenta MCP `edit_screen_html`.

Valida o contrato transacional: ops cirúrgicas aplicadas de uma vez, erro que
devolve a tela byte a byte igual, noop que não cria revisão, guard de partials
(409) e a barreira de validação (`validate`) recusando `id` duplicado.
"""

import json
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


async def _edit(client, headers, screen_id, ops, **extra):
    """Chama o endpoint REST para observar o status HTTP real (409/422)."""
    payload = {"screen_id": screen_id, "ops": ops}
    payload.update(extra)
    return await client.post("/mcp/tools/edit_screen_html", headers=headers, json=payload)


async def _edit_rpc(client, headers, screen_id, ops, **extra):
    """Chama o mesmo tool pelo envelope JSON-RPC (/mcp)."""
    payload = {"screen_id": screen_id, "ops": ops}
    payload.update(extra)
    return await _call_tool(client, headers, "edit_screen_html", payload)


def _payload(rpc_response):
    assert rpc_response.status_code == 200, rpc_response.text
    body = rpc_response.json()
    assert "result" in body, body
    return json.loads(body["result"]["content"][0]["text"])


def _ok(response):
    assert response.status_code == 200, response.text
    return response.json()


async def _snapshot(client, screen_id):
    res = await client.get(f"/api/screens/{screen_id}")
    assert res.status_code == 200, res.text
    data = res.json()
    revs = await client.get(f"/api/screens/{screen_id}/revisions")
    assert revs.status_code == 200, revs.text
    return data["html_content"], data["current_revision"], len(revs.json())


@pytest.mark.asyncio
async def test_mcp_edit_screen_html_suite():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        email = f"mcp_edit_ops_{secrets.token_hex(4)}@empresa.com"
        reg = await client.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": "Password123!",
                "name": "MCP Edit Ops Tester",
                "organization_name": f"Org Edit {secrets.token_hex(3)}",
            },
        )
        assert reg.status_code == 200, reg.text
        csrf = client.cookies.get("mockbird_csrf")
        if csrf:
            client.headers["X-CSRF-Token"] = csrf

        proj_res = await client.post(
            "/api/projects",
            json={"name": "Edit Ops Project", "description": "QA do edit_screen_html"},
        )
        assert proj_res.status_code == 200, proj_res.text
        project_id = proj_res.json()["id"]

        # --- tela do happy path: um único <h1> com "Old" -------------------
        happy_html = '<main data-mb-id="root"><h1 data-mb-id="t">Old</h1></main>'
        happy_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={"name": "Happy Screen", "html_content": happy_html},
        )
        assert happy_res.status_code == 200, happy_res.text
        happy_id = happy_res.json()["id"]

        # --- tela com partial + texto repetido (ambiguidade) ---------------
        partial_html = (
            "<!-- PARTIAL:sidebar -->\n"
            '<aside data-mb-component="sidebar" data-mb-id="omni-sidebar">\n'
            '  <nav data-mb-id="sidebar-links">OmniChat Nav</nav>\n'
            "</aside>\n"
            "<!-- /PARTIAL:sidebar -->\n"
            '<main data-mb-id="chat-inbox">\n'
            '  <h1 data-mb-id="inbox-title">Atendimento OmniChat</h1>\n'
            '  <p data-mb-id="p1">dup</p>\n'
            '  <p data-mb-id="p2">dup</p>\n'
            "</main>"
        )
        partial_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={"name": "Partial Screen", "html_content": partial_html},
        )
        assert partial_res.status_code == 200, partial_res.text
        partial_id = partial_res.json()["id"]

        dup_html = '<main data-mb-id="dup-host"><div data-mb-id="alpha">MARK</div></main>'
        dup_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={"name": "Duplicate Id Screen", "html_content": dup_html},
        )
        assert dup_res.status_code == 200, dup_res.text
        dup_id = dup_res.json()["id"]

        key_res = await client.post(
            "/api/mcp/keys",
            json={
                "name": "Chave Edit Ops",
                "project_ids": [project_id],
                "scopes": ["project:read", "project:write", "screen:read", "screen:write"],
            },
        )
        assert key_res.status_code == 200, key_res.text
        headers = {"Authorization": f"Bearer {key_res.json()['raw_key']}"}

        # ================= happy path =================
        happy_html_before, happy_rev, happy_revs = await _snapshot(client, happy_id)

        happy = _ok(
            await _edit(
                client, headers, happy_id, [{"op": "replace", "find": "Old", "replace": "New"}]
            )
        )
        assert happy["status"] == "success", happy
        assert happy["revision"] == happy_rev + 1, happy
        assert len(happy["applied_ops"]) == 1, happy
        assert "html_content" not in happy, happy
        assert happy["diff"]["chars_before"] == len(happy_html_before), happy
        assert happy["diff"]["delta"] == 0, happy

        state = _payload(
            await _call_tool(
                client,
                headers,
                "get_screen",
                {"screen_id": happy_id, "fields": ["current_revision", "html_content"]},
            )
        )
        assert state["current_revision"] == happy_rev + 1, state
        assert "New" in state["html_content"], state
        assert ">Old<" not in state["html_content"], state

        _, happy_rev_new, happy_revs_new = await _snapshot(client, happy_id)
        assert happy_rev_new == happy_rev + 1, happy_rev_new
        assert happy_revs_new == happy_revs + 1, (happy_revs, happy_revs_new)

        # mesmo tool pelo envelope JSON-RPC (/mcp)
        rpc = _payload(
            await _edit_rpc(
                client, headers, happy_id, [{"op": "replace", "find": "New", "replace": "Novo"}]
            )
        )
        assert rpc["status"] == "success", rpc
        assert rpc["revision"] == happy_rev_new + 1, rpc

        # ============ failure (a): segunda op ambígua ============
        part_html_before, part_rev, part_revs = await _snapshot(client, partial_id)
        ambiguous = await _edit(
            client,
            headers,
            partial_id,
            [
                {"op": "replace", "find": "Atendimento", "replace": "Fila"},
                {"op": "replace", "find": "dup", "replace": "unico"},
            ],
        )
        assert ambiguous.status_code == 422, ambiguous.text
        amb_body = ambiguous.json()["detail"]
        assert amb_body["code"] == "ambiguous", amb_body
        assert amb_body["occurrences"] == 2, amb_body
        assert amb_body["op_index"] == 1, amb_body

        part_html_after, part_rev_after, part_revs_after = await _snapshot(client, partial_id)
        assert part_html_after == part_html_before, "atomicidade violada no caminho de erro"
        assert part_rev_after == part_rev, part_rev_after
        assert part_revs_after == part_revs, (part_revs, part_revs_after)

        # ============ failure (b): resultado já correto => noop ============
        noop = _ok(
            await _edit(
                client,
                headers,
                happy_id,
                [{"op": "replace", "find": "Novo", "replace": "Novo"}],
            )
        )
        assert noop["status"] == "noop", noop
        assert noop["applied_ops"] == [], noop
        assert noop["revision"] == happy_rev_new + 1, noop
        _, happy_rev_noop, happy_revs_noop = await _snapshot(client, happy_id)
        assert happy_rev_noop == happy_rev_new + 1, happy_rev_noop
        assert happy_revs_noop == happy_revs_new + 1, (happy_revs_new, happy_revs_noop)

        empty = _ok(await _edit(client, headers, happy_id, []))
        assert empty["status"] == "noop", empty
        assert empty["revision"] == happy_rev_noop, empty

        # ============ failure (c): guard de partials ============
        part_html_before, part_rev, part_revs = await _snapshot(client, partial_id)
        blocked = await _edit(
            client,
            headers,
            partial_id,
            [{"op": "replace", "find": "OmniChat Nav", "replace": "Nav"}],
        )
        assert blocked.status_code == 409, blocked.text
        blocked_body = blocked.json()["detail"]
        assert blocked_body["partials"] == ["sidebar"], blocked_body
        assert "sidebar" in blocked_body["detail"], blocked_body
        part_html_after, part_rev_after, part_revs_after = await _snapshot(client, partial_id)
        assert part_html_after == part_html_before
        assert part_rev_after == part_rev
        assert part_revs_after == part_revs

        allowed = _ok(
            await _edit(
                client,
                headers,
                partial_id,
                [{"op": "replace", "find": "OmniChat Nav", "replace": "Nav"}],
                allow_component_edit=True,
            )
        )
        assert allowed["status"] == "success", allowed
        part_html_allowed, part_rev_allowed, part_revs_allowed = await _snapshot(client, partial_id)
        assert ">Nav<" in part_html_allowed, part_html_allowed
        assert part_rev_allowed == part_rev + 1, part_rev_allowed
        assert part_revs_allowed == part_revs + 1, (part_revs, part_revs_allowed)

        # ============ extra: validate recusa id duplicado ============
        duplicated_ops = [
            {
                "op": "replace",
                "find": "MARK",
                "replace": '<div data-mb-id="beta">A</div><div data-mb-id="beta">B</div>',
            }
        ]
        dup_html_before, dup_rev, dup_revs = await _snapshot(client, dup_id)
        duplicated = await _edit(client, headers, dup_id, duplicated_ops, ensure_mb_ids=False)
        assert duplicated.status_code == 422, duplicated.text
        dup_body = duplicated.json()["detail"]
        assert dup_body["code"] == "duplicate_id", dup_body
        assert "beta" in dup_body["ids"], dup_body
        dup_html_after, dup_rev_after, dup_revs_after = await _snapshot(client, dup_id)
        assert dup_html_after == dup_html_before
        assert dup_rev_after == dup_rev
        assert dup_revs_after == dup_revs

        # Mesmo com ensure_mb_ids=true (default), colisão de `id` HTML continua recusada (422)
        dup_html_id = await _edit(
            client,
            headers,
            dup_id,
            [{"op": "replace", "find": "MARK", "replace": '<div id="dup-id">A</div><div id="dup-id">B</div>'}],
        )
        assert dup_html_id.status_code == 422, dup_html_id.text
        assert dup_html_id.json()["detail"]["code"] == "duplicate_id"

        # ensure_mb_ids roda ANTES do gate: o duplicado é renomeado e passa
        repaired = _ok(
            await _edit(
                client, headers, dup_id, duplicated_ops, ensure_mb_ids=True, validate=True
            )
        )
        assert repaired["status"] == "success", repaired
        dup_html_repaired, _, _ = await _snapshot(client, dup_id)
        assert 'data-mb-id="beta-1"' in dup_html_repaired, dup_html_repaired

        # ============ validate=False desliga o gate ============
        relaxed = _ok(
            await _edit(
                client,
                headers,
                dup_id,
                [{"op": "replace", "find": "beta-1", "replace": "beta"}],
                ensure_mb_ids=False,
                validate=False,
            )
        )
        assert relaxed["status"] == "success", relaxed

        # ============ R1 + R5 + R7 + R8: partial com atributos, create_screen.screen_id, patch selector, append_css ============
        created_res = await _call_tool(
            client,
            headers,
            "create_screen",
            {
                "project_id": project_id,
                "name": "Audit R1-R8",
                "html_content": (
                    "<head><style>.box{color:#111}</style></head>"
                    "<body>"
                    "<!-- component:sidebar size=md tone=ghost state=default -->"
                    "<nav>Sidebar Canonica</nav>"
                    "<!-- /component:sidebar -->"
                    '<main><p class="lead">Texto</p></main>'
                    "</body>"
                ),
            },
        )
        created_payload = _payload(created_res)
        assert created_payload["screen_id"] == created_payload["screen"]["id"], created_payload
        r1_id = created_payload["screen_id"]

        # R1: insert_before/insert_after no marcador com atributos ou corpo do partial deve falhar (422 invalid_anchor ou 409)
        r1_prefix = await _edit(
            client,
            headers,
            r1_id,
            [{"op": "insert_after", "anchor": "<!-- component:sidebar", "html": "<span>x</span>"}],
        )
        assert r1_prefix.status_code in (409, 422), r1_prefix.text

        r1_before_close = await _edit(
            client,
            headers,
            r1_id,
            [{"op": "insert_before", "anchor": "<!-- /component:sidebar -->", "html": "<span>x</span>"}],
        )
        assert r1_before_close.status_code == 409, r1_before_close.text

        # R1 + R3: fora do marcador (insert_after token completo de fechamento) é permitido e injeta data-mb-id por default
        r1_outside = _ok(
            await _edit(
                client,
                headers,
                r1_id,
                [{"op": "insert_after", "anchor": "<!-- /component:sidebar -->", "html": '<div id="after-sb">OK</div>'}],
            )
        )
        assert r1_outside["status"] == "success", r1_outside
        r1_html_after_r3, _, _ = await _snapshot(client, r1_id)
        assert 'data-mb-id="' in r1_html_after_r3, r1_html_after_r3

        # R8: append_css no edit_screen_html
        r8_res = _ok(
            await _edit(
                client,
                headers,
                r1_id,
                [{"op": "append_css", "css": "@media (max-width:900px){.lead{font-size:14px}}"}],
            )
        )
        assert r8_res["status"] == "success", r8_res
        r1_html_after_css, _, _ = await _snapshot(client, r1_id)
        assert "@media (max-width:900px){.lead{font-size:14px}}" in r1_html_after_css

        # R7: patch_screen_element aceita selector CSS e respeita partial
        r7_blocked = await client.post(
            "/mcp/tools/patch_screen_element",
            headers=headers,
            json={"screen_id": r1_id, "selector": "nav", "new_html_snippet": "<nav>Alterado</nav>"},
        )
        assert r7_blocked.status_code == 409, r7_blocked.text

        r7_ok = _ok(
            await client.post(
                "/mcp/tools/patch_screen_element",
                headers=headers,
                json={"screen_id": r1_id, "selector": "p.lead", "new_html_snippet": '<p class="lead">Atualizado</p>'},
            )
        )
        assert r7_ok["status"] == "success", r7_ok
        r1_html_final, _, _ = await _snapshot(client, r1_id)
        assert '<p class="lead">Atualizado</p>' in r1_html_final
