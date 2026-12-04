"""Handshake MCP: o manual precisa sair nos DOIS pontos que o cliente lê.

Um cliente MCP pode descobrir o servidor por `GET /mcp/info` (handshake público,
sem auth) ou pelo `initialize` do JSON-RPC (com chave). Se o texto divergir entre
os dois, metade dos clientes recebe um manual diferente — por isso a asserção é
de igualdade byte a byte, não de "contém regra 1".

Também travamos a faixa de tamanho: o texto entra no contexto de toda sessão.
"""

import os
import secrets

import httpx
import pytest

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8091")

# O plano exige 200 < len < 4000: vazio não ensina nada e acima de 4000 custa
# contexto em toda sessão.
MIN_LEN = 200
MAX_LEN = 4000


def _stack_is_up() -> bool:
    try:
        return httpx.get(f"{BASE_URL}/api/health", timeout=2.0).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _stack_is_up(), reason=f"stack de homologação indisponível em {BASE_URL}"
)


async def _mint_key(client) -> dict:
    """Registra usuário, cria projeto e devolve o header Bearer de uma chave real."""
    email = f"mcp_instr_{secrets.token_hex(4)}@empresa.com"
    reg = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "name": "Handshake Instructions Tester",
            "organization_name": f"Org Instr {secrets.token_hex(3)}",
        },
    )
    assert reg.status_code == 200, reg.text
    csrf = client.cookies.get("mockbird_csrf")
    if csrf:
        client.headers["X-CSRF-Token"] = csrf

    proj = await client.post(
        "/api/projects",
        json={"name": "Projeto Handshake", "description": "QA instructions"},
    )
    assert proj.status_code == 200, proj.text
    project_id = proj.json()["id"]

    key = await client.post(
        "/api/mcp/keys",
        json={
            "name": f"Chave Handshake {secrets.token_hex(3)}",
            "project_ids": [project_id],
            "scopes": ["project:read", "screen:read"],
        },
    )
    assert key.status_code == 200, key.text
    return {"Authorization": f"Bearer {key.json()['raw_key']}"}


@pytest.mark.asyncio
async def test_mcp_info_publishes_instructions_without_auth():
    """`GET /mcp/info` (sem auth) expõe `instructions` na faixa de tamanho do plano."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        response = await client.get("/mcp/info")

    assert response.status_code == 200, response.text
    body = response.json()

    assert "instructions" in body, f"GET /mcp/info não publica instructions: {sorted(body)}"
    instructions = body["instructions"]
    assert isinstance(instructions, str), type(instructions)

    length = len(instructions)
    assert MIN_LEN < length < MAX_LEN, (
        f"instructions tem {length} caracteres; esperado entre {MIN_LEN} e {MAX_LEN} (exclusivo)."
    )

    # A regra do escopo JS é a primeira; sem ela o manual perde a armadilha mais cara.
    assert instructions.startswith("Manual do Mockbird MCP"), instructions[:80]
    assert "1. ESCOPO JS" in instructions, instructions[:200]

    # As chaves antigas do handshake continuam intactas.
    for key in ("name", "version", "protocol", "description", "auth_required", "auth_type", "tools"):
        assert key in body, f"chave '{key}' desapareceu de GET /mcp/info: {sorted(body)}"

    assert "grep_screen" in {tool["name"] for tool in body["tools"]}, "grep_screen não anunciado em /mcp/info"


@pytest.mark.asyncio
async def test_jsonrpc_initialize_carries_the_identical_instructions():
    """`initialize` (com chave real) devolve o MESMO texto de `GET /mcp/info`, byte a byte."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        info = await client.get("/mcp/info")
        assert info.status_code == 200, info.text
        expected = info.json()["instructions"]

        headers = await _mint_key(client)
        rpc = await client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )

    assert rpc.status_code == 200, rpc.text
    payload = rpc.json()
    assert payload["jsonrpc"] == "2.0", payload
    assert payload["id"] == 1, payload

    result = payload["result"]
    # Nada do contrato anterior pode ter mudado.
    assert result["protocolVersion"] == "2024-11-05", result
    assert "tools" in result["capabilities"], result

    server_info = result["serverInfo"]
    assert server_info["name"] == "mockbird-mcp-server", server_info
    assert server_info["version"] == "2.0.0", server_info
    assert "instructions" in server_info, f"serverInfo sem instructions: {sorted(server_info)}"

    assert server_info["instructions"] == expected, (
        "instructions do initialize difere do /mcp/info: "
        f"{len(server_info['instructions'])} vs {len(expected)} caracteres"
    )
