"""Testes unitários do recorte de elemento (`app.screen_renderer.render_screen_element`).

Puro unitário: chama a coroutine diretamente com `asyncio.run`, sem HTTP, sem
banco e sem Pillow — as dimensões do PNG são lidas do cabeçalho IHDR
(bytes 16:24).
"""

import asyncio
import base64
import struct

from app.screen_renderer import render_screen_element

BOX_HTML = (
    '<div style="width:1200px;height:800px">'
    '<div id="box" style="width:300px;height:470px;background:#0af">x</div>'
    "</div>"
)

# Contrato de sucesso da linha 11 do plano + os dois aliases mantidos por compatibilidade
SUCCESS_KEYS = {
    "status",
    "selector",
    "box",
    "screenshot_bytes",
    "image_base64",
    "image_data_uri",
    "viewport",
    "theme",
    "png_bytes",
    "element",
}
FAILURE_KEYS = {"status", "error", "error_code"}


def _png_size(png: bytes) -> tuple[int, int]:
    """Lê width/height do cabeçalho IHDR de um PNG."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n", "bytes não são um PNG"
    return struct.unpack(">II", png[16:24])


def test_success_contract_and_clip_matches_element_size():
    result = asyncio.run(render_screen_element(BOX_HTML, "#box"))
    # chave exata do contrato de sucesso (8 exigidas + 2 aliases)
    assert set(result) == SUCCESS_KEYS, sorted(result)
    assert result["status"] == "success", result
    assert result["selector"] == "#box"
    assert result["theme"] == "light"

    # PNG bate com o tamanho declarado do elemento e é menor que a viewport 1440×900
    width, height = _png_size(result["screenshot_bytes"])
    assert (width, height) == (300, 470), (width, height)
    assert width < 1440 and height < 900, (width, height)

    # box descreve o retângulo capturado (CSS pixels) e casa com o PNG
    box = result["box"]
    assert set(box) == {"x", "y", "width", "height"}, box
    assert all(isinstance(box[k], float) for k in ("x", "y", "width", "height")), box
    assert box["width"] == width, (box, width)
    assert box["height"] == height, (box, height)

    # base64/image_data_uri coerentes com os bytes do PNG
    assert isinstance(result["image_base64"], str)
    assert base64.b64decode(result["image_base64"]) == result["screenshot_bytes"]
    assert result["image_data_uri"].startswith("data:image/png;base64,")
    assert result["image_data_uri"] == f"data:image/png;base64,{result['image_base64']}"

    # aliases
    assert result["png_bytes"] is result["screenshot_bytes"]
    assert result["element"] == result["box"]

    # viewport da tool
    assert result["viewport"] == {"name": "desktop", "width": 1440, "height": 900}, result


def test_missing_selector_returns_error_dict_without_raising():
    # Não pode levantar exceção: dict de falha com `error` como string
    result = asyncio.run(render_screen_element(BOX_HTML, "#nope"))
    assert set(result) == FAILURE_KEYS, sorted(result)
    assert result["status"] == "error", result
    assert isinstance(result["error"], str), result
    assert result["error"] == "selector não encontrado", result
    assert result["error_code"] == "selector_not_found", result
    assert "screenshot_bytes" not in result and "png_bytes" not in result, result


def test_hidden_selector_returns_element_not_visible():
    html = '<div id="hidden" style="display:none;width:100px;height:50px">x</div>'
    result = asyncio.run(render_screen_element(html, "#hidden"))
    assert set(result) == FAILURE_KEYS, sorted(result)
    assert result["status"] == "error", result
    assert isinstance(result["error"], str), result
    assert result["error"] == "elemento não visível", result
    assert result["error_code"] == "element_not_visible", result


def test_padding_expands_the_capture():
    plain = asyncio.run(render_screen_element(BOX_HTML, "#box"))
    padded = asyncio.run(render_screen_element(BOX_HTML, "#box", padding=16))
    assert plain["status"] == "success", plain
    assert padded["status"] == "success", padded
    plain_w, plain_h = _png_size(plain["screenshot_bytes"])
    padded_w, padded_h = _png_size(padded["screenshot_bytes"])
    assert padded_w > plain_w, (padded_w, plain_w)
    assert padded_h > plain_h, (padded_h, plain_h)
    # box do recorte com padding é maior que o do elemento nu
    assert padded["box"]["width"] > plain["box"]["width"], (padded["box"], plain["box"])
    assert padded["box"]["height"] > plain["box"]["height"], (padded["box"], plain["box"])
    # box segue casando com o PNG capturado
    assert padded["box"]["width"] == padded_w, (padded["box"], padded_w)
    assert padded["box"]["height"] == padded_h, (padded["box"], padded_h)


def test_mobile_viewport_is_returned():
    result = asyncio.run(render_screen_element(BOX_HTML, "#box", viewport_name="mobile"))
    assert result["status"] == "success", result
    assert result["viewport"] == {"name": "mobile", "width": 375, "height": 812}, result


def test_custom_dimensions_are_honoured():
    result = asyncio.run(render_screen_element(BOX_HTML, "#box", custom_width=500, custom_height=400))
    assert result["status"] == "success", result
    assert result["viewport"] == {"name": "desktop", "width": 500, "height": 400}, result


def test_dark_theme_succeeds():
    result = asyncio.run(render_screen_element(BOX_HTML, "#box", theme="dark"))
    assert result["status"] == "success", result
    assert result["theme"] == "dark", result
    assert result["screenshot_bytes"][:8] == b"\x89PNG\r\n\x1a\n", result
