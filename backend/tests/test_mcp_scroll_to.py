"""E2E da ferramenta MCP `scroll_to`.

Valida a rolagem pura exposta pela F12: a página rola até o alvo e o PNG
retornado é da VIEWPORT (1440x900 por padrão), não da página inteira — o
elemento aparece em contexto e a imagem continua barata. Como `scroll_screen_to`
nunca clica/foca/hoveriza, o caminho de falha (sem alvo, seletor inexistente)
também é resposta legítima: HTTP 200 com `error_code`, sem `screenshot_url` e
sem asset persistido.

Cenários:
1. happy — página alta, `selector="#target"` -> `status: "success"`, PNG da
   viewport (altura 900, não a página toda) e `screenshot_url` baixável;
2. `element_mb_id` resolve o alvo sem `selector`;
3. sem nenhum alvo -> HTTP 200, `error_code: "no_target"`, sem `screenshot_url`;
4. seletor inexistente -> HTTP 200, `error_code: "selector_not_found"`, sem
   `screenshot_url` e sem nova linha de asset;
5. viewport dict `{375, 812}` e preset `"mobile"` -> PNG de 375px de largura;
6. JSON-RPC devolve content parts `["text", "image"]` com `mimeType` PNG;
7. `screenshot_bytes` (não serializável em JSON) nunca aparece na resposta.
"""

import base64
import json
import os
import secrets
import struct

import httpx
import pytest

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8091")

# Página alta demais para a viewport desktop (900px): o alvo fica abaixo da dobra.
TALL_HTML = (
    '<div style="height:1600px;background:#e2e8f0">topo</div>'
    '<div id="target" data-mb-id="target" style="width:320px;height:50px;background:#38bdf8">alvo</div>'
    '<div style="height:350px;background:#e2e8f0">base</div>'
)
TALL_CSS = "html,body{margin:0;padding:0}"


def _stack_is_up() -> bool:
    try:
        return httpx.get(f"{BASE_URL}/api/health", timeout=2.0).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _stack_is_up(), reason=f"stack de homologação indisponível em {BASE_URL}"
)


def _png_size(png_bytes: bytes):
    """Lê largura/altura do chunk IHDR do PNG (sem Pillow)."""
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n", "assinatura PNG inválida"
    return struct.unpack(">II", png_bytes[16:24])


async def _fixture(client):
    """Registra usuário, cria projeto + tela alta e devolve (headers MCP, screen_id, project_id)."""
    email = f"mcp_scroll_{secrets.token_hex(4)}@empresa.com"
    reg = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "name": "Scroll To Tester",
            "organization_name": f"Org Scroll {secrets.token_hex(3)}",
        },
    )
    assert reg.status_code == 200, reg.text
    csrf = client.cookies.get("mockbird_csrf")
    if csrf:
        client.headers["X-CSRF-Token"] = csrf

    proj_res = await client.post(
        "/api/projects",
        json={"name": "Scroll To Project", "description": "QA do scroll_to"},
    )
    assert proj_res.status_code == 200, proj_res.text
    project_id = proj_res.json()["id"]

    screen_res = await client.post(
        f"/api/projects/{project_id}/screens",
        json={"name": "Tall Screen", "html_content": TALL_HTML, "css_content": TALL_CSS},
    )
    assert screen_res.status_code == 200, screen_res.text
    screen_id = screen_res.json()["id"]

    key_res = await client.post(
        "/api/mcp/keys",
        json={
            "name": "Chave Scroll",
            "project_ids": [project_id],
            "scopes": ["project:read", "screen:read"],
        },
    )
    assert key_res.status_code == 200, key_res.text
    headers = {"Authorization": f"Bearer {key_res.json()['raw_key']}"}
    return headers, screen_id, project_id


@pytest.mark.asyncio
async def test_mcp_scroll_to_suite():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=90.0) as client:
        headers, screen_id, project_id = await _fixture(client)

        # 1. happy: alvo abaixo da dobra -> rola e devolve PNG da VIEWPORT (1440x900)
        happy = await client.post(
            "/mcp/tools/scroll_to",
            headers=headers,
            json={"screen_id": screen_id, "selector": "#target"},
        )
        assert happy.status_code == 200, happy.text
        body = happy.json()
        assert body["status"] == "success", body
        assert body["scrolled"] is True, body
        assert body["selector"] == "#target", body
        assert body["screen_id"] == screen_id, body
        assert body["screen_name"] == "Tall Screen", body
        assert "screenshot_bytes" not in body, sorted(body)

        png = base64.b64decode(body["image_base64"])
        width, height = _png_size(png)
        assert (width, height) == (1440, 900), (width, height)

        assert body["screenshot_url"], body
        fetched = await client.get(body["screenshot_url"])
        assert fetched.status_code == 200, fetched.text
        assert fetched.headers["content-type"].startswith("image/png"), fetched.headers
        assert _png_size(fetched.content) == (1440, 900), _png_size(fetched.content)

        # 2. element_mb_id resolve o alvo sem selector
        by_id = await client.post(
            "/mcp/tools/scroll_to",
            headers=headers,
            json={"screen_id": screen_id, "element_mb_id": "target"},
        )
        assert by_id.status_code == 200, by_id.text
        id_body = by_id.json()
        assert id_body["status"] == "success", id_body
        assert "#target" in id_body["selector"], id_body
        assert _png_size(base64.b64decode(id_body["image_base64"])) == (1440, 900)

        # 3. sem nenhum alvo -> resposta legítima, sem screenshot_url
        no_target = await client.post(
            "/mcp/tools/scroll_to", headers=headers, json={"screen_id": screen_id}
        )
        assert no_target.status_code == 200, no_target.text
        nt_body = no_target.json()
        assert nt_body["status"] == "error", nt_body
        assert nt_body["error_code"] == "no_target", nt_body
        assert "screenshot_url" not in nt_body, nt_body
        assert "screenshot_bytes" not in nt_body, sorted(nt_body)

        # 4. seletor inexistente -> HTTP 200, sem screenshot_url e sem asset novo
        assets_before = await client.get(f"/api/projects/{project_id}/assets")
        assert assets_before.status_code == 200, assets_before.text
        count_before = len(assets_before.json())

        missing = await client.post(
            "/mcp/tools/scroll_to",
            headers=headers,
            json={"screen_id": screen_id, "selector": "#does-not-exist"},
        )
        assert missing.status_code == 200, missing.text
        miss_body = missing.json()
        assert miss_body["status"] == "error", miss_body
        assert miss_body["error_code"] == "selector_not_found", miss_body
        assert "screenshot_url" not in miss_body, miss_body
        assert "screenshot_bytes" not in miss_body, sorted(miss_body)

        assets_after = await client.get(f"/api/projects/{project_id}/assets")
        assert assets_after.status_code == 200, assets_after.text
        assert len(assets_after.json()) == count_before, "falha persistiu asset indevido"

        # 5. viewport dict {375, 812} e preset "mobile" -> PNG de 375px de largura
        dict_vp = await client.post(
            "/mcp/tools/scroll_to",
            headers=headers,
            json={"screen_id": screen_id, "selector": "#target", "viewport": {"width": 375, "height": 812}},
        )
        assert dict_vp.status_code == 200, dict_vp.text
        dict_body = dict_vp.json()
        assert dict_body["status"] == "success", dict_body
        assert _png_size(base64.b64decode(dict_body["image_base64"]))[0] == 375, dict_body["viewport"]

        preset_vp = await client.post(
            "/mcp/tools/scroll_to",
            headers=headers,
            json={"screen_id": screen_id, "selector": "#target", "viewport": "mobile"},
        )
        assert preset_vp.status_code == 200, preset_vp.text
        preset_body = preset_vp.json()
        assert preset_body["status"] == "success", preset_body
        assert _png_size(base64.b64decode(preset_body["image_base64"])) == (375, 812), preset_body["viewport"]

        # 6. JSON-RPC: content parts ["text", "image"] com mimeType image/png
        rpc = await client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "scroll_to",
                    "arguments": {"screen_id": screen_id, "selector": "#target"},
                },
            },
        )
        assert rpc.status_code == 200, rpc.text
        rpc_body = rpc.json()
        assert "result" in rpc_body, rpc_body
        content = rpc_body["result"]["content"]
        assert [part["type"] for part in content] == ["text", "image"], content
        text_part = json.loads(content[0]["text"])
        assert text_part["status"] == "success", text_part
        assert "image_base64" not in text_part, sorted(text_part)
        assert "screenshot_bytes" not in text_part, sorted(text_part)
        image_part = content[1]
        assert image_part["mimeType"] == "image/png", image_part
        assert _png_size(base64.b64decode(image_part["data"])) == (1440, 900)
