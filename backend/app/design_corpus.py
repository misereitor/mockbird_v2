"""Importação e exportação do corpus `design/` do Mockbird v1.

O repositório antigo gerava, dentro do projeto do cliente, uma pasta `design/`
com um `tokens.json` e uma subpasta por canvas:

    design/
      tokens.json
      login/
        canvas.json
        01-login.html
        02-cadastro.html
      checkout/
        canvas.json
        01-carrinho.html

Cada `canvas.json` descreve as telas daquela pasta::

    {"title": "Login", "screens": [
        {"id": "login", "name": "Login", "file": "01-login.html",
         "device": "mobile", "width": 390, "height": 844}
    ]}

Este módulo converte esse formato para o modelo do app (Canvas + Screen +
DesignTokens) e faz o caminho inverso para o export. As funções aqui são puras
(não tocam no banco) para poderem ser testadas sem infraestrutura.
"""

from __future__ import annotations

import io
import json
import posixpath
import re
import unicodedata
import zipfile
from typing import Any, Dict, Iterable, List, Optional, Tuple

MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_ENTRIES = 5000
MAX_SCREENS = 300

_CSS_LINK_RE = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_REL_RE = re.compile(r"""rel\s*=\s*["']?([^"'\s>]+)""", re.IGNORECASE)
_SCRIPT_SRC_RE = re.compile(
    r"""<script\b[^>]*\bsrc\s*=\s*["']([^"']+)["'][^>]*>\s*</script>""",
    re.IGNORECASE,
)


IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif")


class DesignCorpusError(ValueError):
    """Arquivo de corpus inválido ou fora dos limites aceitos."""


# --------------------------------------------------------------------- utils


def _slugify(value: str) -> str:
    clean = (
        unicodedata.normalize("NFKD", value or "")
        .encode("ASCII", "ignore")
        .decode("ASCII")
    )
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", clean).strip("-").lower()
    return slug or "tela"


def _device_type(raw: Optional[str], width: int) -> str:
    value = (raw or "").strip().lower()
    if value in {"mobile", "tablet", "desktop", "custom"}:
        return value
    if value in {"phone", "smartphone"}:
        return "mobile"
    if value in {"laptop", "screen", "web"}:
        return "desktop"
    if width <= 480:
        return "mobile"
    if width <= 1024:
        return "tablet"
    return "desktop"


_IGNORED_PARTS = {"snapshots", ".visual", "node_modules", ".git", ".cache"}


def _is_ignored_path(path: str) -> bool:
    """Ignora snapshots/backups: eles duplicam canvases já importados."""
    for part in path.split("/"):
        lowered = part.lower()
        if lowered in _IGNORED_PARTS or "backup" in lowered:
            return True
        if lowered.endswith((".new", ".bak", ".orig")):
            return True
    return False


def _is_external(href: str) -> bool:
    lowered = href.strip().lower()
    return (
        not lowered
        or lowered.startswith(("http://", "https://", "//", "data:", "mailto:"))
    )


# ------------------------------------------------------------------- archive


def read_archive(blob: bytes) -> Dict[str, bytes]:
    """Lê o ZIP para um mapa caminho-normalizado -> bytes, com limites."""
    if len(blob) > MAX_ARCHIVE_BYTES:
        raise DesignCorpusError(
            f"Arquivo maior que o limite de {MAX_ARCHIVE_BYTES // (1024 * 1024)} MB."
        )
    if not zipfile.is_zipfile(io.BytesIO(blob)):
        raise DesignCorpusError("Envie um arquivo .zip com a pasta design/ do projeto antigo.")

    files: Dict[str, bytes] = {}
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ENTRIES:
                raise DesignCorpusError("ZIP com arquivos demais.")
            for info in infos:
                if info.is_dir():
                    continue
                name = info.filename.replace("\\", "/")
                parts = [p for p in name.split("/") if p not in ("", ".")]
                if not parts or name.startswith("/") or ".." in parts:
                    continue
                if parts[0] == "__MACOSX" or parts[-1] in {".DS_Store", "Thumbs.db"}:
                    continue
                normalized = "/".join(parts)
                total += info.file_size
                if total > MAX_UNCOMPRESSED_BYTES:
                    raise DesignCorpusError("Conteúdo descompactado acima do limite.")
                files[normalized] = archive.read(info)
    except zipfile.BadZipFile as exc:
        raise DesignCorpusError("ZIP corrompido ou ilegível.") from exc
    return files


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


# -------------------------------------------------------------------- tokens


def flatten_tokens(node: Any, prefix: str = "") -> Dict[str, Any]:
    """Achata tokens DTCG (`{"color": {"bg": {"$value": "#fff"}}}`)."""
    flat: Dict[str, Any] = {}
    if not isinstance(node, dict):
        if prefix:
            flat[prefix] = node
        return flat
    if "$value" in node and not isinstance(node["$value"], dict):
        flat[prefix] = node["$value"]
        return flat
    for key, value in node.items():
        if key.startswith("$"):
            continue
        child = f"{prefix}-{key}" if prefix else key
        flat.update(flatten_tokens(value, child))
    return flat


def nest_tokens(flat: Dict[str, Any]) -> Dict[str, Any]:
    """Faz o caminho inverso: `color-primary` -> `color.primary.$value`."""
    nested: Dict[str, Any] = {}
    for name, value in (flat or {}).items():
        parts = [p for p in str(name).split("-") if p]
        if not parts:
            continue
        cursor = nested
        for part in parts[:-1]:
            nxt = cursor.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                cursor[part] = nxt
            cursor = nxt
        cursor[parts[-1]] = {"$value": value}
        if parts and parts[0] == "color":
            nested.setdefault("color", {})["$type"] = "color"
    return nested


def extract_tokens(files: Dict[str, bytes]) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Encontra o tokens.json do corpus e devolve light/dark/shared achatados."""
    candidates = sorted(
        (path for path in files if posixpath.basename(path) == "tokens.json"),
        key=lambda path: (path.count("/"), path),
    )
    for path in candidates:
        try:
            raw = json.loads(_decode(files[path]))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(raw, dict):
            continue
        if not {"light", "dark", "shared"} & set(raw.keys()):
            continue
        return (
            flatten_tokens(raw.get("light") or {}),
            flatten_tokens(raw.get("dark") or {}),
            flatten_tokens(raw.get("shared") or raw.get("$extensions") or {}),
        )
    return {}, {}, {}


# ---------------------------------------------------------------------- html


def _resolve_asset(href: str, html_path: str, files: Dict[str, bytes]) -> Optional[str]:
    if _is_external(href):
        return None
    target = posixpath.normpath(
        posixpath.join(posixpath.dirname(html_path), href.split("?")[0].split("#")[0])
    )
    if target in files:
        return target
    # Alguns corpora referenciam a raiz do design/ com ../ a partir de subpastas.
    fallback = posixpath.normpath(href.split("?")[0].split("#")[0]).lstrip("./")
    if fallback in files:
        return fallback
    if f"design/{fallback}" in files:
        return f"design/{fallback}"
    return None


def _extract_actions_map(files: Dict[str, bytes]) -> Dict[str, str]:
    """Extrai todos os módulos de ação `actions/<id>.js` do ZIP."""
    actions: Dict[str, str] = {}
    for path, raw in files.items():
        if ("/actions/" in path or path.startswith("actions/")) and path.lower().endswith(".js"):
            stem = posixpath.splitext(posixpath.basename(path))[0]
            actions[stem] = _decode(raw)
    return actions


def _find_overlay_refs(text: str, is_html: bool = True, self_basename: str = "") -> set[str]:
    """Identifica telas referenciadas como modal/overlay (data-overlay, Mock.overlay ou <a href> local)."""
    refs: set[str] = set()
    for m in re.finditer(r"""data-overlay\s*=\s*["']([^"']+)["']""", text, re.IGNORECASE):
        cleaned = m.group(1).split("?")[0].split("#")[0].strip()
        if cleaned:
            refs.add(cleaned)
    for m in re.finditer(r"""Mock\.overlay\(\s*["']([^"']+)["']""", text):
        cleaned = m.group(1).split("?")[0].split("#")[0].strip()
        if cleaned:
            refs.add(cleaned)
    if is_html:
        for m in re.finditer(r"""<a\b[^>]*\bhref\s*=\s*["']([^"']+)["'][^>]*>""", text, re.IGNORECASE):
            tag = m.group(0)
            href = m.group(1).split("?")[0].split("#")[0].strip()
            if (
                href.lower().endswith((".html", ".htm"))
                and "/" not in href
                and "\\" not in href
                and href != self_basename
            ):
                if not any(
                    attr in tag.lower()
                    for attr in (
                        "data-go",
                        "data-overlay",
                        "data-toast",
                        "data-close",
                        "data-action",
                        "onclick",
                        'aria-current="page"',
                        "aria-current='page'",
                    )
                ):
                    refs.add(href)
    return refs


def _patch_mock_js(content: str) -> str:
    """Adapta o runtime `mock.js` do Mockbird v1 para rodar 100% dentro do iframe `srcDoc` do v2."""
    code = content.replace("\r\n", "\n")

    storage_shim = """  const __mbMemStore = (() => {
    try {
      if (window.name && window.name.indexOf('__MB_STATE__:') === 0) {
        return JSON.parse(window.name.slice(13)) || {};
      }
    } catch {}
    return {};
  })();
  function __mbSaveStore() {
    try { window.name = '__MB_STATE__:' + JSON.stringify(__mbMemStore); } catch {}
  }
  const __mbStorage = {
    getItem(k) {
      try { return sessionStorage.getItem(k); } catch {
        return Object.prototype.hasOwnProperty.call(__mbMemStore, k) ? __mbMemStore[k] : null;
      }
    },
    setItem(k, v) {
      try { sessionStorage.setItem(k, v); } catch {
        __mbMemStore[k] = String(v);
        __mbSaveStore();
      }
    },
    removeItem(k) {
      try { sessionStorage.removeItem(k); } catch {
        delete __mbMemStore[k];
        __mbSaveStore();
      }
    },
    get length() {
      try { return sessionStorage.length; } catch { return Object.keys(__mbMemStore).length; }
    },
    key(i) {
      try { return sessionStorage.key(i); } catch { return Object.keys(__mbMemStore)[i] || null; }
    }
  };
"""
    if "'use strict'" in code:
        code = code.replace("'use strict'", "'use strict'\n" + storage_shim, 1)
        code = code.replace("sessionStorage.", "__mbStorage.")

    # Corrige pageParts() para não ler "srcdoc" do location.pathname
    code = code.replace(
        "const parts = location.pathname.split('/').filter(Boolean)",
        "const parts = (window.__MOCKBIRD_V1_PATHNAME__ || location.pathname).split('/').filter(Boolean)",
    )

    # Corrige injectActionModule(id) para carregar módulos pré-empacotados em window.__MOCKBIRD_V1_ACTIONS__
    old_inject = """  function injectActionModule(id) {
    return new Promise((resolve) => {
      const script = document.createElement('script')"""
    new_inject = """  function injectActionModule(id) {
    if (window.__MOCKBIRD_V1_ACTIONS__ && Object.prototype.hasOwnProperty.call(window.__MOCKBIRD_V1_ACTIONS__, id)) {
      return new Promise((resolve) => {
        const run = () => {
          try {
            const srcCode = window.__MOCKBIRD_V1_ACTIONS__[id];
            const s = document.createElement('script');
            s.setAttribute('data-mb-injected-action', id);
            s.textContent = '(function(){\\n' + srcCode + '\\n})();';
            (document.head || document.documentElement).appendChild(s);
            resolve(true);
          } catch (err) {
            console.error('mock: erro ao executar action module ' + id, err);
            resolve(false);
          }
        };
        if (document.readyState === 'loading') {
          document.addEventListener('DOMContentLoaded', run, { once: true });
        } else {
          Promise.resolve().then(run);
        }
      });
    }
    return new Promise((resolve) => {
      const script = document.createElement('script')"""
    if old_inject in code:
        code = code.replace(old_inject, new_inject, 1)

    # Corrige Mock.go(file) para navegar via postMessage no Mockbird v2 e registrar navegação para o MCP
    old_go = """    go(file) {
      saveScroll()"""
    new_go = """    go(file) {
      saveScroll()
      window.__mockbird_last_navigation = String(file || '')
      window.__mockbird_navigated = true
      if (window.parent && window.parent !== window) {
        window.parent.postMessage({ type: 'MOCKBIRD_NAVIGATE', target: String(file || ''), external: false }, '*')
        return
      }
      if (location.protocol === 'about:' || String(location.href).indexOf('about:') === 0) {
        return
      }"""
    if old_go in code:
        code = code.replace(old_go, new_go, 1)

    # Corrige Mock.overlay(url, opts) para resolver HTML de telas pré-empacotadas em window.__MOCKBIRD_V1_SCREENS__
    old_overlay_fetch = """      let html
      try {
        const response = await fetch(url, { cache: 'no-store' })
        if (!response.ok) throw new Error('HTTP ' + response.status)
        html = await response.text()
      } catch {
        window.Mock.toast(mockText().cannotOpen(url))
        return null
      }"""
    new_overlay_fetch = """      let html
      const __cleanUrl = String(url).split(/[?#]/)[0].replace(/^\\.\\//, '')
      const __baseUrl = __cleanUrl.split(/[\\\\/]/).pop()
      const __v1Screens = window.__MOCKBIRD_V1_SCREENS__ || {}
      if (__v1Screens[url] || __v1Screens[__cleanUrl] || __v1Screens[__baseUrl]) {
        html = __v1Screens[url] || __v1Screens[__cleanUrl] || __v1Screens[__baseUrl]
      } else {
        const __localId = __cleanUrl.replace(/^#/, '')
        const __localEl = __localId ? (document.getElementById(__localId) || document.querySelector('[data-mb-id="' + __localId + '"]')) : null
        if (__localEl) {
          __localEl.hidden = false
          __localEl.style.display = (__localEl.tagName === 'SECTION' || __localEl.tagName === 'DIV') ? 'flex' : ''
          __localEl.classList.remove('hidden')
          return __localEl
        }
        try {
          const response = await fetch(url, { cache: 'no-store' })
          if (!response.ok) throw new Error('HTTP ' + response.status)
          html = await response.text()
        } catch {
          window.Mock.toast(mockText().cannotOpen(url))
          return null
        }
      }"""
    if old_overlay_fetch in code:
        code = code.replace(old_overlay_fetch, new_overlay_fetch, 1)

    # Adiciona suporte a Mock.presence e toggles de presença/tema da sidebar v1
    presence_And_Theme_Addon = """
;(function () {
  if (window.Mock && !window.Mock.presence) {
    window.Mock.presence = {
      toggle() {
        const btns = document.querySelectorAll('[data-presence-toggle]');
        let nextOnline = false;
        btns.forEach((btn, idx) => {
          const isOnline = btn.getAttribute('aria-pressed') !== 'false';
          if (idx === 0) nextOnline = !isOnline;
          btn.setAttribute('aria-pressed', nextOnline ? 'true' : 'false');
          const txt = btn.querySelector('.sb-avail-text');
          if (txt) txt.textContent = nextOnline ? 'Disponível' : 'Ausente';
          const dot = btn.querySelector('.sb-avail-dot');
          if (dot) {
            if (nextOnline) dot.removeAttribute('data-tone');
            else dot.setAttribute('data-tone', 'away');
          }
        });
        document.querySelectorAll('.sb-avatar-dot').forEach((dot) => {
          if (nextOnline) dot.removeAttribute('data-tone');
          else dot.setAttribute('data-tone', 'away');
        });
        if (window.Mock && typeof window.Mock.toast === 'function') {
          window.Mock.toast(nextOnline ? 'Status alterado para Disponível' : 'Status alterado para Ausente');
        }
      }
    };
  }
  document.addEventListener('click', (event) => {
    const target = event.target && event.target.closest ? event.target : null;
    if (!target) return;
    const presBtn = target.closest('[data-presence-toggle]');
    if (presBtn && !presBtn.hasAttribute('data-action') && window.Mock && window.Mock.presence) {
      event.preventDefault();
      window.Mock.presence.toggle();
      return;
    }
    const themeBtn = target.closest('[data-theme-toggle]');
    if (themeBtn && !themeBtn.hasAttribute('data-action')) {
      event.preventDefault();
      const htmlEl = document.documentElement;
      const cur = htmlEl.getAttribute('data-theme') || (htmlEl.classList.contains('dark') ? 'dark' : 'light');
      const next = cur === 'dark' ? 'light' : 'dark';
      htmlEl.setAttribute('data-theme', next);
      htmlEl.classList.toggle('dark', next === 'dark');
      if (document.body) {
        document.body.setAttribute('data-theme', next);
        document.body.classList.toggle('dark', next === 'dark');
      }
      if (window.Mock && typeof window.Mock.toast === 'function') {
        window.Mock.toast(next === 'dark' ? 'Tema escuro ativado' : 'Tema claro ativado');
      }
    }
  });
})();
"""
    return code + "\n" + presence_And_Theme_Addon


def inline_assets(
    html: str,
    html_path: str,
    files: Dict[str, bytes],
    actions_map: Optional[Dict[str, str]] = None,
    screen_id: Optional[str] = None,
) -> str:
    """Inlina CSS/JS locais, módulos `actions/<id>.js` e telas de overlay referenciadas pela tela."""
    if actions_map is None:
        actions_map = _extract_actions_map(files)

    rel_v1_path = re.sub(r"^design/", "", html_path.replace("\\", "/"))
    v1_basename = posixpath.basename(rel_v1_path)
    v1_stem = posixpath.splitext(v1_basename)[0]
    v1_id = screen_id or re.sub(r"^\d+[\-_]", "", v1_stem)

    # Descobre transitivamente todos os módulos de ação e telas de overlay que esta tela pode abrir
    needed_actions: set[str] = set()
    if v1_stem in actions_map:
        needed_actions.add(v1_stem)
    for m in re.finditer(r"""data-action\s*=\s*["']([a-zA-Z0-9_-]+)\.""", html):
        if m.group(1) in actions_map:
            needed_actions.add(m.group(1))

    overlays_bundle: Dict[str, str] = {}
    queue: List[Tuple[str, str, bool]] = [(html_path, html, True)]
    for act_name in list(needed_actions):
        queue.append((html_path, actions_map[act_name], False))
    visited_overlay_paths: set[str] = set()

    while queue:
        cur_path, cur_text, is_h = queue.pop(0)
        cur_base = posixpath.basename(cur_path)
        for ref in _find_overlay_refs(cur_text, is_h, cur_base):
            target = _resolve_asset(ref, cur_path, files)
            if not target or target == html_path:
                continue
            ov_raw = _decode(files[target])
            ov_clean = _SCRIPT_SRC_RE.sub("", ov_raw)
            ov_clean = re.sub(r"<script\b[^>]*>.*?</script>", "", ov_clean, flags=re.S | re.I)
            ov_clean = _CSS_LINK_RE.sub("", ov_clean)
            overlays_bundle[ref] = ov_clean
            overlays_bundle[posixpath.basename(target)] = ov_clean
            ov_rel = re.sub(r"^design/", "", target.replace("\\", "/"))
            overlays_bundle[f"../{ov_rel}"] = ov_clean

            ov_stem = posixpath.splitext(posixpath.basename(target))[0]
            if ov_stem in actions_map and ov_stem not in needed_actions:
                needed_actions.add(ov_stem)
                queue.append((target, actions_map[ov_stem], False))
            for m in re.finditer(r"""data-action\s*=\s*["']([a-zA-Z0-9_-]+)\.""", ov_clean):
                if m.group(1) in actions_map and m.group(1) not in needed_actions:
                    needed_actions.add(m.group(1))
                    queue.append((target, actions_map[m.group(1)], False))
            if target not in visited_overlay_paths:
                visited_overlay_paths.add(target)
                queue.append((target, ov_clean, True))

    actions_bundle = {k: actions_map[k] for k in sorted(needed_actions) if k in actions_map}

    def replace_link(match: re.Match[str]) -> str:
        tag = match.group(0)
        rel = _REL_RE.search(tag)
        if not rel or "stylesheet" not in rel.group(1).lower():
            return tag
        href = _HREF_RE.search(tag)
        if not href:
            return tag
        target = _resolve_asset(href.group(1), html_path, files)
        if not target:
            return tag
        return f"<style>\n{_decode(files[target])}\n</style>"

    def replace_script(match: re.Match[str]) -> str:
        src_href = match.group(1)
        target = _resolve_asset(src_href, html_path, files)
        if not target:
            return match.group(0)
        raw_js = _decode(files[target])
        if posixpath.basename(target).lower() == "mock.js":
            raw_js = _patch_mock_js(raw_js)
        content = raw_js.replace("</script", "<\\/script")
        return f"<script>\n{content}\n</script>"

    html = _CSS_LINK_RE.sub(replace_link, html)
    html = _SCRIPT_SRC_RE.sub(replace_script, html)

    # Ajusta referências a location.pathname/location.href em scripts inline do corpus v1 (ex: sidebar e login)
    html = html.replace(
        "var aqui = location.pathname.split('/').slice(0, -1).join('/');",
        "var aqui = (window.__MOCKBIRD_V1_PATHNAME__ || location.pathname).split('/').slice(0, -1).join('/');",
    )
    html = html.replace(
        "new URL(href, location.href)",
        "new URL(href, window.__MOCKBIRD_V1_HREF__ || location.href)",
    )
    html = html.replace(
        "window.location.href = '../atendimento/01-atendimento.html';",
        "if (window.Mock && Mock.go) Mock.go('../atendimento/01-base.html');",
    )
    html = html.replace(
        "else location.href = destino;",
        "else if (window.Mock && Mock.go) Mock.go(destino);",
    )
    html = html.replace(
        "else location.href = '01-login.html';",
        "else if (window.Mock && Mock.go) Mock.go('01-login.html');",
    )

    # Injeta metadados da tela v1 e bundle de ações/overlays antes dos scripts executarem.
    # Escapa '<' e '>' como \u003c e \u003e no JSON para que tags como </head>, </script>, </body>
    # dentro das strings nunca conflitem com o parser HTML nem com o buildCanvasDoc.
    v1_pathname = f"/design/{rel_v1_path}"
    v1_href = f"https://mockbird.local/design/{rel_v1_path}"
    screens_json = (
        json.dumps(overlays_bundle, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    actions_json = (
        json.dumps(actions_bundle, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    bundle_payload = (
        f'<meta name="mockbird-v1-file" content="{rel_v1_path}" data-v1-id="{v1_id}">\n'
        "<script id=\"mockbird-v1-bundle\">\n"
        f"window.__MOCKBIRD_V1_FILE__ = {json.dumps(rel_v1_path)};\n"
        f"window.__MOCKBIRD_V1_PATHNAME__ = {json.dumps(v1_pathname)};\n"
        f"window.__MOCKBIRD_V1_HREF__ = {json.dumps(v1_href)};\n"
        f"window.__MOCKBIRD_V1_SCREENS__ = {screens_json};\n"
        f"window.__MOCKBIRD_V1_ACTIONS__ = {actions_json};\n"
        "</script>\n"
    )
    if re.search(r"<head\b[^>]*>", html, re.IGNORECASE):
        html = re.sub(
            r"(<head\b[^>]*>)",
            lambda m: m.group(1) + "\n" + bundle_payload,
            html,
            count=1,
            flags=re.IGNORECASE,
        )
    else:
        html = bundle_payload + html

    return html


# --------------------------------------------------------------------- parse


def parse_design_corpus(blob: bytes) -> Dict[str, Any]:
    """Converte o ZIP do corpus v1 em canvases/telas prontos para persistir."""
    files = read_archive(blob)
    actions_map = _extract_actions_map(files)
    canvas_files = sorted(
        path
        for path in files
        if posixpath.basename(path) == "canvas.json" and not _is_ignored_path(path)
    )
    light, dark, shared = extract_tokens(files)
    canvases: List[Dict[str, Any]] = []
    warnings: List[str] = []
    screen_count = 0

    if not canvas_files:
        # Fallback inteligente: auto-detecta arquivos .html no ZIP quando canvas.json não está presente
        html_files = sorted(
            path
            for path in files
            if path.lower().endswith(".html")
            and not _is_ignored_path(path)
            and posixpath.basename(path).lower() not in {"viewer.html", "docs.html"}
            and "/components/" not in path
        )
        if not html_files:
            raise DesignCorpusError(
                "Nenhum arquivo .html ou canvas.json encontrado no arquivo ZIP."
            )

        folders_map: Dict[str, List[str]] = {}
        for hpath in html_files:
            folder = posixpath.dirname(hpath)
            c_name = posixpath.basename(folder) if folder else "Principal"
            if c_name.lower() in {"design", "out", "out4", "screens", "html", "dist", "."}:
                c_name = "Principal"
            folders_map.setdefault(c_name, []).append(hpath)

        for c_name, hpaths in folders_map.items():
            screens = []
            for hpath in hpaths:
                stem = posixpath.splitext(posixpath.basename(hpath))[0]
                clean_name = re.sub(r"^\d+[\-_]", "", stem).replace("_", " ").replace("-", " ").strip().title()
                if not clean_name:
                    clean_name = stem
                is_mob = "mobile" in stem.lower()
                w, h = (375, 812) if is_mob else (1440, 900)
                html_raw = _decode(files[hpath])
                html_inlined = inline_assets(html_raw, hpath, files, actions_map=actions_map)
                screens.append({
                    "name": clean_name,
                    "html_content": html_inlined,
                    "width": w,
                    "height": h,
                    "device_type": "mobile" if is_mob else "desktop",
                    "screen_kind": "page",
                    "group": None,
                })
                screen_count += 1
            if screens:
                canvases.append({"name": c_name, "screens": screens})
    else:
        for canvas_path in canvas_files:
            try:
                raw = json.loads(_decode(files[canvas_path]))
            except (json.JSONDecodeError, UnicodeDecodeError):
                warnings.append(f"{canvas_path}: JSON inválido, canvas ignorado.")
                continue
            if not isinstance(raw, dict):
                continue

            folder = posixpath.dirname(canvas_path)
            name = str(raw.get("title") or raw.get("name") or posixpath.basename(folder) or "Canvas")
            screens: List[Dict[str, Any]] = []
            for item in raw.get("screens") or []:
                if not isinstance(item, dict):
                    continue
                file_ref = str(item.get("file") or "")
                if not file_ref:
                    warnings.append(f"{canvas_path}: tela sem arquivo, ignorada.")
                    continue
                html_path = posixpath.normpath(posixpath.join(folder, file_ref))
                if html_path not in files:
                    warnings.append(f"{html_path}: arquivo da tela não está no ZIP.")
                    continue
                if screen_count >= MAX_SCREENS:
                    warnings.append("Limite de telas por importação atingido; restante ignorado.")
                    break
                try:
                    width = int(item.get("width") or 1440)
                    height = int(item.get("height") or 900)
                except (TypeError, ValueError):
                    width, height = 1440, 900
                html = inline_assets(
                    _decode(files[html_path]),
                    html_path,
                    files,
                    actions_map=actions_map,
                    screen_id=str(item.get("id") or ""),
                )
                screens.append(
                    {
                        "name": str(item.get("name") or item.get("id") or posixpath.basename(html_path)),
                        "html_content": html,
                        "width": width,
                        "height": height,
                        "device_type": _device_type(item.get("device"), width),
                        "screen_kind": "modal_overlay" if "modal" in str(item.get("id", "")).lower() else "page",
                        "group": item.get("group"),
                    }
                )
                screen_count += 1

            if screens:
                canvases.append({"name": name, "screens": screens})
            else:
                warnings.append(f"{canvas_path}: nenhuma tela válida.")

    if not canvases:
        raise DesignCorpusError("O corpus não tem nenhuma tela importável.")

    assets_map: Dict[str, bytes] = {}
    for file_path, file_data in files.items():
        lowered = file_path.lower()
        if any(lowered.endswith(ext) for ext in IMAGE_EXTENSIONS) and not _is_ignored_path(file_path):
            assets_map[file_path] = file_data

    return {
        "tokens": {"light": light, "dark": dark, "shared": shared},
        "canvases": canvases,
        "assets": assets_map,
        "warnings": warnings,
        "screen_count": screen_count,
    }


# -------------------------------------------------------------------- export


def _ensure_document(screen: Dict[str, Any], tokens_css: str) -> str:
    html = (screen.get("html_content") or "").strip()
    if "<html" in html.lower() or "<!doctype" in html.lower():
        return html
    css = (screen.get("css_content") or "").strip()
    js = (screen.get("js_content") or "").strip()
    title = re.sub(r"[<>&]", "", str(screen.get("name") or "Tela"))
    return (
        "<!doctype html>\n"
        '<html lang="pt-BR" data-theme="light">\n<head>\n'
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"  <title>{title}</title>\n"
        f"  <style>:root {{\n{tokens_css}\n}}</style>\n"
        f"  <style>\n{css}\n</style>\n"
        "</head>\n<body>\n"
        f"{html}\n"
        + (f"<script>\n{js}\n</script>\n" if js else "")
        + "</body>\n</html>\n"
    )


def build_design_corpus(
    project_name: str,
    tokens: Dict[str, Dict[str, Any]],
    canvases: Iterable[Dict[str, Any]],
) -> bytes:
    """Gera o ZIP no layout `design/` do v1 a partir do estado atual do app."""
    light = nest_tokens(tokens.get("light") or {})
    dark = nest_tokens(tokens.get("dark") or {})
    tokens_css = "\n".join(
        f"  --{key.replace('_', '-')}: {value};"
        for key, value in (tokens.get("light") or {}).items()
    )

    buffer = io.BytesIO()
    used_dirs: set[str] = set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "design/tokens.json",
            json.dumps({"light": light, "dark": dark}, indent=2) + "\n",
        )
        for canvas_index, canvas in enumerate(canvases):
            canvas_name = str(canvas.get("name") or f"Canvas {canvas_index + 1}")
            base = _slugify(canvas_name)
            folder = base
            suffix = 2
            while folder in used_dirs:
                folder = f"{base}-{suffix}"
                suffix += 1
            used_dirs.add(folder)

            entries: List[Dict[str, Any]] = []
            for screen_index, screen in enumerate(canvas.get("screens") or []):
                screen_name = str(screen.get("name") or f"Tela {screen_index + 1}")
                filename = f"{screen_index + 1:02d}-{_slugify(screen_name)}.html"
                entries.append(
                    {
                        "id": _slugify(screen_name),
                        "name": screen_name,
                        "file": filename,
                        "device": screen.get("device_type") or "desktop",
                        "width": screen.get("width") or 1440,
                        "height": screen.get("height") or 900,
                    }
                )
                archive.writestr(
                    f"design/{folder}/{filename}",
                    _ensure_document(screen, tokens_css),
                )

            archive.writestr(
                f"design/{folder}/canvas.json",
                json.dumps({"title": canvas_name, "screens": entries}, indent=2) + "\n",
            )
        archive.writestr(
            "design/README.md",
            f"# {project_name}\n\nCorpus exportado do Mockbird v2 "
            "(tokens.json + uma pasta por canvas com canvas.json e telas .html).\n",
        )
    return buffer.getvalue()
