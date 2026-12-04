"""Lint heurístico de escopo JS: referências globais a identificadores só definidos fora do escopo global.

Diagnóstico consultivo para o atrito A1: um bloco de JS inserido no escopo global
referenciou ``$``/``$$``/``toast``, que só existem dentro do IIFE do mock runtime;
quatro handlers morreram com ``ReferenceError`` e a captura de tela nunca mostrou o erro.

**Isto é uma heurística, não um veredito de compilador.** Os achados são
diagnósticos consultivos para o agente MCP corrigir o HTML — não substituem um
parser/compilador JS e podem conferir falsos positivos (taxa aceita pelo plano;
a barra é "zero falsos positivos nos fixtures do cenário QA", não "completo").

Construções que o scanner NÃO modela (limitações conhecidas):

- Literais de regex: ``/`` é tratado como pontuação comum; aspas ou chaves
  dentro de uma regex deslocam a tokenização (falsos negativos/positivos).
- Hoisting e ordem de execução: só a *localização* da declaração importa.
- ``eval``, ``with``, propriedade dinâmica (``window[name]``), módulos
  (``import``/``export``) e as variantes de IIFE ``!function(){}()`` e
  ``(function(){}())``. Formas de IIFE reconhecidas: ``(function(){...})()``,
  ``(async function(){...})()`` e ``((params) => {...})()`` (``async`` e
  parâmetros opcionais), cada uma invocada como ``( … )( … )`` ou escrita como
  declaração ``( … );``. Arrow de corpo expressão ``(() => expr)()`` não é
  modelado.
- Desestruturação (``const {a} = ...``), parâmetros de arrow/class e chaves de
  objeto literal não viram declaração; uma chave de objeto no nível global pode
  ser contada como referência (falso positivo possível).
- Template literal é opaco: crase aninhada dentro de ``${}`` não é modelada.
- Só o nível de topo do script conta como escopo global: uma declaração ali
  suprime o achado — falso negativo deliberado. Declarações dentro de corpo de
  função comum (``function`` ou ``=>`` com corpo de bloco), mesmo sem invólucro
  IIFE, são escopo de função e NÃO globais: uma referência posterior no topo a
  esse nome vira achado (ex.: ``function f(){ var y = 1 } y;``), como já era o
  caso dentro de IIFE. Métodos de objeto/classe (``m(){…}``) não têm marcador
  ``function``/``=>``, continuam globais (falso negativo). O nome da própria
  IIFE (entre ``(`` e ``{``) pertence ao escopo da IIFE.
"""

from bisect import bisect_right
from html.parser import HTMLParser
from typing import Any, Dict, List, NamedTuple, Tuple

RULE_NAME = "js_scope"
SNIPPET_MAX_LEN = 160

# Corpos com estes types nunca são código executável pelo browser.
SKIPPED_SCRIPT_TYPES = frozenset({"application/json", "application/ld+json"})

# Região de escopo como (índice do token de abertura, índice do token de fechamento).
_Ranges = List[Tuple[int, int]]


class _Token(NamedTuple):
    kind: str  # "ident" | "punct" | "str" (strings/comentários não viram token)
    text: str
    start: int  # offset relativo ao corpo do script
    end: int


class _Source:
    """Texto de origem (HTML ou js_content) com mapa offset→(linha, coluna)."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.lines = text.splitlines()
        self.line_starts: List[int] = [0]
        for index, char in enumerate(text):
            if char == "\n":
                self.line_starts.append(index + 1)

    def position(self, offset: int) -> Tuple[int, int]:
        """Converte offset absoluto em (linha, coluna), ambos 1-based."""
        line = bisect_right(self.line_starts, offset)
        if line > len(self.line_starts):
            line = len(self.line_starts)
        if line < 1:
            line = 1
        return line, offset - self.line_starts[line - 1] + 1

    def snippet(self, line: int) -> str:
        """Linha de origem centrada, com no máximo ``SNIPPET_MAX_LEN`` caracteres."""
        if line < 1 or line > len(self.lines):
            return ""
        text = self.lines[line - 1].strip()
        if len(text) <= SNIPPET_MAX_LEN:
            return text
        start = max(0, len(text) - SNIPPET_MAX_LEN) // 2
        end = start + SNIPPET_MAX_LEN
        left = "…" if start > 0 else ""
        right = "…" if end < len(text) else ""
        budget = SNIPPET_MAX_LEN - len(left) - len(right)
        return (left + text[start : start + budget] + right).strip()


class _ScriptBody(NamedTuple):
    source: _Source
    text: str
    start_offset: int  # offset absoluto do corpo dentro de source.text

    def position(self, script_index: int, body_offset: int) -> Dict[str, Any]:
        line, col = self.source.position(self.start_offset + body_offset)
        return {
            "script_index": script_index,
            "line": line,
            "col": col,
            "snippet": self.source.snippet(line),
        }


def _line_starts(text: str) -> List[int]:
    starts = [0]
    for index, char in enumerate(text):
        if char == "\n":
            starts.append(index + 1)
    return starts


def _is_skipped_type(value: Any) -> bool:
    if value is None:
        return False
    main = str(value).split(";")[0].strip().lower()
    return main in SKIPPED_SCRIPT_TYPES


class _ScriptExtractor(HTMLParser):
    """Extrai corpos de ``<script>`` inline com o offset absoluto do início.

    Segue a convenção de ``html_structure``: o corpo é CDATA tratado pelo próprio
    ``HTMLParser`` (``handle_data`` dentro do starttag de ``script``), sem regex
    sobre o HTML. Ignora ``src=`` e bodies ``type=application/json`` /
    ``application/ld+json``.
    """

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self._line_starts = _line_starts(source)
        self._collecting = False
        self._chunks: List[str] = []
        self._start = 0
        self.bodies: List[Tuple[str, int]] = []  # (texto, offset_inicial)

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() != "script":
            return
        attr_map: Dict[str, Any] = {}
        for name, value in attrs:
            attr_map[(name or "").lower()] = value
        if "src" in attr_map:  # <script src=...> não tem corpo executável nosso
            return
        if _is_skipped_type(attr_map.get("type")):
            return
        line, offset = self.getpos()
        raw_tag = self.get_starttag_text() or ""
        if 1 <= line <= len(self._line_starts):
            base = self._line_starts[line - 1] + offset
        else:
            base = 0
        self._collecting = True
        self._chunks = []
        self._start = base + len(raw_tag)

    def handle_data(self, data: str) -> None:
        if self._collecting:
            self._chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._collecting:
            self._flush()

    def finalize(self) -> None:
        """Descarta o buffer de um ``<script>`` nunca fechado (HTML malformado)."""
        if self._collecting:
            self._flush()

    def _flush(self) -> None:
        self.bodies.append(("".join(self._chunks), self._start))
        self._collecting = False
        self._chunks = []


def _extract_script_bodies(html: str) -> List[Tuple[str, int]]:
    """Corpos dos ``<script>`` inline de ``html`` como ``(texto, offset_inicial)``.

    HTMLParser é tolerante, mas nunca deixamos vazar uma exceção: em falha
    mantém o que já foi coletado e descarta o buffer pendente.
    """
    parser = _ScriptExtractor(html)
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        pass
    parser.finalize()
    return parser.bodies


def _is_ident_start(char: str) -> bool:
    return char.isalpha() or char in "$_"


def _is_ident_part(char: str) -> bool:
    return char.isalnum() or char in "$_"


def _tokenize(text: str) -> List[_Token]:
    """Tokeniza ``text`` ignorando espaços, comentários e literais de string.

    Strings (``'``, ``"``, `` ` ``) são emitidas como tokens opacos ``str`` para
    que ``.``/``(`` vizinhos sejam avaliados contra o token real; o conteúdo
    delas nunca vira identificador. Regex literal NÃO é modelado (ver docstring
    do módulo). Nunca levanta exceção: string/comentário não fechado vai até o EOF.
    """
    tokens: List[_Token] = []
    index = 0
    size = len(text)
    while index < size:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char == "/" and index + 1 < size and text[index + 1] == "/":
            found = text.find("\n", index)
            index = size if found < 0 else found + 1
            continue
        if char == "/" and index + 1 < size and text[index + 1] == "*":
            found = text.find("*/", index + 2)
            index = size if found < 0 else found + 2
            continue
        if char in ("'", '"', "`"):
            scan = index + 1
            while scan < size:
                if text[scan] == "\\":
                    scan += 2
                    continue
                if text[scan] == char:
                    scan += 1
                    break
                scan += 1
            tokens.append(_Token("str", text[index:scan], index, scan))
            index = scan
            continue
        if _is_ident_start(char):
            scan = index + 1
            while scan < size and _is_ident_part(text[scan]):
                scan += 1
            tokens.append(_Token("ident", text[index:scan], index, scan))
            index = scan
            continue
        tokens.append(_Token("punct", char, index, index + 1))
        index += 1
    return tokens


def _is_punct(token: _Token, text: str) -> bool:
    return token.kind == "punct" and token.text == text


def _is_ident(token: _Token, text: str) -> bool:
    return token.kind == "ident" and token.text == text


def _match_params_end(tokens: List[_Token], start: int) -> int:
    """Índice do ``)`` que fecha os parâmetros de ``function`` aberto em ``start``.

    Devolve ``-1`` se os parâmetros nunca fecham.
    """
    depth = 0
    index = start
    while index < len(tokens):
        if _is_punct(tokens[index], "("):
            depth += 1
        elif _is_punct(tokens[index], ")"):
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def _match_body_close(tokens: List[_Token], open_index: int) -> int:
    """Índice do ``}`` que fecha a chave aberta em ``open_index`` (-1 se não fechar)."""
    depth = 0
    for index in range(open_index, len(tokens)):
        if _is_punct(tokens[index], "{"):
            depth += 1
        elif _is_punct(tokens[index], "}"):
            depth -= 1
            if depth == 0:
                return index
    return -1


def _match_iife_open(tokens: List[_Token], open_paren: int) -> int:
    """Se o ``(`` em ``open_paren`` inicia uma IIFE das três formas, devolve o índice
    do ``{`` do corpo; caso contrário -1.

    Formas: ``(function(){...})()``, ``(async function(){...})()`` e
    ``((params) => {...})()`` — no arrow, depois do ``(`` invólucro casa-se o
    parêntese de parâmetros (``()`` ou ``(a, b)``) e exige-se ``=> {``.
    """
    size = len(tokens)
    index = open_paren + 1
    if index >= size:
        return -1
    if _is_ident(tokens[index], "async"):
        index += 1
    if index >= size:
        return -1
    if _is_ident(tokens[index], "function"):
        cursor = index + 1
        if cursor < size and _is_punct(tokens[cursor], "*"):
            cursor += 1
        if cursor < size and tokens[cursor].kind == "ident":
            cursor += 1
        if cursor >= size or not _is_punct(tokens[cursor], "("):
            return -1
        close = _match_params_end(tokens, cursor)
        if close < 0 or close + 1 >= size:
            return -1
        body = close + 1
        return body if _is_punct(tokens[body], "{") else -1
    if _is_punct(tokens[index], "("):
        # Invólucro ``(`` seguido dos parâmetros do arrow: casa o ``)`` de
        # fechamento dos parâmetros (``_match_params_end``) e exige ``=> {``.
        # ``cursor = index`` (não ``index + 1``): o ``(`` em ``index`` É o
        # parêntese de parâmetros de ``(() => {...})``.
        cursor = index
        close = _match_params_end(tokens, cursor)
        if close < 0 or close + 3 >= size:
            return -1
        if not (_is_punct(tokens[close + 1], "=") and _is_punct(tokens[close + 2], ">")):
            return -1
        body = close + 3
        return body if _is_punct(tokens[body], "{") else -1
    return -1


def _find_iife_ranges(tokens: List[_Token]) -> List[Tuple[int, int]]:
    """Regiões de IIFE como ``(índice do '(', índice do '}' do corpo)``.

    A região inclui o invólucro (``(``, ``function``, nome, parâmetros) porque o
    nome de função nomeada pertence ao escopo da própria IIFE. Só conta como
    invólucro de IIFE o ``)(`` (chamada) ou o ``);`` (declaração sem chamada)
    logo após o corpo — sem isso é uma expressão comum. O ``);`` exige ainda que
    o ``(`` do invólucro não seja lista de argumentos de chamada (token
    anterior não é identificador, ``)`` nem ``]``): sem isso,
    ``foo(function(){…});`` seria falsa IIFE (``return (fn);`` e
    ``if (x) (fn);`` ficam de fora — falso negativo documentado).
    """
    ranges: List[Tuple[int, int]] = []
    index = 0
    while index < len(tokens):
        if not _is_punct(tokens[index], "("):
            index += 1
            continue
        body_open = _match_iife_open(tokens, index)
        if body_open < 0:
            index += 1
            continue
        body_close = _match_body_close(tokens, body_open)
        call = body_close + 1
        if body_close < 0 or call + 1 >= len(tokens):
            index += 1
            continue
        if _is_punct(tokens[call], ")") and _is_punct(tokens[call + 1], "("):
            ranges.append((index, body_close))
            index += 1
            continue
        if _is_punct(tokens[call], ")") and _is_punct(tokens[call + 1], ";"):
            prev = tokens[index - 1] if index > 0 else None
            callee = prev is not None and (prev.kind == "ident" or _is_punct(prev, ")") or _is_punct(prev, "]"))
            if not callee:
                ranges.append((index, body_close))
                index += 1
                continue
        index += 1
    return ranges


def _find_function_body_ranges(tokens: List[_Token]) -> List[_Ranges]:
    """Corpos de função comum como ``(índice do '{', índice do '}' do corpo)``.

    Cobre ``function [nome] (params) {…}`` (clássica, ``async``, geradora) e o
    corpo de bloco de arrow ``(params) => {…}`` (com ou sem ``async``). Não
    modela métodos de objeto/classe (``m(){…}``: sem marcador ``function``/
    ``=>``, esses ``var`` continuam contando como globais — falso negativo) nem
    arrow de corpo expressão (sem ``{`` não há declaração). Nunca levanta
    exceção: ``{`` sem fechamento é descartado.
    """
    ranges: List[_Ranges] = []
    size = len(tokens)
    index = 0
    while index < size:
        if _is_ident(tokens[index], "function"):
            cursor = index + 1
            if cursor < size and _is_punct(tokens[cursor], "*"):
                cursor += 1
            if cursor < size and tokens[cursor].kind == "ident":
                cursor += 1
            if cursor < size and _is_punct(tokens[cursor], "("):
                close = _match_params_end(tokens, cursor)
                if close >= 0 and close + 1 < size and _is_punct(tokens[close + 1], "{"):
                    body_close = _match_body_close(tokens, close + 1)
                    if body_close >= 0:
                        ranges.append((close + 1, body_close))
        elif (
            index + 2 < size
            and _is_punct(tokens[index], "=")
            and _is_punct(tokens[index + 1], ">")
            and _is_punct(tokens[index + 2], "{")
        ):
            body_close = _match_body_close(tokens, index + 2)
            if body_close >= 0:
                ranges.append((index + 2, body_close))
        index += 1
    return ranges


_DECL_KEYWORDS = frozenset({"var", "let", "const", "function", "class"})


def _collect_declarations(tokens: List[_Token]) -> List[Tuple[str, int]]:
    """Declarações ``(nome, índice_do_token_do_nome)`` em qualquer nível.

    Formas cobertas: ``var|let|const X``, ``function X``, ``class X`` (com
    ``*`` de gerador) e atribuições ``window.X =`` / ``this.X =`` /
    ``X = function``. O prefixo da declaração é descartado, então ``var $x``
    e a referência ``$x`` produzem o mesmo identificador. Desestruturação não
    é modelada (``const {a}`` não gera declaração).
    """
    decls: List[Tuple[str, int]] = []
    index = 0
    size = len(tokens)
    while index < size:
        token = tokens[index]
        if token.kind == "ident" and token.text in _DECL_KEYWORDS:
            cursor = index + 1
            if token.text == "function" and cursor < size and _is_punct(tokens[cursor], "*"):
                cursor += 1
            if cursor < size and tokens[cursor].kind == "ident":
                decls.append((tokens[cursor].text, cursor))
        elif token.kind == "ident" and token.text in ("window", "this"):
            if (
                index + 3 < size
                and _is_punct(tokens[index + 1], ".")
                and tokens[index + 2].kind == "ident"
                and _is_punct(tokens[index + 3], "=")
            ):
                decls.append((tokens[index + 2].text, index + 2))
        elif token.kind == "ident" and index + 2 < size and _is_punct(tokens[index + 1], "="):
            # X = function  (sem "." antes de X: foo.bar = function não declara bar)
            nxt = tokens[index + 2]
            is_function = _is_ident(nxt, "function") or (
                _is_ident(nxt, "async") and index + 3 < size and _is_ident(tokens[index + 3], "function")
            )
            prev_ok = index == 0 or not _is_punct(tokens[index - 1], ".")
            if is_function and prev_ok:
                decls.append((token.text, index))
        index += 1
    return decls


def _inside_iife(index: int, ranges: List[Tuple[int, int]]) -> bool:
    return any(start <= index <= end for start, end in ranges)


def _collect_references(
    tokens: List[_Token], ranges: List[Tuple[int, int]], decl_names: set
) -> List[Tuple[str, int]]:
    """Referências candidatas no nível global: ``(identificador, índice)``.

    Regra simples (documentada): token identificador que não é nome de
    declaração, está fora de qualquer IIFE e não é imediatamente precedido por
    ``.`` (acesso a membro). Chamadas são referências — exceto nomes declarados
    no global, que escapam pela regra do truque de escopo global.
    """
    refs: List[Tuple[str, int]] = []
    for index, token in enumerate(tokens):
        if token.kind != "ident" or index in decl_names:
            continue
        if _inside_iife(index, ranges):
            continue
        if index > 0 and _is_punct(tokens[index - 1], "."):
            continue
        refs.append((token.text, index))
    return refs


def lint_js_scope(html_content: str, js_content: str = "") -> List[Dict[str, Any]]:
    """Reporta referências no nível de topo a identificadores não globais (IIFE ou corpo de função).

    Heurística consultiva (ver limitações no docstring do módulo): extrai os
    ``<script>`` inline de ``html_content`` (ignora ``src=`` e bodies JSON) mais
    ``js_content`` como um corpo extra, acha as regiões de escopo por casamento
    de chaves com máquina de estados (strings/comentários fora) — IIFE
    (invólucro ``( … )( … )`` ou ``( … );``) e corpos de função comum
    (``function``/``=>`` com corpo de bloco) — e classifica cada declaração em
    topo, corpo de função ou IIFE. Um achado sai por referência cujo nome não
    existe no escopo global: no nível de topo, nomes só-de-IIFE e
    só-de-corpo-de-função são violados; dentro de função comum, apenas nomes
    exclusivos de IIFE. Um nome declarado no topo do script suprime o achado
    (falso negativo deliberado).

    Cada achado: ``{"rule": "js_scope", "severity": "error", "message",
    "details": {"identifier", "reference": {script_index, line, col, snippet},
    "definition": {…} | None}}``. ``line``/``col`` são 1-based; posições de
    ``js_content`` são relativas a ele próprio. Nunca levanta exceção: entrada
    malformada devolve lista (possivelmente vazia).
    """
    html = html_content or ""
    js = js_content or ""
    html_source = _Source(html)
    bodies: List[_ScriptBody] = [
        _ScriptBody(html_source, text, start) for text, start in _extract_script_bodies(html)
    ]
    bodies.append(_ScriptBody(_Source(js), js, 0))

    # Primeira passada: declarações de todos os corpos (o truque de escopo
    # global precisa enxergar todos os corpos antes de decidir o que reportar).
    top_defs: Dict[str, Dict[str, Any]] = {}
    iife_defs: Dict[str, Dict[str, Any]] = {}
    func_defs: Dict[str, Dict[str, Any]] = {}
    refs_per_body: List[Tuple[int, _ScriptBody, List[_Token], _Ranges, List[Tuple[str, int]]]] = []
    for script_index, body in enumerate(bodies):
        tokens = _tokenize(body.text)
        ranges = _find_iife_ranges(tokens)
        func_ranges = _find_function_body_ranges(tokens)
        decls = _collect_declarations(tokens)
        decl_names = {name_index for _, name_index in decls}
        for ident, name_index in decls:
            position = body.position(script_index, tokens[name_index].start)
            if _inside_iife(name_index, ranges):
                iife_defs.setdefault(ident, position)
            elif _inside_iife(name_index, func_ranges):
                func_defs.setdefault(ident, position)
            else:
                top_defs.setdefault(ident, position)
        refs = _collect_references(tokens, ranges, decl_names)
        refs_per_body.append((script_index, body, tokens, func_ranges, refs))

    iife_only = {ident: pos for ident, pos in iife_defs.items() if ident not in top_defs}
    func_only = {ident: pos for ident, pos in func_defs.items() if ident not in top_defs}
    # Referência DENTRO de função comum só viola nome exclusivo de IIFE: se o
    # nome também existe em outro corpo de função, a referência pode estar no
    # escopo dela (heurística conservadora; falsos negativos documentados).
    iife_scoped = {ident: pos for ident, pos in iife_only.items() if ident not in func_defs}
    # No topo, nome só-de-IIFE e só-de-corpo-de-função são igualmente não
    # globais; na mensagem a definição de IIFE vence (é a do mock runtime).
    top_scoped = {**func_only, **iife_only}

    findings: List[Dict[str, Any]] = []
    for script_index, body, tokens, func_ranges, refs in refs_per_body:
        for ident, token_index in refs:
            if _inside_iife(token_index, func_ranges):
                definition = iife_scoped.get(ident)
            else:
                definition = top_scoped.get(ident)
            if definition is None:
                continue
            reference = body.position(script_index, tokens[token_index].start)
            where = definition["snippet"] or (
                f"script {definition['script_index']}, linha {definition['line']}, "
                f"coluna {definition['col']}"
            )
            escopo = "IIFE" if ident in iife_defs else "corpo de função"
            findings.append(
                {
                    "rule": RULE_NAME,
                    "severity": "error",
                    "message": (
                        f"Identificador '{ident}' referenciado no escopo global, "
                        f"mas só definido dentro do {escopo} '{where}'"
                    ),
                    "details": {
                        "identifier": ident,
                        "reference": reference,
                        "definition": definition,
                    },
                }
            )
    return findings
