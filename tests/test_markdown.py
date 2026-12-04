"""Markdown to whitelisted HTML rendering."""

from __future__ import annotations

import re

from app.markdown import ALLOWED_TAGS, markdown_to_html

TAG_PATTERN = re.compile(r"</?([a-zA-Z0-9]+)")


def _tags(html: str) -> set[str]:
    return {match.lower() for match in TAG_PATTERN.findall(html)}


def test_renders_headings_lists_and_inline_markup():
    html = markdown_to_html(
        "# 标题\n\n"
        "## 小节\n\n"
        "- 条目一\n"
        "- 条目二\n\n"
        "1. 第一步\n"
        "2. 第二步\n\n"
        "正文 **加粗** 与 *斜体* 以及 `代码`。\n\n"
        "> 引用段落\n\n"
        "---\n\n"
        "```\nprint('ok')\n```"
    )

    assert "<h1>标题</h1>" in html
    assert "<h2>小节</h2>" in html
    assert "<ul><li>条目一</li><li>条目二</li></ul>" in html
    assert "<ol><li>第一步</li><li>第二步</li></ol>" in html
    assert "<strong>加粗</strong>" in html
    assert "<em>斜体</em>" in html
    assert "<code>代码</code>" in html
    assert "<blockquote><p>引用段落</p></blockquote>" in html
    assert "<hr />" in html
    assert "<pre><code>print('ok')</code></pre>" in html
    assert _tags(html) <= ALLOWED_TAGS


def test_raw_html_is_escaped_not_rendered():
    html = markdown_to_html('<img src=x onerror="alert(1)">\n\n<script>alert(2)</script>')

    assert "<img" not in html
    assert "<script" not in html
    assert "&lt;script&gt;" in html
    assert "&lt;img" in html
    assert _tags(html) <= ALLOWED_TAGS


def test_unsafe_link_schemes_are_dropped():
    html = markdown_to_html("[点我](javascript:alert(1)) 与 [官网](https://example.org/policy)")

    assert "javascript:" not in html
    assert '<a href="https://example.org/policy"' in html
    assert "点我" in html


def test_link_attributes_are_hardened():
    html = markdown_to_html("[官网](https://example.org/policy)")

    assert 'rel="noopener nofollow"' in html


def test_empty_source_returns_empty_string():
    assert markdown_to_html("") == ""
    assert markdown_to_html("   \n  ") == ""
