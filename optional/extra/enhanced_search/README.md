# Enhanced Search Plugin

A Kerniq plugin for search. Fast HTTP engines run first. When a bot wall answers, the plugin opens a normal Chrome, Chromium, or Edge window — never headless — waits, and reads the page. If a check is on screen, the window stays open so a person can pass it.

The Kerniq site filter still applies. A blocked address is not shown to the model, from this plugin or from any other web result.

## Features

### 🔎 Multi-Search (multi_search)
Parallel search across **all available search engines** simultaneously:
- **SearXNG** — meta-searcher aggregating results from Google, Bing, DuckDuckGo, Yandex
- **Brave Search** — HTML and JSON API with User-Agent rotation
- **Yandex** — for Russian-language search (critical for Avito, local listings)
- **DuckDuckGo Fallback** — backup engine with endpoint rotation

Features:
- Removes duplicates between engines
- Sorts by relevance (title match prioritized)
- Shows which engine each result came from
- Configurable custom User-Agent

### 🔗 Deep Fetch (deep_fetch)
Smart page fetch. One normal request first. On a bot wall, 403, or 429, opens a visible window and reads the cleaned text. User-Agent rotation does not pass those checks.

### 🛒 Avito Search (avito_search)
Specific Avito search via search engines:
- `site:avito.ru` search via SearXNG/Yandex/Google
- **Price extraction** from snippet (₽, thousands)
- **City detection** from listing URL
- Price range filtering (`price_min`, `price_max`)
- City-specific search

### 💬 Ixbt Search (ixbt_search)
Specific search on forum.ixbt.com:
- GPU discussion threads, seller reviews
- Fraudster warnings
- Model discussions and hardware issues

## Installation

1. Copy the `enhanced_search` folder into `plugins/`:
```bash
cp -r plugins/enhanced_search /path/to/kerniq/plugins/
```

2. Restart Kerniq:
```bash
kerniq plugins validate
kerniq plugins list
```

3. Configure via UI or CLI:
- Enable/disable engines
- Custom User-Agent
- Max results
- Request timeout

## Settings

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| enable_searxng | boolean | true | Enable SearXNG engine |
| enable_brave | boolean | true | Enable Brave Search |
| enable_yandex | boolean | true | Enable Yandex |
| default_max_results | int | 10 | Default results (3-50) |
| request_timeout | float | 25.0 | Request timeout in seconds |
| use_browser_window | boolean | true | Open a visible window when a request is blocked. Never headless. |
| browser_delay | float | 2.0 | Pause before the window opens and again before reading. |
| challenge_wait | float | 40 | Seconds the window stays up so a person can pass a check. |
| custom_user_agent | string | "" | Custom User-Agent. Empty uses a normal browser. |

## Usage Examples

### Search via all engines:
```
multi_search(query="RTX 3060 12GB used", engines=["all"], max_results=15)
```

### Yandex only for Russian-language search:
```
multi_search(query="RTX 3060 video card Bryansk", engines=["yandex"])
```

### Avito search by city with price filter:
```
avito_search(
    query="RTX 3060 12GB",
    city="Bryansk",
    price_max=25000
)
```

### Page fetching with UA rotation:
```
deep_fetch(url="https://example.com", retry_count=3, user_agent="")
```

## Architecture

```
plugins/enhanced_search/
├── manifest.toml           # Plugin metadata
├── main.py                 # Entry-point (Plugin class)
├── README.md               # Documentation
├── engines/                # Search engines
│   ├── __init__.py
│   ├── base.py             # Base SearchEngine class
│   ├── searxng.py          # SearXNG (meta-searcher)
│   ├── brave.py            # Brave Search
│   ├── yandex.py           # Yandex
│   └── ddg_fallback.py     # DuckDuckGo fallback
├── parsers/                # Specific parsers
│   ├── __init__.py
│   ├── avito.py            # Avito site-search parser
│   ├── ixbt.py             # ixbt.com parser
│   └── drom.py             # Drom.ru parser
└── tools/                  # Agent tools
    ├── __init__.py
    ├── multi_search.py     # multi_search tool
    ├── deep_fetch.py       # deep_fetch tool
    ├── avito_specific.py   # avito_search tool
    └── ixbt_specific.py    # ixbt_search tool
```

## Block Bypass (How It Works)

1. **User-Agent rotation** — each request uses a different UA from the browser pool
2. **Multi-engine** — if one search engine blocks, another may return results
3. **SearXNG meta-search** — aggregates Google, Bing, Yandex results in one response
4. **Site-search via engines** — `site:avito.ru` works even when direct Avito requests are blocked by Cloudflare

## Security

- All URLs are checked for private/local addresses
- No access to host filesystem
- All requests go only to public HTTP(S) resources
- Default timeout is 25 seconds per engine
