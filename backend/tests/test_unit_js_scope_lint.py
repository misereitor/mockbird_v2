"""Testes unitários do lint heurístico de escopo JS (`app.js_scope_lint`).

Puro unitário: sem banco, sem FastAPI, sem navegador, sem I/O.
"""

from app.js_scope_lint import lint_js_scope

# Reprodução do atrito A1: bloco global referenciando `$$`/`toast` que só
# existem dentro do IIFE do mock runtime.
A1_HTML = """<script>
(function(){ var $$ = function(s){return document.querySelectorAll(s)}; var toast = function(){}; })();
document.getElementById('btn').addEventListener('click', function(){ $$('.x').forEach(function(){ toast('a'); }); });
</script>"""


def test_a1_reproduction_reports_two_errors_on_add_event_listener_line():
    findings = lint_js_scope(A1_HTML)
    assert len(findings) == 2, findings
    assert sorted(f["details"]["identifier"] for f in findings) == ["$$", "toast"]
    for finding in findings:
        assert finding["rule"] == "js_scope"
        assert finding["severity"] == "error"
        # Ambas as referências estão na linha do addEventListener (linha 3).
        assert finding["details"]["reference"]["line"] == 3, finding
        assert finding["details"]["reference"]["script_index"] == 0
        assert finding["details"]["definition"] is not None
        assert finding["details"]["definition"]["line"] == 2


def test_reference_moved_inside_iife_reports_nothing():
    html = """<script>
(function(){ var $$ = function(s){return document.querySelectorAll(s)}; $$('.x'); })();
</script>"""
    assert lint_js_scope(html) == []


def test_identifier_also_declared_at_top_level_escapes():
    html = """<script>
var $$ = function(s){return document.querySelectorAll(s)};
(function(){ var $$ = 1; })();
$$('.x');
</script>"""
    assert lint_js_scope(html) == []


def test_identifier_only_in_strings_and_comments_reports_nothing():
    html = """<script>
// $$ is great
var note = "toast";
/* toast again */
(function(){ var $$ = function(){}; var toast = function(){}; })();
</script>"""
    assert lint_js_scope(html) == []


def test_src_script_and_json_script_bodies_are_skipped():
    # Se qualquer um dos corpos skipados fosse escaneado, $$(...) neles seria
    # referência global a um nome só definido no IIFE do quarto script.
    html = """<script src="https://cdn.example.com/runtime.js">$$('a');</script>
<script type="application/json">{a: $$('a')}</script>
<script type="application/ld+json">{b: $$('b')}</script>
<script>
(function(){ var $$ = function(){}; })();
</script>"""
    assert lint_js_scope(html) == []


def test_iife_declaration_never_referenced_at_top_level_reports_nothing():
    html = """<script>
(function(){ var unused = function(){}; })();
</script>"""
    assert lint_js_scope(html) == []


def test_js_content_is_scanned_as_additional_body():
    js = """
(function(){ var helper = function(){}; })();
helper();
"""
    findings = lint_js_scope("<div>sem script</div>", js)
    assert len(findings) == 1, findings
    reference = findings[0]["details"]["reference"]
    assert findings[0]["details"]["identifier"] == "helper"
    # js_content é anexado como corpo de script extra; como o HTML não tem
    # <script>, ele ocupa o índice 0. A referência está na linha 3 dele
    # (a linha 1 do literal é o \n inicial).
    assert reference["script_index"] == 0
    assert reference["line"] == 3


def test_document_with_zero_scripts_reports_nothing():
    assert lint_js_scope("<div><p>sem script aqui</p></div>") == []
    assert lint_js_scope("") == []
    assert lint_js_scope(A1_HTML, "") == lint_js_scope(A1_HTML)


def test_js_malformado_devolve_lista_sem_levantar():
    """Entrada quebrada nunca levanta: o lint é consultivo, devolve lista."""
    assert isinstance(lint_js_scope("<script>function{{{{ var x = 'unclosed</script>"), list)
    assert isinstance(lint_js_scope("<p>x</p>", "(( {{{ 'sem fechar"), list)


# --- F4: IIFE arrow — a forma moderna `(() => {...})()` -------------------
# Cada caso arrow afirma o MESMO achado que o clássico equivalente.

ARROW_A1_HTML = """<script>
(() => { var $$ = function(s){return document.querySelectorAll(s)}; var toast = function(){}; })();
document.getElementById('btn').addEventListener('click', function(){ $$('.x').forEach(function(){ toast('a'); }); });
</script>"""


def test_arrow_iife_with_var_reports_same_as_classic_a1():
    """Arrow IIFE com `var`: mesmo par de achados ($$, toast) do clássico A1."""
    arrow = lint_js_scope(ARROW_A1_HTML)
    classic = lint_js_scope(A1_HTML)
    assert len(arrow) == 2, arrow
    assert sorted(f["details"]["identifier"] for f in arrow) == ["$$", "toast"]
    assert sorted(f["details"]["identifier"] for f in arrow) == sorted(
        f["details"]["identifier"] for f in classic
    )
    for finding in arrow:
        assert finding["details"]["reference"]["line"] == 3, finding
        assert finding["details"]["definition"] is not None


def test_arrow_iife_with_const_reports_same_as_classic():
    classic = lint_js_scope("<script>(function(){ const toast = 1; })(); toast();</script>")
    arrow = lint_js_scope("<script>(() => { const toast = 1; })(); toast();</script>")
    assert len(classic) == 1 and classic[0]["details"]["identifier"] == "toast"
    assert len(arrow) == 1, arrow
    assert arrow[0]["details"]["identifier"] == "toast"


def test_arrow_iife_wrapping_dollar_dollar_reports_one_finding():
    classic = lint_js_scope("<script>(function(){ var $$ = 1; })(); $$(1);</script>")
    arrow = lint_js_scope("<script>(() => { var $$ = 1; })(); $$(1);</script>")
    assert len(classic) == 1 and classic[0]["details"]["identifier"] == "$$"
    assert len(arrow) == 1, arrow
    assert arrow[0]["details"]["identifier"] == "$$"


def test_async_arrow_iife_reports_same_as_async_classic():
    classic = lint_js_scope("<script>(async function(){ var $$ = 1; })(); $$(1);</script>")
    arrow = lint_js_scope("<script>(async () => { var $$ = 1; })(); $$(1);</script>")
    assert len(classic) == 1 and classic[0]["details"]["identifier"] == "$$"
    assert len(arrow) == 1, arrow
    assert arrow[0]["details"]["identifier"] == "$$"


def test_classic_iife_regression_still_reports_exactly_one():
    """Regressão do clássico: `(function(){...})()` continua com exatamente 1 achado."""
    findings = lint_js_scope("<script>(function(){ var $$ = 1; })(); $$(1);</script>")
    assert len(findings) == 1, findings
    assert findings[0]["details"]["identifier"] == "$$"


def test_iife_declaration_without_call_semicolon_wrapper_reports():
    """O invólucro `( … );` (sem chamada) conta como IIFE nas duas formas."""
    arrow = lint_js_scope("<script>(() => { var $$ = 1; }); $$(1);</script>")
    classic = lint_js_scope("<script>(function(){ var $$ = 1; }); $$(1);</script>")
    assert len(classic) == 1 and classic[0]["details"]["identifier"] == "$$"
    assert len(arrow) == 1, arrow
    assert arrow[0]["details"]["identifier"] == "$$"


def test_arrow_iife_with_non_empty_params_reports():
    arrow = lint_js_scope("<script>((a) => { var $$ = 1; })(); $$(1);</script>")
    assert len(arrow) == 1, arrow
    assert arrow[0]["details"]["identifier"] == "$$"


def test_call_shaped_callback_is_not_mistaken_for_iife():
    """`foo(function(){…});` não é invólucro IIFE: o `)` `;` fecha a chamada,
    não um invólucro. A declaração fica no corpo de função comum (mensagem
    'corpo de função', não 'IIFE') e a referência no topo é achado de escopo."""
    html = "<script>el.addEventListener('x', function(){ var cfg = 1; });\ncfg;</script>"
    findings = lint_js_scope(html)
    assert len(findings) == 1, findings
    assert findings[0]["details"]["identifier"] == "cfg"
    assert "corpo de função" in findings[0]["message"], findings[0]["message"]
    assert "IIFE" not in findings[0]["message"], findings[0]["message"]


# --- F4 (judgement documentado): corpo de função comum NÃO é invólucro
# IIFE, mas também NÃO é escopo global. Uma referência posterior no topo a
# variável local de função é achado — idêntico para arrow atribuído e para
# function nomeada. Sem referência externa, nada é reportado.

def test_block_body_arrow_later_top_level_reference_reports_like_classic_function():
    arrow = lint_js_scope("<script>const f = () => { var y = 1; };\ny;</script>")
    classic = lint_js_scope("<script>function f(){ var y = 1; }\ny;</script>")
    assert len(arrow) == 1, arrow
    assert arrow[0]["details"]["identifier"] == "y"
    assert len(classic) == 1, classic
    assert classic[0]["details"]["identifier"] == "y"


def test_plain_function_or_arrow_without_top_level_reference_reports_nothing():
    assert lint_js_scope("<script>const f = () => { var y = 1; };\nf();</script>") == []
    assert lint_js_scope("<script>function f(){ var y = 1; }\nf();</script>") == []


def test_malformed_arrow_iife_never_raises():
    """Setas incompletas devolvem lista: o scanner sobrevive a entrada não fechada."""
    assert isinstance(lint_js_scope("<p>x</p>", "(() =>"), list)
    assert isinstance(lint_js_scope("<p>x</p>", "(async () => {"), list)
    assert isinstance(lint_js_scope("<p>x</p>", "(() => { var $$ = 1; }"), list)


def test_function_params_locals_object_keys_and_optional_chaining_do_not_false_positive():
    """R2: parâmetros, declarações locais, chaves de objeto e `?.` não devem virar achados globais."""
    html = """
    <script>
      (function () {
        var name = "iife";
        var el = null;
        var item = null;
        var err = null;
        var title = "t";
      })();
    </script>
    <script>
      function runAction(name, event, el) {
        const { title: localTitle } = { title: name };
        const [first, ...rest] = [el, event];
        let payload = { name: localTitle, el: first, extra: rest };
        try {
          return payload?.name || event?.target?.el;
        } catch (err) {
          return String(err);
        }
      }
      const list = [{ name: "a" }];
      const mapped = list.map((item) => item.name);
      const single = list.map(item => item?.name);
      runAction("ok", {}, null);
    </script>
    """
    assert lint_js_scope(html) == []


def test_real_iife_reference_inside_function_still_reports():
    """Mesmo com R2, uma referência real dentro de função a um símbolo exclusivo da IIFE ainda é reportada."""
    html = """
    <script>
      (function () {
        var $$ = function () {};
        function toast() {}
      })();
      function runAction(name, el) {
        toast(name);
        return $$(el);
      }
    </script>
    """
    findings = lint_js_scope(html)
    assert sorted(f["details"]["identifier"] for f in findings) == ["$$", "toast"], findings
