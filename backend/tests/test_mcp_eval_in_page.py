"""E2E da ferramenta MCP `eval_in_page`.

Valida que a expressão JS roda no contexto real da tela, que erros são
reportados sem derrubar a chamada HTTP e que a tela permanece somente leitura
(nenhuma revisão criada/alterada) e que cada chamada usa uma página nova.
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


async def _call_eval(client, headers, screen_id, expression, **extra):
    payload = {"screen_id": screen_id, "expression": expression}
    payload.update(extra)
    return await client.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "eval_in_page", "arguments": payload},
    })


def _payload(rpc_response):
    assert rpc_response.status_code == 200
    body = rpc_response.json()
    assert "result" in body, body
    return json.loads(body["result"]["content"][0]["text"])


@pytest.mark.asyncio
async def test_mcp_eval_in_page_suite():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=60.0) as client:
        email = f"mcp_eval_{secrets.token_hex(4)}@empresa.com"
        reg = await client.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": "Password123!",
                "name": "MCP Eval Tester",
                "organization_name": f"Org Eval {secrets.token_hex(3)}",
            },
        )
        assert reg.status_code == 200, reg.text
        csrf = client.cookies.get("mockbird_csrf")
        if csrf:
            client.headers["X-CSRF-Token"] = csrf

        proj_res = await client.post(
            "/api/projects",
            json={"name": "Eval In Page Project", "description": "QA do eval_in_page"},
        )
        assert proj_res.status_code == 200, proj_res.text
        project_id = proj_res.json()["id"]

        html = "<div id='a'>A</div><div id='b'>B</div><div id='c'>C</div>"
        s_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={"name": "Eval Screen", "html_content": html, "viewport": "desktop"},
        )
        assert s_res.status_code == 200, s_res.text
        screen = s_res.json()
        screen_id = screen["id"]

        key_res = await client.post(
            "/api/mcp/keys",
            json={
                "name": "Chave Eval",
                "project_ids": [project_id],
                "scopes": ["project:read", "screen:read"],
            },
        )
        assert key_res.status_code == 200, key_res.text
        headers = {"Authorization": f"Bearer {key_res.json()['raw_key']}"}

        before = await client.get(f"/api/screens/{screen_id}")
        assert before.status_code == 200, before.text
        revision_before = before.json()["current_revision"]

        # happy: contagem de divs no DOM real
        happy = _payload(await _call_eval(client, headers, screen_id,
                                          "document.querySelectorAll('div').length"))
        assert happy["ok"] is True, happy
        assert happy["result"] == 3, happy
        assert happy["error"] is None

        # happy: typeof retorna string real (não objeto serializado)
        typeof_res = _payload(await _call_eval(client, headers, screen_id, "typeof $$"))
        assert typeof_res["ok"] is True, typeof_res
        assert isinstance(typeof_res["result"], str)
        assert typeof_res["result"] in ("function", "undefined"), typeof_res

        # failure: throw retorna ok:false com a mensagem, mas HTTP continua 200
        thrown_rpc = await _call_eval(client, headers, screen_id, "throw new Error('boom')")
        assert thrown_rpc.status_code == 200
        thrown = _payload(thrown_rpc)
        assert thrown["ok"] is False, thrown
        assert thrown["error"] is not None
        assert thrown["error"]["message"] == "boom", thrown["error"]

        # fresh page: estado de window não vaza entre chamadas
        set_res = _payload(await _call_eval(client, headers, screen_id, "window.__x = 1"))
        assert set_res["ok"] is True, set_res
        assert set_res["result"] == 1, set_res
        get_res = _payload(await _call_eval(client, headers, screen_id, "window.__x"))
        assert get_res["ok"] is True, get_res
        # undefined serializa como null JSON: página nova não herdou o estado
        assert get_res["result"] is None, get_res

        # viewport como objeto {width,height}
        vp_res = _payload(await _call_eval(
            client, headers, screen_id, "window.innerWidth", viewport={"width": 800, "height": 600}
        ))
        assert vp_res["ok"] is True, vp_res
        assert vp_res["result"] == 800, vp_res

        # revisão inalterada após todas as chamadas
        after = await client.get(f"/api/screens/{screen_id}")
        assert after.status_code == 200, after.text
        assert after.json()["current_revision"] == revision_before
        assert get_res["current_revision"] == revision_before
