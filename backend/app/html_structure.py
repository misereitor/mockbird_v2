"""Parser estrutural de HTML com posições (linha/coluna/trecho).

Substitui a contagem por regex (frágil com ``<script>``/``<style>``) por uma pilha de
tags sobre :class:`html.parser.HTMLParser`, que já trata o corpo de ``<script>`` e
``<style>`` como CDATA e ignora comentários HTML. Cada problema carrega a posição do
balanceamento que falhou e o trecho da linha original, para que o agente MCP consiga
achar a tag órfã sem tentativa e erro.

Compartilhado por ``audit_screen_rules`` (``validate_screen``) e por
``mcp_validate_screen_html``.
"""

from collections import Counter
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

RULE_NAME = "structural_integrity"
SNIPPET_MAX_LEN = 160

# Elementos void nunca entram na pilha (não têm fechamento).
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

StackEntry = Tuple[str, int, int, int]  # (tag, line, col, offset)


class _StructuralParser(HTMLParser):
    """Empilha tags abertas e reporta fechamentos órfãos/desbalanceados com posição."""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self._lines = source.splitlines()
        self._line_starts: List[int] = [0]
        for index, char in enumerate(source):
            if char == "\n":
                self._line_starts.append(index + 1)
        self.stack: List[StackEntry] = []
        self.opened: Counter = Counter()
        self.closed: Counter = Counter()
        self.issues: List[Dict[str, Any]] = []

    # -- helpers de posição -------------------------------------------------
    def _offset(self, line: int, col: int) -> int:
        if 1 <= line <= len(self._line_starts):
            return self._line_starts[line - 1] + col
        return -1

    def _snippet(self, line: int, col: int) -> str:
        """Linha de origem centrada na tag, com no máximo ``SNIPPET_MAX_LEN`` caracteres."""
        if line < 1 or line > len(self._lines):
            return ""
        text = self._lines[line - 1]
        if len(text) <= SNIPPET_MAX_LEN:
            return text.strip()
        half = SNIPPET_MAX_LEN // 2
        start = max(0, min(col - half, len(text) - SNIPPET_MAX_LEN))
        end = start + SNIPPET_MAX_LEN
        left = "…" if start > 0 else ""
        right = "…" if end < len(text) else ""
        budget = SNIPPET_MAX_LEN - len(left) - len(right)
        return (left + text[start : start + budget].strip() + right).strip()

    def _position(self, line: int, col: int) -> Dict[str, Any]:
        return {"line": line, "col": col, "snippet": self._snippet(line, col)}

    def _add_issue(
        self,
        tag: str,
        message: str,
        unmatched_open: Optional[Dict[str, Any]],
        mismatched_close: Optional[Dict[str, Any]],
        severity: str = "error",
    ) -> None:
        self.issues.append(
            {
                "rule": RULE_NAME,
                "severity": severity,
                "message": message,
                "details": {
                    "tag": tag,
                    "opened": self.opened[tag],
                    "closed": self.closed[tag],
                    "unmatched_open": unmatched_open,
                    "mismatched_close": mismatched_close,
                },
            }
        )

    def _find_open(self, name: str) -> Optional[int]:
        for candidate in range(len(self.stack) - 1, -1, -1):
            if self.stack[candidate][0] == name:
                return candidate
        return None

    # -- hooks do HTMLParser ------------------------------------------------
    def handle_starttag(self, tag, attrs):
        name = tag.lower()
        if name in VOID_TAGS:
            return
        line, col = self.getpos()
        self.opened[name] += 1
        self.stack.append((name, line, col, self._offset(line, col)))

    def handle_startendtag(self, tag, attrs):
        # <div /> fecha a si mesmo: conta como aberta e fechada, nunca entra na pilha.
        name = tag.lower()
        if name in VOID_TAGS:
            return
        self.opened[name] += 1
        self.closed[name] += 1

    def handle_endtag(self, tag):
        name = tag.lower()
        if name in VOID_TAGS:
            return
        line, col = self.getpos()
        self.closed[name] += 1
        close_pos = self._position(line, col)

        index = self._find_open(name)
        if index is None:
            self._add_issue(
                name,
                f"Tag de fechamento </{name}> sem abertura correspondente na linha {line}.",
                None,
                close_pos,
            )
            return

        dangling = self.stack[index + 1 :]
        if dangling:
            names = ", ".join(f"<{entry[0]}>" for entry in dangling)
            entry_name, entry_line, entry_col, _entry_offset = dangling[0]
            self._add_issue(
                entry_name,
                f"Tags não fechadas antes de </{name}> na linha {line}: {names}.",
                self._position(entry_line, entry_col),
                close_pos,
            )

        # Fecha a tag correspondente e descarta (implicitamente) o que ficou acima.
        self.stack = self.stack[:index]

    def finalize(self) -> None:
        while self.stack:
            name, line, col, _offset = self.stack.pop()
            self._add_issue(
                name,
                f"Tag <{name}> aberta na linha {line} não foi fechada até o fim do documento.",
                self._position(line, col),
                None,
            )


def check_structure(html: str) -> Dict[str, Any]:
    """Analisa o balanceamento estrutural do HTML e devolve ``{"balanced", "issues"}``.

    ``balanced`` é ``True`` apenas quando nenhum problema foi encontrado. Cada issue tem
    ``rule="structural_integrity"``, ``severity`` (``"error"``/``"warn"``) e ``details``
    com ``tag``, ``opened``, ``closed``, ``unmatched_open`` e ``mismatched_close``
    (posições ``{"line", "col", "snippet"}`` ou ``None``).
    """
    source = html or ""
    parser = _StructuralParser(source)
    try:
        parser.feed(source)
        parser.close()
    except Exception as exc:  # HTMLParser é tolerante, mas nunca deixamos vazar
        parser.issues.append(
            {
                "rule": RULE_NAME,
                "severity": "error",
                "message": f"Falha ao analisar o HTML: {exc}",
                "details": {
                    "tag": "",
                    "opened": 0,
                    "closed": 0,
                    "unmatched_open": None,
                    "mismatched_close": None,
                },
            }
        )
        return {"balanced": False, "issues": parser.issues}

    parser.finalize()
    return {"balanced": not parser.issues, "issues": parser.issues}
