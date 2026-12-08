# Known limitations

Parts that do not fully work, and why. Updated as the project evolves.

- **Emploi.ma is switched off by default.** The site answers every automated request with a Cloudflare challenge (HTTP 403), and we do not evade bot protection. The parser exists but was written against a reconstructed sample page, not verified live markup. To revive it: save a real results page from a browser as `tests/fixtures/emploi_ma/listing.html`, adjust `parse` if the markup differs, and enable it in your profile.
- **Rekrute.com is switched off by default.** The site returns HTTP 403 to non-browser clients and its robots.txt disallows the search page for AI agents, so we do not scrape it. The parser exists but was written against a reconstructed sample page, not verified live markup. To revive it, save a real results page from a browser as `tests/fixtures/rekrute/listing.html` and check the selectors in `parse`.
