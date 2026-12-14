# Project Overview
Centralized site grab upcoming politician information \
**NOTE:** This is is not comprehensive list of information about any given political candidate, nor an endorsement any candidate

## Repository Layout
| Path | Purpose |
|---|---|
| `*.sh` (repo root) | One run script per task (`run_all.sh`, `check_states.sh`, `find_politician.sh`, `sync_candidates.sh`, `run_election_spider.sh`, `run_news_spider.sh`, `read_page.sh`, `probe_site.sh`, `check_links.sh`, `compress_data.sh`, `build_site.sh`) plus shared venv setup in `common.sh`. Each is a thin wrapper around `PoliticalPoller/cli.py` |
| `PoliticalPoller/cli.py` | The one argparse command line behind every script (`python3 PoliticalPoller/cli.py -h`) |
| `PoliticalPoller/run_all.py` | The all-states run: every state's candidates, the news, mentions, links, site, compression (see The All-States Run) |
| `PoliticalPoller/state_check.py` | Walks every state (and optionally every news outlet) and checks its spider against the live site (see Checking Every State) |
| `PoliticalPoller/state_registry.py` | All 50 states + DC: where each official list lives and which scraper (if any) covers it |
| `PoliticalPoller/news_outlets.py` | The news outlets scraped: local, statewide and national (see News Outlets) |
| `PoliticalPoller/news_matcher.py` | Links saved articles to the candidates they name (`data/mentions_<site>.json`) |
| `PoliticalPoller/document_reader.py`, `document_site_configs.py` | PDF/XLSX/CSV candidate lists (document states) |
| `PoliticalPoller/county_site_configs.py`, `county_runner.py`, `county_discovery.py`, `county_data/` | County states (TX, OH): every county listed, per-county sources, the merged run, website discovery (see County States) |
| `PoliticalPoller/link_checker.py` | Checks candidates' campaign-website links; removes dead or wrong ones on request |
| `PoliticalPoller/compress.py` | Gzips old raw crawl output |
| `web/` | The website builder (Pyramid): `build_site.py` (app, static build, CLI), `site_data.py` (reads the saved data), `templates/`, `static/` (see Website) |
| `scrapy.cfg` | Scrapy project config (`settings = PoliticalPoller.settings`), at the repo root |
| `PoliticalPoller/site_reader.py` | Entry point / orchestration: `find_politician()`, `read_page()` (legacy one-off fetch) |
| `PoliticalPoller/spider_runner.py` | `run_news_spider()`, `run_election_spider()`, `sync_election_candidates()` |
| `PoliticalPoller/candidate_store.py` | Persists candidates to per-site JSON files (`data/candidates_<site>.json`); candidate identity, cycles, and review flags |
| `PoliticalPoller/site_configs.py` | News site configs (selectors, start URLs) used by the news spider |
| `PoliticalPoller/election_site_configs.py` | Government election site configs (e.g. `mn`) |
| `PoliticalPoller/probe_site.py`, `probe_site.sh` | Check a site config against a live or saved page (see Election Sites) |
| `tests/` | pytest unit tests (see Running the Tests) |
| `PoliticalPoller/election_table_parsers.py` | Shared table parsers (`colspan_hierarchy`, `simple_table`) |
| `PoliticalPoller/utils.py` | Fetch strategies (requests, Playwright, persistent browser) and HTML parsing helpers |
| `PoliticalPoller/spiders/` | Scrapy spiders: `news_spider.py` (`news`), `election_spider.py` (`elections`) |
| `PoliticalPoller/{items,pipelines,middlewares,settings}.py` | Scrapy project plumbing |
| `file_manipulation/file_reader.py` | `read_sites_file()` (txt/json/csv site lists) and `read_politician_file()` (candidate stores / result files) |
| `requirements.txt`, `requirements-dev.txt` | Pinned dependencies |
| `.github/workflows/tests.yml` | CI: runs the test suite on every push and pull request |
| `2026_state_candidate_list_sources.md` | Research on candidate-list sources for all 50 states |
| `sitePolicy.md`, `filePolicy.md`, `aiPolicy.md` | Scraping, code-documentation, and AI-usage policies |

## Getting Started
### Requirements
- Python 3.10+
- Git
- A Chromium install via Playwright (installed in the steps below)

### Setup
Assumes a virtual environment named `venv` already exists in the repo root, so create it first:
```bash
git clone https://github.com/open-analysis/PoliticalPoller.git
cd PoliticalPoller
python3 -m venv venv
source venv/bin/activate
pip3 install -r requirements.txt          # requirements-dev.txt adds pytest
playwright install chromium
```
The run scripts do this for you the first time (`common.sh`). Set `PP_CONTACT` (e.g. `export PP_CONTACT=you@example.org`) so the crawler's User-Agent carries a way for site owners to reach you.

## Run Scripts

| Script | Wraps | Example |
|---|---|---|
| `./run_all.sh` | `run_all.py` | `./run_all.sh` (every state + news), `./run_all.sh --states MN WA --build-site` |
| `./check_states.sh` | `state_check.py` | `./check_states.sh`, `./check_states.sh wa ky --max-urls 1`, `./check_states.sh --news-only MN` |
| `./check_links.sh` | `link_checker.py` | `./check_links.sh mn wa`, `./check_links.sh mn --apply` |
| `./compress_data.sh` | `compress.py` | `./compress_data.sh --older-than-days 7 --delete-after-days 90` |
| `./find_politician.sh` | `find_politician()` | `./find_politician.sh -n "Jane Doe" -s mn` |
| `./sync_candidates.sh` | `sync_election_candidates()` | `./sync_candidates.sh -s mn --headed` |
| `./run_election_spider.sh` | `run_election_spider()` | `./run_election_spider.sh -s mn -o mn.json` |
| `./run_news_spider.sh` | `run_news_spider()` | `./run_news_spider.sh -s mn_reformer --candidate "Jane Doe"` (any `news_outlets.py` key, or `cnn`) |
| `./read_page.sh` | `read_page()` | `./read_page.sh -u https://candidates.sos.mn.gov/ -m persistent_browser` |
| `./probe_site.sh` | `probe_site.py` | `./probe_site.sh il` (see Election Sites) |
| `./build_site.sh` | `web/build_site.py` | `./build_site.sh` or `./build_site.sh serve` (see Website) |

Every script takes `-h`. They all call `python3 PoliticalPoller/cli.py <command>`, which you can also run directly (`cli.py states` and `cli.py outlets [STATES]` list what is covered; `cli.py review -s mn` lists review flags).

Browser flags: `--headed` shows the Chromium window (needed the first time, to solve the Minnesota CAPTCHA); `--headless` hides it. `find_politician.sh` defaults to headed, the others default to headless, matching the Python defaults.

## The All-States Run
`./run_all.sh` is the one command to keep everything current. In order:

1. **Candidates.** Every available state (`./PoliticalPoller/cli.py states` lists them: HTML election sites and document states) is synced into `data/candidates_<site>.json`. The run reports who is **new**: new people, and known people filing for a new office.
2. **News.** Every outlet for those states (local, then statewide, then national; see News Outlets) is read through its RSS/Atom feed or news sitemap into `data/news_<outlet>.json`, only articles since the last run (plus a 2-day margin, at most 30 days).
3. **Mentions.** Articles are matched to the candidates they name (`data/mentions_<site>.json`; see Mentions).
4. **Links** (`--check-links`, optional). Candidates' campaign-website links are checked; `--fix-links` removes ones that failed twice.
5. **Site** (`--build-site`, optional). The static website is rebuilt.
6. **Compress.** Raw crawl output older than a week is gzipped; run folders older than `--keep-runs-days` (90) are removed.

Each state and each outlet runs in its own subprocess, so one that fails or times out is reported and the rest go on. Different sites are fetched in parallel (`--workers`, default 3), each on its own host; every spider still honours robots.txt and its delays. A lock file (`data/.run_all.lock`) stops two runs overlapping; a stale lock from a crashed run is taken over.

Every run writes `data/runs/<UTC time>/report.md` (what is new, what failed and why, new mentions) and `report.json`, and updates `data/runs/last_run.json`. The exit status is 0 when everything worked and 1 when anything failed.

```bash
./run_all.sh                                   # everything
./run_all.sh --states MN WA "New Mexico"       # some states (codes, names or site keys)
./run_all.sh --no-news                         # candidates only
./run_all.sh --skip-browser-sites --build-site --check-links   # unattended (cron)
./run_all.sh --headed                          # watched run: solve Minnesota's CAPTCHA / manual steps when asked
```
Minnesota: the run tries it headless with the saved browser profile, downloading its two candidate files (see Bot-protected sites).
- **If the download fails** (CAPTCHA expired, or stuck on the `download=false` page), the run uses files you saved by hand in `data/manual_downloads/mn/` if they are at most 7 days old (`--manual-max-age-days N` to change, 0 to never), and the report says so: "live download failed; used hand-saved files from <date>".
- **With no recent hand-saved files**, Minnesota is marked FAIL and `report.md` gets a **Manual download needed: mn** section with the full steps. Follow them, then run `python3 PoliticalPoller/cli.py manual-import mn`.
- **`--headed`** opens the browser for bot-protected states and waits for you (CAPTCHA, or the printed manual download steps), like `./check_states.sh mn --headed`. Only for runs you are watching; cron runs stay headless and never hang.
- `--skip-browser-sites` leaves Minnesota out entirely.

### Scheduling
For a nightly run during filing season (crontab -e):
```
17 3 * * * cd /path/to/PoliticalPoller && ./run_all.sh --build-site >> data/cron.log 2>&1
```
Read `data/runs/<latest>/report.md` for the new candidates. Cron runs are always headless and never wait for a person, so a bot-protected state that can't be read is reported, not waited on. Add `--skip-browser-sites` only to leave Minnesota out of the run entirely.

### Suggested routine for Minnesota
Minnesota's candidate files sit behind a CAPTCHA and sometimes a download page that needs a human (see Bot-protected sites). This routine keeps it current with as little hand work as possible:

1. **Nightly (cron, unattended):** `./run_all.sh --build-site`. Most nights either the saved browser session still works, or recent hand-saved files (7 days or newer) cover Minnesota. The report says which: a plain "ok", or "live download failed; used hand-saved files from <date>".
2. **When the report shows "Manual download needed: mn":** follow the steps in that section of `report.md` (also in `data/manual_downloads/mn/HOW_TO.txt`) to save the two files by hand into `data/manual_downloads/mn/`. Then either:
   - run `python3 PoliticalPoller/cli.py manual-import mn` to update Minnesota now (`--dry-run` first to see what was read), or
   - do nothing more: the next nightly run picks the files up.
3. **Or, when you're at the computer:** `./run_all.sh --headed`. Minnesota opens a browser window and waits for you to solve the CAPTCHA or follow the printed manual steps; every other state runs as usual.

To check how the last run got Minnesota's files, look at `data/download_status_mn.json`. If hand-saved files keep being used, the saved browser session has probably expired: run `./check_states.sh mn --headed` once to refresh it.

## Checking Every State
`./check_states.sh` walks every state and tests its spider against the live site, without touching the saved data:

- every start URL of every HTML state is fetched (robots.txt honoured, 2 s between requests to one host) and parsed with the state's config;
- every document state's current file is found from its landing page, downloaded and parsed;
- every state with no scraper yet has its landing page fetched and its candidate-list links listed (the starting point for adding it);
- with `--news` / `--news-only`, every news outlet's feed is fetched and its recent entries counted.

Each state is rated `OK`, `PARTIAL` (some URLs empty), `EMPTY` (tables but no candidates), `NO_TABLES` (JavaScript or a form post), `BLOCKED` (CAPTCHA or firewall page, e.g. F5's "Request Rejected"), `HTTP_ERROR` or `ROBOTS`, with a plain-English fix for each problem. Three ratings are correct answers rather than failures: `NONE_FILED` (the candidate table is there but nobody has filed yet, normal early in a filing period), `OFF_CYCLE` (the config's `off_cycle_until` date hasn't come, so a past-election page is expected; the all-states run skips these sites until then) and, for news, `DISABLED` (an outlet that refuses automated readers).

`--browser-fallback` retries in the Playwright browser any page that came back with no tables, a block page, an empty grid, or an HTTP 401/403/406/429/503 (which usually means "not from a script"), for document states too; when the browser gets the list, the report says to set `requires_browser=True`. Rate-limited answers (429/503) are retried after the server's `Retry-After`. Sites with an election dropdown (Washington and the BPro states) no longer go stale: `election_select` reads the dropdown each run and moves every start URL to the next upcoming primary or general (the report says which it picked). It also flags a state whose page is for an election that is **already over** (so it can never show new candidates) and lists the election choices it found on the page (dropdown options and election links) to point the config at the next one. Paged grids that are only partly read are reported.

The report is `data/state_check/<UTC time>/report.md` (and `.json`); every page fetched is saved under `pages/` so a failure can be re-checked offline (`./probe_site.sh <site> --html <file>`) or turned into a test fixture. Exit status 0 means every configured state was OK.

```bash
./check_states.sh                                  # everything (WA and KY have ~30-40 URLs each, so allow time)
./check_states.sh --max-urls 1 --skip-browser-sites  # quick smoke test
./check_states.sh wa ky sd                         # some states
./check_states.sh --browser-fallback               # retry JavaScript/CAPTCHA pages in Playwright
./check_states.sh mn --headed                      # Minnesota, solving its CAPTCHA by hand
./check_states.sh --news-only MN WA                # the news outlets for two states (plus national)
```

## News Outlets
`PoliticalPoller/news_outlets.py` lists the outlets the run reads, in `sitePolicy.md`'s order:

- **Local**: major papers and public radio for each state with a scraper (e.g. MN: Star Tribune, MPR News, Pioneer Press, Duluth News Tribune), and one statewide paper or public broadcaster for the rest.
- **State**: a nonprofit statehouse outlet for every state (mostly States Newsroom: Minnesota Reformer, Washington State Standard, Kentucky Lantern, ...; plus CalMatters, CT Mirror, VTDigger, Mississippi Today, ...).
- **National**: AP, NPR, PBS, Politico, The Hill, NYT, Washington Post, Fox News, NBC, CBS, ABC, Washington Examiner, RealClearPolitics, Stateline, Votebeat, Ballotpedia News. The list mixes outlets across the spectrum; nothing here is an endorsement.

Outlets are read through feeds, never by crawling the whole site: the news spider's **feed mode** reads RSS 2.0, Atom, and (Google News) sitemaps, keeps entries newer than `max_age_days`, and saves each entry's **summary** along with its title (so news filtering and matching go beyond titles). An outlet with no `feeds` configured has them discovered: `<link rel="alternate">` feeds on its homepage, and news sitemaps named in its robots.txt. `./check_states.sh --news-only` shows which outlets work; add a working feed URL under `feeds` for any that do not. The older sitemap-crawl mode (`cnn`) still works.

When an outlet has no configured feed and its homepage advertises none (or refuses the request), the spider tries the common CMS feed paths (`/feed/`, `/rss`, `/index.rss`, `/arc/outboundfeeds/rss/`, BLOX search feeds, ...). TownNews/BLOX papers (most Lee Enterprises titles) advertise an often-empty "top story" feed, so they are given their all-articles feed instead. Outlets that refuse automated readers (robots.txt disallows their feeds, or every feed answers 403: Tribune Publishing and MediaNews papers, The Post and Courier, AP) are marked `disabled` with the reason and never fetched. The news check explains empty feeds: "N entries, none in the last 30 days (newest dated ...)" versus "not a feed: the response is an HTML page (possibly a bot check)".

To add an outlet, add an entry to `news_outlets.py`; its key becomes a news site (`./run_news_spider.sh -s <key>`) and the all-states run picks it up.

## Mentions
`news_matcher.py` links saved articles to saved candidates. It is deliberately conservative, since a wrong link between a person and a story is worse than a missed one:
- only a candidate's **full name** counts (first + last, with or without middle names), as whole words, in the title or summary; list formats like `Moody, Ashley`, `*STEVE DAINES`, nicknames in quotes and `Jr.` are normalised;
- a local or state outlet is only matched against candidates in the states it covers; a national outlet against every state, and a name on file in two states is stored for both but marked **ambiguous**.

Mentions are saved in `data/mentions_<site>.json` (never deleted automatically) and shown on each candidate's page under "In the news".

## County States
Texas and Ohio keep candidate filings county by county (254 Texas counties, 88 Ohio boards of elections), so each is scraped as many small sources merged into **one store per state** (`data/candidates_tx.json`, `..._oh.json`). Nothing about parsing is county-specific: each source is an ordinary HTML election site or document, read by the same readers as every other state.

- **Every county is listed.** `PoliticalPoller/county_data/tx.csv` and `oh.csv` have one row per county (from the Census FIPS list), so coverage is always measured against the whole state. A county is configured by filling in its row: `kind` (`document` or `html`), `landing_url` + `link_pattern` (a document found fresh each run) or `start_url`, and `verification`. No code needed. Anything a row can't say (`header_aliases`, PDF table settings, `requires_browser`) goes in `COUNTY_OVERRIDES` in `county_site_configs.py`.
- **Sub-sites.** Each source has a key `<state>_<county>` (`tx_harris`, `oh_franklin`, `tx_statewide`) that works anywhere a site key does: `./probe_site.sh tx_statewide`, `./check_states.sh tx_harris`.
- **One run per state.** `./sync_candidates.sh -s tx` (and the all-states run) scrapes the statewide list and every configured county, one at a time; a failing county is recorded and the rest go on. Per-county results, with each county's last success, go to `data/county_status_<state>.json`.
- **Shared races vs county races.** The same Governor race appears on every county's list; "Constable, Precinct 1" exists in every county but is a different race in each. Offices matching the state's `statewide_office_patterns` (federal, statewide, appellate courts, legislative and multi-county districts) keep their name and merge across counties. Every other office is renamed `<County>: <office>` and its candidates' identity is scoped to the county, so two different John Smiths running for constable in two counties never merge into one person. A repeat listing of a shared race is dropped, keeping the first source (the statewide list when there is one).
- **Finding the rest.** `python3 PoliticalPoller/cli.py counties tx --discover` reads the state's directory of county election offices (Texas SOS county list; Ohio SOS boards directory), matches each county to its website, fetches it, and lists the candidate-list links it finds, written to `data/county_discovery/`. `--apply` saves the found websites into the CSV; `--apply-kind` also configures counties whose site links a candidate document (`verification=discovered`). Then run `./check_states.sh tx` to see which parse.
- **Status.** `cli.py counties tx [--all]` shows coverage and each county's last result; `./check_states.sh tx [--max-counties N]` checks each configured county live; the state's web page has a county filter and says how many counties are covered.

Seeded (not yet checked live): Texas's statewide TEAM list plus Harris, Dallas, Tarrant, Bexar and Travis; Ohio's Franklin, Cuyahoga, Hamilton, Summit, Montgomery and Lucas. Each is pointed at the county election office's home page with a generic "candidate" link pattern, so expect to adjust them from the state check's report.

## Document States
States that publish only PDF/XLSX/CSV lists are configured in `document_site_configs.py` and read by `document_reader.py`: the current file is found from a landing page each run (several states rename the file with every update; the link that matches `link_pattern` wins by `prefer` words, then newest year, then newest date in the file name), then parsed (pdfplumber, openpyxl or csv) with the same header-text column mapping as the HTML states (`election_table_parsers.parse_rows()`). Records look exactly like the HTML states', so `sync_candidates.sh -s md` and the all-states run treat them the same.

A "document" can also be an HTML page holding the list as a table (Colorado's official list). Sites that answer 403 to scripts can set `requires_browser=True` to fetch the landing page and file in the Playwright browser. When no link matches `link_pattern`, the error lists the candidate-list links the page does have.

Configured: **MD** (CSV downloads, parsed in the Dec 2026 check), **NE** (dated PDFs, found by the check), and ME, IA, NC, WY, WI, CO, NH (from the research notes, not yet seen; run `./check_states.sh <site>` and adjust `header_aliases` from the headers it reports).

## Candidate Website Links
`./check_links.sh <site> ...` checks every campaign-website link on file: `ok` when the page names the candidate (title, site name, first heading, or the domain itself), `dead` (4xx/5xx/DNS), `mismatch` (loads but never names them, e.g. a parked domain), `unsafe` (not http(s)). Without `--apply` it only reports. With `--apply`, a link that failed on two separate runs (unsafe ones at once) is removed from the office entry and kept under `removed_links` with the reason, so nothing is lost.

## Data Size
`./compress_data.sh` (also the last step of every all-states run) gzips raw crawl output (`data/feeds/`, saved state-check pages, run reports) older than a week and removes old run folders. The merged stores stay plain JSON, written atomically; set `PP_COMPACT_JSON=1` to write them without indentation (much smaller).

## Using the Python Functions Directly
The scripts are Python functions; call them from a Python shell or your own script. Run from the repo root with the venv active:
```python
import sys
sys.path.append("PoliticalPoller")
from site_reader import find_politician
from spider_runner import sync_election_candidates, run_election_spider, run_news_spider
```

### Look up a candidate: `find_politician()`
```python
find_politician("Jane Doe", site="mn")
```
1. Checks the saved candidate store for `site` first.
2. If there is no cached match (or `force_refresh=True`), scrapes the live site, saves the results to the store, and searches again.
3. Prints one JSON block per office the candidate has filed for (`candidate_name`, `office_level`, `office`, `party`, `website`, `file_date`) and writes matches to `candidate_results_<YYYY-MM-DD>.json` in the current directory.

| Parameter | Default | Meaning |
|---|---|---|
| `name` | required | Name (or part of a name) to search for |
| `site` | `"mn"` | Key from `election_site_configs.py` |
| `project_dir` | `"PoliticalPoller"` | Directory containing the Scrapy project |
| `store_dir` | `data` | Where per-site JSON stores live |
| `headless` | `False` | Browser window visible or not |
| `force_refresh` | `False` | Skip the cache and scrape live |

### Sync a site's candidate list: `sync_election_candidates()`
```python
summary = sync_election_candidates("mn", headless=False)
```
Scrapes the site and merges the results into `data/candidates_mn.json`. Existing candidates are refreshed, new ones added, and nothing is ever deleted automatically. It prints `+` new candidates, `»` new offices for known candidates, `~` updated records, and `!` possible same-name collisions. Run it each election cycle or periodically during filing season.

### Scrape: `run_election_spider()` / `run_news_spider()`
```python
candidates = run_election_spider("mn", headless=False)
articles = run_news_spider("cnn", candidate="Jane Doe", election="2026", location="Minnesota")
```
- `run_election_spider()` returns a list of dicts (`site, state, office_level, office, candidate_name, party, website, file_date, source_url, scraped_at`). Sites with `requires_browser: True` use Playwright; others use `scrapy crawl elections`.
- `run_news_spider()` runs `scrapy crawl news` and returns `title, url, site, published_date, scraped_at` (plus `summary`, `outlet`, `scope`, `states` for feed outlets). The optional filters match against the article's **title and summary**. `spider_args={"max_age_days": 7}` limits feed outlets to recent entries. It also **saves** every article it scraped to `data/news_<site>.json` (same folder as the candidate files), merged by URL with `first_seen`/`last_seen` and nothing deleted. The *unfiltered* crawl is what is saved, so the file stays a full record of the site. Pass `save=False` to skip it, or `store_dir=` to save elsewhere.

### Where saved data goes
Everything the project writes lives under `data/` in the directory you run from (the `./*.sh` scripts run from the repo root, so that is `<repo>/data/`). The path is **relative**, so Python run from another folder writes there instead; pass `store_dir=` to change it.

| What | File |
|---|---|
| Candidates, per site (`sync_election_candidates()`, `find_politician()`) | `data/candidates_<site>.json` |
| News articles, per site (`run_news_spider()`) | `data/news_<site>.json` |
| News mentions per candidate (`news_matcher.update_mentions()`) | `data/mentions_<site>.json` |
| All-states run reports | `data/runs/<time>/report.md`, `data/runs/last_run.json` |
| State check reports and saved pages | `data/state_check/<time>/` |
| A copy of every Scrapy crawl's output | `data/feeds/<spider>_<site>_<time>.jsonl` (set `PP_FEEDS_DIR` to move it) |
| `find_politician()` matches | `candidate_results_<date>.json` in the current directory |
| Browser profile (solved CAPTCHAs) | `playwright_profile/` |

Both `run_election_spider()` and `run_news_spider()` read a crawl's output back through a temporary file and delete it afterwards.

### Empty results
`run_election_spider()` prints a warning to stderr whenever it returns **0 records**, instead of quietly returning an empty list, and says what it saw: the HTTP statuses, how many items a pipeline dropped, and, from the spider, the page's `<title>`, how many `<table>`s it had, and the first header cells. How to read it:

- an empty or "Error" page title: wrong URL (some sites answer a bad URL with their error page and HTTP 200; Illinois did)
- no tables: the page is JavaScript-rendered, or the list only appears after a form post
- tables but unrecognised headers: add them to `header_aliases`
- "N parsed item(s) were dropped by a pipeline": see the `Dropped:` lines in the Scrapy log

An individual page that parses to nothing logs the same detail and counts in the `elections/empty_pages` Scrapy stat. That can be normal (a Kentucky category with no filings), so it is only a warning.

### Bot-protected sites (Minnesota)
`mn` sits behind a CAPTCHA. The first time, run with `headless=False` (`--headed`): a Chromium window opens, solve the CAPTCHA by hand, and the script continues (it waits up to 10 minutes, and never closes the window before the page it needs is showing; a page that is neither the list nor a recognisable CAPTCHA gets the same wait).

Since December 2026 Minnesota's start page is a search form, not a list, so the browser clicks its two "Downloadable Text Files" links instead (`browser_downloads` in the config): **Federal, State, and County Offices** and **Local Offices** (municipal, school district, hospital district). Both are semicolon-separated text with no header row; the column positions in the config come from the site's `/Media/MediaFileFormat.txt`, which says the layout may change until election day. If a file ever parses to nothing, compare that description with the config. County IDs (88 = statewide) become county names in Minnesota's own numbering, and county and local races are scoped to their county like Texas and Ohio. The state check saves both downloaded files under `pages/`.

**When the download gets stuck** (the click lands on `CandidateFilingTextView.aspx?download=false` and nothing arrives): after two minutes of automatic attempts, a headed run prints a **MANUAL DOWNLOAD NEEDED** block with the steps, keeps the browser open, and watches `data/manual_downloads/mn/`. Click each "Downloadable Text Files" link yourself, copy the text (Ctrl+A, Ctrl+C) or use the page's Download button, and save the two files as `federal_state_county.txt` and `local.txt` there. The run continues on its own once each file is saved (a file left over from an earlier run is ignored). The same steps are written to `data/manual_downloads/mn/HOW_TO.txt`. Files saved by hand can also be used without the browser:
```bash
python3 PoliticalPoller/cli.py manual-import mn --dry-run   # parse and show a sample
python3 PoliticalPoller/cli.py manual-import mn             # merge into data/candidates_mn.json
./check_states.sh mn --manual-files                         # check them
```
A page saved as HTML (File > Save Page As) also works: the text is taken from its text box. The browser profile is saved in `playwright_profile/`, so later runs usually work without solving again, including headless. Both `playwright_profile/` and `data/` are local state; the profile is git-ignored.

### One-off page fetch: `read_page()`
```python
from site_reader import read_page
read_page("https://candidates.sos.mn.gov/", method="persistent_browser")
```
`method` can be `persistent_browser` (default, recommended), `playwright`, or `requests`. The persistent browser keeps its solved-CAPTCHA session in `playwright_profile/`, so there is no separate cookie file to manage. This is the legacy single-site entry point; prefer the functions above.

### Add a new site
- **Election/candidate site:** add an entry to `ELECTION_SITE_CONFIGS` in `PoliticalPoller/election_site_configs.py` (`state`, `allowed_domains`, `start_urls`, `requires_browser`, `table_parser`, `table_parser_config`). Use `simple_table` with CSS selectors for flat tables or `colspan_hierarchy` for MN-style tables. Start from the states recommended in `2026_state_candidate_list_sources.md`.
- **News site:** add an entry to `SITE_CONFIGS` in `PoliticalPoller/site_configs.py` (`allowed_domains`, `start_urls`, `index_link_selectors`, `article_url_contains`).

No spider code changes are needed for either.

### Scrapy settings
`PoliticalPoller/settings.py` sets `ROBOTSTXT_OBEY = True`, a 1-second download delay, and AutoThrottle. The `USER_AGENT` names the project and its GitHub page; set `PP_CONTACT` to add your own contact address when you crawl.

## Candidate Identity and Review Flags
`candidate_store.py` decides whether a scraped row is a person it already has. In order:

1. **Site-issued ID (strongest).** If a site shows a filer/candidate ID, set `filer_id_selector` (`simple_table`) or `filer_id_index` (`colspan_hierarchy`) in that site's `table_parser_config`. Rows then carry `filer_id`, and the store uses it as the identity (via `candidate_hash(..., extra="filer:<id>")`): the same ID always lands on the same candidate, even if the name is respelled, and same-named people with different IDs are never merged. A name-only record that already exists gets the ID attached, keeping its history, unless the party and website both disagree.
2. **Name + state, with a check before merging.** When a name-only match would get a *new office or new cycle*, the store compares the new row to the candidate's latest filing: party (case-insensitive) and website domain (ignoring `www.`), only when both sides have a value.
   - Party **and** website differ: kept as a separate record (scoped to the office), the name goes on the collisions list (`_collisions`), and a `split_conflict` flag is raised.
   - Only one differs: merged, with a `party_changed` or `website_changed` flag, since a party switch or a new campaign site between cycles is common.
   - Pass `split_policy="either"` to `upsert_candidates()` to split when either one differs.
   - The same office in the same cycle is just a refresh of the same filing and is never split.
3. **Same-scrape collisions.** Two different offices under one name in one scrape are treated as two people, as before.

**Cycles.** Each office entry stores `cycle`, the year in `file_date` (`2026-05-26`, `5/26/2026`, and `5/26/26` all work; no readable year means no cycle checks for that row). The candidate has a sorted `cycles` list. If the same office is filed again in a later cycle, the earlier values are kept in that entry's `history` list. A name-only match more than `CYCLE_GAP_WARN_YEARS` (6) from every cycle on file raises a `cycle_gap` flag. Note the cycle is the *filing* year, so a site that opens filing the year before the election reports the earlier year.

**Reviewing flags.** Flags are stored in the candidate file under `_review` and printed at the end of every sync:
```
  ? review [party_changed] Al Kim: party 'DFL' -> 'GOP' (now Senator, cycle 2024) (flag 72317257942f)
```
```python
import candidate_store
candidate_store.list_review_flags("mn")                       # open flags
candidate_store.dismiss_review_flag("mn", "72317257942f", "checked, same person")
```
Flags never block a merge on their own, and a dismissed flag is not raised again.

## Election Sites
`election_site_configs.py` has a config per state. Thirteen open state sites use the `header_table` parser, which finds columns by their **header text** instead of by position or CSS class, so a reordered or extra column does not break it. (Maryland moved to the document reader, see Document States.) Run `./check_states.sh` to see where each one stands today; the table below is what was seen by hand in December 2026, after the 2026 general:

| State | Start URLs | Verified? | Coverage and known gaps |
|---|---|---|---|
| WA | `CandidateList.aspx?e=899`, plus `&c=1..40` (one per county) | layout seen | Includes county and local races. Pages 100 rows at a time through a postback that is not performed, so big lists are incomplete (a warning is logged) |
| OK | `filings.okelections.gov/ViewCandidates/<dates>/99/all` | URL only | County code `99` = all counties. Refused automated fetches in Dec 2026; may need the browser path |
| KY | `CandidateFilings/default.aspx?id=1..27`, plus `countyfilings.aspx` | layout seen | `id` is an office category. The county page is a postback form |
| FL | `CanList.asp?elecid=20281107-GEN` | layout seen | One table per office with the office as a bold line before it (`office_heading_xpath`); party is in the name cell, `Moody, Ashley (REP)` (`party_in_name`); the `CanDetail.asp?account=` id is the `filer_id`. No county races. Now on the 2028 general: Florida lists candidates as soon as they open a campaign account. The Dec 2026 check parsed 867 candidates but no offices; the heading lookup now also covers tables nested in a layout table |
| MO | `displaycandidatesplacement.aspx` | layout seen | One table per office and party: office from the `<h3>` above, party from the italic label above (`party_heading_xpath`). A plain GET showed the 2026 **primary**; the general may need a postback |
| IL | `CandidateList.aspx?ElectionID=<token>` | layout seen | The `ElectionID` is the site's own token for the 11/3/2026 general (559 filings at last check) and looks encrypted, so it may change: take the current one from the *General Election* link on `CandidateOfficeFilingSearch.aspx`. Without an `ElectionID` the site returns its error page with HTTP 200. The grid shows 10 rows per page, so the spider first posts the page-size dropdown to **All** (`page_size`). Names are cut at the first line (the cell also holds the address). Write-in status is not captured |
| AK | `candidates/?election=26gen` | URL only (off cycle until 2028) | A past election shows no table at all ("already occurred"), so 26gen now returns 0 by design. Next: `28prim` / `28gen` |
| VA | `casting-a-ballot/candidate-list/` | URL only | The index is read and its "All/Local Offices" list links are followed (`follow_links`), so a new election's lists are picked up without a config change. The list pages refused an automated fetch in Dec 2026 |
| DE | `genl_fcddt_2026.html` | layout seen | Columns Office, County, Party, Candidate, Status, Filed; the name cell also holds the address and website (`name_first_line`, `website_in_name_cell`). Next: `genl_fcddt_2028.html` |
| SD | `candidatelist.aspx?eid=774` | layout seen | General election; `eid=773` is the primary |
| MT, ND, NM | `CandidateList.aspx?e=`/`eid=` (moved to the next election by `election_select`) | layout seen | Headers read; the ids are the 2026 **primaries**. `./check_states.sh mt nd nm` lists the election choices on each page. Montana's grid is "380 items in 4 pages", now walked by postback (`postback_paging`) |

Washington and the BPro states (MT, ND, SD, NM) now walk their paged grids: the spider posts each numbered pager link in turn (`postback_paging`), carrying the page's ViewState, so their lists are no longer cut at 100 rows.

**"Layout seen"** means the live page's column headers were read and the config was checked against them (with synthetic data, in `tests/fixtures/`). **"URL only"** means the URL comes from `2026_state_candidate_list_sources.md` and the table layout is *assumed*. I could not fetch raw HTML for these, so selectors were not checked. Run the probe on each before trusting it.

### Checking a site: `probe_site.sh`
```bash
./probe_site.sh wa                          # fetch the site's first start URL and parse it
./probe_site.sh ok --browser                # fetch with Playwright instead (JavaScript pages)
./probe_site.sh fl --save fl.html           # keep the page as a test fixture
./probe_site.sh fl --html fl.html           # re-run the parser on a saved page
```
It prints the tables it found, how many candidates it parsed, a few samples, and a diagnosis when there are none (no `<table>` means JavaScript; unrecognised headers are listed so you can add them to `header_aliases`; a CAPTCHA page; a paged grid). The exit status is 0 when at least one candidate was parsed.

### Bot-protected sites and `ready_selector`
A site with `requires_browser: True` is fetched with the persistent Playwright browser. When it shows a CAPTCHA, the browser waits for you to solve it (headed mode) and decides it is solved when the page is on the same host as the URL being fetched, is not a block page, and contains an element matching the site's `ready_selector` (default `"table"`). A site whose real results page has no `<table>` sets its own selector, e.g. `"ready_selector": "div#results"`.

### `header_table` options
Set in a site's `table_parser_config` (all optional): `header_aliases` (`{field: [labels]}` for headers it does not know), `table_selector`, `group_rows` (`"office"` or `"office_level"` when the office is a row above its candidates), `skip_office_patterns` (e.g. ballot amendments), `skip_names`, `name_first_line` (keep only the first line of the name cell, for sites that put the mailing address after a `<br>`, like Illinois), `office_heading_xpath` / `party_heading_xpath` (office or party from a heading **outside** each table, FL and MO), `party_in_name` (split `(REP)` off the name, FL), `filer_id_href_regex` (filer id from the name cell's link, FL), `website_in_name_cell` (DE). A `Write-In` column is captured as `write_in`.

Site-level options: `postback_paging` (walk a paged ASP.NET grid), `follow_links` (`{"pattern", "text_pattern"}`: parse the matching links on an index page too, VA), `block_markers` (this site's bot-protection page markers, default `captcha`/`radware`). The office is built from the office column plus the district column (`State Senator (6th)`), so the same race in different districts stays distinct.

### ASP.NET paged grids: `page_size`
Many state sites (WebForms) page a grid through a `__doPostBack` that plain Scrapy does not perform. When the grid has a page-size dropdown with an "All" choice, a site config can set:
```python
"page_size": {"select": "select[id$='_PageSize']", "value": "32767"},
```
The spider then posts that choice once (carrying the page's `__VIEWSTATE`/`__EVENTVALIDATION` fields) and parses the single full-length response. If the dropdown is not found it logs a warning and parses the first page only. Sites with no such dropdown (Washington's 100-row pages, say) still need real postback paging; they keep using `pagination_hint_regex` so the gap is at least reported.

Records now also carry `status` (Active, Withdrawn, Qualified, ...) when the site shows one. Washington lists withdrawn candidates, so check `status` before treating a row as a current candidate.

## Website
`web/` turns the saved data into a small read-only website with [Pyramid](https://trypyramid.com/) and Jinja2 templates. It reads `data/candidates_<site>.json` and `data/news_<site>.json` and never changes them.

| Page | Shows |
|---|---|
| `index.html` | Every site with data: candidates, offices, news counts, last updated |
| `states/<site>.html` | One site's candidates grouped by office, with a filter box (name, office, party), party and office-level dropdowns, write-in tags and news counts |
| `candidates/<site>/<id>.html` | One candidate's filings (office, party, cycle, file date, status, write-in, website, source, earlier filings) and the news articles that name them |
| `news.html` | Saved news articles by outlet, newest first |
| `search.html` | Search every candidate in every state, with party and office-level filters (runs in the browser; the index is embedded in the page) |
| `review.html` | Open review flags from every state's candidate store |

```bash
./build_site.sh                       # render to <repo>/site (plain HTML; open site/index.html)
./build_site.sh -o public             # render somewhere else (relative to where you ran it)
./build_site.sh serve                 # browse live at http://127.0.0.1:6543/ (re-reads the data on every request)
./build_site.sh serve --port 8080
./build_site.sh --store-dir path/to/data build
```
Or call it directly: `python3 web/build_site.py [--store-dir data] build|serve`. In Python, `create_app(store_dir)` returns a WSGI app and `build_static(store_dir, output_dir)` writes the site.

- **A built site is just files.** Every internal link is relative to its own page, so it works from any folder, any static host, or straight from disk. `404.html` is included for hosts that use one (its links are root-absolute, because it is shown at any depth).
- **Rebuilding is safe.** A build only writes into an empty folder or one an earlier build made (it leaves a `.political-poller-site` marker). It refuses anything else, and clears the old pages first so a candidate removed from the data does not linger.
- **Scraped text is never trusted.** Names, offices and titles are HTML-escaped, and a website or article link is only rendered if it is `http(s)://`. A value such as `javascript:...` is dropped, not linked.
- **Nothing is scraped live.** Run `./sync_candidates.sh` and `./run_news_spider.sh` first; with no data the pages say so rather than erroring.
- `build_site.sh` installs `pyramid` and `pyramid_jinja2` into the venv. The tests need them too (`pip3 install pyramid pyramid_jinja2`) and are skipped without.

## Running the Tests
```bash
source venv/bin/activate
pip3 install -r requirements-dev.txt
python3 -m pytest                                  # whole suite
python3 -m pytest tests/test_candidate_store.py    # one file
python3 -m pytest --cov=PoliticalPoller --cov-report=term-missing
```
CI (`.github/workflows/tests.yml`) runs the suite on every push and pull request. The suite needs no network, browser, or CAPTCHA: Scrapy callbacks run against canned `HtmlResponse`s, `subprocess.run` and the Playwright fetchers are replaced with fakes, and candidate stores are written to pytest's temp directories.

| File | Covers |
|---|---|
| `test_candidate_store.py` | hashing, persistence, upsert, filer IDs, party/website corroboration and splits, cycles, review flags |
| `test_election_table_parsers.py` | the colspan and simple table parsers, the dispatcher, record stamping |
| `test_header_table.py` | the header-text table parser: column mapping, offices, group rows, nesting |
| `test_state_configs.py` | the 14 state configs, end to end on fixtures shaped like the WA, KY and SD pages |
| `test_probe_site.py` | the probe tool and its diagnoses |
| `test_utils.py` | HTML parsing helpers, block detection, `fetch_soup`, `get_base_url` |
| `test_spiders.py` | `NewsSpider` and `ElectionSpider` callbacks, setup errors, empty-page diagnostics |
| `test_spider_runner.py` | `run_news_spider`, `run_election_spider` (including the zero-record warning), `sync_election_candidates` |
| `test_site_reader.py` | `read_page` dispatch, `find_politician` cache/refresh behaviour |
| `test_pipelines.py`, `test_site_configs.py` | validation pipelines (each only touches its own spider's items); every site config is well-formed |
| `test_settings.py` | where the default feed export writes |
| `test_site_data.py` | the website's data layer: reading the saved files, unsafe links, bad files |
| `test_build_site.py` | the Pyramid app, escaping, the static build and its folder-safety rules, the CLI, search/review/mentions pages |
| `test_state_check.py` | the state check: page ratings, past-election detection, election choices, document and landing checks, news outlet checks, robots.txt, the report and exit status |
| `test_new_parser_options.py` | the FL/MO/DE layouts, write-in, `parse_rows()`, postback paging, index-link following |
| `test_pipeline_parts.py` | document reader, state/outlet registries, news feed mode (RSS/Atom/sitemaps, discovery), mention matching, link checker, compression, file readers, `find_political_assoc()`, the CLI |
| `test_county_states.py` | county states: the county registry, shared vs county races, the county runner and its status file, county-scoped identity in the store, the county check, discovery, the county filter on the website |
| `test_run_all.py` | the all-states run end to end with fake scrapers: new-candidate reporting, failures, news window, lock, site build |

Not unit-tested: the real-browser fetchers (`fetch_soup_persistent_browser`, `fetch_soup_playwright`), the generated Scrapy `settings.py`/`middlewares.py`, and the `__main__` block.

## Known Issues
- The state configs point at the **2026** elections, which are over (this was written in December 2026). They still parse, and the state check flags them as past elections and lists the next election's id where the page shows one; each needs pointing at the 2027/2028 election once that state posts it.
- `FormRequest.from_response()` (used for ASP.NET postbacks) is deprecated in Scrapy 2.20 in favour of the `form2request` library, and the pipelines' `process_item(item, spider)` signature is too; both still work.

- For sites that expose no filer/candidate ID (Minnesota's config doesn't use one yet), identity is still name + state, backed by the party/website checks above. Two different people with the same name, party, and website domain would still be merged; the cycle-gap flag is the main safeguard.

- With the default `header_td_count` of 6, a `colspan_hierarchy` data row that has 6 cells is silently skipped (it looks like the column-header row). A site config that adds a filer-ID column needs `header_td_count` overridden as well as `data_row_td_count`.

## Support
Open issues for:
- Missing candidates
- Missing election information
- Missing news sites
- Add user to collaborators list
- Problems with the service
- Efficiency improvements for the service

---

## TODO:
### Initial politician search
1. ~~Walkthrough list of sites~~
    1. ~~How to handle robots.txt?~~
    2. ~~Read in list of sites from a file~~
2. ~~Use scrapy to walkthrough the site for relevant links~~
    1. ~~Search for politicians~~
    2. ~~Search for politician information~~
3. ~~Scrape w/ appropriate tool~~
    - ~~Beautiful Soup - static~~
    - ~~Playwright -dynamic sites~~
    - ~~BeeScrapers - API/anti-bot/etc~~
4. ~~Save information to politician file~~
5. ~~Compress~~ (`compress.py`: raw output gzipped, old runs pruned, `PP_COMPACT_JSON`)

### Scraped politician
1. ~~Walkthrough politician file's links for invalid links~~ (`link_checker.py`)
    1. ~~Remove invalid links~~ (`--apply`; kept under `removed_links`)
    2. ~~Remove links that don't match the title~~ (`mismatch`)
2. ~~Walkthrough list of sites~~
    2. ~~Read in list of sites from a file~~
3. ~~Use scrapy to walkthrough the site for relevant links~~
    2. ~~Search for politician information~~
4. ~~Scrape w/ appropriate tool~~
    - ~~Beautiful Soup - static~~
    - ~~Playwright -dynamic sites~~
    - ~~BeeScrapers - API/anti-bot/etc~~
5. ~~Update information to politician file~~
6. ~~Compress~~

### Execution
1. ~~One run that checks every available state for new candidates, reads the news and updates everything~~ (`run_all.sh`)
2. ~~A state-by-state check of every spider~~ (`check_states.sh`)
3. Point each state's config at its next election as it is posted (the check lists the choices)

### Setup and packaging
1. ~~Reconcile the `scraper/` vs `PoliticalPoller` package name (rename the folder, move `scrapy.cfg` to the repo root)~~
2. ~~Remove the nonexistent `PoliticalpollerPipeline` from `ITEM_PIPELINES` in `settings.py`~~
3. ~~Add a `requirements.txt` (or `pyproject.toml`) with pinned dependencies~~
4. ~~Replace the placeholder `USER_AGENT` contact info in `settings.py`~~ (repo URL, plus `PP_CONTACT`)
5. ~~Add `candidate_data/` and `candidate_results_*.json` to `.gitignore`~~ (saved data now lives in `data/`, and `candidate_results_*.json` is ignored too)
6. ~~Replace the bash heredocs in the run scripts with a proper Python CLI (`argparse`) if the scripts grow~~ (`cli.py`)
7. Move the postbacks to `form2request` and the pipelines off the deprecated `spider` argument (Scrapy 2.20 deprecations)

### Code gaps
1. ~~Implement `read_sites_file()` and `read_politician_file()` in `file_manipulation/file_reader.py` (and add the `typing.List` import)~~
2. ~~Add `find_political_assoc()` back once it is implemented (office, state, district, party, group affiliations, bills/orders)~~ (from saved data). Still to do: group affiliations and bills/orders need legislature / campaign-finance sources
3. ~~Generalize `_looks_solved()` beyond Minnesota~~ ~~Still to do: make the block-page markers (`captcha`, `radware`) configurable per site~~ (`block_markers`)
4. ~~Add a stronger candidate identifier to `candidate_hash()` when a site exposes one~~ (done: `filer_id`; Florida's `account=` id is used). Still to do: check the other states' candidate pages (Minnesota's included) for a filer/candidate ID
5. ~~Add tests~~ ~~add a CI workflow that runs `python3 -m pytest`~~. Still to do: browser-level tests for the Playwright fetchers

### Website
1. ~~Search across sites, and a party/office-level filter on the state pages~~
2. ~~Show write-in status, and `office_level` where a site provides it (IL does not)~~
3. ~~Link a candidate's news mentions~~
4. ~~Surface open review flags from `candidate_store` on a page~~

### More sources
1. ~~Add election site configs for WA, OK, KY, FL, MO, IL, AK, MD, VA, DE, MT, ND, SD, NM~~ (done, see Election Sites). Still to do:
    - ~~run `./probe_site.sh <state>` on each "URL only" state and fix its config~~ (FL, MO, DE, MT, ND, NM layouts read and fixed; MD moved to its CSVs; AK and VA explained). Still unchecked live: `ok`, `ak` (current election), `va` list pages: run `./check_states.sh ok ak va --browser-fallback`
    - Virginia: confirm the "numeric party column" report once its list pages can be fetched
    - find the 2027/2028 election ids for every state (`./check_states.sh` lists them)
    - ~~add postback support for the remaining paged or form-driven sites~~ (WA and BPro pagers done). Still to do: KY county filings and MO's election choice (form posts, not pagers)
    - add the remaining ~18 live-HTML states (`./check_states.sh` lists the candidate links on each one's landing page)
2. ~~Add document parsing (PDF/XLSX) for the 16 states that publish only documents; follow landing-page links since filenames change~~ (`document_reader.py`; MD, ME, IA, NC, WY, WI, CO, NH configured). Still to do: AL, CA, CT, IN, NE, NJ, NY, TN, WV, and checking the 7 unverified configs
3. ~~Handle county-decentralized states (TX, OH)~~ (County States). Still to do: run discovery, check the seeded counties live, and fill in the remaining 249 Texas / 82 Ohio counties
4. ~~Test each state site for bot protection and ASP.NET ViewState/postback handling~~ (`check_states.sh` rates BLOCKED / NO_TABLES / paged)
5. ~~Add news site configs beyond `cnn` (local and state organizations first, per `sitePolicy.md`)~~ (`news_outlets.py`). Still to do: confirm the discovered feeds (`./check_states.sh --news-only`) and mark them `verified`
6. Add candidate summarizer sites from `sitePolicy.md` (knowyourvotes.com, whoisrunning.org, kyc.vote, theballotbrief.com, ballotmatch.org)
7. ~~Add a body/snippet field to `NewsArticleItem` so news filtering can go beyond titles~~ (`summary`)

---

# Developer Support
[Buy me a Ko-Fi](https://ko-fi.com/opnanalysis)
