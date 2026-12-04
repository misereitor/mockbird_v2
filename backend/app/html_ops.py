"""Motor de operações cirúrgicas de HTML (7 tipos) com aplicação transacional.

Antes deste módulo, editar uma tela via MCP custava baixar e reenviar o documento
inteiro (~250 KB) para trocar uma palavra. Aqui o chamador envia apenas a
operação, e o motor a aplica sobre o HTML que já está no servidor.

Contrato de atomicidade
-----------------------
As operações são aplicadas **sequencialmente na string que evolui** (a operação
N vê a saída da operação N-1), mas o original é preservado. Qualquer falha
levanta `OpError` e o erro carrega `html` com o **original byte a byte**, além
de `applied == []` — nunca existe estado parcial observável.

Contrato de `replace` (literal)
-------------------------------
`replace` usa `str.replace` sobre uma substring exata. `$&`, `$$` e `$1` no
texto de substituição são copiados verbatim; nunca passam por `re.sub`.

Contrato de `spans`
-------------------
`OpsResult.spans` traz um item por operação aplicada::

    {"op_index": int, "start": int, "end": int}

`start`/`end` são offsets (0-based, `end` exclusivo) **na string ORIGINAL**
recebida por `apply_ops` — nunca na string que evolui. Como o motor conta as
ocorrências internamente, o chamador não tem como recomputar isso depois; o
guard de partials (todo 4) depende destes offsets.

Sentinela: `start == end == -1` significa "este trecho não existe no original",
isto é, o `find`/`anchor` casado foi inserido (ou reescrito) por uma operação
anterior. Quem consome deve simplesmente ignorar o span nesse caso.

Ocorrências
-----------
`replace`, `delete`, `insert_before` e `insert_after` contam com `str.count`:
`count == 0` → `OpError(code="no_match", occurrences=0)`; `count > 1` sem
`find_nth`/`anchor_nth` → `OpError(code="ambiguous", occurrences=count)`. Nunca
aplicamos "primeiro match" silenciosamente. Operações de `selector` seguem a
mesma regra (`nth` opcional, 1-based) para nunca escolher em silêncio.
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

OP_NAMES = (
    "replace",
    "insert_before",
    "insert_after",
    "delete",
    "set_attr",
    "set_text",
    "replace_css_rule",
    "append_css",
)

SUMMARY_MAX = 120


class OpError(Exception):
    """Falha de uma operação. Carrega o original intacto e nenhuma aplicação."""

    def __init__(
        self,
        code: str,
        message: str,
        op_index: int = -1,
        op: str = "",
        occurrences: int = 0,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.op_index = op_index
        self.op = op
        self.occurrences = occurrences
        self.html = ""
        self.applied: List[Dict[str, object]] = []
        self.spans: List[Dict[str, int]] = []

    def as_dict(self) -> Dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "op_index": self.op_index,
            "op": self.op,
            "occurrences": self.occurrences,
        }


@dataclass
class OpsResult:
    html: str
    applied: List[Dict[str, object]] = field(default_factory=list)
    noop: bool = False
    spans: List[Dict[str, int]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Mapa de offsets: string que evolui -> string original
# ---------------------------------------------------------------------------


class _OffsetMap:
    """Mantém, por trecho da string atual, o offset correspondente no original.

    Cada entrada é `(ev_start, ev_end, orig_start)`; `orig_start == -1` marca
    texto sintetizado (inserido/substituído) que não existe no original.
    """

    def __init__(self, length: int) -> None:
        self.entries: List[Tuple[int, int, int]] = [(0, length, 0)] if length else []

    def orig_span(self, start: int, end: int) -> Tuple[int, int]:
        """Converte `[start, end)` da string atual para o original, ou (-1, -1)."""
        if end <= start:
            return (-1, -1)
        for ev_start, ev_end, orig_start in self.entries:
            if ev_start <= start and end <= ev_end:
                if orig_start < 0:
                    return (-1, -1)
                offset = start - ev_start
                return (orig_start + offset, orig_start + offset + (end - start))
        return (-1, -1)

    def splice(self, start: int, end: int, new_length: int) -> None:
        """Registra que `[start, end)` da string atual virou `new_length` chars."""
        prefix: List[Tuple[int, int, int]] = []
        suffix: List[Tuple[int, int, int]] = []
        for ev_start, ev_end, orig_start in self.entries:
            if ev_start < start:
                piece_end = min(ev_end, start)
                if piece_end > ev_start:
                    prefix.append((ev_start, piece_end, orig_start))
            if ev_end > end:
                piece_start = max(ev_start, end)
                if ev_end > piece_start:
                    shifted = orig_start + (piece_start - ev_start) if orig_start >= 0 else -1
                    suffix.append((piece_start, ev_end, shifted))
        pieces = prefix
        if new_length:
            pieces.append((start, start + new_length, -1))
        pieces.extend(suffix)
        rebuilt: List[Tuple[int, int, int]] = []
        cursor = 0
        for piece_start, piece_end, orig_start in pieces:
            size = piece_end - piece_start
            if size <= 0:
                continue
            rebuilt.append((cursor, cursor + size, orig_start))
            cursor += size
        self.entries = rebuilt


# ---------------------------------------------------------------------------
# Varredura de elementos (HTMLParser, nunca regex na localização)
# ---------------------------------------------------------------------------


class _ElementScan(HTMLParser):
    """Coleta elementos (com spans) e blocos `<style>` de um HTML."""

    _ATTR_RE = re.compile(
        r"([a-zA-Z_:][-a-zA-Z0-9_:.]*)(?:\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]*))?"
    )

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self.source = source
        self.elements: List[Dict[str, object]] = []
        self.style_spans: List[Tuple[int, int]] = []
        self._stack: List[Dict[str, object]] = []
        self._style_data_start: Optional[int] = None
        self._line_starts = [0]
        for match in re.finditer("\n", source):
            self._line_starts.append(match.end())

    # -- helpers
    def _offset(self, pos: Tuple[int, int]) -> int:
        line, col = pos
        if line - 1 >= len(self._line_starts):
            return len(self.source)
        return self._line_starts[line - 1] + col

    def _attr_spans(
        self, raw: str, tag_start: int, tag_name_end: int
    ) -> Dict[str, Tuple[int, int, bool]]:
        """Offsets absolutos da região de valor de cada atributo (com as aspas)."""
        spans: Dict[str, Tuple[int, int, bool]] = {}
        for match in self._ATTR_RE.finditer(raw[tag_name_end:]):
            name = match.group(1)
            if name is None or name.lower() in {"", "="}:
                continue
            value_text = match.group(2)
            if value_text is None:
                spans[name.lower()] = (0, 0, False)
                continue
            quoted = value_text[:1] in {'"', "'"}
            spans[name.lower()] = (
                tag_start + tag_name_end + match.start(2),
                tag_start + tag_name_end + match.end(2),
                quoted,
            )
        return spans

    # -- parser hooks
    def handle_starttag(self, tag, attrs) -> None:
        tag = tag.lower()
        start = self._offset(self.getpos())
        raw = self.get_starttag_text() or ""
        tag_end = start + len(raw)
        element = {
            "tag": tag,
            "start": start,
            "tag_end": tag_end,
            "end": tag_end,
            "inner_start": tag_end,
            "inner_end": tag_end,
            "attrs": {},
            "raw": raw,
            "void": tag in VOID_TAGS,
        }
        name_end = 1 + len(tag)
        spans = self._attr_spans(raw, start, name_end)
        for name, value in attrs:
            element["attrs"][name.lower()] = value  # type: ignore[index]
        element["attr_spans"] = spans  # type: ignore[index]
        self.elements.append(element)
        if tag in VOID_TAGS:
            return
        self._stack.append(element)
        if tag == "style":
            self._style_data_start = tag_end

    def handle_startendtag(self, tag, attrs) -> None:
        self.handle_starttag(tag, attrs)
        element = self.elements[-1]
        if self._stack and self._stack[-1] is element:
            self._stack.pop()
        end = int(element["start"]) + len(str(element["raw"]))
        element["end"] = end
        element["inner_start"] = end
        element["inner_end"] = end
        element["void"] = True

    def handle_endtag(self, tag) -> None:
        tag = tag.lower()
        if tag == "style" and self._style_data_start is not None:
            close = self._offset(self.getpos())
            self.style_spans.append((int(self._style_data_start), close))
            self._style_data_start = None
        start = self._offset(self.getpos())
        close = self.source.find(">", start)
        end = close + 1 if close >= 0 else start + len(tag) + 3
        index = None
        for pos in range(len(self._stack) - 1, -1, -1):
            if self._stack[pos]["tag"] == tag:
                index = pos
                break
        if index is None:
            return
        while len(self._stack) > index + 1:
            element = self._stack.pop()
            element["end"] = start
            element["inner_end"] = start
        element = self._stack.pop()
        element["end"] = end
        element["inner_end"] = start

    def close(self) -> None:
        super().close()
        while self._stack:
            element = self._stack.pop()
            element["end"] = len(self.source)
            element["inner_end"] = len(self.source)


def _scan(source: str) -> _ElementScan:
    scan = _ElementScan(source)
    try:
        scan.feed(source)
        scan.close()
    except Exception as exc:  # HTMLParser é tolerante; nunca deixamos vazar
        raise OpError("invalid_html", f"Falha ao parsear HTML: {exc}") from exc
    return scan


# ---------------------------------------------------------------------------
# Selector mínimo: [tag][#id|.classe|\[attr\]|\[attr=valor\]]...
# ---------------------------------------------------------------------------


def _parse_selector(selector: str) -> Dict[str, object]:
    text = (selector or "").strip()
    if not text:
        raise OpError("invalid_op", "selector vazio")
    spec: Dict[str, object] = {"tag": "", "id": "", "classes": [], "attrs": []}
    index = 0
    match = re.match(r"[a-zA-Z][a-zA-Z0-9:-]*|\*", text)
    if match:
        spec["tag"] = "" if match.group(0) == "*" else match.group(0).lower()
        index = match.end()
    while index < len(text):
        char = text[index]
        if char in "#.":
            match = re.match(r"[A-Za-z0-9_:-]+", text[index + 1 :])
            if not match:
                raise OpError("invalid_op", f"selector inválido: {selector!r}")
            value = match.group(0)
            if char == "#":
                spec["id"] = value
            else:
                spec["classes"].append(value)  # type: ignore[union-attr]
            index += 1 + len(value)
            continue
        if char == "[":
            close = text.find("]", index)
            if close < 0:
                raise OpError("invalid_op", f"selector inválido: {selector!r}")
            body = text[index + 1 : close]
            if "=" in body:
                name, value = body.split("=", 1)
                spec["attrs"].append((name.strip().lower(), value.strip().strip("\"'"), True))  # type: ignore[union-attr]
            else:
                spec["attrs"].append((body.strip().lower(), "", False))  # type: ignore[union-attr]
            index = close + 1
            continue
        raise OpError("invalid_op", f"selector inválido: {selector!r}")
    return spec


def _element_matches(element: Dict[str, object], spec: Dict[str, object]) -> bool:
    tag = str(element.get("tag") or "")
    attrs = element.get("attrs") or {}
    assert isinstance(attrs, dict)
    if spec.get("tag") and tag != spec["tag"]:
        return False
    wanted_id = str(spec.get("id") or "")
    if wanted_id:
        if str(attrs.get("id") or "") != wanted_id and str(attrs.get("data-mb-id") or "") != wanted_id:
            return False
    classes = [str(item) for item in spec.get("classes") or []]
    if classes:
        declared = str(attrs.get("class") or "").split()
        if any(item not in declared for item in classes):
            return False
    for name, value, needs_value in spec.get("attrs") or []:  # type: ignore[union-attr]
        if name not in attrs:
            return False
        if needs_value and str(attrs.get(name) or "") != value:
            return False
    return True


def _select(html: str, selector: str, op_index: int, op_name: str, nth) -> List[Dict[str, object]]:
    """Devolve o elemento casado; nunca escolhe o primeiro em silêncio."""
    spec = _parse_selector(selector)
    matches = [element for element in _scan(html).elements if _element_matches(element, spec)]
    if not matches:
        raise OpError(
            "no_match",
            f"selector {selector!r} não casou nenhum elemento",
            op_index=op_index,
            op=op_name,
            occurrences=0,
        )
    if nth is None and len(matches) > 1:
        raise OpError(
            "ambiguous",
            f"selector {selector!r} casou {len(matches)} elementos; use 'nth' (1-based)",
            op_index=op_index,
            op=op_name,
            occurrences=len(matches),
        )
    if nth is None:
        return matches
    if nth < 1 or nth > len(matches):
        raise OpError(
            "no_match",
            f"nth={nth} fora do intervalo ({len(matches)} elementos casados)",
            op_index=op_index,
            op=op_name,
            occurrences=len(matches),
        )
    return [matches[nth - 1]]


# ---------------------------------------------------------------------------
# CSS: localizar regras e reescrever uma propriedade
# ---------------------------------------------------------------------------


def _css_rules(css: str, base: int) -> List[Dict[str, int]]:
    """Lista regras `selector{...}` (com aninhamento em @media) do bloco."""
    rules: List[Dict[str, int]] = []
    brace_stack: List[Dict[str, object]] = []
    seg_start = 0
    index = 0
    quote = ""
    while index < len(css):
        char = css[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if css.startswith("/*", index):
            close = css.find("*/", index + 2)
            index = len(css) if close < 0 else close + 2
            continue
        if char in "\"'":
            quote = char
            index += 1
            continue
        if char == "{":
            selector = css[seg_start:index].strip()
            entry = {"selector": selector, "open": index, "rule": not selector.startswith("@")}
            brace_stack.append(entry)
            seg_start = index + 1
        elif char == "}":
            if brace_stack:
                entry = brace_stack.pop()
                if entry["rule"]:
                    rules.append(
                        {
                            "selector": str(entry["selector"]),
                            "open": base + int(entry["open"]),  # type: ignore[arg-type]
                            "close": base + index,
                        }
                    )
            seg_start = index + 1
        elif char == ";" and not brace_stack:
            seg_start = index + 1
        index += 1
    return rules


def _normalize_css_selector(selector: str) -> str:
    text = re.sub(r"\s+", " ", selector).strip()
    text = re.sub(r"\s*([>+~,])\s*", r"\1", text)
    return text


def _rewrite_property(
    html: str, open_index: int, close_index: int, property_name: str, value: str
) -> Tuple[int, int, str]:
    """Devolve (start, end, replacement) da propriedade, preservando o resto."""
    wanted = property_name.strip().lower()
    if not wanted:
        raise OpError("invalid_op", "property vazia")
    segments: List[Tuple[int, int]] = []
    seg_start = open_index + 1
    parens = 0
    quote = ""
    index = open_index + 1
    while index < close_index:
        char = html[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "\"'":
            quote = char
        elif char == "(":
            parens += 1
        elif char == ")":
            parens = max(0, parens - 1)
        elif char == ";" and parens == 0:
            segments.append((seg_start, index))
            seg_start = index + 1
        index += 1
    segments.append((seg_start, close_index))

    for start, end in segments:
        colon = html.find(":", start, end)
        if colon < 0:
            continue
        if html[start:colon].strip().lower() != wanted:
            continue
        value_start = colon + 1
        while value_start < end and html[value_start].isspace():
            value_start += 1
        value_end = end
        while value_end > value_start and html[value_end - 1].isspace():
            value_end -= 1
        return (value_start, value_end, value)

    insert_at = close_index
    while insert_at > open_index + 1 and html[insert_at - 1].isspace():
        insert_at -= 1
    separator = " " if insert_at > open_index + 1 and html[insert_at - 1] == ";" else "; "
    if insert_at == open_index + 1:
        separator = ""
    return (insert_at, insert_at, f"{separator}{property_name.strip()}: {value};")


# ---------------------------------------------------------------------------
# Operações
# ---------------------------------------------------------------------------


def _nth_value(op: Dict[str, object], key: str, op_index: int, op_name: str) -> Optional[int]:
    raw = op.get(key)
    if raw is None:
        return None
    try:
        value = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise OpError("invalid_op", f"{key} precisa ser inteiro", op_index=op_index, op=op_name) from exc
    if value < 1:
        raise OpError("invalid_op", f"{key} é 1-based (>= 1)", op_index=op_index, op=op_name)
    return value


def _occurrence_index(text: str, needle: str, nth: int) -> Optional[int]:
    position = -1
    cursor = 0
    for _ in range(nth):
        position = text.find(needle, cursor)
        if position < 0:
            return None
        cursor = position + len(needle)
    return position


def _require_str(op: Dict[str, object], key: str, op_index: int, op_name: str) -> str:
    value = op.get(key)
    if not isinstance(value, str) or value == "":
        raise OpError("invalid_op", f"{key} é obrigatório", op_index=op_index, op=op_name)
    return value


def _resolve_literal(
    text: str, needle: str, nth: Optional[int], key: str, op_index: int, op_name: str
) -> int:
    count = text.count(needle)
    if count == 0:
        raise OpError(
            "no_match",
            f"{key} {needle!r} não encontrado",
            op_index=op_index,
            op=op_name,
            occurrences=0,
        )
    if nth is None and count > 1:
        field_name = "find_nth" if key == "find" else "anchor_nth"
        raise OpError(
            "ambiguous",
            f"{key} {needle!r} casou {count} ocorrências; use '{field_name}' (1-based)",
            op_index=op_index,
            op=op_name,
            occurrences=count,
        )
    index = _occurrence_index(text, needle, nth or 1)
    if index is None:
        raise OpError(
            "no_match",
            f"nth={nth} fora do intervalo ({count} ocorrências)",
            op_index=op_index,
            op=op_name,
            occurrences=count,
        )
    return index


def _summary(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= SUMMARY_MAX else flat[: SUMMARY_MAX - 1] + "…"


def _escape_value(value: str) -> str:
    return html_lib.escape(value, quote=True)


_ATTR_NAME_RE = re.compile(r"^[a-zA-Z_:][-a-zA-Z0-9_:.]*$")


def _validate_attr_name(name: str, op_index: int, op_name: str) -> str:
    if not _ATTR_NAME_RE.match(name):
        raise OpError("invalid_op", f"nome de atributo inválido: {name!r}", op_index=op_index, op=op_name)
    return name


_HEAD_CLOSE_RE = re.compile(r"</head\s*>", re.IGNORECASE)
_RAW_TEXT_CLOSE_RE = {
    "script": re.compile(r"</script\s*>", re.IGNORECASE),
    "style": re.compile(r"</style\s*>", re.IGNORECASE),
}


def _insertion_inside_syntax(html: str, pos: int) -> Optional[str]:
    """Retorna 'comentário' ou 'tag' se ``pos`` cair estritamente dentro da sintaxe HTML."""
    size = len(html)
    if pos <= 0 or pos >= size:
        return None
    index = 0
    while index < size:
        if index >= pos:
            return None
        lt = html.find("<", index)
        if lt < 0 or lt >= pos:
            return None
        if html.startswith("<!--", lt):
            close = html.find("-->", lt + 4)
            end = size if close < 0 else close + 3
            if lt < pos < end:
                return "comentário"
            index = end
            continue
        # Ignora declaração <!DOCTYPE ...> / <![CDATA[...]]> com busca simples de '>'
        if lt + 1 < size and html[lt + 1] in "!?" :
            gt = html.find(">", lt + 2)
            end = size if gt < 0 else gt + 1
            if lt < pos < end:
                return "tag"
            index = end
            continue
        # Tag normal <tag ...> ou </tag> respeitando aspas em atributos
        cursor = lt + 1
        quote = ""
        while cursor < size:
            ch = html[cursor]
            if quote:
                if ch == quote:
                    quote = ""
            else:
                if ch in "\"'":
                    quote = ch
                elif ch == ">":
                    break
            cursor += 1
        end = size if cursor >= size else cursor + 1
        if lt < pos < end:
            return "tag"
        tag_match = re.match(r"<\s*(script|style)\b", html[lt:end], re.IGNORECASE)
        if tag_match and not html[lt:end].rstrip().endswith("/>"):
            raw_name = tag_match.group(1).lower()
            close_match = _RAW_TEXT_CLOSE_RE[raw_name].search(html, end)
            index = close_match.start() if close_match else size
            continue
        index = end
    return None


def _apply_one(
    current: str, omap: _OffsetMap, name: str, op: Dict[str, object], op_index: int
) -> Tuple[str, str, Tuple[int, int]]:
    if name == "replace":
        find = _require_str(op, "find", op_index, name)
        replacement = op.get("replace")
        if not isinstance(replacement, str):
            raise OpError("invalid_op", "replace é obrigatório (string)", op_index=op_index, op=name)
        nth = _nth_value(op, "find_nth", op_index, name)
        index = _resolve_literal(current, find, nth, "find", op_index, name)
        span = omap.orig_span(index, index + len(find))
        omap.splice(index, index + len(find), len(replacement))
        current = current[:index] + replacement + current[index + len(find) :]
        return current, _summary(f"replace {find!r} -> {replacement!r}"), span

    if name == "delete":
        find = _require_str(op, "find", op_index, name)
        nth = _nth_value(op, "find_nth", op_index, name)
        index = _resolve_literal(current, find, nth, "find", op_index, name)
        span = omap.orig_span(index, index + len(find))
        omap.splice(index, index + len(find), 0)
        current = current[:index] + current[index + len(find) :]
        return current, _summary(f"delete {find!r}"), span

    if name in ("insert_before", "insert_after"):
        anchor = _require_str(op, "anchor", op_index, name)
        insert = op.get("html")
        if not isinstance(insert, str):
            raise OpError("invalid_op", "html é obrigatório (string)", op_index=op_index, op=name)
        nth = _nth_value(op, "anchor_nth", op_index, name)
        index = _resolve_literal(current, anchor, nth, "anchor", op_index, name)
        span = omap.orig_span(index, index + len(anchor))
        at = index if name == "insert_before" else index + len(anchor)
        inside = _insertion_inside_syntax(current, at)
        if inside is not None:
            raise OpError(
                "invalid_anchor",
                f"ponto de inserção cai dentro de {inside} HTML; ancore no token completo",
                op_index=op_index,
                op=name,
            )
        omap.splice(at, at, len(insert))
        current = current[:at] + insert + current[at:]
        return current, _summary(f"{name} {anchor!r}"), span

    if name == "set_attr":
        selector = _require_str(op, "selector", op_index, name)
        attribute = _validate_attr_name(_require_str(op, "name", op_index, name), op_index, name)
        if "value" not in op:
            raise OpError("invalid_op", "value é obrigatório", op_index=op_index, op=name)
        value = "" if op.get("value") is None else str(op.get("value"))
        nth = _nth_value(op, "nth", op_index, name)
        element = _select(current, selector, op_index, name, nth)[0]
        span = omap.orig_span(int(element["start"]), int(element["tag_end"]))  # type: ignore[arg-type]
        attr_spans = element.get("attr_spans") or {}
        assert isinstance(attr_spans, dict)
        existing = attr_spans.get(attribute.lower())
        if existing is not None:
            start, end, _quoted = existing
            omap.splice(int(start), int(end), len(_escape_value(value)) + 2)
            current = current[: int(start)] + f'"{_escape_value(value)}"' + current[int(end) :]
        else:
            raw = str(element.get("raw") or "")
            insert_at = int(element["tag_end"])
            if raw.rstrip().endswith("/>"):
                insert_at -= 2
            else:
                insert_at -= 1
            addition = f' {attribute}="{_escape_value(value)}"'
            omap.splice(insert_at, insert_at, len(addition))
            current = current[:insert_at] + addition + current[insert_at:]
        return current, _summary(f"set_attr {selector} {attribute}={value!r}"), span

    if name == "set_text":
        selector = _require_str(op, "selector", op_index, name)
        if "text" not in op:
            raise OpError("invalid_op", "text é obrigatório", op_index=op_index, op=name)
        text = "" if op.get("text") is None else str(op.get("text"))
        nth = _nth_value(op, "nth", op_index, name)
        element = _select(current, selector, op_index, name, nth)[0]
        if element.get("void"):
            raise OpError(
                "invalid_op",
                f"<{element['tag']}> é void: não tem conteúdo textual",
                op_index=op_index,
                op=name,
            )
        start = int(element["inner_start"])
        end = int(element["inner_end"])
        span = omap.orig_span(start, end)
        escaped = html_lib.escape(text, quote=False)
        omap.splice(start, end, len(escaped))
        current = current[:start] + escaped + current[end:]
        return current, _summary(f"set_text {selector} -> {text!r}"), span

    if name == "replace_css_rule":
        selector = _require_str(op, "selector", op_index, name)
        property_name = _require_str(op, "property", op_index, name)
        if "value" not in op:
            raise OpError("invalid_op", "value é obrigatório", op_index=op_index, op=name)
        value = "" if op.get("value") is None else str(op.get("value"))
        nth = _nth_value(op, "nth", op_index, name)
        wanted = _normalize_css_selector(selector)
        scan = _scan(current)
        rules: List[Dict[str, int]] = []
        for style_start, style_end in scan.style_spans:
            rules.extend(_css_rules(current[style_start:style_end], style_start))
        matches = [rule for rule in rules if _normalize_css_selector(str(rule["selector"])) == wanted]
        if not matches:
            raise OpError(
                "no_match",
                f"regra CSS {selector!r} não encontrada em <style>",
                op_index=op_index,
                op=name,
                occurrences=0,
            )
        if nth is None and len(matches) > 1:
            raise OpError(
                "ambiguous",
                f"regra CSS {selector!r} casou {len(matches)} vezes; use 'nth' (1-based)",
                op_index=op_index,
                op=name,
                occurrences=len(matches),
            )
        if nth is not None and (nth < 1 or nth > len(matches)):
            raise OpError(
                "no_match",
                f"nth={nth} fora do intervalo ({len(matches)} regras)",
                op_index=op_index,
                op=name,
                occurrences=len(matches),
            )
        rule = matches[(nth or 1) - 1]
        span = omap.orig_span(int(rule["open"]), int(rule["close"]) + 1)
        start, end, replacement = _rewrite_property(
            current, int(rule["open"]), int(rule["close"]), property_name, value
        )
        omap.splice(start, end, len(replacement))
        current = current[:start] + replacement + current[end:]
        return current, _summary(f"replace_css_rule {selector} {property_name}: {value}"), span

    if name == "append_css":
        css = _require_str(op, "css", op_index, name)
        nth = _nth_value(op, "nth", op_index, name)
        scan = _scan(current)
        if scan.style_spans:
            if nth is not None and nth > len(scan.style_spans):
                raise OpError(
                    "no_match",
                    f"nth={nth} fora do intervalo ({len(scan.style_spans)} blocos <style>)",
                    op_index=op_index,
                    op=name,
                    occurrences=len(scan.style_spans),
                )
            style_start, style_end = scan.style_spans[(nth - 1) if nth is not None else -1]
            body_css = css.strip("\n")
            prefix = "" if style_end == style_start or current[style_end - 1] == "\n" else "\n"
            addition = f"{prefix}{body_css}\n"
            span_start = style_start if style_end > style_start else max(0, style_end - 1)
            span = omap.orig_span(span_start, style_end) if style_end > span_start else (-1, -1)
            omap.splice(style_end, style_end, len(addition))
            current = current[:style_end] + addition + current[style_end:]
            return current, _summary(f"append_css ({len(body_css)} chars)"), span
        if nth is not None:
            raise OpError(
                "no_match",
                f"nth={nth} fora do intervalo (0 blocos <style>)",
                op_index=op_index,
                op=name,
                occurrences=0,
            )
        block = f"<style>\n{css.strip()}\n</style>\n"
        head_close = _HEAD_CLOSE_RE.search(current)
        if head_close:
            at = head_close.start()
            span = omap.orig_span(head_close.start(), head_close.end())
            omap.splice(at, at, len(block))
            current = current[:at] + block + current[at:]
        else:
            at = len(current)
            prefix = "" if not current or current.endswith("\n") else "\n"
            addition = f"{prefix}<style>\n{css.strip()}\n</style>"
            span = omap.orig_span(max(0, at - 1), at) if at > 0 else (-1, -1)
            omap.splice(at, at, len(addition))
            current = current + addition
        return current, _summary(f"append_css (new <style>, {len(css.strip())} chars)"), span

    raise OpError("unknown_op", f"operação desconhecida: {name!r}", op_index=op_index, op=name)


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------


def apply_ops(html: str, ops: Optional[List[dict]] = None, dry_run: bool = False) -> OpsResult:
    """Aplica `ops` sequencialmente e transacionalmente; `dry_run` não persiste nada.

    Nunca persiste nada: `dry_run` é apenas o sinal que o chamador usa para saber
    que o resultado é uma simulação (útil para obter `spans` e o output provável
    antes de decidir aplicar). Em qualquer falha levanta `OpError` com o HTML
    original intacto em `OpError.html`.
    """
    del dry_run  # o motor nunca persiste; o flag é contrato do chamador
    original = html or ""
    if not ops:
        return OpsResult(html=original, applied=[], noop=True, spans=[])

    current = original
    omap = _OffsetMap(len(original))
    applied: List[Dict[str, object]] = []
    spans: List[Dict[str, int]] = []

    for index, raw_op in enumerate(ops):
        if not isinstance(raw_op, dict):
            error = OpError("invalid_op", f"operação #{index} não é um objeto", op_index=index)
            error.html = original
            raise error
        name = str(raw_op.get("op") or "").strip().lower()
        if name not in OP_NAMES:
            error = OpError("unknown_op", f"operação desconhecida: {name!r}", op_index=index, op=name)
            error.html = original
            raise error
        try:
            current, summary, span = _apply_one(current, omap, name, raw_op, index)
        except OpError as exc:
            exc.html = original
            exc.applied = []
            exc.spans = []
            raise
        applied.append({"index": index, "op": name, "summary": summary})
        spans.append({"op_index": index, "start": span[0], "end": span[1]})

    return OpsResult(html=current, applied=applied, noop=not applied, spans=spans)
