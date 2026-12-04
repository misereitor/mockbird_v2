"""Normalização de escapes para exibição literal de código em HTML.

Módulo puro: transforma strings. Não importa banco, FastAPI, Playwright e não
tem efeito colateral de importação.

Dois problemas do fluxo F6/A4 (o snippet de instalação
``<script src="..." async></script>`` exibido dentro de ``<pre>`` executava em
vez de renderizar):

* :func:`escape_for_text` recebe um trecho de código e devolve as entidades
  numéricas que o navegador exibe literalmente dentro de um nó de texto.
* :func:`normalize_textual_scripts` faz o mesmo tratamento, mas usando
  ``HTMLParser`` para separar TEXTO de MARCAÇÃO: só as sequências cruas de
  ``<script``/``</script`` que caem em nó de texto viram entidade; a marcação
  genuína e o corpo dos elementos ``<script>``/``<style>`` ficam byte a byte.

Diferença em relação aos precedentes do repositório
---------------------------------------------------
``design_corpus.py:562`` reescreve ``</script`` como ``<\\/script`` e
``design_corpus.py:597`` serializa o JSON do corpus com ``\\u003c``: são
substituições que REESCREVEM o artefato de propósito. Aqui é o contrário — o
documento de entrada é PRESERVADO: só os trechos apontados pelo parser mudam e
todo o resto (comentários, atributos, corpo de script, entidades) é copiado dos
bytes originais.
"""

from html.parser import HTMLParser
from typing import Any, List, NamedTuple, Set, Tuple

# Tags de documento: servem para achar o ancestral de conteúdo mais próximo
# (o primeiro tag interno que não é html/head/body).
_SHELL_TAGS = frozenset({"html", "head", "body"})

# Ancestrais de conteúdo cujo sinal significa "exibir este snippet como texto":
# um <script> vazio só é escapado quando o ancestral de conteúdo mais próximo
# é p ou pre (o caso F6/A4: instrução de instalação em prosa). Em div,
# section, span ou qualquer outro conteúdo, o <script src> vazio é um
# carregador legítimo que o navegador deve executar — escapá-lo seria neutrar
# a página silenciosamente.
_CONTENT_SNIPPET_TAGS = frozenset({"p", "pre"})

# Elementos cujo conteúdo é código de verdade. O nó de dados deles nunca é
# transformado — é o que mantém o corpo de um <script> real byte a byte.
_CODE_CONTENT_TAGS = frozenset({"script", "style"})

# (offset absoluto no fonte, tipo, carga). Tipos: "data", "starttag",
# "startendtag", "endtag" ou "markup" (comentário, decl, pi, entityref,
# charref, declaração inválida). A carga de starttag/startendtag é
# (tag, get_starttag_text()).
_Event = Tuple[int, str, Any]


def escape_for_text(code: str) -> str:
    """Escapa um trecho de código para exibição literal dentro de um nó de texto HTML.

    Substitui ``&`` → ``&#38;`` PRIMEIRO, depois ``<`` → ``&#60;`` e por último
    ``>`` → ``&#62;``. A ordem é essencial, não cosmética:

    * Se ``<`` viesse antes de ``&``, a troca de ``<`` introduziria um ``&``
      novo em ``&#60;`` e a etapa seguinte de ``&`` o reespaçaria: o ``&#60;``
      já emitido viraria ``&#38;#60;`` já na segunda passada, quebrando a
      idempotência. Fazer ``&`` primeiro garante que nenhum ``&`` introduzido
      pelas etapas seguintes seja reescapado.

    * Entidades numéricas (``&#60;``) e não nomeadas (``&lt;``): por evidência
      empírica, ``&lt;script&gt;`` colapsou para uma tag real em um dos dois
      contextos de tela testados, enquanto ``&#60;script&#62;`` sobreviveu nos
      dois. Só a forma numérica é segura nos dois contextos.

    Mexe somente nos três caracteres ``&``, ``<`` e ``>``: ``$``, ``$&``,
    ``$$``, ``$1``, aspas e ``\\`` passam intactos, porque a implementação é
    ``str.replace`` — nunca ``re.sub``, que interpretaria ``$&``/``$$``/``$1``
    como metacaracteres da string de substituição.
    """
    return code.replace("&", "&#38;").replace("<", "&#60;").replace(">", "&#62;")


def normalize_textual_scripts(html: str) -> str:
    """Converte sequências cruas '<script'/`</script` que aparecem como TEXTO em entidades numéricas.

    Estratégia de reconstrução (o ponto central do módulo): o documento é
    remontado a partir dos bytes ORIGINAIS, nunca re-serializado.

    * ``convert_charrefs=False`` para que as referências cheguem a
      ``handle_entityref``/``handle_charref`` em vez de serem decodificadas em
      silêncio — assim ``&#60;script&#62;`` já escapado atravessa o parser
      intacto e a idempotência se prova sozinha.
    * Cada evento guarda seu offset exato via ``getpos()``; os start tags usam
      ``get_starttag_text()`` (o recorte literal que o próprio parser leu) e os
      demais terminam onde começa o próximo evento — o parser varre o fonte de
      forma contígua. O trecho entre eventos é copiado byte a byte.
    * Nada é reflowado, reindentado, reaspasado ou re-serializado: o que não é
      alvo (marcação, comentários, entidades, declarações, corpo de
      ``<script>``/``<style>``) vai para a saída exatamente como veio.

    Regras de conteúdo:

    * ``handle_data`` (nó de texto): troca o ``<`` de qualquer ``<script`` ou
      ``</script`` cru por ``&#60;``, sem mexer nos demais caracteres do nó.
      Exceto dentro de ``<script>``/``<style>``: o corpo desses elementos é
      CDATA/código e é copiado byte a byte (por isso um ``"<div>"`` — ou um
      ``"<script>"`` — dentro de string de script real não é tocado).
    * ``handle_starttag``/``handle_endtag``/``handle_comment``/
      ``handle_entityref``/``handle_charref`` são marcação de verdade e ficam
      intactos. A única exceção são as tags de um ``<script>`` de exibição:
      quando o elemento (1) não tem código no corpo — é um snippet vazio do
      tipo ``<script src="..." async></script>`` — e (2) o ancestral de
      conteúdo mais próximo é ``p`` ou ``pre`` (a fronteira do contrato: só
      ``p``/``pre`` significam "mostrar este snippet como texto"), as tags
      viram entidades numéricas para o navegador exibir o snippet em vez de
      executá-lo (é exatamente o defeito F6/A4). Em qualquer outro ancestral
      de conteúdo (``div``, ``section``, ``span``…) ou em nível de documento
      (``html``/``head``/``body``), o snippet vazio é carregador legítimo e
      permanece byte a byte. Qualquer script com corpo real
      (``<script>alert(1)</script>``) também é genuíno. ``<style>`` nunca é
      escapado.

    Idempotente: ``f(f(x)) == f(x)``.
    """
    parser = _SourceParser(html)
    parser.feed(html)
    parser.close()
    events = parser.events
    return _reconstruct(html, events, _build_plan(events))


def _line_starts(source: str) -> List[int]:
    """Offset de início de cada linha, contando só ``\\n`` (igual ao ``updatepos`` do parser)."""
    starts = [0]
    index = source.find("\n")
    while index >= 0:
        starts.append(index + 1)
        index = source.find("\n", index + 1)
    return starts


class _SourceParser(HTMLParser):
    """Grava cada evento do parser com seu offset exato no fonte original."""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self._line_starts = _line_starts(source)
        self.events: List[_Event] = []

    def _offset(self) -> int:
        line, col = self.getpos()
        return self._line_starts[line - 1] + col

    def handle_data(self, data: str) -> None:
        self.events.append((self._offset(), "data", data))

    def handle_starttag(self, tag: str, attrs) -> None:
        # get_starttag_text() é o recorte literal lido pelo parser; é ele que
        # define o fim do trecho quando a tag precisa ser escapada inteira.
        self.events.append((self._offset(), "starttag", (tag, self.get_starttag_text())))

    def handle_startendtag(self, tag: str, attrs) -> None:
        self.events.append((self._offset(), "startendtag", (tag, self.get_starttag_text())))

    def handle_endtag(self, tag: str) -> None:
        self.events.append((self._offset(), "endtag", tag))

    def handle_comment(self, data: str) -> None:
        self.events.append((self._offset(), "markup", None))

    def handle_decl(self, decl: str) -> None:
        self.events.append((self._offset(), "markup", None))

    def handle_pi(self, data: str) -> None:
        self.events.append((self._offset(), "markup", None))

    def unknown_decl(self, data: str) -> None:
        self.events.append((self._offset(), "markup", None))

    def handle_entityref(self, name: str) -> None:
        self.events.append((self._offset(), "markup", None))

    def handle_charref(self, name: str) -> None:
        self.events.append((self._offset(), "markup", None))


class _Plan(NamedTuple):
    """Decisões da primeira varredura, indexadas por offset (starttag) ou índice (data)."""

    escape_starts: Set[int]
    escape_ends: Set[int]
    raw_data: Set[int]


def _nearest_content_ancestor(stack: List[str]) -> str:
    """Ancestral de conteúdo mais próximo: o primeiro tag interno que não é ``html``/``head``/``body``.

    Vazio quando o ``<script>`` está direto em ``html``/``head``/``body`` ou em
    fragmento sem ancestral — nesse caso não há sinal de "mostrar como texto".
    """
    for tag in reversed(stack):
        if tag not in _SHELL_TAGS:
            return tag
    return ""


def _is_displayed_snippet(events: List[_Event], index: int, stack: List[str]) -> bool:
    """Um ``<script>`` é texto exibido quando o ancestral de conteúdo mais próximo é ``p`` ou ``pre`` e não tem código no corpo.

    Contrato revisado e verificado: só ``p``/``pre`` sinalizam "exibir o
    snippet como texto" (o caso F6/A4: instrução de instalação em prosa).
    Qualquer outro ancestral de conteúdo (``div``, ``section``, ``span``…) ou
    nenhum (carregador direto em ``html``/``head``/``body``) deixa o ``<script>``
    vazio byte a byte — escapá-lo neutraria um carregador legítimo. Corpo com
    qualquer conteúdo não-branco significa script real (``alert(1)``): genuíno,
    não toca — é o que impede a normalização de neutrar script executável.
    """
    if _nearest_content_ancestor(stack) not in _CONTENT_SNIPPET_TAGS:
        return False
    cursor = index + 1
    while cursor < len(events):
        _start, kind, payload = events[cursor]
        if kind == "endtag" and payload == "script":
            break
        if kind == "data" and payload.strip():
            return False
        cursor += 1
    return True


def _pop_tag(stack: List[str], tag: str) -> None:
    """Desempilha até a tag correspondente (descarta também o que ficou pendente acima)."""
    if stack and stack[-1] == tag:
        stack.pop()
        return
    for index in range(len(stack) - 1, -1, -1):
        if stack[index] == tag:
            del stack[index:]
            return


def _build_plan(events: List[_Event]) -> _Plan:
    """Primeira varredura: separa texto exibido, código e marcação sobre os eventos."""
    escape_starts: Set[int] = set()
    escape_ends: Set[int] = set()
    raw_data: Set[int] = set()
    stack: List[str] = []
    # Estado de cada <script> aberto: True quando ele é exibição e precisa
    # escapar também o </script> correspondente. <script> é CDATA, não anida.
    scripts: List[bool] = []

    for index, (start, kind, payload) in enumerate(events):
        if kind == "data":
            if stack and stack[-1] in _CODE_CONTENT_TAGS:
                raw_data.add(index)
        elif kind in ("starttag", "startendtag"):
            tag, _text = payload
            if tag == "script":
                textual = _is_displayed_snippet(events, index, stack)
                if textual:
                    escape_starts.add(start)
                if kind == "starttag":
                    # <script/> (startendtag) não tem </script> para casar.
                    scripts.append(textual)
            if kind == "starttag":
                stack.append(tag)
        elif kind == "endtag":
            if payload == "script" and scripts and scripts.pop():
                escape_ends.add(start)
            _pop_tag(stack, payload)
        # "markup" (comentário, decl, pi, entityref, charref): nada a decidir.

    return _Plan(escape_starts, escape_ends, raw_data)


def _span_end(events: List[_Event], index: int, source_len: int) -> int:
    """Fim do trecho de origem do evento ``index``.

    Start tags terminam no recorte exato do parser (``get_starttag_text()``,
    guardado na carga do evento); os demais eventos terminam onde começa o
    próximo (a varredura do parser é contígua) ou no fim do documento.
    """
    start, kind, payload = events[index]
    if kind in ("starttag", "startendtag"):
        return start + len(payload[1])
    if index + 1 < len(events):
        return events[index + 1][0]
    return source_len


def _escape_textual_scripts(data: str) -> str:
    """Troca o ``<`` de ``<script``/``</script`` cruos por ``&#60;`` dentro de um nó de texto.

    Só o ``<`` muda; o restante da sequência — inclusive o caso das letras — é
    copiado byte a byte. Varredura manual, sem regex: a decisão de O QUE é texto
    já veio do ``HTMLParser`` (é ela que isola o corpo CDATA de um script real);
    aqui só aplicamos a troca no nó de texto que ele entregou.
    """
    parts: List[str] = []
    cursor = 0
    index = data.find("<", cursor)
    while index >= 0:
        tail = data[index : index + 8].lower()
        if tail.startswith("<script") or tail.startswith("</script"):
            parts.append(data[cursor:index])
            parts.append("&#60;")
            cursor = index + 1
        index = data.find("<", index + 1)
    parts.append(data[cursor:])
    return "".join(parts)


def _reconstruct(source: str, events: List[_Event], plan: _Plan) -> str:
    """Segunda varredura: remonta o documento a partir dos bytes originais.

    Cada evento consome exatamente o seu trecho do fonte: o que não é alvo
    (marcação, comentários, entidades, corpo de script) é copiado pela lacuna
    entre eventos ou pelo flush final — nunca re-serializado.
    """
    parts: List[str] = []
    cursor = 0
    source_len = len(source)
    for index in range(len(events)):
        start, kind, _payload = events[index]
        end = _span_end(events, index, source_len)
        if start > cursor:
            parts.append(source[cursor:start])
            cursor = start
        if kind == "data" and index not in plan.raw_data:
            parts.append(_escape_textual_scripts(source[start:end]))
            cursor = end
        elif kind in ("starttag", "startendtag") and start in plan.escape_starts:
            parts.append(escape_for_text(source[start:end]))
            cursor = end
        elif kind == "endtag" and start in plan.escape_ends:
            parts.append(escape_for_text(source[start:end]))
            cursor = end
    parts.append(source[cursor:])
    return "".join(parts)
