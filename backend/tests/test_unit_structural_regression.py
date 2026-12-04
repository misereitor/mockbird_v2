"""Pin de regressão F4: a remoção de `<script>`/`<style>`/comentários nunca pode voltar a faltar.

Contrato fixo que já foi quebrado uma vez: tags literais dentro de strings JavaScript,
dentro de `content: "..."` CSS e dentro de comentários HTML não podem ser contadas como
marcação real. `audit_screen_rules` deve continuar devolvendo `structural_integrity:
"pass"` nesses casos e `fail` + posição em desbalanceamentos genuínos.

Os fixtures (a)-(c) trazem também um tag literal desequilibrado (`<section>`) dentro da
região protegida: é o que dá dentes ao teste contra uma contagem por regex sobre o HTML
bruto (a implementação pré-correção), além do par `<div>`/`</div>` exigido pelo contrato.

Puro unitário: sem navegador, sem banco, sem FastAPI.
"""

from app.html_structure import check_structure
from app.screen_renderer import audit_screen_rules


def _structural_status(html: str, css: str = "", js: str = "") -> str:
    audit = audit_screen_rules(html, css, js)
    return audit["checks"]["structural_integrity"]["status"]


def test_regression_script_string_with_div_tags_is_pass():
    # (a) `<div>`/`</div>` dentro de string JavaScript dentro de <script>
    html = '<div class="a">\n<script>var open = "<div>"; var close = "</div>"; var extra = "<section>";</script>\n</div>'
    assert _structural_status(html) == "pass"


def test_regression_style_content_string_with_div_tags_is_pass():
    # (b) `<div>`/`</div>` dentro de `content: "..."` dentro de <style>
    html = (
        '<div class="a">\n'
        '<style>.x::before { content: "<div></div>"; } .y::before { content: "<section>"; }</style>\n'
        "</div>"
    )
    assert _structural_status(html) == "pass"


def test_regression_html_comment_with_div_tags_is_pass():
    # (c) `<div>`/`</div>` dentro de comentário HTML
    html = '<div class="a">\n<!-- exemplo: <div></div> e <section> -->\n</div>'
    assert _structural_status(html) == "pass"


def test_regression_genuine_imbalance_still_fails_with_position():
    # (d) desbalanceamento real continua falhando e carrega posição
    html = "<div><section></div>"
    audit = audit_screen_rules(html)
    check = audit["checks"]["structural_integrity"]
    assert check["status"] == "fail"
    details = check["unmatched_open"]
    assert details is not None
    assert details["line"] > 0

    structural = check_structure(html)
    assert structural["balanced"] is False
    issue = structural["issues"][0]
    assert issue["rule"] == "structural_integrity"
    assert issue["details"]["unmatched_open"] is not None
    assert issue["details"]["unmatched_open"]["line"] > 0
