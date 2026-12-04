"""Testes unitários do manual de handshake MCP (`app.mcp_instructions`).

O texto é servido verbatim em `server_info.instructions` e entra no contexto do
modelo a cada sessão — daí a faixa de tamanho ser contrato, não sugestão. Este
teste também é a trava contra duas falhas silenciosas: uma regra apagada para
"caber" no cap e um nome de ferramenta inventado (ou renomeado) no manual.

Sem DB, sem FastAPI, sem browser: importa a constante e inspeciona a string.
"""

import re

from app.mcp_instructions import MCP_SERVER_INSTRUCTIONS

# Faixa exigida pelo plano (todo 14). O limite superior existe porque o texto vai
# no contexto de TODA sessão; o inferior porque um manual vazio é pior que nenhum.
MIN_LEN = 200
MAX_LEN = 4000

# As 11 regras do plano, na ordem em que são publicadas.
RULE_MARKERS = tuple(f"{index}." for index in range(1, 12))

# Ferramentas citadas pelo manual. Cada uma existe em `MCP_TOOLS_SPEC`.
REQUIRED_TOOL_NAMES = (
    "edit_screen_html",
    "eval_in_page",
    "grep_screen",
    "set_code_snippet",
    "set_component_source",
    "get_screen",
)

# Parâmetros que o manual precisa citar como saída: sem eles o agente não tem
# como editar um partial nem desarmar a colisão de data-mb-id.
REQUIRED_PARAMS = ("allow_component_edit", "ensure_mb_ids")

PLACEHOLDERS = ("TODO", "FIXME", "XXX", "TBD", "lorem ipsum", "<placeholder>")


def _rule(index: int) -> str:
    """Texto da regra `index` (1-based), da marca numerada ao fim da linha."""
    start = MCP_SERVER_INSTRUCTIONS.index(f"\n{index}.")
    end = MCP_SERVER_INSTRUCTIONS.find("\n", start + 1)
    return MCP_SERVER_INSTRUCTIONS[start + 1 : end]


def test_length_is_within_the_handshake_budget():
    length = len(MCP_SERVER_INSTRUCTIONS)
    assert MIN_LEN < length < MAX_LEN, (
        f"MCP_SERVER_INSTRUCTIONS tem {length} caracteres; esperado entre "
        f"{MIN_LEN} e {MAX_LEN} (exclusivo)."
    )


def test_all_eleven_rules_are_present_in_order():
    positions = []
    for marker in RULE_MARKERS:
        assert marker in MCP_SERVER_INSTRUCTIONS, f"regra '{marker}' ausente do manual"
        positions.append(MCP_SERVER_INSTRUCTIONS.index(marker))

    assert positions == sorted(positions), (
        "as regras numeradas não estão em ordem; a numeração do manual precisa "
        f"subir monotonicamente, obtido: {positions}"
    )
    assert len(set(positions)) == len(positions), "marcador de regra duplicado no manual"


def test_required_tool_names_are_mentioned():
    # Fronteira de palavra: `grep_screens` NÃO conta como menção a `grep_screen`.
    # Sem isso, renomear a ferramenta no manual passaria despercebido (o nome
    # antigo continua sendo substring do novo) e o agente leria um nome inválido.
    missing = [
        name
        for name in REQUIRED_TOOL_NAMES
        if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", MCP_SERVER_INSTRUCTIONS)
    ]
    assert not missing, f"o manual não cita: {', '.join(missing)}"


def test_required_parameters_are_mentioned():
    missing = [
        name
        for name in REQUIRED_PARAMS
        if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", MCP_SERVER_INSTRUCTIONS)
    ]
    assert not missing, f"o manual não cita os parâmetros: {', '.join(missing)}"


def test_escaping_rule_uses_the_numeric_entity():
    # `&#60;` é a forma que sobreviveu nos dois contextos de tela; `&lt;` colapsou
    # para tag real em um deles (ver app.html_escape).
    assert "&#60;" in MCP_SERVER_INSTRUCTIONS, "a regra de escape perdeu a entidade numérica &#60;"
    assert "&lt;" not in MCP_SERVER_INSTRUCTIONS.replace("&#60;", ""), (
        "o manual recomenda a entidade nomeada &lt;, que não sobrevive em todos os contextos"
    )


def test_replace_literality_is_stated():
    assert "replace" in MCP_SERVER_INSTRUCTIONS
    assert "$&" in MCP_SERVER_INSTRUCTIONS, "a literalidade do replace não cita $&"


def test_rule_three_describes_both_partial_write_guards():
    # F4: o manual precisava dizer que os DOIS tools de escrita recusam com 409
    # quando o corpo de um partial mudaria — e que os gatilhos são diferentes.
    rule3 = _rule(3)
    assert "update_screen_html" in rule3, "a regra 3 não descreve o guard do update_screen_html"
    assert "allow_component_edit" in rule3, "a regra 3 perdeu a saída allow_component_edit=true"
    assert "edit_screen_html" in rule3, "a regra 3 não descreve mais o guard do edit_screen_html"
    # Frase antiga (falsa): update_screen_html NÃO reescreve o corpo dos partials;
    # ele compara corpo-a-corpo e devolve 409 quando o corpo mudaria.
    assert "inclusive o corpo dos partials" not in MCP_SERVER_INSTRUCTIONS, (
        "a regra 3 afirma que update_screen_html reescreve o corpo dos partials; "
        "isso é falso — ele recusa com 409 quando o corpo muda, salvo allow_component_edit=true"
    )


def test_rule_two_covers_both_auto_escape_paths():
    # F4: set_code_snippet não é o único caminho que escapa — edit_screen_html
    # roda normalize_textual_scripts em toda chamada.
    rule2 = _rule(2)
    assert "set_code_snippet" in rule2, "a regra 2 perdeu a referência a set_code_snippet"
    assert "edit_screen_html" in rule2, (
        "a regra 2 só cita set_code_snippet; edit_screen_html também normaliza "
        "snippets textuais em toda chamada"
    )


def test_no_placeholders_or_todo_markers():
    upper = MCP_SERVER_INSTRUCTIONS.upper()
    found = [token for token in PLACEHOLDERS if token.upper() in upper]
    assert not found, f"o manual contém marcador de rascunho: {', '.join(found)}"


def test_is_a_plain_module_level_string():
    assert isinstance(MCP_SERVER_INSTRUCTIONS, str)
    assert MCP_SERVER_INSTRUCTIONS == MCP_SERVER_INSTRUCTIONS.strip(), "sobras de espaço nas pontas"
    assert "\n\n" not in MCP_SERVER_INSTRUCTIONS, "padding de linha em branco no manual"
