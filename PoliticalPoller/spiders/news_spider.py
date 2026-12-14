"""
Description: Generic sitemap-crawling spider for news sites.

Replaces the old CNN-only cnn_spider.py. Instead of hard-coding one site's
selectors and writing CSV rows by hand mid-parse, this spider:
  - reads its start_urls / allowed_domains / link selectors from
    site_configs.py, so it works for any registered site
  - yields proper scrapy Items instead of opening a file and exporting
    rows itself (export is handled by Scrapy's FEEDS/pipelines, which is
    the standard, crash-safe way to do it)
  - fixes the `href.count('article') is not 0` bug (comparing an int with
    `is` is never reliable) and drops the bare `except: pass` blocks that
    were silently swallowing real errors

Two modes, chosen by the site's config:
  - "sitemap" (SITE_CONFIGS, e.g. cnn): crawl a site's HTML sitemap
    hierarchy and read each article page's meta tags.
  - "feed" (every outlet in news_outlets.py): read the outlet's RSS/Atom
    feeds or Google News sitemap -- discovered from the homepage and
    robots.txt when not configured -- and keep entries newer than
    max_age_days (default 30). Entries carry the feed's summary.

Run it directly with:
    scrapy crawl news -a site=cnn -o cnn_articles.jsonl
    scrapy crawl news -a site=mn_reformer -a max_age_days=14 -o mn.jsonl

Or invoke it programmatically -- see run_news_spider() in site_reader.py.
LLM: claude-sonnet-5
"""

import html
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import scrapy

from PoliticalPoller.items import NewsArticleItem
from PoliticalPoller.site_configs import get_site_config


def fix_feed_url(url: str) -> str:
    """BLOX (TownNews) homepages advertise a "#topstory" keyword feed, which
    is usually empty; drop the keyword so the feed lists every new article."""
    if "f=rss" in url and "topstory" in url:
        url = re.sub(r"&k(%5B%5D|\[\])=%23topstory", "", url)
    return url


def _clean_text(value) -> str:
    """Feed text without HTML tags, entities or extra whitespace."""
    text = re.sub(r"<[^>]+>", " ", value or "")
    return " ".join(html.unescape(text).split())


def _parse_date(value):
    """An RSS (RFC 822) or ISO 8601 date as an aware UTC datetime, or None."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        try:
            when = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc)


class NewsSpider(scrapy.Spider):
    """
    Description: Generic, config-driven sitemap-crawling spider -- works
        for any site registered in site_configs.py without code changes.
    """
    name = "news"

    """
    Description: Loads `site`'s config and sets up this spider instance's
        allowed_domains/start_urls/link-selectors/article-URL pattern
        from it.
    Param[in] site:  News site key, e.g. "cnn"
    Owner: @open-analysis
    LLM: claude-sonnet-5
    """
    def __init__(self, site: str = None, max_age_days=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not site:
            raise ValueError(
                "NewsSpider requires a site, e.g. `scrapy crawl news -a site=cnn`"
            )
        self.site = site
        config = get_site_config(site)
        self.mode = config.get("mode", "sitemap")
        self.allowed_domains = list(config["allowed_domains"])
        if self.mode == "feed":
            self.homepage = config["homepage"]
            self.feeds = list(config.get("feeds") or [])
            self.outlet = config.get("outlet", site)
            self.scope = config.get("scope")
            self.outlet_states = list(config.get("states") or [])
            self.max_age_days = int(max_age_days) if max_age_days not in (None, "") else 30
            self.max_sitemaps = 3
            self.start_urls = []
        else:
            self.start_urls = list(config["start_urls"])
            self.index_link_selectors = config["index_link_selectors"]
            self.article_url_contains = config["article_url_contains"]

    """
    Description: Feed mode: request the configured feeds, or, with none,
        the homepage (for <link rel="alternate"> feeds) and robots.txt (for
        news sitemaps). Sitemap mode: Scrapy's default (start_urls).
    Owner: @open-analysis
    LLM: claude-opus-5.5
    """
    def start_requests(self):
        if self.mode != "feed":
            for url in self.start_urls:
                yield scrapy.Request(url, dont_filter=True)
            return
        if self.feeds:
            for url in self.feeds:
                yield scrapy.Request(url, callback=self.parse_feed)
            return
        # A homepage that refuses us (403) still lets the common feed paths be tried.
        yield scrapy.Request(self.homepage, callback=self.discover_feeds, errback=self._homepage_failed)
        root = "{0.scheme}://{0.netloc}".format(urlparse(self.homepage))
        yield scrapy.Request(root + "/robots.txt", callback=self.discover_sitemaps, dont_filter=True)

    def _homepage_failed(self, failure):
        self.logger.info("%s: homepage failed (%s); trying common feed paths", self.site, failure.value)
        yield from self.probe_common_paths()

    """
    Description: Scrapy 2.13+ entry point; yields what start_requests()
        (kept for older Scrapy versions) builds.
    Owner: @open-analysis
    LLM: claude-opus-5.5
    """
    async def start(self):
        for request in self.start_requests():
            yield request

    """
    Description: Follows the RSS/Atom feeds a homepage advertises (at most 2,
        preferring ones whose URL or title mentions politics/elections).
    Owner: @open-analysis
    LLM: claude-opus-5.5
    """
    def discover_feeds(self, response):
        links = response.css('link[rel="alternate"][type*="rss"], link[rel="alternate"][type*="atom"]')
        found = []
        for link in links:
            href = link.attrib.get("href")
            if href:
                found.append((response.urljoin(href), (link.attrib.get("title") or "")))
        found = [(fix_feed_url(url), title) for url, title in found]
        found.sort(key=lambda f: not re.search(r"politic|election|government|news", f[0] + f[1], re.I))
        for url, _ in found[:2]:
            yield scrapy.Request(url, callback=self.parse_feed)
        if not found:
            self.logger.info("%s: homepage advertises no RSS/Atom feed; trying common feed paths", self.site)
            yield from self.probe_common_paths()

    """
    Description: When no feed is configured or advertised, tries the common
        CMS feed paths (news_outlets.COMMON_FEED_PATHS). Paths that are not
        feeds parse to nothing, so only real feeds produce articles.
    Owner: @open-analysis
    LLM: claude-opus-5.5
    """
    def probe_common_paths(self):
        try:
            from PoliticalPoller.news_outlets import COMMON_FEED_PATHS
        except ImportError:  # pragma: no cover
            from news_outlets import COMMON_FEED_PATHS
        root = "{0.scheme}://{0.netloc}".format(urlparse(self.homepage))
        for path in COMMON_FEED_PATHS:
            yield scrapy.Request(root + path, callback=self.parse_feed, dont_filter=True,
                                 meta={"handle_httpstatus_list": [403, 404, 410]})

    """
    Description: Follows the news sitemaps named in robots.txt ("Sitemap:"
        lines whose URL mentions news), at most max_sitemaps of them.
    Owner: @open-analysis
    LLM: claude-opus-5.5
    """
    def discover_sitemaps(self, response):
        sitemaps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", response.text or "")
        news = [u for u in sitemaps if re.search(r"news", u, re.I)]
        for url in news[: self.max_sitemaps]:
            yield scrapy.Request(url, callback=self.parse_feed)

    """
    Description: Parses an RSS 2.0 feed, an Atom feed, a sitemap index or a
        (Google News) sitemap and yields one NewsArticleItem per entry newer
        than max_age_days. Sitemap indexes are followed (newest first, at
        most max_sitemaps children).
    Param[in] response:  The feed/sitemap Response
    Owner: @open-analysis
    LLM: claude-opus-5.5
    """
    def parse_feed(self, response):
        if getattr(response, "status", 200) >= 400:
            return
        sel = scrapy.Selector(text=response.text, type="xml")
        sel.remove_namespaces()
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.max_age_days)
        scraped_at = datetime.now(timezone.utc).isoformat()

        children = sel.xpath("/sitemapindex/sitemap")
        if children:
            entries = sorted(((c.xpath("string(lastmod)").get() or "", c.xpath("string(loc)").get() or "")
                              for c in children), reverse=True)
            for _, loc in entries[: self.max_sitemaps]:
                if loc:
                    yield scrapy.Request(loc.strip(), callback=self.parse_feed)
            return

        entries = []
        for item in sel.xpath("//item"):  # RSS
            entries.append((item.xpath("string(title)").get(), item.xpath("string(link)").get(),
                            item.xpath("string(pubDate)").get() or item.xpath("string(date)").get(),
                            item.xpath("string(description)").get()))
        for entry in sel.xpath("//entry"):  # Atom
            link = (entry.xpath("link[@rel='alternate']/@href").get() or entry.xpath("link/@href").get()
                    or entry.xpath("string(link)").get())
            entries.append((entry.xpath("string(title)").get(), link,
                            entry.xpath("string(published)").get() or entry.xpath("string(updated)").get(),
                            entry.xpath("string(summary)").get() or entry.xpath("string(content)").get()))
        for url_node in sel.xpath("/urlset/url"):  # (news) sitemap
            entries.append((url_node.xpath("string(news/title)").get(), url_node.xpath("string(loc)").get(),
                            url_node.xpath("string(news/publication_date)").get()
                            or url_node.xpath("string(lastmod)").get(), ""))

        for title, link, published, summary in entries:
            title, link = _clean_text(title), (link or "").strip()
            if not title or not link:
                continue
            when = _parse_date(published)
            if when is not None and when < cutoff:
                continue
            yield NewsArticleItem(
                site=self.site, title=title, url=response.urljoin(link),
                published_date=when.isoformat() if when else (published or None),
                scraped_at=scraped_at, summary=_clean_text(summary)[:600] or None,
                outlet=self.outlet, scope=self.scope, states=self.outlet_states,
            )

    """
    Description: Scrapy's callback for every downloaded page (start_urls
        and every followed link). Yields a NewsArticleItem if the page
        looks like an article, and always follows every configured
        index-link selector to keep crawling the sitemap/index hierarchy.
    Param[in] response:  The downloaded Response for a page
    Owner: @open-analysis
    LLM: claude-sonnet-5
    """
    def parse(self, response):
        if self.article_url_contains in response.url:
            item = self.extract_article(response)
            if item is not None:
                yield item
            # An article page can still link to more index pages (e.g. a
            # "more from this section" sitemap link), so fall through to
            # following links rather than returning early.

        for selector in self.index_link_selectors:
            yield from response.follow_all(css=selector, callback=self.parse)

    def extract_article(self, response):
        """Best-effort, mostly site-agnostic extraction using common meta
        tags, falling back to <title> if a site doesn't set them."""
        title = (
            response.css('meta[property="og:title"]::attr(content)').get()
            or response.css("title::text").get()
        )
        if not title:
            # No usable title means this probably isn't a real article
            # page (e.g. a redirect or a stub) -- skip rather than yield
            # a useless item.
            return None

        published_date = response.css(
            'meta[property="article:published_time"]::attr(content)'
        ).get()
        summary = (response.css('meta[property="og:description"]::attr(content)').get()
                   or response.css('meta[name="description"]::attr(content)').get())

        return NewsArticleItem(
            site=self.site,
            title=title.strip(),
            url=response.url,
            published_date=published_date,
            scraped_at=datetime.now(timezone.utc).isoformat(),
            summary=_clean_text(summary)[:600] or None,
        )
