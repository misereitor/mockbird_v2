"""E2E das asserções e da viewport arbitrária nos tools MCP de renderização.

Cobre o atrito F11: depois de dirigir uma interação o agente precisa verificar o
estado com uma asserção real, e uma checagem em 375px com interação precisa ser
possível sem estar limitado aos presets desktop/tablet/mobile.
"""

import base64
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

PAGE_HTML = """<input id="name" value="">
<span id="out">Old</span>"""

PAGE_JS = """document.getElementById('name').addEventListener('input', function () {
  document.getElementById('out').innerText = document.getElementById('name').value;
});"""


def _png_size(png_bytes: bytes):
    """Lê largura/altura do chunk IHDR do PNG (sem Pillow)."""
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n", "assinatura PNG inválida"
    return struct.unpack(">II", png_bytes[16:24])


@pytest.mark.asyncio
async def test_mcp_assert_and_viewport_suite():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=90.0) as client:
        email = f"mcp_assert_{secrets.token_hex(4)}@empresa.com"
        reg = await client.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": "Password123!",
                "name": "MCP Assert Tester",
                "organization_name": f"Org Assert {secrets.token_hex(3)}",
            },
        )
        assert reg.status_code == 200, reg.text
        csrf = client.cookies.get("mockbird_csrf")
        if csrf:
            client.headers["X-CSRF-Token"] = csrf

        proj_res = await client.post(
            "/api/projects",
            json={"name": "Assert Project", "description": "QA de assertions e viewport"},
        )
        assert proj_res.status_code == 200, proj_res.text
        project_id = proj_res.json()["id"]

        screen_res = await client.post(
            f"/api/projects/{project_id}/screens",
            json={
                "name": "Assert Screen",
                "html_content": PAGE_HTML,
                "css_content": "html,body{margin:0;padding:0}",
                "js_content": PAGE_JS,
            },
        )
        assert screen_res.status_code == 200, screen_res.text
        screen_id = screen_res.json()["id"]

        key_res = await client.post(
            "/api/mcp/keys",
            json={
                "name": "Chave Assert",
                "project_ids": [project_id],
                "scopes": ["project:read", "screen:read"],
            },
        )
        assert key_res.status_code == 200, key_res.text
        headers = {"Authorization": f"Bearer {key_res.json()['raw_key']}"}

        actions = [{"action": "input", "selector": "#name", "value": "Accert"}]

        # happy: asserção verdadeira
        happy = await client.post(
            "/mcp/tools/render_screen_state",
            headers=headers,
            json={
                "screen_id": screen_id,
                "actions": actions,
                "assertions": [{"selector": "#out", "property": "text", "equals": "Accert"}],
            },
        )
        assert happy.status_code == 200, happy.text
        happy_body = happy.json()
        assert happy_body["assertions_failed"] == 0, happy_body
        assert happy_body["assertions"][0]["passed"] is True, happy_body["assertions"]
        assert happy_body["assertions"][0]["actual"] == "Accert", happy_body["assertions"]

        # contrato de actions_executed preservado
        assert happy_body["actions_executed"], happy_body
        step = happy_body["actions_executed"][0]
        for key in ("step", "action", "status", "details"):
            assert key in step, step
        assert step["step"] == 1 and step["action"] == "input", step

        # failure: asserção falsa não derruba a interação
        failing = await client.post(
            "/mcp/tools/render_screen_state",
            headers=headers,
            json={
                "screen_id": screen_id,
                "actions": actions,
                "assertions": [{"selector": "#out", "property": "text", "equals": "Wrong"}],
            },
        )
        assert failing.status_code == 200, failing.text
        failing_body = failing.json()
        assert failing_body["assertions"][0]["passed"] is False, failing_body["assertions"]
        assert failing_body["assertions"][0]["actual"] == "Accert", failing_body["assertions"]
        assert failing_body["assertions_failed"] == 1, failing_body
        assert failing_body["status"] == "success", failing_body

        # viewport arbitrária: 375x812 ecoada e screenshot em 2x
        custom = await client.post(
            "/mcp/tools/render_screen_screenshot",
            headers=headers,
            json={"screen_id": screen_id, "viewport": {"width": 375, "height": 812}},
        )
        assert custom.status_code == 200, custom.text
        custom_body = custom.json()
        assert custom_body["width"] == 375 and custom_body["height"] == 812, custom_body
        assert _png_size(base64.b64decode(custom_body["image_base64"])) == (750, 1624)

        # preset string continua funcionando no tool alargado
        preset = await client.post(
            "/mcp/tools/render_screen_state",
            headers=headers,
            json={"screen_id": screen_id, "actions": [], "viewport": "mobile"},
        )
        assert preset.status_code == 200, preset.text
        preset_body = preset.json()
        assert preset_body["status"] == "success", preset_body
        assert preset_body["viewport"] == "mobile", preset_body
        assert preset_body["viewport_size"] == {"width": 375, "height": 812}, preset_body

        # interact aceita objeto de viewport e ecoa as dimensões
        interact = await client.post(
            "/mcp/tools/interact_screen_element",
            headers=headers,
            json={
                "screen_id": screen_id,
                "selector": "#name",
                "action": "input",
                "input_value": "Accert",
                "viewport": {"width": 375, "height": 812},
                "capture_screenshot": False,
            },
        )
        assert interact.status_code == 200, interact.text
        interact_body = interact.json()
        assert interact_body["status"] == "success", interact_body
        assert interact_body["viewport_size"] == {"width": 375, "height": 812}, interact_body.get("viewport_size")
