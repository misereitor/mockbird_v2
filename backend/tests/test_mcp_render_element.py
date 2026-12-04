"""E2E da ferramenta MCP `render_screen_element`.

Valida o recorte de um elemento pequeno (PNG do tamanho do elemento, não da
viewport), a URL pública do asset e o caminho de falha quando o seletor não
existe (HTTP 200 com `status: "error"`, sem persistir asset).
"""

import base64
import json
import os
import secrets
import struct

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


def _png_size(png_bytes: bytes):
    """Lê largura/altura do chunk IHDR do PNG (sem Pillow)."""
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n", "assinatura PNG inválida"
    return struct.unpack(">II", png_bytes[16:24])


async def _call_element(client, headers, payload):
    return await client.post(
        "/mcp/tools/render_screen_element", headers=headers, json=payload
    )


@pytest.mark.asyncio
async def test_mcp_render_element_suite():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=90.0) as client:
        email = f"mcp_element_{secrets.token_hex(4)}@empresa.com"
        reg = await client.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": "Password123!",
                "name": "MCP Element Tester",
                "organization_name": f"Org Element {secrets.token_hex(3)}",
            },
        )
        assert reg.status_code == 200, reg.text
        csrf = client.cookies.get("mockbird_csrf")
        if csrf:
            client.headers["X-CSRF-Token"] = csrf

        proj_res = await client.post(
            "/api/projects",
            json={"name": "Render Element Project", "description": "QA do render_screen_element"},
        )
        assert proj_res.status_code == 200, proj_res.text
        project_id = proj_res.json()["id"]

        html = "<div id='box'>Widget</div>"
        css = "html,body{margin:0;padding:0}#box{width:300px;height:470px;background:#22aa55;color:#fff}"
        screen_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={"name": "Element Screen", "html_content": html, "css_content": css},
        )
        assert screen_res.status_code == 200, screen_res.text
        screen = screen_res.json()
        screen_id = screen["id"]

        key_res = await client.post(
            "/api/mcp/keys",
            json={
                "name": "Chave Element",
                "project_ids": [project_id],
                "scopes": ["project:read", "screen:read"],
            },
        )
        assert key_res.status_code == 200, key_res.text
        headers = {"Authorization": f"Bearer {key_res.json()['raw_key']}"}

        # happy: recorte exato do elemento (300x470) dentro de uma página 1200x800
        happy = await _call_element(
            client,
            headers,
            {
                "screen_id": screen_id,
                "selector": "#box",
                "viewport": {"width": 1200, "height": 800},
            },
        )
        assert happy.status_code == 200, happy.text
        body = happy.json()
        assert body["status"] == "success", body
        assert body["selector"] == "#box", body
        assert body["screen_id"] == screen_id, body
        assert body["screen_name"] == "Element Screen", body
        assert body["viewport"]["width"] == 1200 and body["viewport"]["height"] == 800, body

        png = base64.b64decode(body["image_base64"])
        assert _png_size(png) == (300, 470), _png_size(png)

        assert body["screenshot_url"], body
        fetched = await client.get(body["screenshot_url"])
        assert fetched.status_code == 200, fetched.text
        assert fetched.headers["content-type"].startswith("image/png"), fetched.headers
        assert _png_size(fetched.content) == (300, 470), _png_size(fetched.content)

        # failure: seletor inexistente é resposta legítima, não erro de servidor
        missing = await _call_element(
            client, headers, {"screen_id": screen_id, "selector": "#nope"}
        )
        assert missing.status_code == 200, missing.text
        err = missing.json()
        assert err["status"] == "error", err
        assert err["error_code"] == "selector_not_found", err
        assert "screenshot_url" not in err, err
        assert err["screen_id"] == screen_id, err

        # JSON-RPC: emite imagem nativa MCP com o base64 omitido do texto
        rpc = await client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "render_screen_element",
                    "arguments": {
                        "screen_id": screen_id,
                        "selector": "#box",
                        "viewport": {"width": 1200, "height": 800},
                    },
                },
            },
        )
        assert rpc.status_code == 200, rpc.text
        rpc_body = rpc.json()
        assert "result" in rpc_body, rpc_body
        content = rpc_body["result"]["content"]
        text_part = json.loads(content[0]["text"])
        assert text_part["status"] == "success", text_part
        assert "image_base64" not in text_part, text_part
        image_part = content[1]
        assert image_part["type"] == "image", image_part
        assert image_part["mimeType"] == "image/png", image_part
        assert _png_size(base64.b64decode(image_part["data"])) == (300, 470)
