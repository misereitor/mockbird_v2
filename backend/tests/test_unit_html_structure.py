"""Testes unitários do parser estrutural com posições (`app.html_structure`).

Puro unitário: sem banco, sem FastAPI, sem navegador.
"""

from app.html_structure import check_structure
from app.screen_renderer import audit_screen_rules


def test_balanced_document_has_no_issues():
    html = "<div><section><p>ok</p></section></div>"
    result = check_structure(html)
    assert result["balanced"] is True
    assert result["issues"] == []


def test_div_inside_script_string_is_ignored():
    html = '<div class="a">\n<script>var s = "<div>";</script>\n</div>'
    result = check_structure(html)
    assert result["balanced"] is True, result["issues"]


def test_div_inside_style_content_string_is_ignored():
    html = '<div class="a">\n<style>.x{content:"<div>"}</style>\n</div>'
    result = check_structure(html)
    assert result["balanced"] is True, result["issues"]


def test_html_comment_with_tags_is_ignored():
    html = "<div>\n<!-- <section><div></section> -->\n</div>"
    result = check_structure(html)
    assert result["balanced"] is True, result["issues"]


def test_stray_close_reports_exact_line():
    html = "<div>\n<p>ok</p>\n</div>\n</div>\n"
    result = check_structure(html)
    assert result["balanced"] is False
    assert len(result["issues"]) == 1
    issue = result["issues"][0]
    assert issue["rule"] == "structural_integrity"
    assert issue["severity"] == "error"
    details = issue["details"]
    assert details["tag"] == "div"
    assert details["unmatched_open"] is None
    assert details["mismatched_close"]["line"] == 4
    assert "</div>" in details["mismatched_close"]["snippet"]


def test_misnesting_names_unmatched_open_as_error():
    html = "<div><section></div>"
    result = check_structure(html)
    assert result["balanced"] is False
    issue = result["issues"][0]
    assert issue["severity"] == "error"
    details = issue["details"]
    assert details["tag"] == "section"
    assert details["opened"] == 1
    assert details["closed"] == 0
    assert "section" in issue["message"]
    assert details["unmatched_open"]["line"] == 1
    assert details["unmatched_open"]["col"] == 5
    assert details["mismatched_close"]["col"] == 14


def test_void_elements_never_unbalance():
    html = (
        "<div>"
        "<area><base><br><col><embed><hr><img src=x><input><link><meta>"
        "<param><source><track><wbr>"
        "</div>"
    )
    result = check_structure(html)
    assert result["balanced"] is True, result["issues"]


def test_self_closing_tag_does_not_leave_stack_entry():
    result = check_structure("<div><span /></div>")
    assert result["balanced"] is True, result["issues"]


def test_all_non_void_tags_are_covered_not_only_layout_ones():
    result = check_structure("<table><tbody><tr><td>x</td></tr></tbody>")
    assert result["balanced"] is False
    details = result["issues"][0]["details"]
    assert details["tag"] == "table"
    assert details["unmatched_open"]["line"] == 1


def test_snippet_is_capped_at_160_chars():
    html = "<div>" + ("x" * 500) + "</span></div>"
    result = check_structure(html)
    snippet = result["issues"][0]["details"]["mismatched_close"]["snippet"]
    assert 0 < len(snippet) <= 160


def test_2000_line_document_reports_line_1841():
    lines = ["</div>" if number == 1841 else f"<p>line {number}</p>" for number in range(1, 2001)]
    result = check_structure("\n".join(lines))
    assert result["balanced"] is False
    assert len(result["issues"]) == 1
    details = result["issues"][0]["details"]
    assert details["mismatched_close"]["line"] == 1841
    assert details["mismatched_close"]["snippet"] == "</div>"


def test_unclosed_open_at_eof_reports_position():
    result = check_structure("<div>\n<section>\n<p>x</p>")
    assert result["balanced"] is False
    details = result["issues"][0]["details"]
    assert details["tag"] == "section"
    assert details["unmatched_open"]["line"] == 2
    assert details["unmatched_open"]["snippet"] == "<section>"


def test_audit_screen_rules_reaches_fail_status_on_imbalance():
    audit = audit_screen_rules("<div><section></div>")
    assert audit["overall_status"] == "fail"
    structural = [issue for issue in audit["issues"] if issue["rule"] == "structural_integrity"]
    assert len(structural) == 1
    assert structural[0]["severity"] == "error"
    assert set(structural[0]["details"]) >= {"tag", "opened", "closed", "unmatched_open", "mismatched_close"}
    assert audit["checks"]["structural_integrity"]["status"] == "fail"
    # Compatibilidade: as chaves `tag`/`opened`/`closed` continuam no check.
    assert audit["checks"]["structural_integrity"]["tag"] == "section"
    assert audit["checks"]["structural_integrity"]["opened"] == 1
    assert audit["checks"]["structural_integrity"]["closed"] == 0
    assert audit["checks"]["structural_integrity"]["discrepancies"] == [
        {"tag": "section", "opened": 1, "closed": 0}
    ]


def test_audit_screen_rules_passes_balanced_markup():
    audit = audit_screen_rules("<div><script>var s='<div>';</script></div>")
    structural = [issue for issue in audit["issues"] if issue["rule"] == "structural_integrity"]
    assert structural == []
    assert audit["checks"]["structural_integrity"]["status"] == "pass"


def test_snippet_centers_around_col_on_long_line():
    """R6: linha longa com tag inválida próxima ao fim centraliza em col (~60 chars antes/depois)."""
    long_line = ("a" * 240) + "<broken></mismatch>" + ("b" * 240)
    result = check_structure(long_line)
    assert result["balanced"] is False
    mismatch = result["issues"][0]["details"]["mismatched_close"]
    assert mismatch is not None
    assert "</mismatch>" in mismatch["snippet"]
    assert mismatch["snippet"].startswith("…")
    assert mismatch["snippet"].endswith("…")
