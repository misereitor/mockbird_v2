"""E2E das ferramentas MCP `get_component_source` / `set_component_source`.

Valida a fonte canônica de componentes/parciais e a propagação transacional:
- happy: 2 telas com o mesmo partial -> 1 chamada, 1 revisão por tela;
- falha: marcador malformado em uma tela -> HTTP 409 e todas as telas byte a byte iguais;
- aninhado: o regex genérico (não-guloso + backreference) não isola `inner`; o padrão
  por componente isola, e a propagação de `outer` envolve exatamente uma vez;
- partial repetido duas vezes na mesma tela -> ambos os spans atualizados, 1 revisão.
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


SIDEBAR_HTML = (
    "<!-- PARTIAL:sidebar -->\n"
    '<aside data-mb-id="omni-sidebar">Original</aside>\n'
    "<!-- /PARTIAL:sidebar -->\n"
    '<main data-mb-id="body">corpo</main>'
)

NESTED_HTML = (
    "<!-- PARTIAL:outer -->X"
    "<!-- PARTIAL:inner -->Y<!-- /PARTIAL:inner -->"
    "Z<!-- /PARTIAL:outer -->"
)

DOUBLE_HTML = (
    "<!-- PARTIAL:sidebar -->\n"
    '<aside data-mb-id="s1">A</aside>\n'
    "<!-- /PARTIAL:sidebar -->\n"
    '<main data-mb-id="m1">meio</main>\n'
    "<!-- PARTIAL:sidebar -->\n"
    '<aside data-mb-id="s2">B</aside>\n'
    "<!-- /PARTIAL:sidebar -->"
)


@pytest.mark.asyncio
async def test_mcp_component_source_suite():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        email = f"mcp_comp_src_{secrets.token_hex(4)}@empresa.com"
        reg = await client.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": "Password123!",
                "name": "MCP Component Source Tester",
                "organization_name": f"Org Comp {secrets.token_hex(3)}",
            },
        )
        assert reg.status_code == 200, reg.text
        csrf = client.cookies.get("mockbird_csrf")
        if csrf:
            client.headers["X-CSRF-Token"] = csrf

        proj_res = await client.post(
            "/api/projects",
            json={"name": "Component Source Project", "description": "QA da fonte canônica"},
        )
        assert proj_res.status_code == 200, proj_res.text
        project_id = proj_res.json()["id"]

        async def create_screen(name, html):
            res = await client.post(
                f"/api/projects/{project_id}/screens",
                json={"name": name, "html_content": html},
            )
            assert res.status_code == 200, res.text
            return res.json()["id"]

        s1_id = await create_screen("Inbox Um", SIDEBAR_HTML)
        s2_id = await create_screen("Inbox Dois", SIDEBAR_HTML)
        nested_id = await create_screen("Nested Screen", NESTED_HTML)

        key_res = await client.post(
            "/api/mcp/keys",
            json={
                "name": "Chave Component Source",
                "project_ids": [project_id],
                "scopes": ["project:read", "project:write", "screen:read", "screen:write"],
            },
        )
        assert key_res.status_code == 200, key_res.text
        headers = {"Authorization": f"Bearer {key_res.json()['raw_key']}"}

        # ============ seeding da biblioteca (presets de partial) ============
        library = _payload(
            await _call_tool(
                client, headers, "get_component_library", {"project_id": project_id}
            )
        )
        assert library["total_components"] >= 1, library

        seeded = _payload(
            await _call_tool(
                client,
                headers,
                "get_component_source",
                {"project_id": project_id, "component_id": "card-surface"},
            )
        )
        assert seeded["is_preset"] is True, seeded
        assert seeded["component_id"] == "card-surface", seeded
        assert seeded["source_html"], seeded
        assert "PARTIAL" not in seeded["source_html"], seeded  # guarda só o corpo

        # preset sem marcador de partial NÃO deve ser semeado na fonte canônica
        for skipped in ("mb-btn-primary", "mb-input-field", "mb-status-badge"):
            missing = await client.post(
                "/mcp/tools/get_component_source",
                headers=headers,
                json={"project_id": project_id, "component_id": skipped},
            )
            assert missing.status_code == 404, (skipped, missing.text)
            assert missing.json()["detail"] == "Componente não encontrado"

        # ================= happy path: 2 telas =================
        snap_1 = await _snapshot(client, s1_id)
        snap_2 = await _snapshot(client, s2_id)

        set_res = await client.post(
            "/mcp/tools/set_component_source",
            headers=headers,
            json={
                "project_id": project_id,
                "component_id": "sidebar",
                "source_html": "<aside>NEW</aside>",
            },
        )
        assert set_res.status_code == 200, set_res.text
        applied = set_res.json()
        assert applied["status"] == "success", applied
        assert applied["total"] == 2, applied
        affected = {s["screen_id"] for s in applied["updated_screens"]}
        assert affected == {s1_id, s2_id}, applied
        for entry in applied["updated_screens"]:
            assert entry["revision"] == 2, entry
            assert len(entry["name"]) >= 2, entry

        for screen_id, before in ((s1_id, snap_1), (s2_id, snap_2)):
            html_after, rev_after, revs_after = await _snapshot(client, screen_id)
            assert (
                "<!-- PARTIAL:sidebar --><aside>NEW</aside><!-- /PARTIAL:sidebar -->" in html_after
            ), html_after
            assert "Original" not in html_after, html_after
            assert rev_after == before[1] + 1, (before[1], rev_after)
            assert revs_after == before[2] + 1, (before[2], revs_after)

        read = _payload(
            await _call_tool(
                client,
                headers,
                "get_component_source",
                {"project_id": project_id, "component_id": "sidebar"},
            )
        )
        assert read["component_id"] == "sidebar", read
        assert read["source_html"] == "<aside>NEW</aside>", read
        # a linha veio do seed de presets (get_component_library foi chamado antes);
        # o importante é que a fonte canônica foi atualizada e continua rastreável.
        assert isinstance(read["is_preset"], bool), read
        assert read["updated_at"], read
        assert {u["screen_id"] for u in read["used_by_screens"]} == {s1_id, s2_id}, read

        # mesmo tool pelo envelope JSON-RPC (/mcp)
        rpc = _payload(
            await _call_tool(
                client,
                headers,
                "set_component_source",
                {
                    "project_id": project_id,
                    "component_id": "sidebar",
                    "source_html": "<aside>RPC</aside>",
                },
            )
        )
        assert rpc["status"] == "success", rpc
        assert rpc["total"] == 2, rpc

        # ================= caso aninhado (regressão do regex genérico) =================
        nested_before, nested_rev, nested_revs = await _snapshot(client, nested_id)
        assert nested_before == NESTED_HTML, nested_before

        inner_res = await client.post(
            "/mcp/tools/set_component_source",
            headers=headers,
            json={
                "project_id": project_id,
                "component_id": "inner",
                "source_html": "<em>Y2</em>",
            },
        )
        assert inner_res.status_code == 200, inner_res.text
        inner_body = inner_res.json()
        assert inner_body["total"] == 1, inner_body
        assert inner_body["updated_screens"][0]["screen_id"] == nested_id, inner_body

        nested_after, _, nested_revs_after = await _snapshot(client, nested_id)
        expected_inner = (
            "<!-- PARTIAL:outer -->X"
            "<!-- PARTIAL:inner --><em>Y2</em><!-- /PARTIAL:inner -->"
            "Z<!-- /PARTIAL:outer -->"
        )
        assert nested_after == expected_inner, (nested_after, expected_inner)
        assert nested_revs_after == nested_revs + 1, (nested_revs, nested_revs_after)
        assert "PARTIAL:outer -->X" in nested_after, nested_after

        outer_res = await client.post(
            "/mcp/tools/set_component_source",
            headers=headers,
            json={
                "project_id": project_id,
                "component_id": "outer",
                "source_html": "<div>ALL</div>",
            },
        )
        assert outer_res.status_code == 200, outer_res.text
        assert outer_res.json()["total"] == 1, outer_res.json()

        nested_final, _, _ = await _snapshot(client, nested_id)
        assert nested_final == "<!-- PARTIAL:outer --><div>ALL</div><!-- /PARTIAL:outer -->", nested_final
        assert "PARTIAL:inner" not in nested_final, nested_final
        assert nested_final.count("PARTIAL:outer") == 2, nested_final

        # ================= partial repetido duas vezes na mesma tela =================
        double_id = await create_screen("Double Partial Screen", DOUBLE_HTML)
        double_before, double_rev, double_revs = await _snapshot(client, double_id)
        assert double_before.count("<!-- PARTIAL:sidebar -->") == 2, double_before

        double_res = await client.post(
            "/mcp/tools/set_component_source",
            headers=headers,
            json={
                "project_id": project_id,
                "component_id": "sidebar",
                "source_html": "<aside>DUPLO</aside>",
            },
        )
        assert double_res.status_code == 200, double_res.text
        double_body = double_res.json()
        double_entries = [s for s in double_body["updated_screens"] if s["screen_id"] == double_id]
        assert len(double_entries) == 1, double_body  # a tela conta UMA vez
        assert double_entries[0]["revision"] == double_rev + 1, double_body

        double_after, _, double_revs_after = await _snapshot(client, double_id)
        assert double_after.count("<aside>DUPLO</aside>") == 2, double_after
        assert double_revs_after == double_revs + 1, (double_revs, double_revs_after)

        # ============ escopos e 404 ============
        readonly_key = await client.post(
            "/api/mcp/keys",
            json={
                "name": "Chave Somente Leitura",
                "project_ids": [project_id],
                "scopes": ["project:read", "screen:read"],
            },
        )
        assert readonly_key.status_code == 200, readonly_key.text
        readonly_headers = {"Authorization": f"Bearer {readonly_key.json()['raw_key']}"}

        forbidden = await client.post(
            "/mcp/tools/set_component_source",
            headers=readonly_headers,
            json={
                "project_id": project_id,
                "component_id": "sidebar",
                "source_html": "<aside>X</aside>",
            },
        )
        assert forbidden.status_code == 403, forbidden.text
        assert "screen:write" in forbidden.json()["detail"], forbidden.text

        missing_component = await client.post(
            "/mcp/tools/get_component_source",
            headers=headers,
            json={"project_id": project_id, "component_id": "nao-existe"},
        )
        assert missing_component.status_code == 404, missing_component.text
        assert missing_component.json()["detail"] == "Componente não encontrado"

        # ============ propagate=False grava só a fonte canônica ============
        quiet_id = await create_screen("Quiet Screen", SIDEBAR_HTML)
        quiet_before = await _snapshot(client, quiet_id)
        quiet_res = await client.post(
            "/mcp/tools/set_component_source",
            headers=headers,
            json={
                "project_id": project_id,
                "component_id": "sidebar",
                "source_html": "<aside>SOMENTE FONTE</aside>",
                "propagate": False,
            },
        )
        assert quiet_res.status_code == 200, quiet_res.text
        assert quiet_res.json()["total"] == 0, quiet_res.json()
        quiet_after = await _snapshot(client, quiet_id)
        assert quiet_after[0] == quiet_before[0], "propagate=False não pode tocar telas"
        assert quiet_after[1] == quiet_before[1], quiet_after[1]

        read_quiet = _payload(
            await _call_tool(
                client,
                headers,
                "get_component_source",
                {"project_id": project_id, "component_id": "sidebar"},
            )
        )
        assert read_quiet["source_html"] == "<aside>SOMENTE FONTE</aside>", read_quiet

        # ============ a propagação nunca cruza projetos ============
        other_proj = await client.post(
            "/api/projects",
            json={"name": "Outro Projeto", "description": "isolamento de projeto"},
        )
        assert other_proj.status_code == 200, other_proj.text
        other_project_id = other_proj.json()["id"]
        other_screen = await client.post(
            f"/api/projects/{other_project_id}/screens",
            json={"name": "Tela Externa", "html_content": SIDEBAR_HTML},
        )
        assert other_screen.status_code == 200, other_screen.text
        other_screen_id = other_screen.json()["id"]
        other_before = await _snapshot(client, other_screen_id)

        cross_res = await client.post(
            "/mcp/tools/set_component_source",
            headers=headers,
            json={
                "project_id": project_id,
                "component_id": "sidebar",
                "source_html": "<aside>ISOLADO</aside>",
            },
        )
        assert cross_res.status_code == 200, cross_res.text
        assert all(
            entry["screen_id"] != other_screen_id for entry in cross_res.json()["updated_screens"]
        ), cross_res.json()
        other_after = await _snapshot(client, other_screen_id)
        assert other_after[0] == other_before[0], "propagação vazou para outro projeto"
        assert other_after[1] == other_before[1], other_after[1]

        # ============ falha: marcador malformado -> 409 e rollback total ============
        broken_id = await create_screen(
            "Broken Partial Screen",
            '<!-- PARTIAL:sidebar -->\n<aside data-mb-id="broken">SEM FECHAMENTO</aside>',
        )
        before_state = {}
        for screen_id in (s1_id, s2_id, nested_id, double_id, quiet_id, broken_id):
            before_state[screen_id] = await _snapshot(client, screen_id)

        broken_res = await client.post(
            "/mcp/tools/set_component_source",
            headers=headers,
            json={
                "project_id": project_id,
                "component_id": "sidebar",
                "source_html": "<aside>NAO DEVE GRAVAR</aside>",
            },
        )
        assert broken_res.status_code == 409, broken_res.text
        broken_body = broken_res.json()["detail"]
        assert broken_body["updated_screens"] == [], broken_body
        assert [f["screen_id"] for f in broken_body["failed_screens"]] == [broken_id], broken_body

        for screen_id, before in before_state.items():
            html_after, rev_after, revs_after = await _snapshot(client, screen_id)
            assert html_after == before[0], (screen_id, "html alterado após rollback")
            assert rev_after == before[1], (screen_id, before[1], rev_after)
            assert revs_after == before[2], (screen_id, before[2], revs_after)

        # a fonte canônica também não foi gravada
        read_after_rollback = _payload(
            await _call_tool(
                client,
                headers,
                "get_component_source",
                {"project_id": project_id, "component_id": "sidebar"},
            )
        )
        assert read_after_rollback["source_html"] == "<aside>ISOLADO</aside>", read_after_rollback
