"""
Description: Using Pyramid, build the HTML for the website associated with the spider results

    The site is a read-only view of what the spiders saved (see site_data.py):
      /index.html                       every site with data, and its counts
      /states/<site>.html               a site's candidates grouped by office
      /candidates/<site>/<id>.html      one candidate's filing history
      /news.html                        saved news articles, by news site
    The same Pyramid app serves two ways:
      python3 web/build_site.py serve   run locally at http://127.0.0.1:6543/
                                        (re-reads the data on every request)
      python3 web/build_site.py build   render every page above to plain HTML
                                        files in an output folder (default
                                        ./site) that any static host can serve
    Every internal link is relative to the page it is on, so a built site
    works from any folder (or straight from disk), not only at a domain root.

    Pages only ever show what was scraped; nothing is written back to the data.
LLM: claude-sonnet-5.5
"""

import argparse
import os
import posixpath
import shutil
import sys
from wsgiref.simple_server import make_server

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from pyramid.config import Configurator  # noqa: E402
from pyramid.httpexceptions import HTTPFound, HTTPNotFound  # noqa: E402
from pyramid.request import Request  # noqa: E402

from site_data import (  # noqa: E402
    CANDIDATE_ID_PATTERN,
    SITE_KEY_PATTERN,
    SiteData,
)

TEMPLATE_DIR = os.path.join(HERE, "templates")
STATIC_DIR = os.path.join(HERE, "static")
DEFAULT_STORE_DIR = "data"
DEFAULT_OUTPUT_DIR = "site"

# Dropped into a built site so a later build knows the folder is its own and
# is safe to refresh (and a mistyped --output pointing at a real folder is not).
BUILD_MARKER = ".political-poller-site"
# Everything a build creates inside its output folder; cleared before a rebuild
# so a page for a candidate who has since left the data does not linger.
BUILT_ENTRIES = ("index.html", "news.html", "search.html", "review.html", "404.html", "states", "candidates",
                 "static")


# ---------------------------------------------------------------- request helpers
"""
Description: Builds a link from the current page to a named route, written
    relative to the current page's own location (../../states/mn.html), so
    the built site works wherever it is hosted. When no route matched (the
    404 page can be shown at any depth) it falls back to a root-absolute link.
Param[in] request:  The current request
Param[in] name:     Route name ("home", "state", "candidate", "news")
Param[in] kw:       The route's placeholders, e.g. site="mn"
Param[out] url:     Link text for an href
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def rel_url(request, name: str, **kw) -> str:
    target = request.route_path(name, **kw)
    if request.matched_route is None:
        return target
    return posixpath.relpath(target, posixpath.dirname(request.path) or "/")


"""
Description: Link to a file in the static folder, relative to the current page
    (same rules as rel_url()).
Param[in] request:  The current request
Param[in] filename: File inside web/static, e.g. "site.css"
Param[out] url:     Link text for an href
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def rel_static(request, filename: str) -> str:
    target = f"/static/{filename}"
    if request.matched_route is None:
        return target
    return posixpath.relpath(target, posixpath.dirname(request.path) or "/")


"""
Description: The SiteData for this request. A static build sets
    "pp.shared_data" so every page reuses one parsed copy of the files; a
    running server builds a fresh one per request so new scrapes show up
    without a restart.
Param[in] request:  The current request
Param[out] data:    SiteData
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def get_data(request) -> SiteData:
    shared = request.registry.settings.get("pp.shared_data")
    return shared if shared is not None else SiteData(request.registry.settings["pp.store_dir"])


# ---------------------------------------------------------------- views
def home_view(request):
    return {"page_title": "Candidates and news", "sites": request.data.site_summaries()}


def state_view(request):
    site = request.matchdict["site"]
    if not request.data.candidates(site):
        raise HTTPNotFound()
    offices = request.data.offices(site)
    parties = sorted({c["party"] for g in offices for c in g["candidates"] if c["party"]}, key=str.lower)
    levels = sorted({c["office_level"] or g["office_level"] for g in offices for c in g["candidates"]
                     if c["office_level"] or g["office_level"]}, key=str.lower)
    counties = sorted({c["county"] for g in offices for c in g["candidates"] if c["county"]}, key=str.lower)
    return {
        "parties": parties,
        "levels": levels,
        "counties": counties,
        "county_coverage": request.data.county_coverage(site),
        "page_title": request.data.state_name(site),
        "site": site,
        "state": request.data.state_name(site),
        "offices": offices,
        "candidate_count": len(request.data.candidates(site)),
    }


def candidate_view(request):
    site, cid = request.matchdict["site"], request.matchdict["cid"]
    candidate = request.data.candidate(site, cid)
    if candidate is None:
        raise HTTPNotFound()
    return {
        "page_title": candidate.get("candidate_name") or "Candidate",
        "site": site,
        "candidate": candidate,
        "state": candidate.get("state") or request.data.state_name(site),
        "offices": request.data.candidate_offices(candidate),
        "mentions": request.data.mentions(site, cid),
    }


def news_view(request):
    sections = []
    for s in request.data.news_sites():
        articles = request.data.news(s)
        outlet = next((a["outlet"] for a in articles if a.get("outlet")), "")
        sections.append({"site": s, "outlet": outlet or s, "articles": articles})
    sections.sort(key=lambda sec: sec["outlet"].lower())
    return {"page_title": "News", "sections": sections}


def search_view(request):
    import json
    index = request.data.search_index()
    # Embedded as JSON for the page's script. Every "<" is written as \u003c
    # (still the same JSON), so no scraped value can close the <script>.
    payload = json.dumps(index, separators=(",", ":")).replace("<", "\\u003c")
    return {"page_title": "Search candidates", "index_json": payload, "count": len(index)}


def review_view(request):
    return {"page_title": "Records to review", "flags": request.data.review_flags()}


def root_redirect(request):
    return HTTPFound(location=request.route_path("home"))


def notfound_view(request):
    request.response.status = 404
    return {"page_title": "Page not found"}


# ---------------------------------------------------------------- app
"""
Description: Creates the Pyramid WSGI app for a store directory.
Param[in] store_dir:  Directory holding candidates_<site>.json / news_<site>.json
Param[in] shared:     True to parse each data file once and reuse it for every
    request (what a static build wants); False to re-read per request (what
    a live server wants)
Param[out] app:       A WSGI application
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def create_app(store_dir: str = DEFAULT_STORE_DIR, shared: bool = False):
    settings = {
        "pp.store_dir": store_dir,
        "pp.shared_data": SiteData(store_dir) if shared else None,
        "jinja2.autoescape": True,
    }
    with Configurator(settings=settings) as config:
        config.include("pyramid_jinja2")
        config.add_jinja2_search_path(TEMPLATE_DIR)

        config.add_request_method(get_data, "data", reify=True)
        config.add_request_method(rel_url, "rel_url")
        config.add_request_method(rel_static, "rel_static")

        config.add_static_view("static", STATIC_DIR)

        config.add_route("root", "/")
        config.add_route("home", "/index.html")
        config.add_route("state", "/states/{site:%s}.html" % SITE_KEY_PATTERN)
        config.add_route("candidate", "/candidates/{site:%s}/{cid:%s}.html" % (SITE_KEY_PATTERN, CANDIDATE_ID_PATTERN))
        config.add_route("news", "/news.html")
        config.add_route("search", "/search.html")
        config.add_route("review", "/review.html")

        config.add_view(root_redirect, route_name="root")
        config.add_view(home_view, route_name="home", renderer="index.jinja2")
        config.add_view(state_view, route_name="state", renderer="state.jinja2")
        config.add_view(candidate_view, route_name="candidate", renderer="candidate.jinja2")
        config.add_view(news_view, route_name="news", renderer="news.jinja2")
        config.add_view(search_view, route_name="search", renderer="search.jinja2")
        config.add_view(review_view, route_name="review", renderer="review.jinja2")
        config.add_notfound_view(notfound_view, renderer="notfound.jinja2")

        config.commit()
    return config.make_wsgi_app()


# ---------------------------------------------------------------- static build
"""
Description: Lists every page a static build writes, as (url path, file path
    relative to the output folder) pairs.
Param[in] data:  SiteData for the store
Param[out] pages: [(url_path, relative_file_path)]
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def page_list(data: SiteData) -> list:
    pages = [("/index.html", "index.html"), ("/news.html", "news.html"),
             ("/search.html", "search.html"), ("/review.html", "review.html")]
    for site in data.candidate_sites():
        pages.append((f"/states/{site}.html", f"states/{site}.html"))
        for candidate in data.candidates(site):
            cid = candidate["candidate_id"]
            pages.append((f"/candidates/{site}/{cid}.html", f"candidates/{site}/{cid}.html"))
    return pages


"""
Description: Renders the whole site to plain HTML files. The output folder is
    created if needed. An existing folder is only touched if it is empty or
    was made by an earlier build (it holds BUILD_MARKER); anything else is
    refused, so a wrong --output cannot overwrite someone's real files. Pages
    from an earlier build are removed first so none go stale.
Param[in] store_dir:   Directory holding the spiders' saved JSON
Param[in] output_dir:  Folder to write the site into
Param[out] written:    Relative paths of the files written
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def build_static(store_dir: str = DEFAULT_STORE_DIR, output_dir: str = DEFAULT_OUTPUT_DIR) -> list:
    if not os.path.isdir(store_dir):
        raise FileNotFoundError(
            f"Data folder {store_dir!r} not found. Run a spider first (e.g. ./sync_candidates.sh -s mn) "
            "or point --store-dir at the folder that holds candidates_<site>.json."
        )

    marker = os.path.join(output_dir, BUILD_MARKER)
    if os.path.exists(output_dir):
        if not os.path.isdir(output_dir):
            raise NotADirectoryError(f"{output_dir!r} exists and is not a folder.")
        if os.listdir(output_dir) and not os.path.exists(marker):
            raise FileExistsError(
                f"Refusing to write into {output_dir!r}: it is not empty and was not created by this "
                f"builder (no {BUILD_MARKER} file). Choose a new or empty folder with --output."
            )
        for name in BUILT_ENTRIES:
            path = os.path.join(output_dir, name)
            if os.path.isdir(path):
                shutil.rmtree(path)
            elif os.path.exists(path):
                os.remove(path)

    os.makedirs(output_dir, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as f:
        f.write("Created by web/build_site.py; safe to delete or rebuild.\n")

    app = create_app(store_dir, shared=True)
    data = SiteData(store_dir)
    written = []

    for url_path, rel_file in page_list(data):
        response = Request.blank(url_path).get_response(app)
        if response.status_int != 200:
            raise RuntimeError(f"Rendering {url_path} gave HTTP {response.status_int}")
        destination = os.path.join(output_dir, *rel_file.split("/"))
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        with open(destination, "wb") as f:
            f.write(response.body)
        written.append(rel_file)

    # A 404 page for hosts that look for one (GitHub Pages, Netlify, ...).
    response = Request.blank("/no-such-page").get_response(app)
    with open(os.path.join(output_dir, "404.html"), "wb") as f:
        f.write(response.body)
    written.append("404.html")

    shutil.copytree(STATIC_DIR, os.path.join(output_dir, "static"))
    written.extend(
        "static/" + name for name in sorted(os.listdir(STATIC_DIR))
    )
    return written


# ---------------------------------------------------------------- CLI
"""
Description: Command-line entry point: `build` writes the static site,
    `serve` runs it locally.
Param[in] argv:  Argument list (None -> sys.argv[1:])
Param[out] code: Process exit status
Owner: @open-analysis
LLM: claude-sonnet-5.5
"""
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build or serve the website for the saved spider results.")
    ap.add_argument("--store-dir", default=DEFAULT_STORE_DIR,
                    help=f"folder with the spiders' saved JSON (default: {DEFAULT_STORE_DIR}, relative to where you run this)")
    sub = ap.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="render the site to static HTML files")
    build.add_argument("-o", "--output", default=DEFAULT_OUTPUT_DIR, help=f"folder to write (default: {DEFAULT_OUTPUT_DIR})")

    serve = sub.add_parser("serve", help="run the site locally")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=6543)

    args = ap.parse_args(argv)

    if args.command == "build":
        try:
            written = build_static(args.store_dir, args.output)
        except (FileNotFoundError, FileExistsError, NotADirectoryError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        pages = [w for w in written if w.endswith(".html")]
        print(f"Wrote {len(pages)} page(s) to {os.path.abspath(args.output)}")
        print(f"Open {os.path.join(os.path.abspath(args.output), 'index.html')}")
        return 0

    if not os.path.isdir(args.store_dir):
        print(f"warning: data folder {args.store_dir!r} not found; the site will be empty.", file=sys.stderr)
    app = create_app(args.store_dir)
    server = make_server(args.host, args.port, app)
    print(f"Serving {args.store_dir!r} at http://{args.host}:{args.port}/  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
