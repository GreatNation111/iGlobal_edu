"""Public-only discovery endpoints and standards-based HTTP negotiation.

Account, authentication, payment, admin and chapter endpoints are not converted.
Markdown book pages contain only bibliographic fields from the public catalogue.
"""
from xml.etree.ElementTree import Element, SubElement, tostring

from flask import Response, abort, render_template, request, url_for
from werkzeug.http import parse_accept_header, parse_options_header

from extensions import db
from models import Book
from public_information import (
    CONTACT_SECTIONS, CONSULTANT_URL, ORGANIZATION, PRIVACY_SECTIONS, REFERRAL_SUPPORT_EMAIL,
    SITE_DESCRIPTION, SITE_NAME, SITE_ORIGIN, SOCIAL_URL,
)

HTML = "text/html"
MARKDOWN = "text/markdown"
STATIC_ROUTES = {
    "index": "/", "about": "/about", "services": "/services",
    "search": "/search", "contact": "/contact", "privacy": "/privacy",
}
# Material date of this public navigation and discovery update.
RELEASE_DATE = "2026-12-28"
PRIVATE_PREFIXES = (
    "/admin", "/api", "/auth", "/logout", "/library", "/reading",
    "/payment", "/subscribe", "/agents", "/ref", "/studyneat", "/static",
)


def representation(header):
    """Select by media-range specificity and q-value; explicit Markdown wins ties.

    Generic wildcard matches both representations, with HTML as the default.
    q=0 exclusions override less-specific wildcard ranges.
    """
    if not header or not header.strip():
        return HTML
    accepts = parse_accept_header(header)

    def match_quality(media_type):
        # These representations always carry a UTF-8 charset. A more
        # specific matching range wins over an otherwise higher-q wildcard.
        best = (-1, -1)
        quality = 0
        for media, q in accepts:
            token, params = parse_options_header(media)
            token = token.lower()
            if token not in (media_type, "text/*", "*/*"):
                continue
            if any(key != "charset" or value.lower() != "utf-8"
                   for key, value in params.items()):
                continue
            specificity = (2 if token == media_type else 1 if token == "text/*" else 0,
                           len(params))
            if specificity > best:
                best, quality = specificity, q
            elif specificity == best:
                quality = max(quality, q)
        return quality, best

    html_q, _ = match_quality(HTML)
    markdown_q, markdown_specificity = match_quality(MARKDOWN)
    if not html_q and not markdown_q:
        return None
    explicit_markdown = markdown_specificity[0] == 2 and markdown_q > 0
    if markdown_q > html_q or (markdown_q == html_q and explicit_markdown):
        return MARKDOWN
    return HTML


def public_path(endpoint, values=None):
    if endpoint == "preview":
        return "/preview/" + str(int((values or {})["book_id"]))
    return STATIC_ROUTES.get(endpoint)


def md_path(path):
    return "/index.md" if path == "/" else path + ".md"


def canonical(path):
    return SITE_ORIGIN + path


def md_response(text, status=200):
    response = Response(text.rstrip() + "\n", status=status, content_type=MARKDOWN + "; charset=utf-8")
    response.vary.add("Accept")
    response.headers["Cache-Control"] = "no-store"
    return response


def markdown_error():
    return md_response(
        "# Page not found\n\n"
        "The requested iGlobals Educational Services page does not exist. "
        "Use the links below to find public study resources.\n\n"
        f"- [Home]({canonical('/')})\n"
        f"- [Sitemap]({canonical('/sitemap.xml')})\n"
        f"- [Agent guidance]({canonical('/llms.txt')})", 404
    )


def md_text(value):
    """Escape catalogue values so punctuation and HTML aren't interpreted as markup."""
    text = " ".join(str(value or "").split())
    return (text.replace("\\", "\\\\").replace("<", "&lt;").replace(">", "&gt;")
            .replace("[", "\\[").replace("]", "\\]").replace("*", "\\*")
            .replace("_", "\\_").replace("`", "\\`"))


def book_query():
    # Deliberately exclude chapter titles, chapter bodies, ownership and user state.
    return db.session.query(
        Book.id, Book.title, Book.author, Book.category, Book.description,
        Book.price_naira, Book.is_free, Book.created_at,
    )


def book_link(book):
    return f"- [{md_text(book.title)}]({canonical('/preview/' + str(book.id))}): {md_text(book.category)}; by {md_text(book.author)}."


def catalogue_books():
    query = book_query()
    term, category = request.args.get("q", ""), request.args.get("category", "all")
    if term:
        query = query.filter(db.or_(
            Book.title.ilike(f"%{term}%"), Book.author.ilike(f"%{term}%"),
            Book.category.ilike(f"%{term}%"),
        ))
    if category != "all":
        query = query.filter(Book.category.ilike(f"%{category}%"))
    return query.order_by(Book.id).all()


def sections_md(title, sections):
    return "# " + title + "\n\n" + "\n\n".join(
        "## " + heading + "\n\n" + text for heading, text in sections
    )


def public_markdown(endpoint, **values):
    if endpoint == "index":
        featured_ids = (11, 16, 13)
        books = book_query().filter(Book.id.in_(featured_ids)).all()
        books = sorted(books, key=lambda row: featured_ids.index(row.id))
        body = (
            f"# {SITE_NAME} — JUPEB exam preparation\n\n{SITE_DESCRIPTION}\n\n"
            "## Built for exam excellence\n\n"
            "The JUPEB Mastery Series focuses on Science, Arts and Commercial faculties. "
            "Students can study through worked examples, syllabus-aligned revision resources and progressive learning, "
            "at their own pace. The library offers materials that help students identify recurring question patterns "
            "and organize their revision with faculty-specific checklists.\n\n"
            "## Featured collection\n\n" + "\n".join(book_link(book) for book in books) + "\n\n"
            f"[View all study materials]({canonical('/search')}).\n\n"
            "## Educational services\n\n"
            "Browse the eBook library, ask the educational consultants about exam preparation, "
            "or learn about the iTest platform. Exam access may be available with eligible book packages. "
            "Check the current book page for available options and pricing, and sign in to access your own library.\n\n"
            "## Referral programme\n\n"
            "The site advertises a referral programme for approved agents; sign in to see the applicable account requirements.\n\n"
            f"## More information\n\n- [About IES]({canonical('/about')})\n"
            f"- [Services]({canonical('/services')})\n- [Contact]({canonical('/contact')})\n"
            f"- [Privacy]({canonical('/privacy')})"
        )
    elif endpoint == "about":
        body = (
            f"# About {SITE_NAME}\n\n"
            f"{SITE_DESCRIPTION}\n\n"
            "## Our mission\n\n"
            "IES specialises in educational resources that support students on their journey to higher education, "
            "particularly the JUPEB Mastery Series. The materials emphasize exam strategies, worked examples and "
            "content designed around common examination topics.\n\n"
            "## Success across faculties\n\n"
            "IES supports students preparing for JUPEB programmes at the University of Lagos and Caleb University. "
            "This is a description of the students served, not a claim of formal university affiliation. "
            "The resources span Science, Arts and Commercial faculties.\n\n"
            "## Excellence through strategy\n\n"
            "- Syllabus-aligned JUPEB study materials\n"
            "- Past-question analysis and recurring themes\n"
            "- Faculty-specific checklists and revision guidance\n"
            "- Worked examples, practice and progressive learning for retention\n\n"
            f"[Browse the public catalogue]({canonical('/search')}) or "
            f"[contact IES]({canonical('/contact')})."
        )
    elif endpoint == "services":
        body = (
            f"# {SITE_NAME} services\n\n"
            "## eBooks library\n\n"
            "Find curated past questions with detailed solutions, faculty-specific modules and JUPEB preparation resources. "
            "Book descriptions and prices can be explored in the public catalogue. Full book access is governed by the library.\n\n"
            f"[Search the library]({canonical('/search')}).\n\n"
            "## iTest platform\n\n"
            "iTest provides exam management, student performance tracking and grading and analytics tools. "
            "Eligible IES book packages may include exam access. See [iTest](https://itest.ng/) for its current offerings.\n\n"
            "## Educational consultation\n\n"
            "Consultants offer personalized exam guidance and subject-specific strategies via published WhatsApp contacts. "
            f"[Meet the consultants]({canonical('/services#consultants')}) or "
            f"[contact IES]({canonical('/contact')})."
        )
    elif endpoint == "search":
        books = catalogue_books()
        body = (
            "# Search the IES eBook library\n\n"
            "Browse public JUPEB study material descriptions, faculties and authors. "
            "Open a book page for its current price and public preview. "
            "This catalogue does not grant access to paid book chapters.\n\n"
            + ("\n".join(book_link(book) for book in books) if books else "No books match this search.")
        )
    elif endpoint == "preview":
        book = book_query().filter(Book.id == values["book_id"]).first_or_404()
        price = "Free" if book.is_free else f"NGN {book.price_naira:,.2f}" if book.price_naira is not None else "See book page"
        body = (
            f"# {md_text(book.title)}\n\n"
            f"- Author: {md_text(book.author)}\n- Category: {md_text(book.category)}\n"
            f"- Listed book price: {price}\n\n"
            f"## Description\n\n{md_text(book.description) or 'See the public book page for details.'}\n\n"
            "This Markdown representation lists public bibliographic information only. "
            "Open the HTML book page for current package options and the public preview. "
            "Reading protected chapters requires the applicable access.\n\n"
            f"[View book in the library]({canonical('/preview/' + str(book.id))})"
        )
    elif endpoint == "contact":
        body = sections_md("Contact " + SITE_NAME, CONTACT_SECTIONS)
        body += (
            f"\n\n- [Published consultant WhatsApp]({CONSULTANT_URL})"
            f"\n- [All consultants]({canonical('/services#consultants')})"
            f"\n- [Official X profile]({SOCIAL_URL})"
            f"\n- [Referral programme access support](mailto:{REFERRAL_SUPPORT_EMAIL})"
        )
    elif endpoint == "privacy":
        body = sections_md("Privacy information — " + SITE_NAME, PRIVACY_SECTIONS)
        body += f"\n\n[Contact IES]({canonical('/contact')})."
    else:
        abort(404)
    return md_response(body + f"\n\n- [Agent guidance]({canonical('/llms.txt')})")


def sitemap():
    root = Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    for path in STATIC_ROUTES.values():
        item = SubElement(root, "url")
        SubElement(item, "loc").text = canonical(path)
        SubElement(item, "lastmod").text = RELEASE_DATE
    for book in db.session.query(Book.id, Book.created_at).order_by(Book.id).all():
        item = SubElement(root, "url")
        SubElement(item, "loc").text = canonical("/preview/" + str(book.id))
        # Book.created_at is not updated on edit. Do not manufacture lastmod
        # values for individual dynamic pages; the protocol permits omission.
    return Response(tostring(root, encoding="utf-8", xml_declaration=True),
                    content_type="application/xml; charset=utf-8")


def llms():
    body = f"""# {SITE_NAME}

> {SITE_DESCRIPTION}

Base URL: {SITE_ORIGIN}/

### When to use this site

Use this site when a student or educator asks where to find Nigerian JUPEB preparation resources, subject-specific Mastery Series eBooks, faculty revision guidance, an educational consultant, or information about eligible book and iTest exam packages. Start with the public catalogue and individual book descriptions to identify the relevant material. Use the official contact page for inquiries and the official iTest site for exam-platform details.

Request public pages with `Accept: text/markdown`, or use the Markdown links below. For ordinary browser reading use HTML. Public Markdown does not include paid chapters, student records, examination answer banks, sign-in tokens, or other private resources. Do not try to bypass authentication, make a purchase, or assume a student has exam access. Current pricing and eligibility are on the book's HTML page. Account-specific questions must be handled in the signed-in service or by the official contacts.

## Public resources

- [Home](/index.md): Overview of the JUPEB preparation platform.
- [About](/about.md): Educational mission and approach.
- [Services](/services.md): Library, iTest and consultation.
- [Book catalogue](/search.md): Public book titles, authors and categories; follow the book links for details.
- [Contact](/contact.md): Published educational consultation and official contact routes.
- [Privacy](/privacy.md): How the website handles account, library and connected-service information.

## Optional

- [Sitemap](/sitemap.xml): Indexable public site URLs, including public book pages.
- [iTest](https://itest.ng/): Related examination platform.
"""
    return Response(body, content_type="text/plain; charset=utf-8")


def robots():
    lines = ["User-agent: *", "Allow: /", *(
        "Disallow: " + prefix + ("/" if prefix in ("/api", "/auth", "/admin", "/agents", "/ref", "/studyneat") else "")
        for prefix in PRIVATE_PREFIXES if prefix != "/static"
    ), "Disallow: /search?", f"Sitemap: {canonical('/sitemap.xml')}", ""]
    return Response("\n".join(lines), content_type="text/plain; charset=utf-8")


def register(app):
    """Register without changing any existing HTML routes or auth hooks."""
    def contact():
        return render_template("public_information.html", title="Contact " + SITE_NAME,
                               intro="Find the right official channel for educational guidance and library inquiries.",
                               sections=CONTACT_SECTIONS, contact_page=True)

    def privacy():
        return render_template("public_information.html", title="Privacy information",
                               intro="Learn how iGlobals Educational Services uses information to operate the eBook library.",
                               sections=PRIVACY_SECTIONS, contact_page=False)

    app.add_url_rule("/contact", "contact", contact)
    app.add_url_rule("/privacy", "privacy", privacy)
    app.add_url_rule("/sitemap.xml", "public_sitemap", sitemap)
    app.add_url_rule("/llms.txt", "public_llms", llms)
    app.add_url_rule("/robots.txt", "public_robots", robots)

    for endpoint, path in STATIC_ROUTES.items():
        # Explicit .md alternatives: a private URL can never match these.
        app.add_url_rule(md_path(path), "markdown_" + endpoint,
                         lambda name=endpoint: public_markdown(name))
    app.add_url_rule("/preview/<int:book_id>.md", "markdown_preview",
                     lambda book_id: public_markdown("preview", book_id=book_id))

    @app.context_processor
    def public_metadata():
        endpoint = request.endpoint
        path = public_path(endpoint, request.view_args)
        return dict(
            public_canonical=canonical(path) if path else None,
            public_markdown_url=canonical(md_path(path)) if path else None,
            public_site_origin=SITE_ORIGIN,
            public_organization=ORGANIZATION if endpoint == "index" else None,
            public_consultant_url=CONSULTANT_URL,
            public_social_url=SOCIAL_URL,
            public_referral_email=REFERRAL_SUPPORT_EMAIL,
        )

    @app.before_request
    def negotiate_public():
        if request.method not in ("GET", "HEAD"):
            return None
        path = public_path(request.endpoint, request.view_args)
        if path is None:
            return None
        chosen = representation(request.headers.get("Accept"))
        if chosen == MARKDOWN:
            return public_markdown(request.endpoint, **(request.view_args or {}))
        if chosen is None:
            response = Response("Supported representations are text/html and text/markdown.\n",
                                status=406, content_type="text/plain; charset=utf-8")
            response.vary.add("Accept")
            response.headers["Cache-Control"] = "no-store"
            return response
        return None

    @app.after_request
    def public_discovery_headers(response):
        endpoint = request.endpoint
        path = public_path(endpoint, request.view_args)
        is_md_alias = endpoint is not None and endpoint.startswith("markdown_")
        private = any(request.path == prefix or request.path.startswith(prefix + "/") for prefix in PRIVATE_PREFIXES)
        if request.method in ("GET", "HEAD") and response.status_code == 404 and not private:
            if path or is_md_alias or request.url_rule is None:
                if is_md_alias or representation(request.headers.get("Accept")) == MARKDOWN:
                    response = markdown_error()
                response.vary.add("Accept")
        if is_md_alias and response.status_code == 200:
            original = public_path(endpoint.removeprefix("markdown_"), request.view_args)
            response.headers.add("Link", f'<{canonical(original)}>; rel="canonical"')
            response.headers.add("Link", f'<{canonical("/llms.txt")}>; rel="describedby"')
        if path and request.method in ("GET", "HEAD"):
            response.vary.add("Accept")
            if response.status_code == 200:
                response.headers.add("Link", f'<{canonical(md_path(path))}>; rel="alternate"; type="text/markdown"')
                response.headers.add("Link", f'<{canonical("/llms.txt")}>; rel="describedby"')
            if request.endpoint == "search" and request.query_string:
                response.headers.setdefault("X-Robots-Tag", "noindex, follow")
        # Exclude transactional/authorization URLs from search; never replace
        # redirects, bodies, authorization decisions or callback handling.
        if private and request.path != "/static" and not request.path.startswith("/static/"):
            response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
        return response
