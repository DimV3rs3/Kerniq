"""Site filter: http(s) hosts only, before a page reaches the model."""

from Kerniq.tools.site_filter import (
    SitePolicy,
    denied_reason,
    host_matches,
    host_of,
    parse_rules,
    redact_urls,
    scrub_output,
)


def test_domain_blocks_itself_and_subdomains_only():
    policy = SitePolicy(enabled=True, mode="deny", rules=("4chan.org",))
    assert host_matches("4chan.org", "4chan.org")
    assert host_matches("www.4chan.org", "4chan.org")
    assert host_matches("a.b.4chan.org", "4chan.org")
    assert not host_matches("not4chan.org", "4chan.org")
    assert denied_reason("https://www.4chan.org/a", policy)
    assert denied_reason("https://not4chan.org/a", policy) == ""


def test_rules_ignore_scheme_port_and_case():
    assert parse_rules(" https://Example.COM:443/path , *.News.Example.com ") == (
        "example.com",
        "news.example.com",
    )


def test_idn_and_ipv6_are_exact_where_required():
    rules = parse_rules("пример.рф\n2001:db8::1")
    assert host_matches(host_of("https://пример.рф/a"), rules[0])
    assert host_matches(host_of("https://[2001:db8::1]/a"), rules[1])
    assert not host_matches(host_of("https://[2001:db8::2]/a"), rules[1])
    assert not host_matches("2001:db8::1", "example.com")


def test_empty_allow_list_blocks_every_web_address():
    policy = SitePolicy(enabled=True, mode="allow", rules=())
    assert denied_reason("https://example.com/a", policy)
    assert denied_reason("ssh://example.com", policy) == ""
    assert denied_reason("not a url", policy) == ""


def test_mention_without_a_url_stays_and_a_url_is_redacted():
    policy = SitePolicy(enabled=True, mode="deny", rules=("example.com",))
    prose = "The article mentions example.com but the page itself is fine."
    assert redact_urls(prose, policy) == prose
    assert redact_urls("See https://example.com/a.", policy) == "See [blocked site]."


def test_blocked_page_body_is_dropped():
    policy = SitePolicy(enabled=True, mode="deny", rules=("example.com",))
    note, output = scrub_output(
        "secret body",
        {"url": "https://cdn.example.com/page", "text": "secret body", "images": [{"path": "x"}]},
        policy,
    )
    assert "secret" not in note
    assert output["blocked"] is True
    assert "text" not in output
    assert "images" not in output


def test_result_rows_lose_blocked_addresses_only():
    policy = SitePolicy(enabled=True, mode="deny", rules=("bad.example",))
    text, output = scrub_output(
        "https://bad.example/a and https://ok.example/b",
        {"results": [{"url": "https://bad.example/a"}, {"url": "https://ok.example/b"}]},
        policy,
    )
    assert output["results"] == [{"url": "https://ok.example/b"}]
    assert "bad.example" not in text
    assert "ok.example" in text


def test_filter_off_changes_nothing():
    policy = SitePolicy(enabled=False, mode="deny", rules=("example.com",))
    assert denied_reason("https://example.com", policy) == ""
    text, output = scrub_output("https://example.com", {"text": "keep"}, policy)
    assert text == "https://example.com"
    assert output == {"text": "keep"}
