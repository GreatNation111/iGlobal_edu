# Public agent discovery

The existing Flask site continues to return normal HTML to browsers. The
public index, about, services, search, book preview, contact, and privacy
routes support HTTP content negotiation. Request `Accept: text/markdown`
for a Markdown representation, or `Accept: text/html` for the original
HTML. The server honors media-range specificity and quality values, and
provides explicit Markdown alternatives linked from each HTML document.

Book Markdown includes **only public catalogue metadata**; it never loads
chapter content, purchase records, or user data. It is not a means to read
protected books. Login, redirect, callback, payment, chapter, admin, and
server-to-server endpoints retain their existing behavior. The external ICA
login is a transactional, non-indexable page, not a marketing page. It
retains its redirect and requires JavaScript on the external identity site.

The sitemap includes the public catalogue's book URLs. Static page dates
represent this actual content release. Per-book lastmod is omitted rather
than using an unreliable timestamp: the existing Book model records creation,
but not last modification. Update static dates when changing those pages.

The contact and privacy pages use verified published contacts and concrete
application behavior. The corporate contact street address, formal privacy
retention schedule, and legal policy details require the organisation's
confirmation; do not invent these. Country-only organization schema reflects
the Nigeria-focused service and published country-code contacts.

## Verification

Run locally:

```sh
python -m unittest discover -s tests -v
```

On the deployment domain:

```sh
curl -sS -L -i -H 'Accept: text/markdown' https://iglobalseducationalservices.org/
curl -sS -L -i -H 'Accept: text/html' https://iglobalseducationalservices.org/
curl -sS -L -i -H 'Accept: text/markdown' https://iglobalseducationalservices.org/__ora-404-probe-ok8j2bpl
curl -sS -L https://iglobalseducationalservices.org/llms.txt
curl -sS -L https://iglobalseducationalservices.org/sitemap.xml
```

Expect 200 for both homepage representations, proper MIME types and
`Vary: Accept` (and existing cookie variance where applicable), and a genuine
404 with a Markdown body linking to sitemap and guidance. Verify all sitemap
URLs and all linked Markdown alternatives. Ensure protected routes retain
their original redirects or access-denial responses.
