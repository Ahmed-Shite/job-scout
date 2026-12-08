# Known limitations

Parts that do not fully work, and why. Updated as the project evolves.

- **Emploi.ma is switched off by default.** The site answers every automated request with a Cloudflare challenge (HTTP 403), and we do not evade bot protection. The parser exists but was written against a reconstructed sample page, not verified live markup. To revive it: save a real results page from a browser as `tests/fixtures/emploi_ma/listing.html`, adjust `parse` if the markup differs, and enable it in your profile.
- **Rekrute.com is switched off by default.** The site returns HTTP 403 to non-browser clients and its robots.txt disallows the search page for AI agents, so we do not scrape it. The parser exists but was written against a reconstructed sample page, not verified live markup. To revive it, save a real results page from a browser as `tests/fixtures/rekrute/listing.html` and check the selectors in `parse`.
- **Welcome to the Jungle is switched off by default.** Its sitemaps are public, but job pages answer HTTP 403 to non-browser clients, and we do not use the site's private search backend. The parser reads schema.org `JobPosting` data and is tested on hand-built samples; it will work again if the site reopens job pages to plain HTTP clients.
- **JobSpy: Google Jobs returned nothing** in live testing (Indeed, LinkedIn and Glassdoor worked). The source logs a warning and keeps the other sites' results. JobSpy scrapes third-party sites, so individual sites can break at any time.
- **The Muse is switched off by default.** Its public API answered HTTP 403 (Cloudflare challenge) from the build machine. The plugin follows the documented API shape with a hand-made sample; enable it in your profile if the API answers from your network.
