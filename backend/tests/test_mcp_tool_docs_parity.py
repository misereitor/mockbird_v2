"""Paridade entre o catálogo de ferramentas MCP e a grade de cards da UI.

A grade em `frontend/src/views/SettingsPage.tsx` é mantida à mão e duplica
`MCP_TOOLS_SPEC` por decisão de arquitetura (não é gerada). Este teste é a
trava durável contra a deriva: toda ferramenta que `GET /mcp/info` anuncia
precisa de um card com o nome como título.

O card só conta se o nome aparecer como título
(`<span className="font-mono font-bold text-mockbird-cyan">NAME</span>`),
nunca como menção em prosa ou comentário.
"""

import os
import re
from pathlib import Path

import httpx
import pytest

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8091")

# Caminho resolvido a partir de `__file__` (tests/ -> backend/ -> raiz do repo),
# porque o pytest roda com CWD em `backend/`.
SETTINGS_PAGE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "views" / "SettingsPage.tsx"

CARD_TITLE_RE = re.compile(r'<span className="font-mono font-bold text-mockbird-cyan">([a-z_]+)</span>')

# Cards escritos por desenho do plano antes das ferramentas existirem; garantem
# que a grade continue completa quando os todos 11 e 13 chegarem.
PLANNED_TOOLS = ("render_screen_element", "grep_screen", "scroll_to")


def _card_titles() -> set[str]:
    assert SETTINGS_PAGE.is_file(), f"grade de cards não encontrada em {SETTINGS_PAGE}"
    return set(CARD_TITLE_RE.findall(SETTINGS_PAGE.read_text(encoding="utf-8")))


async def _spec_tool_names() -> list[str]:
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        response = await client.get("/mcp/info")
    assert response.status_code == 200, f"GET /mcp/info devolveu {response.status_code}: {response.text[:400]}"
    tools = response.json()["tools"]
    assert tools, "GET /mcp/info não anunciou nenhuma ferramenta"
    return [tool["name"] for tool in tools]


@pytest.mark.asyncio
async def test_every_spec_tool_has_a_card():
    """Toda ferramenta anunciada em /mcp/info tem card próprio na grade."""
    titles = _card_titles()
    spec_names = await _spec_tool_names()

    missing = sorted(set(spec_names) - titles)
    assert not missing, (
        f"{len(missing)} ferramenta(s) em /mcp/info sem card em {SETTINGS_PAGE.name}: "
        f"{', '.join(missing)}. Adicione o card com o nome em "
        f'<span className="font-mono font-bold text-mockbird-cyan">NAME</span>.'
    )


def test_planned_tools_have_cards():
    """As ferramentas planejadas já têm card, para a grade não reabrir depois."""
    titles = _card_titles()
    missing = [name for name in PLANNED_TOOLS if name not in titles]
    assert not missing, f"cards ausentes para ferramentas planejadas: {', '.join(missing)}"


def test_card_titles_are_unique():
    """Um card por ferramenta: título duplicado esconde a remoção de um card real."""
    text = SETTINGS_PAGE.read_text(encoding="utf-8")
    titles = CARD_TITLE_RE.findall(text)
    duplicates = sorted({name for name in titles if titles.count(name) > 1})
    assert not duplicates, f"títulos de card duplicados: {', '.join(duplicates)}"
