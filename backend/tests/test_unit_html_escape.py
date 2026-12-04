"""Testes unitários do módulo de escape (`app.html_escape`).

Puro unitário: sem banco, sem FastAPI, sem navegador, sem fixtures. Cobre a
ordem de escape de `escape_for_text` e a reconstrução byte a byte de
`normalize_textual_scripts` (idempotência, preservação de script real e do
carregador em nível de documento, e neutralização do snippet exibido).
"""

import re

from app.html_escape import escape_for_text, normalize_textual_scripts

# Caso documental do F6/A4: snippet de instalação vazio colado em conteúdo.
TEXTUAL_IN_P = '<p><script src="x"></script></p>'
TEXTUAL_IN_P_ESCAPED = '<p>&#60;script src="x"&#62;&#60;/script&#62;</p>'
TEXTUAL_IN_PRE = "<pre><script src=x></script></pre>"
REAL_SCRIPT = '<script>var s = "<div>";</script>'


def test_escape_for_text_escapes_three_characters_in_order():
    assert escape_for_text("& < >") == "&#38; &#60; &#62;"
    # Ordem load-bearing: '&' antes de '<'. Com '<' na frente, o '&' que a
    # própria troca acaba de introduzir em '&#60;' seria reescapado na mesma
    # passada e o resultado seria '&#38;#60;' em vez de '&#60;'.
    assert escape_for_text("<") == "&#60;"
    assert escape_for_text("&") == "&#38;"
    assert escape_for_text("&<") == "&#38;&#60;"
    assert escape_for_text("<>") == "&#60;&#62;"


def test_escape_for_text_idempotent():
    """Idempotência no sentido que o fluxo exige: o texto escapado é ponto fixo da normalização.

    Auto-aplicação estrita `f(f(x)) == f(x)` só vale quando `x` não tem
    caracteres-alvo (`f('&') == '&#38;'` e `f('&#38;') == '&#38;#38;'`,
    porque reescapear é justamente o que faz o código exibir `&` literalmente).
    O invariante do fluxo é que uma única passada não corrija os próprios
    artefatos e que o resultado não mude mais ao passar por
    `normalize_textual_scripts` — é isso que a idempotência do todo 8 precisa.
    """
    once = escape_for_text('<script src="x" async></script>')
    assert once == '&#60;script src="x" async&#62;&#60;/script&#62;'
    assert normalize_textual_scripts(once) == once

    # Sem '&'/'<'/'>' para reescapear, a auto-aplicação é identidade.
    plain = "preço 10$$ com $1 e \\barra"
    assert escape_for_text(escape_for_text(plain)) == escape_for_text(plain)


def test_escape_for_text_preserves_dollar_patterns():
    """`$&`, `$$` e `$1` não são interpretados: `str.replace`, nunca `re.sub`."""
    assert escape_for_text("$$") == "$$"
    assert escape_for_text("$1") == "$1"
    # Só o '&' (um dos três caracteres-alvo) muda; o '$' sobrevive.
    assert escape_for_text("a $& b $$ c $1 d") == "a $&#38; b $$ c $1 d"
    assert escape_for_text('aspas \' " e barra \\') == 'aspas \' " e barra \\'


def test_real_script_body_is_byte_identical():
    """Corpo de `<script>` real é CDATA: não vira nó de texto e sobrevive intacto."""
    assert normalize_textual_scripts(REAL_SCRIPT) == REAL_SCRIPT


def test_textual_script_inside_p_is_escaped_to_text():
    assert normalize_textual_scripts(TEXTUAL_IN_P) == TEXTUAL_IN_P_ESCAPED


def test_install_snippet_in_pre_is_escaped():
    """Critério de aceite do plano: o '<script' cru some e a normalização é idempotente."""
    once = normalize_textual_scripts(TEXTUAL_IN_PRE)
    assert "<script" not in once
    assert once == "<pre>&#60;script src=x&#62;&#60;/script&#62;</pre>"
    assert normalize_textual_scripts(once) == once


def test_install_snippet_with_async_in_pre_is_escaped():
    """Caso exato do defeito F6/A4: snippet com src+async dentro de <pre> vira texto."""
    doc = '<pre><script src="x" async></script></pre>'
    once = normalize_textual_scripts(doc)
    assert once == '<pre>&#60;script src="x" async&#62;&#60;/script&#62;</pre>'
    assert normalize_textual_scripts(once) == once


# -- Regressão: escopo de escape é p/pre, nunca qualquer ancestral de conteúdo --
# Um <script> vazio embrulhado em div/section/span é carregador legítimo:
# escapá-lo neutra a página. Edit_screen_html roda a normalização em TODA
# chamada, então um alargamento do escopo quebrava telas existentes.

def test_div_wrapped_empty_script_is_byte_identical():
    doc = '<div><script src="x"></script></div>'
    assert normalize_textual_scripts(doc) == doc


def test_section_wrapped_empty_script_is_byte_identical():
    doc = '<section><script src="analytics.js"></script></section>'
    assert normalize_textual_scripts(doc) == doc


def test_span_wrapped_empty_script_is_byte_identical():
    doc = '<span><script src="x"></script></span>'
    assert normalize_textual_scripts(doc) == doc


def test_div_wrapped_empty_inline_script_is_byte_identical():
    doc = "<div><script></script></div>"
    assert normalize_textual_scripts(doc) == doc


def test_body_direct_empty_script_is_byte_identical():
    doc = '<body><script src="x"></script></body>'
    assert normalize_textual_scripts(doc) == doc


def test_wrapped_loader_survives_textual_edit_unchanged():
    """O cenário real da regressão: uma edição de texto num lugar vizinho não pode tocar no loader."""
    doc = (
        '<div class="app"><div><script src="https://cdn.example/analytics.js"></script></div>'
        '<h1 id="t">Titulo</h1>'
        '<script>window.__widget = 1;</script></div>'
    )
    edited = doc.replace("Titulo", "Titulo Novo")
    normalized = normalize_textual_scripts(edited)
    assert normalized == edited
    assert '<script src="https://cdn.example/analytics.js"></script>' in normalized


def test_already_escaped_text_is_unchanged():
    doc = '<p>Instale com &#60;script src="x" async&#62;&#60;/script&#62;</p>'
    assert normalize_textual_scripts(doc) == doc


def test_normalize_is_idempotent():
    for doc in (
        TEXTUAL_IN_P,
        TEXTUAL_IN_PRE,
        REAL_SCRIPT,
        '<script>var t = "<script>";</script>',
        '<p>Instale com &#60;script src="x" async&#62;&#60;/script&#62;</p>',
        '<div title="a < b">x</div>',
    ):
        once = normalize_textual_scripts(doc)
        assert normalize_textual_scripts(once) == once, doc


def test_document_level_external_script_is_preserved():
    """Carregador em nível de html/head/body é genuíno: passa byte a byte."""
    doc = (
        '<html><head><script src="/a.js"></script></head>'
        '<body><div id="app"></div><script type="module" src="/b.js"></script></body></html>'
    )
    assert normalize_textual_scripts(doc) == doc


def test_attribute_less_than_is_not_mangled():
    doc = '<div title="a < b" data-x=\'<y>\'><a href="?a=1&b=2">x</a></div>'
    assert normalize_textual_scripts(doc) == doc


def test_naive_regex_corrupts_script_body_while_parser_preserves_it():
    """Lado a lado: a regex quebraria o script real; o parser devolve byte a byte."""
    doc = '<script>var t = "<script>";</script>'
    naive = re.sub(r"<script", "&#60;script", doc)
    assert naive == '&#60;script>var t = "&#60;script>";</script>'
    assert normalize_textual_scripts(doc) == doc


# -- Caso multi-KB: identidade de bytes em um documento realista --------------

_HEAD = (
    "<!DOCTYPE html>\n"
    '<html lang="pt-BR">\n'
    "<head>\n"
    '<meta charset="utf-8">\n'
    '<link rel="stylesheet" href="app.css">\n'
    '<style>.card { border: 1px solid #ddd } .card::before { content: "< > &" }</style>\n'
    "</head>\n"
    "<body>\n"
)

_SECTION = (
    '<section class="card" data-x=\'<y>\' title="aspas duplas \' e simples">\n'
    "  <!-- comentário com <script> e </script> por dentro -->\n"
    '  <h2 class="titulo">Título com "aspas" e \'apóstrofos\'</h2>\n'
    '  <p style="font-family: \'JetBrains Mono\', monospace">Texto &amp; mais texto</p>\n'
    "  <ul>\n"
    "    <li data-label='<li>'>item um &lt; dois</li>\n"
    "    <li>item dois</li>\n"
    "  </ul>\n"
    "</section>\n"
)

_FOOT = (
    '<script src="/assets/app.js"></script>\n'
    '<script>var s = "<div>"; var t = "</style>";</script>\n'
    "</body>\n"
    "</html>\n"
)

REALISTIC_DOC = _HEAD + _SECTION * 8 + _FOOT


def test_multi_kb_document_is_byte_identical():
    """Snippet de vários KB com <style>, comentário, aspas, apóstrofos e '<' em atributo."""
    assert len(REALISTIC_DOC) > 2048
    assert "<style>" in REALISTIC_DOC
    assert "<!-- comentário" in REALISTIC_DOC
    assert "data-x='<y>'" in REALISTIC_DOC
    assert normalize_textual_scripts(REALISTIC_DOC) == REALISTIC_DOC
