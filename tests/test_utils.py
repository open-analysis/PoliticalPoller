"""utils.py: HTML parsing helpers, block detection, and the requests fetcher.

The Playwright-based fetchers (fetch_soup_persistent_browser /
fetch_soup_playwright) need a real browser and are not unit-tested here.
"""
import pytest
from bs4 import BeautifulSoup

pytest.importorskip("playwright", reason="utils.py imports playwright at module load")
pytest.importorskip("playwright_stealth", reason="utils.py imports playwright_stealth at module load")

import utils  # noqa: E402


def td(html):
    return BeautifulSoup(f"<table><tr>{html}</tr></table>", "html.parser").find("td")


# ---------------------------------------------------------------- cell helpers
class TestCellHelpers:
    def test_cell_text_strips(self):
        assert utils._cell_text(td("<td>  hello \n</td>")) == "hello"

    def test_cell_text_none(self):
        assert utils._cell_text(None) == ""

    @pytest.mark.parametrize("html,expected", [
        ('<td><a href="https://a.com">link</a></td>', "https://a.com"),
        ('<td><a href="  https://a.com  ">link</a></td>', "https://a.com"),
        ('<td><a href="javascript:void(0)">visit</a></td>', "visit"),
        ('<td><a href="JavaScript:x()"></a></td>', ""),
        ('<td><a href="http://">here</a></td>', "here"),
        ('<td><a href="">here</a></td>', "here"),
        ("<td>plain.com</td>", "plain.com"),
        ("<td></td>", ""),
    ])
    def test_extract_website(self, html, expected):
        assert utils._extract_website(td(html)) == expected

    def test_extract_website_none(self):
        assert utils._extract_website(None) == ""

    @pytest.mark.parametrize("attr,expected", [('colspan="5"', 5), ("", 1), ('colspan="x"', 1), ('colspan=""', 1)])
    def test_colspan(self, attr, expected):
        assert utils._colspan(td(f"<td {attr}></td>")) == expected


# ---------------------------------------------------------------- parse_candidates / group_by_office
class TestParseCandidates:
    def parse(self, html):
        return utils.parse_candidates(BeautifulSoup(html, "html.parser"))

    def test_levels_offices_and_candidates(self, mn_html):
        recs = self.parse(mn_html)
        assert [(r["level"], r["office"], r["name"]) for r in recs] == [
            ("Federal Offices", "U.S. Senator", "Jane Doe"),
            ("Federal Offices", "U.S. Senator", "John Roe"),
            ("State Offices", "Governor", "Jane Doe"),
        ]

    def test_record_fields(self, mn_html):
        rec = self.parse(mn_html)[0]
        assert rec == {"level": "Federal Offices", "office": "U.S. Senator", "name": "Jane Doe",
                       "party": "DFL", "website": "https://janedoe.com", "file_date": "05/26/2026"}

    def test_header_and_nameless_rows_skipped(self, mn_html):
        assert all(r["name"] not in ("", "Candidate Name") for r in self.parse(mn_html))

    def test_rows_before_any_header_get_none_level_and_office(self):
        recs = self.parse('<table><tr><td colspan="2"></td><td>Zed</td><td>GRN</td><td>w.com</td><td>1/1/26</td></tr></table>')
        assert [(r["level"], r["office"], r["name"]) for r in recs] == [(None, None, "Zed")]

    def test_empty_and_unrelated_pages(self):
        assert self.parse("<html></html>") == []
        assert self.parse("<p>nothing here</p>") == []

    def test_agrees_with_the_shared_parser(self, mn_html):
        """utils.parse_candidates is a legacy copy of the colspan parser; they should not drift apart."""
        from parsel import Selector
        import election_table_parsers as ep
        legacy = [(r["level"], r["office"], r["name"], r["party"], r["website"], r["file_date"])
                  for r in self.parse(mn_html)]
        shared = [(r["office_level"], r["office"], r["candidate_name"], r["party"], r["website"], r["file_date"])
                  for r in ep.parse_table(Selector(text=mn_html), "colspan_hierarchy", {})]
        assert legacy == shared


class TestGroupByOffice:
    def test_nested_grouping(self):
        recs = [
            {"level": "Fed", "office": "Senator", "name": "A", "party": "X", "website": "w", "file_date": "d"},
            {"level": "Fed", "office": "Senator", "name": "B", "party": "Y", "website": "", "file_date": "d"},
            {"level": "State", "office": "Governor", "name": "C", "party": "Z", "website": "", "file_date": "d"},
        ]
        grouped = utils.group_by_office(recs)
        assert list(grouped) == ["Fed", "State"]
        assert [c["name"] for c in grouped["Fed"]["Senator"]] == ["A", "B"]
        assert grouped["State"]["Governor"][0] == {"name": "C", "party": "Z", "website": "", "file_date": "d"}

    def test_missing_level_and_office_get_placeholders(self):
        grouped = utils.group_by_office([{"level": None, "office": None, "name": "A",
                                          "party": "", "website": "", "file_date": ""}])
        assert "Unknown Office" in grouped["Unknown Level"]

    def test_empty(self):
        assert utils.group_by_office([]) == {}


# ---------------------------------------------------------------- block detection
class FakePage:
    def __init__(self, url, content):
        self.url, self._content = url, content

    def content(self):
        return self._content

    def query_selector(self, selector):
        return BeautifulSoup(self._content, "html.parser").select_one(selector)


class TestBlockDetection:
    @pytest.mark.parametrize("text,expected", [
        ("Please solve the CAPTCHA", True), ("protected by Radware", True),
        ("<table>results</table>", False), ("", False),
    ])
    def test_looks_blocked(self, text, expected):
        assert utils._looks_blocked(text) is expected

    HOST = "candidates.sos.mn.gov"

    def test_solved_on_the_expected_host_with_a_results_table(self):
        page = FakePage("https://candidates.sos.mn.gov/", "<table><tr></tr></table>")
        assert utils._looks_solved(page, self.HOST)

    def test_works_for_any_site_not_just_minnesota(self):
        page = FakePage("https://voter.votewa.gov/CandidateList.aspx?e=899", "<table></table>")
        assert utils._looks_solved(page, "voter.votewa.gov")
        assert not utils._looks_solved(page, self.HOST)

    def test_subdomains_of_the_expected_host_count(self):
        assert utils._looks_solved(FakePage("https://www.example.gov/x", "<table></table>"), "example.gov")

    def test_a_lookalike_host_does_not_count(self):
        assert not utils._looks_solved(FakePage("https://evilexample.gov/x", "<table></table>"), "example.gov")
        assert not utils._looks_solved(FakePage("https://example.gov.evil.test/x", "<table></table>"), "example.gov")

    def test_not_solved_on_another_host(self):
        assert not utils._looks_solved(FakePage("https://elsewhere.example/", "<table></table>"), self.HOST)

    def test_host_match_ignores_case_and_port(self):
        assert utils._looks_solved(FakePage("https://CANDIDATES.sos.mn.gov:443/", "<table></table>"), self.HOST.upper())

    def test_not_solved_while_captcha_is_showing(self):
        assert not utils._looks_solved(FakePage("https://candidates.sos.mn.gov/", "captcha <table></table>"), self.HOST)

    def test_not_solved_without_the_ready_element(self):
        assert not utils._looks_solved(FakePage("https://candidates.sos.mn.gov/", "<p>loading</p>"), self.HOST)

    def test_a_site_can_name_its_own_ready_selector(self):
        page = FakePage("https://a.example.gov/", "<div id='results'>rows</div>")
        assert not utils._looks_solved(page, "a.example.gov")                   # default is "table"
        assert utils._looks_solved(page, "a.example.gov", ready_selector="div#results")

    def test_an_empty_expected_host_never_matches(self):
        assert not utils._looks_solved(FakePage("https://a.example.gov/", "<table></table>"), "")


# ---------------------------------------------------------------- fetch_soup_persistent_browser
class FakeContext:
    def __init__(self, page):
        self.pages, self.closed = [page], False

    def close(self):
        self.closed = True


class ScriptedPage(FakePage):
    """A page whose HTML changes as the 'human' works: each time.sleep() call advances one step."""

    def __init__(self, steps):
        super().__init__(steps[0][0], steps[0][1])
        self.steps, self.step, self.goto_url = steps, 0, None

    def goto(self, url, **kwargs):
        self.goto_url = url

    def advance(self):
        self.step = min(self.step + 1, len(self.steps) - 1)
        self.url, self._content = self.steps[self.step]


@pytest.fixture
def browser(monkeypatch):
    """Replaces Playwright, the stealth patch, and sleeping; returns a function that scripts one run."""
    state = {"sleeps": 0}

    class FakeStealth:
        def apply_stealth_sync(self, context):
            pass

    def run(steps, **kwargs):
        page = ScriptedPage(steps)
        context = FakeContext(page)

        class Chromium:
            def launch_persistent_context(self, *a, **kw):
                state["launch"] = kw
                return context

        class PW:
            chromium = Chromium()

        class Manager:
            def __enter__(self):
                return PW()
            def __exit__(self, *exc):
                return False

        def fake_sleep(_):
            state["sleeps"] += 1
            page.advance()

        monkeypatch.setattr(utils, "sync_playwright", lambda: Manager())
        monkeypatch.setattr(utils, "Stealth", FakeStealth)
        monkeypatch.setattr(utils.time, "sleep", fake_sleep)
        state.update(page=page, context=context)
        return state, lambda url="https://candidates.sos.mn.gov/", **kw: utils.fetch_soup_persistent_browser(url, **{**kwargs, **kw})
    return run


RESULTS = "<html><table><tr><td>Jane Doe</td></tr></table></html>"
CAPTCHA = "<html>Please solve the CAPTCHA</html>"
MN = "https://candidates.sos.mn.gov/"


class TestPersistentBrowser:
    def test_an_unblocked_page_is_returned_and_the_browser_closed(self, browser):
        state, fetch = browser([(MN, RESULTS)])
        soup = fetch()
        assert "Jane Doe" in soup.text and state["context"].closed and state["sleeps"] == 0
        assert state["page"].goto_url == MN

    def test_headless_runs_do_not_wait_for_a_human(self, browser):
        state, fetch = browser([(MN, CAPTCHA)], headless=True)
        with pytest.raises(RuntimeError, match="headless"):
            fetch()
        assert state["context"].closed and state["sleeps"] == 0

    def test_a_headed_run_waits_until_the_captcha_is_solved(self, browser):
        state, fetch = browser([(MN, CAPTCHA), (MN, CAPTCHA), (MN, CAPTCHA), (MN, RESULTS)], headless=False)
        soup = fetch()
        assert "Jane Doe" in soup.text and state["sleeps"] == 3 and state["context"].closed

    def test_solving_on_a_different_site_works_the_same_way(self, browser):
        votewa = "https://voter.votewa.gov/CandidateList.aspx?e=899"
        state, fetch = browser([(votewa, CAPTCHA), (votewa, RESULTS)], headless=False)
        assert "Jane Doe" in fetch(votewa).text

    def test_a_redirect_to_another_host_is_not_a_solve(self, browser):
        state, fetch = browser([(MN, CAPTCHA), ("https://login.example.test/", RESULTS)],
                               headless=False, manual_wait_seconds=3)
        with pytest.raises(TimeoutError, match="Gave up after 3s"):
            fetch()
        assert state["context"].closed

    def test_the_wait_is_bounded_by_manual_wait_seconds(self, browser):
        state, fetch = browser([(MN, CAPTCHA)], headless=False, manual_wait_seconds=5)
        with pytest.raises(TimeoutError):
            fetch()
        assert state["sleeps"] == 5

    def test_a_site_without_a_table_needs_its_own_ready_selector(self, browser):
        listing = "<html><div id='results'>Jane Doe</div></html>"
        state, fetch = browser([(MN, CAPTCHA), (MN, listing)], headless=False, manual_wait_seconds=3)
        with pytest.raises(TimeoutError):
            fetch()                                                 # default selector "table"
        state, fetch = browser([(MN, CAPTCHA), (MN, listing)], headless=False, manual_wait_seconds=3,
                               ready_selector="div#results")
        assert "Jane Doe" in fetch().text

    def test_profile_dir_and_visibility_are_forwarded_to_the_browser(self, browser):
        state, fetch = browser([(MN, RESULTS)], user_data_dir="/tmp/prof", headless=False)
        fetch()
        assert state["launch"]["headless"] is False


# ---------------------------------------------------------------- get_base_url
class TestGetBaseUrl:
    @pytest.mark.parametrize("url,expected", [
        ("https://candidates.sos.mn.gov/results", "https://candidates.sos.mn.gov"),
        ("https://candidates.sos.mn.gov", "https://candidates.sos.mn.gov"),
        ("http://example.org/a/b?x=1#frag", "http://example.org"),
        ("https://www.cnn.com/sitemap.html", "https://www.cnn.com"),
        ("https://example.net:8443/x", "https://example.net:8443"),
        ("https://user:pw@example.com/x", "https://example.com"),
        ("HTTPS://EXAMPLE.COM/X", "https://example.com"),
        ("candidates.sos.mn.gov/results", "https://candidates.sos.mn.gov"),
        ("https://example.gov.uk/page", "https://example.gov.uk"),
    ])
    def test_returns_scheme_and_full_host(self, url, expected):
        assert utils.get_base_url(url) == expected

    @pytest.mark.parametrize("url", [
        "https://example.xyz/page",
        "https://example.community/",   # ".com" only as a prefix of another label
        "https://localhost:8000/",
        "https://example.io/?next=http://other.com",  # suffix only in the query string
        "https://example.io/path.com/x",              # suffix only in the path
        "",
    ])
    def test_unrecognized_hosts_raise_the_documented_error(self, url):
        import custom_exceptions
        with pytest.raises(custom_exceptions.UnableToFindBaseUrlError) as err:
            utils.get_base_url(url)
        assert err.value.url == url and ".gov" in err.value.domain_names
        assert repr(url) in str(err.value) and "Base URL not found" in str(err.value)


# ---------------------------------------------------------------- make_session / fetch_soup
class FakeResponse:
    def __init__(self, text="<html><body><table></table></body></html>", status=200):
        self.text, self.content, self.status_code = text, text.encode(), status

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"{self.status_code}")


class FakeSession:
    def __init__(self, response):
        self.response, self.calls = response, []

    def get(self, url, timeout=None):
        self.calls.append((url, timeout))
        return self.response


class TestFetchSoup:
    def test_returns_parsed_soup(self):
        session = FakeSession(FakeResponse("<html><p id='x'>hi</p></html>"))
        soup = utils.fetch_soup("https://a.test/page", session=session)
        assert soup.find(id="x").text == "hi" and session.calls == [("https://a.test/page", 30)]

    @pytest.mark.parametrize("body", ["Please solve this CAPTCHA", "Incident ID: 123"])
    def test_block_pages_raise(self, body):
        with pytest.raises(RuntimeError, match="CAPTCHA"):
            utils.fetch_soup("https://a.test/", session=FakeSession(FakeResponse(body)))

    def test_http_errors_propagate(self):
        import requests
        with pytest.raises(requests.HTTPError):
            utils.fetch_soup("https://a.test/", session=FakeSession(FakeResponse(status=403)))

    def test_builds_a_session_when_none_given(self, monkeypatch):
        built = {}
        session = FakeSession(FakeResponse())
        monkeypatch.setattr(utils, "get_base_url", lambda url: "BASE")
        monkeypatch.setattr(utils, "make_session", lambda base: built.setdefault("base", base) and session)
        utils.fetch_soup("https://a.test/page")
        assert built["base"] == "BASE" and session.calls


class TestWarmUpTarget:
    def test_fetch_soup_warms_up_the_real_host_then_fetches_the_page(self, monkeypatch):
        import requests
        urls = []

        def fake_get(self, url, timeout=None):
            urls.append(url)
            return FakeResponse()

        monkeypatch.setattr(requests.Session, "get", fake_get)
        utils.fetch_soup("https://candidates.sos.mn.gov/results")
        assert urls == ["https://candidates.sos.mn.gov", "https://candidates.sos.mn.gov/results"]


class TestMakeSession:
    def test_sets_browser_headers_and_warms_up(self, monkeypatch):
        import requests
        warm = {}

        def fake_get(self, url, timeout=None):
            warm["url"] = url
            return FakeResponse()

        monkeypatch.setattr(requests.Session, "get", fake_get)
        session = utils.make_session("https://a.test")
        assert warm["url"] == "https://a.test"
        assert session.headers["User-Agent"] == utils.HEADERS["User-Agent"]

    def test_warm_up_failure_is_not_fatal(self, monkeypatch):
        import requests

        def boom(self, url, timeout=None):
            raise requests.ConnectionError("down")

        monkeypatch.setattr(requests.Session, "get", boom)
        assert utils.make_session("https://a.test") is not None


INTERSTITIAL = "<html><title>Verifying</title><p>Checking your browser...</p></html>"


class TestPersistentBrowserSettling:
    """The Dec 2026 report: `./check_states.sh mn --headed` opened Chrome and closed it at once,
    because the first snapshot was neither a CAPTCHA nor the list."""

    def test_an_interstitial_that_turns_into_the_list_is_waited_for(self, browser):
        state, fetch = browser([(MN, INTERSTITIAL), (MN, INTERSTITIAL), (MN, RESULTS)], headless=True)
        assert "Jane Doe" in fetch().text and state["sleeps"] == 2

    def test_an_interstitial_that_becomes_a_captcha_waits_for_a_human_when_headed(self, browser):
        steps = [(MN, INTERSTITIAL), (MN, CAPTCHA), (MN, CAPTCHA), (MN, RESULTS)]
        state, fetch = browser(steps, headless=False)
        assert "Jane Doe" in fetch().text and state["context"].closed

    def test_a_headed_window_stays_open_when_nothing_recognisable_appears(self, browser):
        state, fetch = browser([(MN, INTERSTITIAL)] * 3 + [(MN, RESULTS)], headless=False, settle_seconds=1)
        assert "Jane Doe" in fetch().text  # not closed after the settle window

    def test_headless_gives_up_with_the_page_it_saw(self, browser):
        state, fetch = browser([(MN, INTERSTITIAL)], headless=True, settle_seconds=2)
        with pytest.raises(utils.BrowserFetchError) as info:
            fetch()
        assert "Checking your browser" in info.value.html and "headless" in str(info.value)
        assert state["sleeps"] == 2 and state["context"].closed

    def test_a_locked_profile_gets_a_clear_message(self, monkeypatch):
        class Chromium:
            def launch_persistent_context(self, *a, **kw):
                raise Exception("Failed to create a ProcessSingleton for your profile directory")

        class Manager:
            def __enter__(self):
                return type("PW", (), {"chromium": Chromium()})()

            def __exit__(self, *exc):
                return False
        monkeypatch.setattr(utils, "sync_playwright", lambda: Manager())
        with pytest.raises(RuntimeError, match="in use by another browser window"):
            utils.fetch_soup_persistent_browser(MN, user_data_dir="/tmp/prof")

    def test_the_state_check_saves_what_the_browser_saw(self, monkeypatch):
        import state_check
        monkeypatch.setattr(utils, "fetch_soup_persistent_browser",
                            lambda *a, **k: (_ for _ in ()).throw(
                                utils.BrowserFetchError("Blocked", html=CAPTCHA, url=MN, title="Verify")))
        got = state_check.browser_fetch(MN, headless=True)
        assert got["text"] == CAPTCHA and "Verify" in got["error"]
        page = state_check.check_page({"table_parser": "colspan_hierarchy", "table_parser_config": {}}, got,
                                      __import__("datetime").date(2026, 12, 13))
        assert page["status"] == "BLOCKED"


class TestBrowserDownloads:
    """fetch_downloads_persistent_browser: get past the check, click each link, and keep the
    file however the site hands it over (Minnesota's click opened a page with download=false
    instead of downloading)."""

    FORM = ("<html><table><tr><td><a id='state'>State file</a><a id='local'>Local file</a></td></tr></table>"
            "</html>")
    DATA = "1;Ada Example;1;Governor;88;DFL;a;b;c;d\n2;Ben Sample;2;Auditor;88;R;a;b;c;d"

    class Resp:
        def __init__(self, url, body, ctype="text/plain", disposition="", kind="document", status=200):
            self.url, self._body, self.status = url, body, status
            self.headers = {"Content-Type": ctype, "Content-Disposition": disposition}
            self.request = type("Req", (), {"resource_type": kind})()
            self.ok = status < 400

        def body(self):
            return self._body

    def make(self, monkeypatch, tmp_path, on_click, request_get=None):
        test = self

        class Emitter:
            def __init__(self):
                self.handlers = {}

            def on(self, event, handler):
                self.handlers.setdefault(event, []).append(handler)

            def remove_listener(self, event, handler):
                self.handlers.get(event, []).remove(handler)

            def emit(self, event, value):
                for handler in list(self.handlers.get(event, [])):
                    handler(value)

        class Page(Emitter):
            def __init__(self, context, url="about:blank", html=""):
                super().__init__()
                self.context, self.url, self.html, self.closed = context, url, html, False

            def goto(self, url, **kw):
                self.url, self.html = url, test.FORM

            def content(self):
                return self.html

            def title(self):
                return ""

            def query_selector(self, selector):
                found = BeautifulSoup(self.html, "html.parser").select_one(selector)
                if found is None:
                    return None
                return type("Handle", (), {"inner_text": lambda self_: found.get_text()})()

            def inner_text(self, selector):
                return BeautifulSoup(self.html, "html.parser").get_text()

            def evaluate(self, js):
                # Only the textarea read is used.
                return "\n".join(t.get_text() for t in BeautifulSoup(self.html, "html.parser").find_all("textarea"))

            def query_selector_all(self, css):
                page_ = self
                handles = []
                for tag in BeautifulSoup(self.html, "html.parser").select(css):
                    handles.append(type("H", (), {
                        "inner_text": lambda self_, t=tag: t.get_text(),
                        "get_attribute": lambda self_, name, t=tag: t.get(name),
                        "click": lambda self_, t=tag: test.on_button(page_, t),
                    })())
                return handles

            def click(self, selector):
                on_click(self, selector)

            def close(self):
                self.closed = True

        class Context(Emitter):
            def __init__(self):
                super().__init__()
                self.pages = [Page(self)]
                self.closed = False
                self.request = type("R", (), {"get": staticmethod(request_get or (lambda url, **kw: None))})()

            def close(self):
                self.closed = True

        context = Context()

        class Manager:
            def __enter__(self):
                chromium = type("C", (), {"launch_persistent_context": lambda self_, *a, **kw: context})()
                return type("PW", (), {"chromium": chromium})()

            def __exit__(self, *exc):
                return False

        monkeypatch.setattr(utils, "sync_playwright", lambda: Manager())
        monkeypatch.setattr(utils, "Stealth", lambda: type("S", (), {"apply_stealth_sync": lambda self_, c: None})())
        monkeypatch.setattr(utils.time, "sleep", lambda s: None)
        items = [{"name": "state", "click": "#state"}, {"name": "local", "click": "#local"}]
        run = lambda: utils.fetch_downloads_persistent_browser(MN, items, ready_selector="#state",  # noqa: E731
                                                               settle_seconds=1, download_timeout=2)
        return context, run, Page

    def test_a_real_download(self, monkeypatch, tmp_path):
        def click(page, selector):
            path = tmp_path / f"{selector[1:]}.txt"
            path.write_text(self.DATA)
            page.emit("download", type("D", (), {"path": lambda self_: str(path),
                                                 "suggested_filename": f"{selector[1:]}.txt"})())
        context, run, _ = self.make(monkeypatch, tmp_path, click)
        files = run()
        assert files["state"]["via"] == "download" and files["local"]["content"] == self.DATA.encode()
        assert context.closed

    def test_a_plain_text_file_shown_in_the_tab(self, monkeypatch, tmp_path):
        def click(page, selector):
            page.url, page.html = f"https://candidates.sos.mn.gov/Media/{selector[1:]}.txt", f"<pre>{self.DATA}</pre>"
            page.context.emit("response", self.Resp(page.url, self.DATA.encode()))
        context, run, _ = self.make(monkeypatch, tmp_path, click)
        files = run()
        assert files["state"]["via"] == "response" and files["local"]["filename"] == "local.txt"

    def test_page_text_when_no_response_is_usable(self, monkeypatch, tmp_path):
        def click(page, selector):
            page.url, page.html = "https://candidates.sos.mn.gov/Viewer.aspx", f"<html><pre>{self.DATA}</pre></html>"
        _, run, _ = self.make(monkeypatch, tmp_path, click)
        assert run()["state"]["via"] == "page text"

    def test_download_false_is_retried_as_download_true(self, monkeypatch, tmp_path):
        asked = []

        def click(page, selector):
            page.url = f"https://candidates.sos.mn.gov/MediaFile.aspx?file={selector[1:]}&download=false"
            page.html = "<html><body><p>Preparing your file...</p></body></html>"

        def request_get(url, **kw):
            asked.append(url)
            return self.Resp(url, self.DATA.encode())
        _, run, _ = self.make(monkeypatch, tmp_path, click, request_get)
        files = run()
        assert files["state"]["via"] == "download=true"
        assert asked[0] == "https://candidates.sos.mn.gov/MediaFile.aspx?file=state&download=true"

    def test_a_file_opened_in_a_new_tab(self, monkeypatch, tmp_path):
        def click(page, selector):
            tab = Page(page.context, "https://candidates.sos.mn.gov/Media/x.txt", f"<pre>{self.DATA}</pre>")
            page.context.pages.append(tab)
            page.context.emit("page", tab)
        context, run, Page = self.make(monkeypatch, tmp_path, click)
        files = run()
        assert files["state"]["via"] == "page text" and all(p.closed for p in context.pages[1:])

    def test_nothing_delivered_names_where_the_browser_ended(self, monkeypatch, tmp_path):
        def click(page, selector):
            page.url, page.html = "https://candidates.sos.mn.gov/?download=false", "<html><p>Nothing</p></html>"
        _, run, _ = self.make(monkeypatch, tmp_path, click, lambda url, **kw: self.Resp(url, b"<html></html>",
                                                                                         ctype="text/html"))
        with pytest.raises(utils.BrowserFetchError, match=r"delivered no file within 2s .*download=false") as info:
            run()
        assert "Nothing" in info.value.html

    VIEWER = "https://candidates.sos.mn.gov/CandidateFilingTextView.aspx?download=false"

    def test_minnesotas_text_view_page_with_a_textarea(self, monkeypatch, tmp_path):
        # Seen Dec 2026: the click lands on CandidateFilingTextView.aspx?download=false.
        def click(page, selector):
            page.url = self.VIEWER
            page.html = f"<html><form><textarea id='txt'>{self.DATA}</textarea></form></html>"
        _, run, _ = self.make(monkeypatch, tmp_path, click,
                              lambda url, **kw: self.Resp(url, b"<html>viewer</html>", ctype="text/html"))
        files = run()
        assert files["state"]["via"] == "page text" and b"Ada Example" in files["state"]["content"]

    def test_a_captcha_during_the_click_then_the_viewer(self, monkeypatch, tmp_path):
        steps = {"n": 0}
        asked = []

        def click(page, selector):
            page.url, page.html = "https://candidates.sos.mn.gov/validate", "<html>Please solve the CAPTCHA</html>"
            steps["n"] = 0

        original_sleep = utils.time.sleep

        def request_get(url, **kw):
            asked.append(url)
            return self.Resp(url, self.DATA.encode())
        context, run, _ = self.make(monkeypatch, tmp_path, click, request_get)
        page = context.pages[0]

        def solve_after_a_while(_):
            steps["n"] += 1
            if steps["n"] == 400 and "validate" in page.url:   # 200 s of "solving": longer than the 2 s file wait
                page.url, page.html = self.VIEWER, "<html><p>Your file</p></html>"
        monkeypatch.setattr(utils.time, "sleep", solve_after_a_while)
        files = utils.fetch_downloads_persistent_browser(MN, [{"name": "state", "click": "#state"}],
                                                         headless=False, ready_selector="#state",
                                                         settle_seconds=1, download_timeout=2)
        assert files["state"]["via"] == "download=true"
        assert asked == ["https://candidates.sos.mn.gov/CandidateFilingTextView.aspx?download=true"]

    def test_the_viewer_pages_download_button_is_clicked(self, monkeypatch, tmp_path):
        def click(page, selector):
            page.url = self.VIEWER
            page.html = "<html><p>Preview</p><input type='submit' id='btnDownload' value='Download'/></html>"

        def button(page, tag):
            path = tmp_path / "f.txt"
            path.write_text(self.DATA)
            page.emit("download", type("D", (), {"path": lambda self_: str(path), "suggested_filename": "f.txt"})())
        self.on_button = button
        _, run, _ = self.make(monkeypatch, tmp_path, click,
                              lambda url, **kw: self.Resp(url, b"<html>viewer</html>", ctype="text/html"))
        assert run()["state"]["via"] == "download"

    def test_download_true_page_with_a_textarea(self, monkeypatch, tmp_path):
        def click(page, selector):
            page.url, page.html = self.VIEWER, "<html><p>Loading</p></html>"
        html = f"<html><textarea>{self.DATA}</textarea></html>".encode()
        _, run, _ = self.make(monkeypatch, tmp_path, click,
                              lambda url, **kw: self.Resp(url, html, ctype="text/html"))
        assert run()["state"]["via"] == "download=true page text"

    def test_delimited_detection(self):
        assert utils._looks_like_delimited(self.DATA)
        assert not utils._looks_like_delimited("Candidate Filings\nSearch by Office; Search by Name")
        assert not utils._looks_like_delimited("")
