"""Web search encoding and page cleaning."""

from datetime import datetime

from Kerniq.core.agent import compose_system_prompt, stamp_current_date, stamp_messages_date
from Kerniq.interfaces.models import Message, MessageRole
from Kerniq.tools.web_search import WebSearchTool, clean_html, clip_cleaned


PAGE = """
<html><head><title>Kernels</title>
<script>app.ts</script>
<style>.x { color: red }</style>
<meta property="og:image" content="https://cdn.example.com/photo.jpg">
</head>
<body>
<div class="ad-banner">BUY NOW</div>
<div class="cookie-consent">accept cookies</div>
<div class="additional">keep additional</div>
<article><p>Real article about kernels.</p></article>
<img src="https://cdn.example.com/photo.jpg" width="800">
<img src="https://cdn.example.com/pixel.gif" width="1" height="1">
<img src="/icons/favicon.ico">
</body></html>
"""


def test_url_encode_basic():
    from Kerniq.tools.web_search import _url_encode

    assert _url_encode("hello world") == "hello+world"
    assert " " not in _url_encode("a b")
    assert _url_encode("c++") == "c%2B%2B"


def test_web_search_disabled():
    import asyncio

    async def _run():
        tool = WebSearchTool(enabled=False)
        r = await tool.execute({"query": "test", "tool_call_id": "1"}, None)
        assert r.status == "error"
        assert r.error == "DISABLED"

    asyncio.run(_run())


def test_clean_drops_script_metadata_and_ads():
    text, images = clean_html(PAGE, strip_ads=True, page_url="https://example.com/docs")
    assert "app.ts" not in text
    assert "color: red" not in text
    assert "BUY NOW" not in text
    assert "accept cookies" not in text
    assert "keep additional" in text
    assert "Real article about kernels." in text
    assert text.startswith("Kernels")
    assert "https://cdn.example.com/photo.jpg" in images
    assert all("pixel" not in item and "favicon" not in item for item in images)


def test_ads_stay_when_the_switch_is_off():
    text, _images = clean_html(PAGE, strip_ads=False, page_url="https://example.com/docs")
    assert "BUY NOW" in text
    assert "app.ts" not in text


def test_limit_counts_cleaned_text_not_the_html():
    html = "<script>" + ("A" * 8000) + "</script><p>" + ("B" * 80) + "</p>"
    text, _images = clean_html(html, strip_ads=True, page_url="https://example.com")
    assert "A" not in text
    assert "B" * 80 in text
    clipped = clip_cleaned(text, 40)
    assert "B" in clipped
    assert "A" not in clipped
    assert len(clipped) <= 40 + len("\n…[truncated]")


def test_search_drops_sponsored_hits():
    html = """
    <div class="result result--ad"><a class="result__a" href="http://ad.example">Ad title</a>
    <a class="result__snippet">buy</a></div>
    <div class="result"><a class="result__a" href="http://real.example">Real title</a>
    <td class="result__snippet">facts</td></div>
    """
    tool = WebSearchTool()
    assert tool.strip_ads is True
    rows = tool._parse_ddg_html(html, 5)
    assert [row["title"] for row in rows] == ["Real title"]
    tool.strip_ads = False
    rows = tool._parse_ddg_html(html, 5)
    assert "Ad title" in [row["title"] for row in rows]


def test_every_prompt_gets_today_and_not_a_clock():
    today = datetime.now().astimezone().date().isoformat()
    text = compose_system_prompt("OPERATOR", lang="en", mode="act")
    assert text.startswith("You are Kerniq")
    assert f"Current date: {today}." in text
    assert "not a clock time" in text
    assert "Текущая дата" not in text
    stale = text.replace(today, "1999-01-01")
    fresh = stamp_current_date(stale)
    assert today in fresh
    assert "1999-01-01" not in fresh
    messages = [Message(role=MessageRole.SYSTEM, content=stale), Message(role=MessageRole.USER, content="hi")]
    stamp_messages_date(messages)
    assert today in messages[0].content
    assert messages[0].content.count("Current date:") == 1
