"""Motor de Renderização Headless e Simulação de Interações para Agentes MCP.

Permite que agentes externos (Claude Code, Cursor, Windsurf) renderizem screenshots
de alta fidelidade, executem sequências de ações interativas no Mockbird, diagnostiquem
erros de scripts/listeners e validem a integridade das telas contra regras de design.
"""

import asyncio
import base64
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from playwright.async_api import async_playwright, Page, Route

from app.config import settings
from app.html_structure import check_structure
from app.js_scope_lint import lint_js_scope

VIEWPORT_CONFIGS = {
    "desktop": {"width": 1440, "height": 900},
    "tablet": {"width": 768, "height": 1024},
    "mobile": {"width": 375, "height": 812},
}

PLACEHOLDER_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="120" viewBox="0 0 120 120">'
    b'<rect width="120" height="120" fill="#f1f5f9" rx="8"/>'
    b'<path d="M40 75l12-16 10 12 14-18 16 22H28z" fill="#94a3b8"/>'
    b'<circle cx="46" cy="44" r="6" fill="#94a3b8"/>'
    b'</svg>'
)


def _resolve_local_asset_bytes(url: str) -> Optional[tuple[bytes, str]]:
    """Tenta localizar um asset local em disco pelo caminho ou ID da URL."""
    try:
        root = Path(settings.ASSETS_DIR)
        if not root.exists():
            return None

        # Procura arquivos correspondentes ao sufixo da URL
        parts = url.rstrip("/").split("/")
        candidate_name = parts[-1]
        for p in root.rglob(candidate_name):
            if p.is_file():
                ext = p.suffix.lower()
                ctype = "image/png"
                if ext in [".jpg", ".jpeg"]:
                    ctype = "image/jpeg"
                elif ext == ".svg":
                    ctype = "image/svg+xml"
                elif ext == ".webp":
                    ctype = "image/webp"
                elif ext == ".gif":
                    ctype = "image/gif"
                return p.read_bytes(), ctype
    except Exception:
        pass
    return None


async def _setup_page_network_and_diagnostics(
    page: Page,
    console_logs: List[Dict[str, Any]],
    page_errors: List[str],
) -> None:
    """Configura interceptação resiliente de rotas (evitando timeouts de 30s) e monitoramento de logs."""
    page.set_default_timeout(10000)
    page.set_default_navigation_timeout(10000)

    page.on("console", lambda msg: console_logs.append({"type": msg.type, "text": msg.text}))
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))

    async def route_handler(route: Route) -> None:
        url = route.request.url
        # Intercepta assets do Mockbird (/api/assets/...)
        if "/api/assets/" in url or url.startswith("/api/assets/"):
            found = _resolve_local_asset_bytes(url)
            if found:
                data, ctype = found
                await route.fulfill(status=200, body=data, content_type=ctype)
                return
            # Se não encontrado localmente, responde placeholder SVG rápido para não dar timeout
            await route.fulfill(status=200, body=PLACEHOLDER_SVG, content_type="image/svg+xml")
            return

        # URLs data: ou Tailwind CDN ou fontes
        if url.startswith("data:"):
            await route.continue_()
            return

        if any(h in url for h in ["cdn.tailwindcss.com", "fonts.googleapis.com", "fonts.gstatic.com"]):
            try:
                await route.continue_()
            except Exception:
                await route.fulfill(status=200, body=b"", content_type="text/javascript")
            return

        # Para imagens ou mídias externas desconhecidas que possam travar sem rede externa
        if route.request.resource_type in ["image", "media", "font"]:
            try:
                await route.continue_()
            except Exception:
                await route.fulfill(status=200, body=PLACEHOLDER_SVG, content_type="image/svg+xml")
            return

        try:
            await route.continue_()
        except Exception:
            await route.abort()

    await page.route("**/*", route_handler)


def build_full_page_html(
    html_content: str,
    css_content: str = "",
    js_content: str = "",
    tokens: Optional[Dict[str, Any]] = None,
    theme: str = "light",
) -> str:
    """Monta documento HTML autocontido com Tailwind CDN, CSS, tokens e script."""
    tokens = tokens or {}
    light_tokens = tokens.get("light") or {}
    dark_tokens = tokens.get("dark") or {}
    shared_tokens = tokens.get("shared") or {}

    active_tokens = dict(shared_tokens)
    if theme == "dark":
        active_tokens.update(dark_tokens)
    else:
        active_tokens.update(light_tokens)

    # Injeta variáveis CSS de design tokens
    css_rules = " ".join(f"--{k}: {v};" for k, v in active_tokens.items() if v)
    token_style = f":root, [data-theme='{theme}'], html, body {{ {css_rules} }}"

    raw_html = (html_content or "").strip()
    is_full_doc = "<html" in raw_html.lower() or "<!doctype" in raw_html.lower()
    is_v1_corpus = (
        'name="mockbird-v1-file"' in raw_html
        or "name='mockbird-v1-file'" in raw_html
        or "/* mockbird:config-driven:v2 */" in raw_html
    )

    navigation_script = """
    // Suporte a mock navigation e captura de eventos
    window.__mockbird_actions = [];
    document.addEventListener('click', function(e) {
      var target = e.target && e.target.closest ? e.target.closest('[data-mb-nav], [data-go]') : null;
      if (target) {
        var dest = target.getAttribute('data-mb-nav') || target.getAttribute('data-go');
        window.__mockbird_last_navigation = dest;
        window.__mockbird_navigated = true;
      }
      var actionTarget = e.target && e.target.closest ? e.target.closest('[data-action], [data-mb-action], button, a') : null;
      if (actionTarget) {
        window.__mockbird_actions.push({
          type: 'click',
          tag: actionTarget.tagName.toLowerCase(),
          id: actionTarget.id || null,
          action: actionTarget.getAttribute('data-action') || actionTarget.getAttribute('data-mb-action') || null
        });
      }
    }, true);
    """

    tailwind_tag = "" if is_v1_corpus else '<script src="https://cdn.tailwindcss.com"></script>'
    custom_styles = f"""
    {tailwind_tag}
    <style>
      {token_style}
      body {{
        margin: 0;
        padding: 0;
        box-sizing: border-box;
        background-color: var(--color-bg, {('#090d16' if theme == 'dark' else '#ffffff')});
        color: var(--color-text, {('#f8fafc' if theme == 'dark' else '#0f172a')});
        font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      }}
      {css_content or ''}
    </style>
    """

    custom_scripts = f"""
    <script>
      {navigation_script}
      {js_content or ''}
    </script>
    """

    if is_full_doc:
        # Injeta estilos no <head> e scripts antes de </body> preservando a integridade
        doc = raw_html
        if "</head>" in doc:
            doc = doc.replace("</head>", lambda: f"{custom_styles}</head>", 1) if False else doc.replace("</head>", f"{custom_styles}</head>", 1)
        elif "<head>" in doc:
            doc = doc.replace("<head>", f"<head>{custom_styles}", 1)
        elif "<head " in doc:
            doc = re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + custom_styles, doc, count=1, flags=re.IGNORECASE)
        else:
            doc = f"{custom_styles}\n{doc}"

        if "</body>" in doc:
            doc = doc.replace("</body>", f"{custom_scripts}</body>", 1)
        else:
            doc = f"{doc}\n{custom_scripts}"

        # Assegura atributo data-theme e classe sem duplicar data-theme existente
        def _patch_html_tag(m: re.Match[str]) -> str:
            attrs = m.group(1) or ""
            if re.search(r"data-theme\s*=\s*[\"'][^\"']*[\"']", attrs, re.IGNORECASE):
                attrs = re.sub(r"data-theme\s*=\s*[\"'][^\"']*[\"']", f'data-theme="{theme}"', attrs, flags=re.IGNORECASE)
            else:
                attrs = f'{attrs} data-theme="{theme}"'
            if re.search(r"class\s*=\s*[\"'][^\"']*[\"']", attrs, re.IGNORECASE):
                attrs = re.sub(
                    r"class\s*=\s*[\"']([^\"']*)[\"']",
                    lambda cm: f'class="{cm.group(1)} {theme}"',
                    attrs,
                    flags=re.IGNORECASE,
                )
            else:
                attrs = f'{attrs} class="{theme}"'
            return f"<html{attrs}>"

        doc = re.sub(r"<html\b([^>]*)>", _patch_html_tag, doc, count=1, flags=re.IGNORECASE)
        return doc

    # Fragmento HTML: envelopa em documento padrão
    document = f"""<!DOCTYPE html>
<html lang="pt-BR" data-theme="{theme}" class="{theme}">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  {custom_styles}
</head>
<body data-theme="{theme}">
  {raw_html}
  {custom_scripts}
</body>
</html>"""
    return document


async def render_screen_screenshot(
    html_content: str,
    css_content: str = "",
    js_content: str = "",
    tokens: Optional[Dict[str, Any]] = None,
    viewport_name: str = "desktop",
    theme: str = "light",
    custom_width: Optional[int] = None,
    custom_height: Optional[int] = None,
    full_page: bool = False,
) -> Dict[str, Any]:
    """Renderiza a tela em navegador Chromium headless e extrai screenshot PNG em base64 com resiliência de rede."""
    vp = VIEWPORT_CONFIGS.get(viewport_name.lower(), VIEWPORT_CONFIGS["desktop"])
    width = custom_width or vp["width"]
    height = custom_height or vp["height"]

    full_html = build_full_page_html(
        html_content=html_content,
        css_content=css_content,
        js_content=js_content,
        tokens=tokens,
        theme=theme,
    )

    console_logs: List[Dict[str, Any]] = []
    page_errors: List[str] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=2,  # Retina crisp
        )
        page = await context.new_page()
        await _setup_page_network_and_diagnostics(page, console_logs, page_errors)

        try:
            await page.set_content(full_html, wait_until="domcontentloaded", timeout=10000)
        except Exception:
            pass  # Continua mesmo se algum subrecurso demorar

        await page.wait_for_timeout(250)

        screenshot_bytes = await page.screenshot(
            type="png",
            full_page=full_page,
        )
        await browser.close()

    b64_image = base64.b64encode(screenshot_bytes).decode("ascii")

    return {
        "screenshot_bytes": screenshot_bytes,
        "image_base64": b64_image,
        "image_data_uri": f"data:image/png;base64,{b64_image}",
        "width": width,
        "height": height,
        "viewport": viewport_name,
        "theme": theme,
        "size_bytes": len(screenshot_bytes),
        "console_logs": console_logs[-10:],
        "page_errors": page_errors,
    }


async def render_screen_element(
    html_content: str,
    selector: str,
    css_content: str = "",
    js_content: str = "",
    tokens: Optional[Dict[str, Any]] = None,
    viewport_name: str = "desktop",
    theme: str = "light",
    padding: int = 0,
    custom_width: Optional[int] = None,
    custom_height: Optional[int] = None,
) -> Dict[str, Any]:
    """Renderiza a tela e captura apenas o elemento apontado por `selector` (PNG recortado).

    Evita baixar o screenshot full-screen (1440×900) para revisar um widget
    pequeno: o PNG retornado tem o tamanho do elemento, não o da viewport.

    Detalhes importantes:
    - `padding > 0`: `locator.screenshot` não aceita margem, então o recorte é
      calculado pela `bounding_box()` expandida em `padding` CSS pixels nos
      quatro lados (limitada aos limites da viewport) e capturado com
      `page.screenshot(clip=...)`.
    - `scale="css"`: o contexto usa `device_scale_factor=2` (padrão do projeto),
      mas o PNG sai em pixels CSS, de modo que o tamanho do arquivo reflete o
      tamanho real do elemento.
    - Seletor ausente, elemento invisível ou falha de captura NÃO levanta
      exceção: retorna `{"status": "error", "error": "<mensagem>", "error_code":
      "selector_not_found" | "element_not_visible" | "screenshot_failed"}`,
      onde `error` é sempre a string ("selector não encontrado", "elemento não
      visível" ou "falha ao capturar o screenshot").

    Sucesso: `{"status", "selector", "box", "screenshot_bytes", "image_base64",
    "image_data_uri", "viewport", "theme"}` mais os aliases `png_bytes`
    (= `screenshot_bytes`) e `element` (= `box`). `box` é o retângulo capturado
    em CSS pixels (com o `padding` já incluído quando solicitado) e `viewport`
    a viewport efetivamente usada.
    """
    vp = VIEWPORT_CONFIGS.get((viewport_name or "desktop").lower(), VIEWPORT_CONFIGS["desktop"])
    width = custom_width or vp["width"]
    height = custom_height or vp["height"]

    full_html = build_full_page_html(
        html_content=html_content,
        css_content=css_content,
        js_content=js_content,
        tokens=tokens,
        theme=theme,
    )

    console_logs: List[Dict[str, Any]] = []
    page_errors: List[str] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        try:
            context = await browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=2,
            )
            page = await context.new_page()
            await _setup_page_network_and_diagnostics(page, console_logs, page_errors)

            try:
                await page.set_content(full_html, wait_until="domcontentloaded", timeout=10000)
            except Exception:
                pass  # Continua mesmo se algum subrecurso demorar

            await page.wait_for_timeout(250)

            locator = page.locator(selector).first
            if await locator.count() == 0:
                return {
                    "status": "error",
                    "error": "selector não encontrado",
                    "error_code": "selector_not_found",
                }

            if not await locator.is_visible():
                return {
                    "status": "error",
                    "error": "elemento não visível",
                    "error_code": "element_not_visible",
                }

            # Garante coordenadas da bounding box relativas à viewport (no-op se já visível)
            await locator.scroll_into_view_if_needed()
            box = await locator.bounding_box()

            if padding > 0:
                # Sem margem no `locator.screenshot`: recorta pela bounding box expandida
                clip_x = max(0.0, float(box["x"]) - padding)
                clip_y = max(0.0, float(box["y"]) - padding)
                clip_right = min(float(width), float(box["x"]) + float(box["width"]) + padding)
                clip_bottom = min(float(height), float(box["y"]) + float(box["height"]) + padding)
                clip_width = clip_right - clip_x
                clip_height = clip_bottom - clip_y
                png_bytes = await page.screenshot(
                    type="png",
                    clip={"x": clip_x, "y": clip_y, "width": clip_width, "height": clip_height},
                    scale="css",
                )
                captured = {
                    "x": float(clip_x),
                    "y": float(clip_y),
                    "width": float(clip_width),
                    "height": float(clip_height),
                }
            else:
                png_bytes = await locator.screenshot(type="png", scale="css")
                captured = {
                    "x": float(box["x"]),
                    "y": float(box["y"]),
                    "width": float(box["width"]),
                    "height": float(box["height"]),
                }
        except Exception:
            return {
                "status": "error",
                "error": "falha ao capturar o screenshot",
                "error_code": "screenshot_failed",
            }
        finally:
            try:
                await browser.close()
            except Exception:
                pass

    b64_image = base64.b64encode(png_bytes).decode("ascii")

    return {
        "status": "success",
        "selector": selector,
        "box": captured,
        "screenshot_bytes": png_bytes,
        "image_base64": b64_image,
        "image_data_uri": f"data:image/png;base64,{b64_image}",
        "viewport": {"name": viewport_name, "width": width, "height": height},
        "theme": theme,
        # Aliases de compatibilidade: png_bytes (= screenshot_bytes), element (= box)
        "png_bytes": png_bytes,
        "element": captured,
    }


async def scroll_screen_to(
    html_content: str,
    selector: Optional[str] = None,
    element_mb_id: Optional[str] = None,
    css_content: str = "",
    js_content: str = "",
    tokens: Optional[Dict[str, Any]] = None,
    viewport_name: str = "desktop",
    theme: str = "light",
    behavior: str = "auto",
    custom_width: Optional[int] = None,
    custom_height: Optional[int] = None,
) -> Dict[str, Any]:
    """Rola a página até o alvo e captura um screenshot da viewport com o elemento em contexto.

    Criado para a fricção F12: antes o agente "rolava" clicando em coisas, o
    que disparava os handlers da própria página e produzia screenshots
    mentirosos. Esta função apenas ROLA — nunca clica, foca, dá hover ou
    dispara eventos no elemento.

    Alvo: `selector` tem precedência; na ausência dele, `element_mb_id` vira o
    seletor combinado `[data-mb-id='X'], #X` (mesmo idioma de
    `simulate_element_interaction`, inclusive removendo o `#` inicial do id).
    Sem nenhum dos dois retorna `no_target` antes de abrir navegador.

    `behavior="smooth"` usa `scrollIntoView({behavior:'smooth'})` via
    `page.evaluate` (o `scroll_into_view_if_needed` do Playwright não aceita
    `behavior`) e aguarda 400ms para o screenshot não sair no meio da
    animação; `"auto"` usa o próprio `scroll_into_view_if_needed`.

    Contrato de sucesso: `{"status", "scrolled", "selector", "box", "viewport",
    "theme", "screenshot_bytes", "image_base64", "image_data_uri",
    "diagnostics"}` — o PNG é da viewport em pixels CSS (sem `full_page`, sem
    `clip`), para mostrar o elemento em contexto. Falhas NÃO levantam exceção:
    `{"status": "error", "error": "<pt-BR>", "error_code": "no_target" |
    "selector_not_found" | "element_not_visible" | "screenshot_failed"}`; as
    falhas após o load também trazem `diagnostics`.
    """
    target_selector = selector
    if not target_selector and element_mb_id:
        clean_id = element_mb_id.lstrip("#").strip()
        target_selector = f"[data-mb-id='{clean_id}'], #{clean_id}"

    if not target_selector:
        return {"status": "error", "error": "informe selector ou element_mb_id", "error_code": "no_target"}

    vp = VIEWPORT_CONFIGS.get((viewport_name or "desktop").lower(), VIEWPORT_CONFIGS["desktop"])
    width = custom_width or vp["width"]
    height = custom_height or vp["height"]

    full_html = build_full_page_html(
        html_content=html_content,
        css_content=css_content,
        js_content=js_content,
        tokens=tokens,
        theme=theme,
    )

    console_logs: List[Dict[str, Any]] = []
    page_errors: List[str] = []

    async with async_playwright() as p:
        browser = None
        try:
            browser = await p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
            )
            context = await browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=2,
            )
            page = await context.new_page()
            await _setup_page_network_and_diagnostics(page, console_logs, page_errors)

            try:
                await page.set_content(full_html, wait_until="domcontentloaded", timeout=10000)
            except Exception:
                pass  # Continua mesmo se algum subrecurso demorar

            await page.wait_for_timeout(250)

            locator = page.locator(target_selector).first
            if await locator.count() == 0:
                return {
                    "status": "error",
                    "error": "selector não encontrado",
                    "error_code": "selector_not_found",
                    "diagnostics": {"console_logs": console_logs, "page_errors": page_errors},
                }

            if not await locator.is_visible():
                return {
                    "status": "error",
                    "error": "elemento não visível",
                    "error_code": "element_not_visible",
                    "diagnostics": {"console_logs": console_logs, "page_errors": page_errors},
                }

            # ROLAGEM PURA: nenhum clique, foco, hover ou disparo de eventos.
            if behavior == "smooth":
                element_handle = await locator.element_handle()
                await page.evaluate(
                    "el => el.scrollIntoView({behavior: 'smooth', block: 'nearest'})",
                    element_handle,
                )
                # Evita screenshot no meio da animação suave
                await page.wait_for_timeout(400)
            else:
                await locator.scroll_into_view_if_needed()

            await page.wait_for_timeout(200)

            screenshot_bytes = await page.screenshot(type="png", scale="css")
            box = await locator.bounding_box()
            if box is None:
                raise RuntimeError("bounding box indisponível após a rolagem")
        except Exception:
            return {
                "status": "error",
                "error": "falha ao capturar o screenshot",
                "error_code": "screenshot_failed",
                "diagnostics": {"console_logs": console_logs, "page_errors": page_errors},
            }
        finally:
            if browser is not None:
                try:
                    await browser.close()
                except Exception:
                    pass

    b64_image = base64.b64encode(screenshot_bytes).decode("ascii")

    return {
        "status": "success",
        "scrolled": True,
        "selector": target_selector,
        "box": {
            "x": float(box["x"]),
            "y": float(box["y"]),
            "width": float(box["width"]),
            "height": float(box["height"]),
        },
        "viewport": viewport_name,
        "theme": theme,
        "screenshot_bytes": screenshot_bytes,
        "image_base64": b64_image,
        "image_data_uri": f"data:image/png;base64,{b64_image}",
        "diagnostics": {"console_logs": console_logs, "page_errors": page_errors},
    }


async def simulate_element_interaction(
    html_content: str,
    css_content: str = "",
    js_content: str = "",
    tokens: Optional[Dict[str, Any]] = None,
    element_mb_id: Optional[str] = None,
    selector: Optional[str] = None,
    action: str = "click",
    input_value: Optional[str] = None,
    viewport_name: str = "desktop",
    theme: str = "light",
    capture_screenshot: bool = True,
    custom_width: Optional[int] = None,
    custom_height: Optional[int] = None,
) -> Dict[str, Any]:
    """Executa interação em um elemento da tela, analisando efeitos no DOM e capturando logs e erros de script.

    Aceita `custom_width`/`custom_height` para sobrescrever a viewport nomeada,
    exatamente como `render_screen_screenshot`. O `viewport` retornado traz os
    números efetivamente usados.
    """
    target_selector = selector
    if element_mb_id:
        clean_id = element_mb_id.lstrip("#").strip()
        target_selector = f"[data-mb-id='{clean_id}'], #{clean_id}"

    if not target_selector:
        raise ValueError("Informe 'element_mb_id' ou 'selector' para interagir com o elemento.")

    vp = VIEWPORT_CONFIGS.get(viewport_name.lower(), VIEWPORT_CONFIGS["desktop"])
    width = custom_width or vp["width"]
    height = custom_height or vp["height"]

    full_html = build_full_page_html(
        html_content=html_content,
        css_content=css_content,
        js_content=js_content,
        tokens=tokens,
        theme=theme,
    )

    console_logs: List[Dict[str, Any]] = []
    page_errors: List[str] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=2,
        )
        page = await context.new_page()
        await _setup_page_network_and_diagnostics(page, console_logs, page_errors)

        try:
            await page.set_content(full_html, wait_until="domcontentloaded", timeout=10000)
        except Exception:
            pass

        await page.wait_for_timeout(200)

        locator = page.locator(target_selector).first
        count = await locator.count()
        if count == 0:
            await browser.close()
            raise ValueError(f"Elemento não encontrado na tela com o seletor: '{target_selector}'")

        tag_name = await locator.evaluate("el => el.tagName.toLowerCase()")
        initial_text = (await locator.inner_text()) or ""
        initial_classes = (await locator.get_attribute("class")) or ""
        nav_dest = await locator.get_attribute("data-mb-nav")
        href_attr = await locator.get_attribute("href")
        onclick_attr = await locator.get_attribute("onclick")
        data_action = await locator.get_attribute("data-action")

        # Snapshot de classes antes da ação para detectar mutações em contêineres/pais
        parent_snapshot_before = await locator.evaluate("""
            el => {
                let curr = el.parentElement;
                const parents = [];
                while (curr && curr !== document.body && parents.length < 5) {
                    parents.push({ tag: curr.tagName.toLowerCase(), id: curr.id, cls: curr.className });
                    curr = curr.parentElement;
                }
                return parents;
            }
        """)

        # 2. Executa a ação
        action_name = action.lower()
        if action_name == "click":
            await locator.click()
        elif action_name == "input":
            await locator.fill(input_value or "")
        elif action_name == "hover":
            await locator.hover()
        else:
            await locator.click()

        # Aguarda listeners, mutações de DOM ou transições
        await page.wait_for_timeout(350)

        # 3. Inspeciona alterações pós-interação
        post_classes = (await locator.get_attribute("class")) or ""
        post_text = (await locator.inner_text()) or ""
        last_nav = await page.evaluate("() => window.__mockbird_last_navigation || null")
        body_classes = await page.evaluate("() => document.body.className")

        parent_snapshot_after = await locator.evaluate("""
            el => {
                let curr = el.parentElement;
                const parents = [];
                while (curr && curr !== document.body && parents.length < 5) {
                    parents.push({ tag: curr.tagName.toLowerCase(), id: curr.id, cls: curr.className });
                    curr = curr.parentElement;
                }
                return parents;
            }
        """)

        # Detecta mutações em nós pais ou irmãos
        parent_mutations = []
        for b, a in zip(parent_snapshot_before, parent_snapshot_after):
            if b["cls"] != a["cls"]:
                parent_mutations.append({
                    "tag": a["tag"],
                    "id": a["id"],
                    "before": b["cls"],
                    "after": a["cls"],
                })

        shot_bytes = None
        screenshot_b64 = None
        if capture_screenshot:
            shot_bytes = await page.screenshot(type="png")
            screenshot_b64 = base64.b64encode(shot_bytes).decode("ascii")

        await browser.close()

    classes_added = list(set(post_classes.split()) - set(initial_classes.split()))
    classes_removed = list(set(initial_classes.split()) - set(post_classes.split()))

    return {
        "status": "success",
        "action": action_name,
        "target": {
            "selector_used": target_selector,
            "tag": tag_name,
            "initial_text": initial_text.strip(),
            "has_onclick": bool(onclick_attr),
            "data_action": data_action,
            "nav_destination": nav_dest or last_nav or href_attr,
        },
        "dom_effects": {
            "text_changed": post_text.strip() != initial_text.strip(),
            "new_text": post_text.strip() if post_text.strip() != initial_text.strip() else None,
            "classes_added": classes_added,
            "classes_removed": classes_removed,
            "parent_mutations": parent_mutations,
            "body_classes": body_classes,
            "navigation_triggered": bool(nav_dest or last_nav),
            "navigation_target": nav_dest or last_nav,
        },
        "diagnostics": {
            "console_logs": console_logs,
            "page_errors": page_errors,
            "has_script_error": len(page_errors) > 0,
        },
        "screenshot_bytes": shot_bytes,
        "screenshot_base64": screenshot_b64,
        "viewport": viewport_name,
        "viewport_size": {"width": width, "height": height},
        "theme": theme,
    }


_ASSERTION_EVAL_SCRIPT = """
(assertions) => assertions.map((a) => {
  const hasOwn = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
  const property = a.property;
  const expected = hasOwn(a, 'equals') ? a.equals : (hasOwn(a, 'contains') ? a.contains : null);
  const base = { selector: a.selector, property, expected, actual: null, passed: false };
  try {
    const nodes = document.querySelectorAll(a.selector);
    if (property === 'count') {
      base.actual = nodes.length;
      base.passed = hasOwn(a, 'contains')
        ? String(base.actual).includes(String(a.contains))
        : base.actual === expected;
      return base;
    }
    if (!nodes.length) {
      return base;
    }
    const el = nodes[0];
    let actual;
    if (property === 'text') actual = (el.innerText || '').trim();
    else if (property === 'value') actual = el.value;
    else if (property === 'hidden') actual = el.offsetParent === null;
    else if (property === 'class') actual = el.className;
    else if (property === 'style') actual = getComputedStyle(el).getPropertyValue(a.style_property || 'display');
    else {
      base.error = `propriedade desconhecida: ${property}`;
      return base;
    }
    base.actual = actual;
    base.passed = hasOwn(a, 'contains')
      ? actual !== null && actual !== undefined && String(actual).includes(String(a.contains))
      : actual === expected;
    return base;
  } catch (e) {
    base.error = String(e);
    return base;
  }
})
"""


async def simulate_sequence_interactions(
    html_content: str,
    actions: List[Dict[str, Any]],
    css_content: str = "",
    js_content: str = "",
    tokens: Optional[Dict[str, Any]] = None,
    viewport_name: str = "desktop",
    theme: str = "light",
    full_page: bool = False,
    custom_width: Optional[int] = None,
    custom_height: Optional[int] = None,
    assertions: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Executa uma sequência de passos (clicar, aguardar, digitar) e extrai o screenshot do estado final resultante.

    `assertions` verifica o DOM depois que a sequência termina — inclusive quando
    um passo falha e o loop é interrompido, porque o caso mais valioso costuma ser
    "o estado continua igual após a ação que falhou". Cada item é
    `{"selector", "property", "equals"?, "contains"?, "style_property"?}` com
    `property` em `text`, `value`, `hidden`, `class`, `style` ou `count`. As
    asserções NÃO alteram `status`: uma asserção falsa é reportada em
    `assertions`/`assertions_failed`, não transforma a interação em falha.
    """
    vp = VIEWPORT_CONFIGS.get((viewport_name or "desktop").lower(), VIEWPORT_CONFIGS["desktop"])
    width = custom_width or vp["width"]
    height = custom_height or vp["height"]

    full_html = build_full_page_html(
        html_content=html_content,
        css_content=css_content,
        js_content=js_content,
        tokens=tokens,
        theme=theme,
    )

    console_logs: List[Dict[str, Any]] = []
    page_errors: List[str] = []
    action_results: List[Dict[str, Any]] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=2,
        )
        page = await context.new_page()
        await _setup_page_network_and_diagnostics(page, console_logs, page_errors)

        try:
            await page.set_content(full_html, wait_until="domcontentloaded", timeout=10000)
        except Exception:
            pass

        await page.wait_for_timeout(250)

        for idx, act in enumerate(actions):
            act_type = str(act.get("action") or "click").lower()
            selector = act.get("selector") or (f"[data-mb-id='{act.get('element_mb_id')}']" if act.get("element_mb_id") else None)

            step_res = {"step": idx + 1, "action": act_type, "status": "executed"}
            try:
                if act_type == "wait":
                    ms = int(act.get("ms") or 500)
                    await page.wait_for_timeout(ms)
                    step_res["details"] = f"Aguardou {ms}ms"
                elif act_type == "click":
                    if not selector:
                        raise ValueError("Ação 'click' exige 'selector' ou 'element_mb_id'")
                    await page.locator(selector).first.click()
                    await page.wait_for_timeout(200)
                    step_res["details"] = f"Clicou em {selector}"
                elif act_type in ["input", "fill", "type"]:
                    if not selector:
                        raise ValueError(f"Ação '{act_type}' exige 'selector' ou 'element_mb_id'")
                    val = str(act.get("value") or act.get("text") or "")
                    await page.locator(selector).first.fill(val)
                    step_res["details"] = f"Preencheu '{val}' em {selector}"
                elif act_type == "hover":
                    if not selector:
                        raise ValueError("Ação 'hover' exige 'selector' ou 'element_mb_id'")
                    await page.locator(selector).first.hover()
                    step_res["details"] = f"Hover sobre {selector}"
                else:
                    step_res["status"] = "skipped"
                    step_res["details"] = f"Ação desconhecida: {act_type}"
            except Exception as e:
                step_res["status"] = "failed"
                step_res["error"] = str(e)
                action_results.append(step_res)
                break

            action_results.append(step_res)

        # Asserções do estado final: rodam mesmo se um passo falhou e o loop
        # quebrou, já que "nada mudou após a falha" é uma verificação legítima.
        assertion_results: List[Dict[str, Any]] = []
        if assertions:
            try:
                assertion_results = await page.evaluate(_ASSERTION_EVAL_SCRIPT, assertions)
            except Exception as e:
                assertion_results = [
                    {
                        "selector": item.get("selector"),
                        "property": item.get("property"),
                        "expected": item.get("equals", item.get("contains")),
                        "actual": None,
                        "passed": False,
                        "error": str(e),
                    }
                    for item in assertions
                ]
        assertions_failed = sum(1 for r in assertion_results if not r.get("passed"))

        screenshot_bytes = await page.screenshot(type="png", full_page=full_page)
        await browser.close()

    b64_image = base64.b64encode(screenshot_bytes).decode("ascii")
    status = "failed" if any(r.get("status") == "failed" for r in action_results) else "success"

    return {
        "status": status,
        "actions_executed": action_results,
        "assertions": assertion_results,
        "assertions_failed": assertions_failed,
        "screenshot_bytes": screenshot_bytes,
        "image_base64": b64_image,
        "image_data_uri": f"data:image/png;base64,{b64_image}",
        "viewport": viewport_name,
        "viewport_size": {"width": width, "height": height},
        "theme": theme,
        "diagnostics": {
            "console_logs": console_logs,
            "page_errors": page_errors,
        },
    }


async def eval_in_page(
    html_content: str,
    expression: str,
    css_content: str = "",
    js_content: str = "",
    tokens: Optional[Dict[str, Any]] = None,
    viewport_name: str = "desktop",
    theme: str = "light",
    custom_width: Optional[int] = None,
    custom_height: Optional[int] = None,
    await_promise: bool = True,
    timeout_ms: int = 5000,
) -> Dict[str, Any]:
    """Avalia uma expressão JavaScript no contexto real da tela renderizada.

    Somente leitura para a tela (não altera HTML/CSS/JS nem revisões), mas NÃO é
    sandbox de rede: a página roda com sua origem completa e requisições
    desconhecidas são continuadas pelo handler de rotas, exatamente como na
    renderização de screenshot.
    """
    vp = VIEWPORT_CONFIGS.get((viewport_name or "desktop").lower(), VIEWPORT_CONFIGS["desktop"])
    width = custom_width or vp["width"]
    height = custom_height or vp["height"]

    full_html = build_full_page_html(
        html_content=html_content,
        css_content=css_content,
        js_content=js_content,
        tokens=tokens,
        theme=theme,
    )

    console_logs: List[Dict[str, Any]] = []
    page_errors: List[str] = []
    result: Any = None
    error_info: Optional[Dict[str, Any]] = None
    ok = False
    timeout_s = max(int(timeout_ms or 5000), 1) / 1000

    wrapped = (
        f"async () => {{ return ({expression}); }}"
        if await_promise
        else f"() => {{ return ({expression}); }}"
    )

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        try:
            context = await browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=2,
            )
            page = await context.new_page()
            await _setup_page_network_and_diagnostics(page, console_logs, page_errors)

            try:
                await page.set_content(full_html, wait_until="domcontentloaded", timeout=10000)
            except Exception:
                pass

            await page.wait_for_timeout(250)

            try:
                result = await asyncio.wait_for(page.evaluate(wrapped), timeout=timeout_s)
            except Exception as e:
                # Expressões que são statements (ex.: `throw new Error('boom')`)
                # não podem ser embrulhadas em `return (...)`; reavalia como corpo.
                if not _is_eval_syntax_error(e):
                    raise
                statement_wrapped = (
                    f"async () => {{ {expression} }}"
                    if await_promise
                    else f"() => {{ {expression} }}"
                )
                result = await asyncio.wait_for(page.evaluate(statement_wrapped), timeout=timeout_s)
            ok = True
        except asyncio.TimeoutError:
            error_info = {
                "message": f"Timeout de {int(timeout_s * 1000)}ms excedido ao avaliar a expressão",
                "stack": None,
            }
        except Exception as e:
            error_info = _split_eval_error(e)
        finally:
            try:
                await browser.close()
            except Exception:
                pass

    serialised = None
    result_truncated = False
    truncated = False
    try:
        serialised = json.dumps(result, ensure_ascii=False)
    except Exception:
        serialised = repr(result)
        result_truncated = True

    encoded = serialised.encode("utf-8")
    if len(encoded) > 32768:
        serialised = encoded[:32768].decode("utf-8", errors="ignore")
        truncated = True

    out_result: Any = serialised if (result_truncated or truncated) else result

    payload: Dict[str, Any] = {
        "ok": ok,
        "result": out_result,
        "error": error_info,
        "console_logs": console_logs,
        "page_errors": page_errors,
    }
    if result_truncated:
        payload["result_truncated"] = True
    if truncated:
        payload["truncated"] = True
    return payload


def _is_eval_syntax_error(exc: Exception) -> bool:
    raw = str(exc) or ""
    return "SyntaxError" in raw or "Unexpected token" in raw


def _split_eval_error(exc: Exception) -> Dict[str, Any]:
    """Extrai mensagem e stack legíveis de um erro do Playwright."""
    raw = str(exc) or exc.__class__.__name__
    first_line = raw.splitlines()[0] if raw.splitlines() else raw
    match = re.search(r"([A-Za-z]*Error): (.*)", first_line)
    if match:
        message = match.group(2).strip()
    else:
        message = first_line.replace("page.evaluate: ", "").strip()
    stack = "\n".join(raw.splitlines()[1:]).strip() or None
    return {"message": message, "stack": stack}


MAX_HANDLER_DISPATCH = 25

HANDLER_CANDIDATE_SELECTOR = (
    'button, [role="button"], a, input, select, textarea, [onclick], [data-action]'
)


def _group_console_logs(
    console_logs: List[Dict[str, Any]],
    filter_by_level: Optional[str] = None,
) -> Dict[str, Any]:
    """Agrupa logs de console por (level, texto) preservando a ordem de primeira aparição.

    `console_logs` original continua plano; esta é apenas a visão agrupada.
    """
    entries: List[Dict[str, Any]] = []
    by_level: Dict[str, int] = {}
    index: Dict[tuple[str, str], int] = {}
    for log in console_logs:
        level = str(log.get("type") or "log")
        text = str(log.get("text") or "")
        by_level[level] = by_level.get(level, 0) + 1
        key = (level, text)
        if key in index:
            entries[index[key]]["count"] += 1
        else:
            index[key] = len(entries)
            entries.append({"level": level, "text": text, "count": 1})
    filtered = [entry for entry in entries if entry["level"] == filter_by_level] if filter_by_level else entries
    return {"entries": entries, "by_level": by_level, "filtered": filtered}


async def _dispatch_handlers(page: Page) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], int]:
    """Dispara handlers visíveis com isolamento de falhas (até 25 elementos).

    Instala um coletor de `error` na janela (erros assíncronos de listeners) e
    bloqueia submits antes de clicar/digitar. Erros nunca propagam: cada um vira
    um item de `handler_errors`. Navegação (`<a href>` e `data-mb-nav`) é pulada.
    """
    handler_errors: List[Dict[str, Any]] = []
    skipped_navigation: List[Dict[str, Any]] = []
    handlers_not_dispatched = 0
    # Instala o coletor de erros de listener e bloqueia submits de formulário.
    await page.evaluate(
        """() => {
            window.__mb_handler_errors = [];
            window.__mb_dispatch_selector = null;
            window.addEventListener('error', function (event) {
                const err = event && event.error;
                window.__mb_handler_errors.push({
                    selector: window.__mb_dispatch_selector || null,
                    message: (event && event.message) || String(err) || 'erro de listener',
                    stack: (err && err.stack) || ''
                });
            });
            document.addEventListener('submit', function (event) {
                event.preventDefault();
            }, true);
        }"""
    )
    total_candidates = await page.evaluate(
        "(selector) => document.querySelectorAll(selector).length",
        HANDLER_CANDIDATE_SELECTOR,
    )
    handlers_not_dispatched = max(0, total_candidates - MAX_HANDLER_DISPATCH)
    dispatch_limit = min(total_candidates, MAX_HANDLER_DISPATCH)
    for idx in range(dispatch_limit):
        outcome = await page.evaluate(
            """
            ({ selector, index }) => {
                const nodes = Array.from(document.querySelectorAll(selector));
                const el = nodes[index];
                if (!el) return { status: 'missing', selector: null };
                const buildSelector = (node) => {
                    if (node.id) return '#' + (window.CSS && CSS.escape ? CSS.escape(node.id) : node.id);
                    const parts = [];
                    let cur = node;
                    while (cur && cur.nodeType === 1 && parts.length < 8) {
                        let part = cur.tagName.toLowerCase();
                        if (cur.id) {
                            parts.unshift('#' + (window.CSS && CSS.escape ? CSS.escape(cur.id) : cur.id));
                            break;
                        }
                        const parent = cur.parentElement;
                        if (parent) {
                            const same = Array.from(parent.children).filter(
                                (child) => child.tagName === cur.tagName
                            );
                            if (same.length > 1) part += ':nth-of-type(' + (same.indexOf(cur) + 1) + ')';
                        }
                        parts.unshift(part);
                        cur = cur.parentElement;
                    }
                    return parts.join(' > ');
                };
                const nodeSelector = buildSelector(el);
                const rects = el.getClientRects();
                const position = window.getComputedStyle(el).position;
                if (rects.length === 0 || (el.offsetParent === null && position !== 'fixed')) {
                    return { status: 'hidden', selector: nodeSelector };
                }
                const tag = el.tagName.toLowerCase();
                const href = el.getAttribute('href');
                if (tag === 'a' && href && href.trim()) {
                    return { status: 'skip', selector: nodeSelector, reason: 'link de navegação' };
                }
                if (el.hasAttribute('data-mb-nav')) {
                    return { status: 'skip', selector: nodeSelector, reason: 'navegação mock' };
                }
                window.__mb_dispatch_selector = nodeSelector;
                window.__mb_handler_errors = [];
                const syncErrors = [];
                try {
                    if (tag === 'input' || tag === 'select' || tag === 'textarea') {
                        el.focus();
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                        if (tag === 'select' || tag === 'input') {
                            el.dispatchEvent(new Event('change', { bubbles: true }));
                        }
                    } else {
                        el.click();
                    }
                } catch (err) {
                    syncErrors.push({
                        selector: nodeSelector,
                        message: (err && err.message) || String(err),
                        stack: (err && err.stack) || ''
                    });
                }
                const collected = window.__mb_handler_errors.slice();
                window.__mb_handler_errors = [];
                return {
                    status: 'dispatched',
                    selector: nodeSelector,
                    errors: syncErrors.concat(collected)
                };
            }
            """,
            {"selector": HANDLER_CANDIDATE_SELECTOR, "index": idx},
        )
        if not outcome:
            continue
        if outcome.get("status") == "skip":
            skipped_navigation.append(
                {"selector": outcome.get("selector"), "reason": outcome.get("reason")}
            )
            continue
        if outcome.get("status") != "dispatched":
            continue
        for err in outcome.get("errors") or []:
            handler_errors.append(
                {
                    "selector": err.get("selector") or outcome.get("selector"),
                    "error": {
                        "message": err.get("message") or "erro desconhecido no handler",
                        "stack": err.get("stack") or "",
                    },
                }
            )
        # Coleta erros assíncronos (setTimeout/promises) disparados pelo handler.
        await page.wait_for_timeout(20)
        async_errors = await page.evaluate(
            """() => {
                const pending = window.__mb_handler_errors || [];
                window.__mb_handler_errors = [];
                return pending;
            }"""
        )
        for err in async_errors or []:
            handler_errors.append(
                {
                    "selector": err.get("selector") or outcome.get("selector"),
                    "error": {
                        "message": err.get("message") or "erro desconhecido no handler",
                        "stack": err.get("stack") or "",
                    },
                }
            )
    return handler_errors, skipped_navigation, handlers_not_dispatched


async def diagnose_screen_structure(
    html_content: str,
    css_content: str = "",
    js_content: str = "",
    tokens: Optional[Dict[str, Any]] = None,
    viewport_name: str = "desktop",
    theme: str = "light",
    trigger_handlers: bool = True,
    filter_by_level: Optional[str] = None,
    custom_width: Optional[int] = None,
    custom_height: Optional[int] = None,
) -> Dict[str, Any]:
    """Inspeciona a tela, listando scripts, ordem de carga, elementos interativos e erros de console.

    Quando `trigger_handlers` é verdadeiro, dispara de forma segura os handlers dos
    primeiros elementos interativos visíveis (até 25) para revelar erros que só
    acontecem no clique — exatamente a classe do atrito A1 que `pageerror` não vê.
    """
    vp = VIEWPORT_CONFIGS.get(viewport_name.lower(), VIEWPORT_CONFIGS["desktop"])
    width = custom_width or vp["width"]
    height = custom_height or vp["height"]

    full_html = build_full_page_html(
        html_content=html_content,
        css_content=css_content,
        js_content=js_content,
        tokens=tokens,
        theme=theme,
    )

    console_logs: List[Dict[str, Any]] = []
    page_errors: List[str] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        try:
            context = await browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=2,
            )
            page = await context.new_page()
            await _setup_page_network_and_diagnostics(page, console_logs, page_errors)

            try:
                await page.set_content(full_html, wait_until="domcontentloaded", timeout=10000)
            except Exception as e:
                page_errors.append(f"Timeout ou erro no carregamento do DOM: {str(e)}")

            await page.wait_for_timeout(300)

            # Dispara handlers de forma isolada para revelar erros só visíveis no clique.
            handler_errors: List[Dict[str, Any]] = []
            skipped_navigation: List[Dict[str, Any]] = []
            handlers_not_dispatched = 0
            if trigger_handlers:
                # Exceções de listener chegam ao `pageerror` do Playwright; elas pertencem
                # a `handler_errors` e não devem poluir `page_errors` (falhas de carga).
                page_errors_before_dispatch = len(page_errors)
                handler_errors, skipped_navigation, handlers_not_dispatched = await _dispatch_handlers(page)
                await page.wait_for_timeout(50)
                del page_errors[page_errors_before_dispatch:]

            # Inspeciona elementos interativos
            interactive_elements = await page.evaluate("""
                () => {
                    const list = [];
                    const nodes = document.querySelectorAll('button, a, input, select, textarea, [data-mb-nav], [data-action], [data-mb-action], [onclick], [role="button"]');
                    nodes.forEach((el, idx) => {
                        if (idx < 50) {
                            list.push({
                                tag: el.tagName.toLowerCase(),
                                id: el.id || null,
                                text: (el.innerText || el.value || '').trim().slice(0, 50),
                                classes: el.className || null,
                                nav: el.getAttribute('data-mb-nav') || null,
                                action: el.getAttribute('data-action') || el.getAttribute('data-mb-action') || null,
                                has_onclick: !!el.getAttribute('onclick'),
                                visible: el.offsetParent !== null
                            });
                        }
                    });
                    return list;
                }
            """)

            script_tags = await page.evaluate("""
                () => {
                    const scripts = [];
                    document.querySelectorAll('script').forEach(s => {
                        scripts.push({
                            src: s.src || null,
                            inline: !s.src,
                            length: s.innerText ? s.innerText.length : 0
                        });
                    });
                    return scripts;
                }
            """)

        finally:
            try:
                await browser.close()
            except Exception:
                pass

    # O lint de escopo é consultivo: uma falha do linter nunca deve quebrar o diagnóstico.
    try:
        js_scope = lint_js_scope(html_content, js_content or "")
    except Exception:
        js_scope = []

    return {
        "status": "success",
        "viewport": viewport_name,
        "viewport_size": {"width": width, "height": height},
        "theme": theme,
        "diagnostics": {
            "page_errors": page_errors,
            "console_logs": console_logs,
            "has_runtime_errors": len(page_errors) > 0,
        },
        "scripts": {
            "total_scripts": len(script_tags),
            "script_list": script_tags,
            "has_js_content": bool(js_content and js_content.strip()),
        },
        "interactive_elements": {
            "count": len(interactive_elements),
            "elements": interactive_elements,
        },
        "handler_errors": handler_errors,
        "skipped_navigation": skipped_navigation,
        "handlers_not_dispatched": handlers_not_dispatched,
        "console_groups": _group_console_logs(console_logs, filter_by_level),
        "js_scope": js_scope,
    }


def audit_screen_rules(
    html_content: str,
    css_content: str = "",
    js_content: str = "",
) -> Dict[str, Any]:
    """Aplica regras de validação estruturais (equivalente a validate.mjs) na tela publicada."""
    html = html_content or ""
    css = css_content or ""
    _ = js_content

    issues: List[Dict[str, Any]] = []
    checks: Dict[str, Any] = {}

    # 1. Checagem de Dark Mode
    has_dark_classes = bool(re.search(r"\bdark:[a-z0-9_-]+", html))
    has_theme_vars = "--color-" in html or "--color-" in css
    dark_mode_supported = has_dark_classes or has_theme_vars
    checks["dark_mode"] = {
        "status": "pass" if dark_mode_supported else "warn",
        "has_dark_classes": has_dark_classes,
        "has_theme_vars": has_theme_vars,
        "message": "Suporte a tema escuro detectado" if dark_mode_supported else "Nenhuma classe 'dark:' ou variável CSS de tema encontrada.",
    }
    if not dark_mode_supported:
        issues.append({
            "rule": "dark_mode",
            "severity": "warn",
            "message": "A tela não parece conter variantes para Dark Mode (classes 'dark:*' ou tokens CSS)."
        })

    # 2. Checagem de Responsividade / Variantes
    responsive_classes = bool(re.search(r"\b(sm|md|lg|xl|2xl):[a-z0-9_-]+", html))
    has_media_queries = "@media" in css or "@media" in html
    responsive_supported = responsive_classes or has_media_queries
    checks["responsiveness"] = {
        "status": "pass" if responsive_supported else "info",
        "has_responsive_classes": responsive_classes,
        "has_media_queries": has_media_queries,
        "message": "Classes responsivas detectadas" if responsive_supported else "Tela com layout fixo ou sem breakpoints responsivos declarados.",
    }

    # 3. Interação Mínima
    has_nav = "data-mb-nav" in html or "data-go" in html or "data-overlay" in html
    has_buttons = "<button" in html.lower() or "role=\"button\"" in html.lower()
    has_inputs = "<input" in html.lower() or "<select" in html.lower()
    has_actions = "data-action" in html or "onclick=" in html
    checks["interactivity"] = {
        "status": "pass" if (has_nav or has_buttons or has_inputs or has_actions) else "info",
        "has_mock_navigation": has_nav,
        "has_buttons": has_buttons,
        "has_inputs": has_inputs,
        "has_actions": has_actions,
    }

    # 4. Integridade Estrutural (ignora strings dentro de <script>, <style> e comentários HTML)
    markup_only = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.S | re.I)
    markup_only = re.sub(r"<style\b[^>]*>.*?</style>", "", markup_only, flags=re.S | re.I)
    markup_only = re.sub(r"<!--.*?-->", "", markup_only, flags=re.S)
    # Guard de regressão (IS-6/GAP-6): a normalização acima permanece como contrato fixo.
    # O parser de `check_structure` já trata <script>/<style> como CDATA e ignora comentários,
    # portanto analisa o HTML original (posições reais) e não o texto normalizado.
    _ = markup_only
    structural = check_structure(html)

    if structural["issues"]:
        first_issue = structural["issues"][0]
        details = first_issue["details"]
        unclosed_tags = [{"tag": details["tag"], "opened": details["opened"], "closed": details["closed"]}]
        issues.append({
            "rule": "structural_integrity",
            "severity": first_issue["severity"],
            "message": first_issue["message"],
            "details": details,
        })
        checks["structural_integrity"] = {
            "status": "fail",
            "discrepancies": unclosed_tags,
            **details,
        }
    else:
        checks["structural_integrity"] = {"status": "pass", "message": "Tags balanceadas"}

    overall_status = "pass"
    if any(i["severity"] == "error" for i in issues):
        overall_status = "fail"
    elif any(i["severity"] == "warn" for i in issues):
        overall_status = "warn"

    return {
        "overall_status": overall_status,
        "total_issues": len(issues),
        "issues": issues,
        "checks": checks,
    }


def _extract_mb_element_map(html_content: str) -> Dict[str, str]:
    """Extrai mapa de elementos com data-mb-id ou id e seu tag/atributos de abertura + trecho interno."""
    elements: Dict[str, str] = {}
    if not html_content:
        return elements
    pattern = re.compile(
        r'<([a-zA-Z0-9\-]+)([^>]*\b(?:data-mb-id|id)=["\']([^"\']+)["\'][^>]*)>',
        re.IGNORECASE,
    )
    for match in pattern.finditer(html_content):
        tag = match.group(1).lower()
        attrs = re.sub(r"\s+", " ", match.group(2)).strip()
        el_id = match.group(3).strip()
        start = match.start()
        snippet = re.sub(r"\s+", " ", html_content[start : start + 240]).strip()
        elements[el_id] = f"<{tag} {attrs}> :: {snippet}"
    return elements


def compute_structural_diff(
    html_a: str,
    html_b: str,
    css_a: str = "",
    css_b: str = "",
    js_a: str = "",
    js_b: str = "",
) -> Dict[str, Any]:
    """Calcula o diff estrutural (HTML, CSS, JS e inventário de elementos data-mb-id/id) entre duas telas ou revisões."""
    import difflib

    norm_html_a = (html_a or "").strip()
    norm_html_b = (html_b or "").strip()
    norm_css_a = (css_a or "").strip()
    norm_css_b = (css_b or "").strip()
    norm_js_a = (js_a or "").strip()
    norm_js_b = (js_b or "").strip()

    lines_a = norm_html_a.splitlines()
    lines_b = norm_html_b.splitlines()

    matcher = difflib.SequenceMatcher(None, norm_html_a, norm_html_b)
    similarity = round(matcher.ratio(), 4)

    diff_lines = list(
        difflib.unified_diff(
            lines_a,
            lines_b,
            fromfile="screen_a.html",
            tofile="screen_b.html",
            lineterm="",
            n=2,
        )
    )

    lines_added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    lines_removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))

    map_a = _extract_mb_element_map(norm_html_a)
    map_b = _extract_mb_element_map(norm_html_b)

    ids_a = set(map_a.keys())
    ids_b = set(map_b.keys())

    mb_ids_added = sorted(ids_b - ids_a)
    mb_ids_removed = sorted(ids_a - ids_b)
    mb_ids_modified = sorted(el_id for el_id in (ids_a & ids_b) if map_a[el_id] != map_b[el_id])

    return {
        "identical_code": (norm_html_a == norm_html_b and norm_css_a == norm_css_b and norm_js_a == norm_js_b),
        "html_changed": norm_html_a != norm_html_b,
        "css_changed": norm_css_a != norm_css_b,
        "js_changed": norm_js_a != norm_js_b,
        "similarity_ratio": similarity,
        "lines_added": lines_added,
        "lines_removed": lines_removed,
        "elements_diff": {
            "total_elements_a": len(ids_a),
            "total_elements_b": len(ids_b),
            "added": mb_ids_added,
            "removed": mb_ids_removed,
            "modified": mb_ids_modified,
        },
        "unified_diff_preview": "\n".join(diff_lines[:120]),
    }


async def compare_rendered_screens(
    html_a: str,
    html_b: str,
    css_a: str = "",
    css_b: str = "",
    js_a: str = "",
    js_b: str = "",
    tokens_a: Optional[Dict[str, Any]] = None,
    tokens_b: Optional[Dict[str, Any]] = None,
    viewport_name: str = "desktop",
    theme: str = "light",
    full_page: bool = False,
    include_visual_diff: bool = True,
) -> Dict[str, Any]:
    """Compara duas telas ou duas revisões estruturalmente (HTML/DOM) e visualmente (pixel diff via Chromium headless)."""
    structural = compute_structural_diff(
        html_a=html_a,
        html_b=html_b,
        css_a=css_a,
        css_b=css_b,
        js_a=js_a,
        js_b=js_b,
    )

    if not include_visual_diff:
        return {
            "status": "success",
            "viewport": viewport_name,
            "theme": theme,
            "structural_diff": structural,
            "visual_diff": None,
        }

    vp = VIEWPORT_CONFIGS.get(viewport_name.lower(), VIEWPORT_CONFIGS["desktop"])
    width = vp["width"]
    height = vp["height"]

    full_html_a = build_full_page_html(
        html_content=html_a,
        css_content=css_a,
        js_content=js_a,
        tokens=tokens_a,
        theme=theme,
    )
    full_html_b = build_full_page_html(
        html_content=html_b,
        css_content=css_b,
        js_content=js_b,
        tokens=tokens_b if tokens_b is not None else tokens_a,
        theme=theme,
    )

    console_logs: List[Dict[str, Any]] = []
    page_errors: List[str] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=1,
        )
        page = await context.new_page()
        await _setup_page_network_and_diagnostics(page, console_logs, page_errors)

        try:
            await page.set_content(full_html_a, wait_until="domcontentloaded", timeout=10000)
        except Exception:
            pass
        await page.wait_for_timeout(220)
        shot_a_bytes = await page.screenshot(type="png", full_page=full_page)

        try:
            await page.set_content(full_html_b, wait_until="domcontentloaded", timeout=10000)
        except Exception:
            pass
        await page.wait_for_timeout(220)
        shot_b_bytes = await page.screenshot(type="png", full_page=full_page)

        b64_a = base64.b64encode(shot_a_bytes).decode("ascii")
        b64_b = base64.b64encode(shot_b_bytes).decode("ascii")

        # Executa pixel diff em Canvas HTML5 dentro do Chromium e gera imagem PNG com highlight magenta
        diff_eval = await page.evaluate(
            """
            async ([srcA, srcB]) => {
                const loadImg = (src) => new Promise((resolve, reject) => {
                    const img = new Image();
                    img.onload = () => resolve(img);
                    img.onerror = (e) => reject(e);
                    img.src = 'data:image/png;base64,' + src;
                });
                const [imgA, imgB] = await Promise.all([loadImg(srcA), loadImg(srcB)]);
                const w = Math.max(imgA.width, imgB.width);
                const h = Math.max(imgA.height, imgB.height);

                const canvasA = document.createElement('canvas');
                const canvasB = document.createElement('canvas');
                const canvasDiff = document.createElement('canvas');
                canvasA.width = canvasB.width = canvasDiff.width = w;
                canvasA.height = canvasB.height = canvasDiff.height = h;

                const ctxA = canvasA.getContext('2d');
                const ctxB = canvasB.getContext('2d');
                const ctxD = canvasDiff.getContext('2d');

                ctxA.drawImage(imgA, 0, 0);
                ctxB.drawImage(imgB, 0, 0);

                const dataA = ctxA.getImageData(0, 0, w, h).data;
                const dataB = ctxB.getImageData(0, 0, w, h).data;
                const diffImg = ctxD.createImageData(w, h);
                const out = diffImg.data;

                let diffPixels = 0;
                const totalPixels = w * h;
                const threshold = 16; // tolerância anti-aliasing por canal
                let minX = w, minY = h, maxX = -1, maxY = -1;

                for (let i = 0; i < dataA.length; i += 4) {
                    const dr = Math.abs(dataA[i] - dataB[i]);
                    const dg = Math.abs(dataA[i + 1] - dataB[i + 1]);
                    const db = Math.abs(dataA[i + 2] - dataB[i + 2]);
                    const da = Math.abs(dataA[i + 3] - dataB[i + 3]);

                    if (dr > threshold || dg > threshold || db > threshold || da > threshold) {
                        diffPixels++;
                        const pxIndex = i / 4;
                        const x = pxIndex % w;
                        const y = Math.floor(pxIndex / w);
                        if (x < minX) minX = x;
                        if (x > maxX) maxX = x;
                        if (y < minY) minY = y;
                        if (y > maxY) maxY = y;

                        // Destaca pixel alterado em magenta vibrante (#ff0055)
                        out[i] = 255;
                        out[i + 1] = 0;
                        out[i + 2] = 85;
                        out[i + 3] = 255;
                    } else {
                        // Mantém imagem B esmaecida ao fundo para contexto visual
                        out[i] = Math.round(dataB[i] * 0.35 + 15);
                        out[i + 1] = Math.round(dataB[i + 1] * 0.35 + 20);
                        out[i + 2] = Math.round(dataB[i + 2] * 0.35 + 30);
                        out[i + 3] = 255;
                    }
                }

                ctxD.putImageData(diffImg, 0, 0);
                if (maxX >= minX && maxY >= minY) {
                    ctxD.strokeStyle = '#00e5ff';
                    ctxD.lineWidth = 2;
                    ctxD.strokeRect(
                        Math.max(0, minX - 2),
                        Math.max(0, minY - 2),
                        Math.min(w, maxX - minX + 4),
                        Math.min(h, maxY - minY + 4)
                    );
                }

                const dataUrl = canvasDiff.toDataURL('image/png');
                const diffBase64 = dataUrl.replace(/^data:image\\/png;base64,/, '');
                const diffPct = totalPixels > 0 ? Number(((diffPixels / totalPixels) * 100).toFixed(4)) : 0;

                return {
                    width: w,
                    height: h,
                    total_pixels: totalPixels,
                    diff_pixels: diffPixels,
                    diff_percentage: diffPct,
                    identical_visual: diffPixels === 0,
                    changed_bounding_box: maxX >= minX ? {
                        x: minX,
                        y: minY,
                        width: maxX - minX + 1,
                        height: maxY - minY + 1,
                    } : null,
                    diff_image_base64: diffBase64,
                };
            }
            """,
            [b64_a, b64_b],
        )

        await browser.close()

    diff_b64 = diff_eval.pop("diff_image_base64", "")
    diff_bytes = base64.b64decode(diff_b64) if diff_b64 else b""

    return {
        "status": "success",
        "viewport": viewport_name,
        "theme": theme,
        "structural_diff": structural,
        "visual_diff": {
            **diff_eval,
            "diff_image_base64": diff_b64,
        },
        "diff_screenshot_bytes": diff_bytes,
    }

