# Web tool pack

`web_search` and `fetch_url`.

Search returns titles, URLs, and snippets. Sponsored hits are dropped unless Strip ads is off.

`fetch_url` returns cleaned page text, not HTML. Scripts, styles, and metadata are removed before the model sees the page. The character limit is that cleaned text, not the raw document. Strip ads is on by default and cuts advertisement, sponsor, and cookie-banner blocks. Turn it off on the tool to keep them. If the loaded model can see images, pictures from the page are attached with the result.

Timeouts, result counts, and the character limit are tool settings.
