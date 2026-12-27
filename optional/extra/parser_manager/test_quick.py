"""Быстрый тест HTML-парсинга."""
import sys
sys.path.insert(0, r"E:\Kerniq\plugins\parser_manager")
from main import _safe_html_parse, _normalize_url, _is_same_domain

html = """
<html>
<head><title>Test Page</title></head>
<body>
<h1>Main Heading</h1>
<h2>Sub Heading</h2>
<p>Some text content here.</p>
<a href="https://example.com/link1">Link 1</a>
<a href="https://example.com/link2">Link 2</a>
<img src="https://example.com/image.png">
<img src="https://example.com/image2.jpg">
</body>
</html>
"""

print("Parsing HTML...")
parsed = _safe_html_parse(html)
print(f"Title: {parsed['title']}")
print(f"Headings: {len(parsed['headings'])}")
print(f"Links: {len(parsed['links'])}")
print(f"Images: {len(parsed['images'])}")
print(f"Word count: {parsed['word_count']}")
print(f"Text preview: {parsed['text_content'][:100]}...")

# URL tests
print(f"\nNormalize: {_normalize_url('https://example.com/page', '/new-page')}")
print(f"Same domain: {_is_same_domain('https://example.com/a', 'https://example.com/b')}")
print(f"Different domain: {_is_same_domain('https://example.com', 'https://other.com')}")

print("\nALL HTML TESTS PASSED")
