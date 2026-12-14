# -*- coding: utf-8 -*-

"""
Description: The news outlets the all-states run scrapes for candidate
    coverage, ordered the way sitePolicy.md asks: local and state outlets
    first, national ones last.

    Each outlet is read through its RSS/Atom feed or its Google News
    sitemap (NewsSpider "feed" mode), never by crawling the whole site:
    feeds are small, list only recent articles, carry a summary we can match
    candidate names against, and are what publishers expect bots to read.

    Keys per outlet:
      name        Display name
      homepage    Site root. With no "feeds", NewsSpider discovers them:
                  <link rel="alternate" type="application/rss+xml"> on the
                  homepage and "Sitemap:" lines in robots.txt that look like
                  news sitemaps
      feeds       Explicit feed / news-sitemap URLs (optional)
      scope       "local" (a city/region), "state" (statewide), "national"
      states      Postal codes the outlet covers (empty for national)
      kind        "newspaper", "public_media", "nonprofit", "broadcast", "wire"
      disabled    A reason string when the outlet refuses automated readers
                  (robots.txt disallows its feeds, or it answers 403 to
                  every feed request). Disabled outlets are skipped by the
                  run and the check; nothing is fetched from them.
      verified    True once a feed URL has been seen working
                  (./check_states.sh --news-only reports which work)

    States Newsroom runs a nonprofit statehouse outlet in most states, all on
    the same WordPress setup, so their feeds are <site>/feed/. Political
    balance matters for a neutral candidate site: the national list mixes
    outlets across the spectrum, and nothing here is an endorsement.

    To add an outlet: add an entry below. Its key becomes a NewsSpider site
    (./run_news_spider.sh -s <key>), and the all-states run picks it up.
LLM: claude-opus-5.5
"""

def _sn(key, name, domain, state, feeds=None):
    """A States Newsroom (or same-shaped nonprofit WordPress) statehouse outlet."""
    return key, {"name": name, "homepage": f"https://{domain}/", "feeds": feeds or [f"https://{domain}/feed/"],
                 "scope": "state", "states": [state], "kind": "nonprofit"}


def _local(key, name, domain, states, scope="local", kind="newspaper", feeds=None):
    return key, {"name": name, "homepage": f"https://{domain}/", "feeds": feeds or [],
                 "scope": scope, "states": list(states), "kind": kind}


def blox_feed(domain: str) -> str:
    """The all-articles RSS feed of a TownNews BLOX site (most Lee Enterprises
    papers). Their homepages advertise a "#topstory" feed instead, which is
    usually empty; this one lists the newest 50 articles."""
    return f"https://{domain}/search/?f=rss&t=article&l=50&s=start_time&sd=desc"


# Outlets that refuse automated readers. Seen in the Dec 2026 state check:
# robots.txt disallows their feeds and the feed URL answers 403.
_DISABLED = {
    "fl_orlandosentinel": "robots.txt disallows feeds; /feed/ answers 403 (Tribune Publishing)",
    "md_baltimoresun": "robots.txt disallows feeds; /feed/ answers 403",
    "il_chicagotribune": "robots.txt disallows feeds; /feed/ answers 403 (Tribune Publishing)",
    "va_pilot": "robots.txt disallows feeds; /feed/ answers 403 (Tribune Publishing)",
    "mn_pioneerpress": "robots.txt disallows feeds; /feed/ answers 403 (MediaNews Group)",
    "co_denverpost": "robots.txt disallows feeds; /feed/ answers 403 (MediaNews Group)",
    "sc_postandcourier": "robots.txt disallows its RSS search feed",
    "ap": "every feed and sitemap answers 403; AP offers its content through licensed APIs",
}

# BLOX sites: use the all-articles feed rather than the advertised top-story one.
_BLOX = {
    "mt_billingsgazette": "billingsgazette.com", "nm_santafenewmexican": "www.santafenewmexican.com",
    "ok_tulsaworld": "tulsaworld.com", "sd_rapidcityjournal": "rapidcityjournal.com",
    "va_richmondtimes": "richmond.com", "nd_bismarcktribune": "bismarcktribune.com",
    "wy_casperstartribune": "trib.com", "la_theadvocate": "www.theadvocate.com",
    "mo_postdispatch": "www.stltoday.com", "ne_omaha": "omaha.com",
}


_STATE_OUTLETS = [
    _sn("al_reflector", "Alabama Reflector", "alabamareflector.com", "AL"),
    _sn("ak_beacon", "Alaska Beacon", "alaskabeacon.com", "AK"),
    _sn("az_mirror", "Arizona Mirror", "azmirror.com", "AZ"),
    _sn("ar_advocate", "Arkansas Advocate", "arkansasadvocate.com", "AR"),
    _sn("ca_calmatters", "CalMatters", "calmatters.org", "CA"),
    _sn("co_newsline", "Colorado Newsline", "coloradonewsline.com", "CO"),
    _sn("ct_mirror", "CT Mirror", "ctmirror.org", "CT"),
    _sn("de_spotlight", "Spotlight Delaware", "spotlightdelaware.org", "DE"),
    _sn("fl_phoenix", "Florida Phoenix", "floridaphoenix.com", "FL"),
    _sn("ga_recorder", "Georgia Recorder", "georgiarecorder.com", "GA"),
    _sn("hi_civilbeat", "Honolulu Civil Beat", "www.civilbeat.org", "HI"),
    _sn("id_capitalsun", "Idaho Capital Sun", "idahocapitalsun.com", "ID"),
    _sn("il_capitolnews", "Capitol News Illinois", "capitolnewsillinois.com", "IL"),
    _sn("in_capitalchronicle", "Indiana Capital Chronicle", "indianacapitalchronicle.com", "IN"),
    _sn("ia_capitaldispatch", "Iowa Capital Dispatch", "iowacapitaldispatch.com", "IA"),
    _sn("ks_reflector", "Kansas Reflector", "kansasreflector.com", "KS"),
    _sn("ky_lantern", "Kentucky Lantern", "kentuckylantern.com", "KY"),
    _sn("la_illuminator", "Louisiana Illuminator", "lailluminator.com", "LA"),
    _sn("me_morningstar", "Maine Morning Star", "mainemorningstar.com", "ME"),
    _sn("md_matters", "Maryland Matters", "marylandmatters.org", "MD"),
    _sn("ma_commonwealthbeacon", "CommonWealth Beacon", "commonwealthbeacon.org", "MA"),
    _sn("mi_advance", "Michigan Advance", "michiganadvance.com", "MI"),
    _sn("mn_reformer", "Minnesota Reformer", "minnesotareformer.com", "MN"),
    _sn("ms_today", "Mississippi Today", "mississippitoday.org", "MS"),
    _sn("mo_independent", "Missouri Independent", "missouriindependent.com", "MO"),
    _sn("mt_dailymontanan", "Daily Montanan", "dailymontanan.com", "MT"),
    _sn("ne_examiner", "Nebraska Examiner", "nebraskaexaminer.com", "NE"),
    _sn("nv_current", "Nevada Current", "nevadacurrent.com", "NV"),
    _sn("nh_bulletin", "New Hampshire Bulletin", "newhampshirebulletin.com", "NH"),
    _sn("nj_monitor", "New Jersey Monitor", "newjerseymonitor.com", "NJ"),
    _sn("nm_sourcenm", "Source NM", "sourcenm.com", "NM"),
    _sn("ny_focus", "New York Focus", "nysfocus.com", "NY"),
    _sn("nc_newsline", "NC Newsline", "ncnewsline.com", "NC"),
    _sn("nd_monitor", "North Dakota Monitor", "northdakotamonitor.com", "ND"),
    _sn("oh_capitaljournal", "Ohio Capital Journal", "ohiocapitaljournal.com", "OH"),
    _sn("ok_voice", "Oklahoma Voice", "oklahomavoice.com", "OK"),
    _sn("or_capitalchronicle", "Oregon Capital Chronicle", "oregoncapitalchronicle.com", "OR"),
    _sn("pa_capitalstar", "Pennsylvania Capital-Star", "penncapital-star.com", "PA"),
    _sn("ri_current", "Rhode Island Current", "rhodeislandcurrent.com", "RI"),
    _sn("sc_dailygazette", "SC Daily Gazette", "scdailygazette.com", "SC"),
    _sn("sd_searchlight", "South Dakota Searchlight", "southdakotasearchlight.com", "SD"),
    _sn("tn_lookout", "Tennessee Lookout", "tennesseelookout.com", "TN"),
    _sn("tx_tribune", "The Texas Tribune", "www.texastribune.org", "TX", feeds=[]),
    _sn("ut_newsdispatch", "Utah News Dispatch", "utahnewsdispatch.com", "UT"),
    _sn("vt_digger", "VTDigger", "vtdigger.org", "VT"),
    _sn("va_mercury", "Virginia Mercury", "virginiamercury.com", "VA"),
    _sn("wa_standard", "Washington State Standard", "washingtonstatestandard.com", "WA"),
    _sn("wv_watch", "West Virginia Watch", "westvirginiawatch.com", "WV"),
    _sn("wi_examiner", "Wisconsin Examiner", "wisconsinexaminer.com", "WI"),
    _sn("wy_wyofile", "WyoFile", "wyofile.com", "WY"),
]

# Local newspapers and public media. Feeds are discovered from the homepage
# and robots.txt unless given. Listed for every state, with the states that
# have a candidate scraper covered most heavily.
_LOCAL_OUTLETS = [
    # Minnesota
    _local("mn_startribune", "Star Tribune", "www.startribune.com", ["MN"], scope="state"),
    _local("mn_mprnews", "MPR News", "www.mprnews.org", ["MN"], scope="state", kind="public_media"),
    _local("mn_pioneerpress", "Pioneer Press", "www.twincities.com", ["MN"]),
    _local("mn_duluthnewstribune", "Duluth News Tribune", "www.duluthnewstribune.com", ["MN"]),
    # Washington
    _local("wa_seattletimes", "The Seattle Times", "www.seattletimes.com", ["WA"], scope="state"),
    _local("wa_kuow", "KUOW", "www.kuow.org", ["WA"], kind="public_media"),
    _local("wa_spokesman", "The Spokesman-Review", "www.spokesman.com", ["WA"]),
    _local("wa_newstribune", "The News Tribune", "www.thenewstribune.com", ["WA"]),
    # Oklahoma
    _local("ok_oklahoman", "The Oklahoman", "www.oklahoman.com", ["OK"], scope="state"),
    _local("ok_tulsaworld", "Tulsa World", "tulsaworld.com", ["OK"]),
    _local("ok_kosu", "KOSU", "www.kosu.org", ["OK"], kind="public_media"),
    # Kentucky
    _local("ky_courierjournal", "Louisville Courier Journal", "www.courier-journal.com", ["KY"], scope="state"),
    _local("ky_heraldleader", "Lexington Herald-Leader", "www.kentucky.com", ["KY"]),
    _local("ky_lpm", "Louisville Public Media", "www.lpm.org", ["KY"], kind="public_media"),
    # Florida
    _local("fl_tampabaytimes", "Tampa Bay Times", "www.tampabay.com", ["FL"], scope="state"),
    _local("fl_miamiherald", "Miami Herald", "www.miamiherald.com", ["FL"]),
    _local("fl_orlandosentinel", "Orlando Sentinel", "www.orlandosentinel.com", ["FL"]),
    _local("fl_floridapolitics", "Florida Politics", "floridapolitics.com", ["FL"], scope="state",
           feeds=["https://floridapolitics.com/feed/"]),
    _local("fl_wusf", "WUSF", "www.wusf.org", ["FL"], kind="public_media"),
    # Missouri
    _local("mo_postdispatch", "St. Louis Post-Dispatch", "www.stltoday.com", ["MO"], scope="state"),
    _local("mo_kcstar", "The Kansas City Star", "www.kansascity.com", ["MO"]),
    _local("mo_kcur", "KCUR", "www.kcur.org", ["MO"], kind="public_media"),
    _local("mo_stlpr", "St. Louis Public Radio", "www.stlpr.org", ["MO"], kind="public_media"),
    # Illinois
    _local("il_chicagotribune", "Chicago Tribune", "www.chicagotribune.com", ["IL"], scope="state"),
    _local("il_suntimes", "Chicago Sun-Times", "chicago.suntimes.com", ["IL"]),
    _local("il_wbez", "WBEZ", "www.wbez.org", ["IL"], kind="public_media"),
    _local("il_sjr", "The State Journal-Register", "www.sj-r.com", ["IL"]),
    # Alaska
    _local("ak_adn", "Anchorage Daily News", "www.adn.com", ["AK"], scope="state"),
    _local("ak_alaskapublic", "Alaska Public Media", "alaskapublic.org", ["AK"], scope="state", kind="public_media"),
    # Maryland
    _local("md_baltimorebanner", "The Baltimore Banner", "www.thebaltimorebanner.com", ["MD"], scope="state"),
    _local("md_baltimoresun", "The Baltimore Sun", "www.baltimoresun.com", ["MD"]),
    _local("md_wypr", "WYPR", "www.wypr.org", ["MD"], kind="public_media"),
    # Virginia
    _local("va_richmondtimes", "Richmond Times-Dispatch", "richmond.com", ["VA"], scope="state"),
    _local("va_cardinal", "Cardinal News", "cardinalnews.org", ["VA"], kind="nonprofit",
           feeds=["https://cardinalnews.org/feed/"]),
    _local("va_vpm", "VPM News", "www.vpm.org", ["VA"], kind="public_media"),
    _local("va_pilot", "The Virginian-Pilot", "www.pilotonline.com", ["VA"]),
    # Delaware
    _local("de_delawareonline", "Delaware News Journal", "www.delawareonline.com", ["DE"], scope="state"),
    _local("de_publicmedia", "Delaware Public Media", "www.delawarepublic.org", ["DE"], scope="state", kind="public_media"),
    # Montana
    _local("mt_freepress", "Montana Free Press", "montanafreepress.org", ["MT"], scope="state", kind="nonprofit",
           feeds=["https://montanafreepress.org/feed/"]),
    _local("mt_mtpr", "Montana Public Radio", "www.mtpr.org", ["MT"], scope="state", kind="public_media"),
    _local("mt_billingsgazette", "Billings Gazette", "billingsgazette.com", ["MT"]),
    # North Dakota
    _local("nd_bismarcktribune", "Bismarck Tribune", "bismarcktribune.com", ["ND"], scope="state"),
    _local("nd_inforum", "InForum (Fargo)", "www.inforum.com", ["ND"]),
    _local("nd_prairiepublic", "Prairie Public News", "news.prairiepublic.org", ["ND"], scope="state", kind="public_media"),
    # South Dakota
    _local("sd_argusleader", "Argus Leader", "www.argusleader.com", ["SD"], scope="state"),
    _local("sd_sdpb", "South Dakota Public Broadcasting", "www.sdpb.org", ["SD"], scope="state", kind="public_media"),
    _local("sd_rapidcityjournal", "Rapid City Journal", "rapidcityjournal.com", ["SD"]),
    # New Mexico
    _local("nm_abqjournal", "Albuquerque Journal", "www.abqjournal.com", ["NM"], scope="state"),
    _local("nm_santafenewmexican", "Santa Fe New Mexican", "www.santafenewmexican.com", ["NM"]),
    _local("nm_kunm", "KUNM", "www.kunm.org", ["NM"], kind="public_media"),
    # Document states (PDF/XLSX/CSV lists)
    _local("me_pressherald", "Portland Press Herald", "www.pressherald.com", ["ME"], scope="state"),
    _local("me_mainepublic", "Maine Public", "www.mainepublic.org", ["ME"], scope="state", kind="public_media"),
    _local("ia_desmoinesregister", "The Des Moines Register", "www.desmoinesregister.com", ["IA"], scope="state"),
    _local("ia_iowapublicradio", "Iowa Public Radio", "www.iowapublicradio.org", ["IA"], scope="state", kind="public_media"),
    _local("nc_newsobserver", "The News & Observer", "www.newsobserver.com", ["NC"], scope="state"),
    _local("nc_wunc", "WUNC", "www.wunc.org", ["NC"], scope="state", kind="public_media"),
    _local("wy_casperstartribune", "Casper Star-Tribune", "trib.com", ["WY"], scope="state"),
    _local("wy_wyomingpublicmedia", "Wyoming Public Media", "www.wyomingpublicmedia.org", ["WY"], scope="state", kind="public_media"),
    _local("wi_jsonline", "Milwaukee Journal Sentinel", "www.jsonline.com", ["WI"], scope="state"),
    _local("wi_wpr", "Wisconsin Public Radio", "www.wpr.org", ["WI"], scope="state", kind="public_media"),
    _local("co_denverpost", "The Denver Post", "www.denverpost.com", ["CO"], scope="state"),
    _local("co_coloradosun", "The Colorado Sun", "coloradosun.com", ["CO"], scope="state", kind="nonprofit",
           feeds=["https://coloradosun.com/feed/"]),
    _local("co_cpr", "Colorado Public Radio", "www.cpr.org", ["CO"], scope="state", kind="public_media"),
    _local("nh_unionleader", "New Hampshire Union Leader", "www.unionleader.com", ["NH"], scope="state"),
    _local("nh_nhpr", "New Hampshire Public Radio", "www.nhpr.org", ["NH"], scope="state", kind="public_media"),
    # One major statewide paper or public broadcaster for each remaining state.
    _local("al_com", "AL.com", "www.al.com", ["AL"], scope="state"),
    _local("az_republic", "The Arizona Republic", "www.azcentral.com", ["AZ"], scope="state"),
    _local("ar_democratgazette", "Arkansas Democrat-Gazette", "www.arkansasonline.com", ["AR"], scope="state"),
    _local("ca_latimes", "Los Angeles Times", "www.latimes.com", ["CA"], scope="state"),
    _local("ct_ctpublic", "Connecticut Public", "www.ctpublic.org", ["CT"], scope="state", kind="public_media"),
    _local("dc_wamu", "WAMU", "wamu.org", ["DC", "MD", "VA"], kind="public_media"),
    _local("ga_ajc", "The Atlanta Journal-Constitution", "www.ajc.com", ["GA"], scope="state"),
    _local("hi_staradvertiser", "Honolulu Star-Advertiser", "www.staradvertiser.com", ["HI"], scope="state"),
    _local("id_statesman", "Idaho Statesman", "www.idahostatesman.com", ["ID"], scope="state"),
    _local("in_indystar", "IndyStar", "www.indystar.com", ["IN"], scope="state"),
    _local("ks_kcur_ks", "Kansas News Service", "www.kcur.org", ["KS"], scope="state", kind="public_media"),
    _local("la_theadvocate", "The Advocate", "www.theadvocate.com", ["LA"], scope="state"),
    _local("ma_bostonglobe", "The Boston Globe", "www.bostonglobe.com", ["MA"], scope="state"),
    _local("mi_bridge", "Bridge Michigan", "www.bridgemi.com", ["MI"], scope="state", kind="nonprofit"),
    _local("ms_clarionledger", "Clarion Ledger", "www.clarionledger.com", ["MS"], scope="state"),
    _local("ne_omaha", "Omaha World-Herald", "omaha.com", ["NE"], scope="state"),
    _local("nv_independent", "The Nevada Independent", "thenevadaindependent.com", ["NV"], scope="state", kind="nonprofit",
           feeds=["https://thenevadaindependent.com/feed"]),
    _local("nj_njspotlight", "NJ Spotlight News", "www.njspotlightnews.org", ["NJ"], scope="state", kind="public_media"),
    _local("ny_cityandstate", "City & State New York", "www.cityandstateny.com", ["NY"], scope="state"),
    _local("oh_cleveland", "Cleveland.com", "www.cleveland.com", ["OH"], scope="state"),
    _local("or_opb", "OPB", "www.opb.org", ["OR"], scope="state", kind="public_media"),
    _local("pa_spotlightpa", "Spotlight PA", "www.spotlightpa.org", ["PA"], scope="state", kind="nonprofit"),
    _local("ri_providencejournal", "The Providence Journal", "www.providencejournal.com", ["RI"], scope="state"),
    _local("sc_postandcourier", "The Post and Courier", "www.postandcourier.com", ["SC"], scope="state"),
    _local("tn_tennessean", "The Tennessean", "www.tennessean.com", ["TN"], scope="state"),
    _local("tx_houstonchronicle", "Houston Chronicle", "www.houstonchronicle.com", ["TX"], scope="state"),
    _local("ut_saltlaketribune", "The Salt Lake Tribune", "www.sltrib.com", ["UT"], scope="state"),
    _local("vt_vtpublic", "Vermont Public", "www.vermontpublic.org", ["VT"], scope="state", kind="public_media"),
    _local("wv_mountainstatespotlight", "Mountain State Spotlight", "mountainstatespotlight.org", ["WV"],
           scope="state", kind="nonprofit"),
]

_NATIONAL_OUTLETS = [
    ("ap", {"name": "Associated Press", "homepage": "https://apnews.com/", "feeds": [], "kind": "wire"}),
    ("npr", {"name": "NPR Politics", "homepage": "https://www.npr.org/",
             "feeds": ["https://feeds.npr.org/1014/rss.xml"], "kind": "public_media"}),
    ("pbs", {"name": "PBS News", "homepage": "https://www.pbs.org/newshour/",
             "feeds": ["https://www.pbs.org/newshour/feeds/rss/politics"], "kind": "public_media"}),
    ("politico", {"name": "Politico", "homepage": "https://www.politico.com/",
                  "feeds": ["https://rss.politico.com/politics-news.xml"], "kind": "newspaper"}),
    ("thehill", {"name": "The Hill", "homepage": "https://thehill.com/",
                 "feeds": ["https://thehill.com/homenews/campaign/feed/"], "kind": "newspaper"}),
    ("nyt", {"name": "The New York Times", "homepage": "https://www.nytimes.com/",
             "feeds": ["https://rss.nytimes.com/services/xml/rss/nyt/Politics.xml"], "kind": "newspaper"}),
    ("wapo", {"name": "The Washington Post", "homepage": "https://www.washingtonpost.com/",
              "feeds": ["https://feeds.washingtonpost.com/rss/politics"], "kind": "newspaper"}),
    ("foxnews", {"name": "Fox News Politics", "homepage": "https://www.foxnews.com/",
                 "feeds": ["https://moxie.foxnews.com/google-publisher/politics.xml"], "kind": "broadcast"}),
    ("nbcnews", {"name": "NBC News Politics", "homepage": "https://www.nbcnews.com/",
                 "feeds": ["https://feeds.nbcnews.com/nbcnews/public/politics"], "kind": "broadcast"}),
    ("cbsnews", {"name": "CBS News Politics", "homepage": "https://www.cbsnews.com/",
                 "feeds": ["https://www.cbsnews.com/latest/rss/politics"], "kind": "broadcast"}),
    ("abcnews", {"name": "ABC News Politics", "homepage": "https://abcnews.go.com/",
                 "feeds": ["https://abcnews.go.com/abcnews/politicsheadlines"], "kind": "broadcast"}),
    ("washingtonexaminer", {"name": "Washington Examiner", "homepage": "https://www.washingtonexaminer.com/",
                            "feeds": [], "kind": "newspaper"}),
    ("realclearpolitics", {"name": "RealClearPolitics", "homepage": "https://www.realclearpolitics.com/",
                           "feeds": [], "kind": "newspaper"}),
    ("stateline", {"name": "Stateline", "homepage": "https://stateline.org/",
                   "feeds": ["https://stateline.org/feed/"], "kind": "nonprofit"}),
    ("votebeat", {"name": "Votebeat", "homepage": "https://www.votebeat.org/", "feeds": [], "kind": "nonprofit"}),
    ("ballotpedia_news", {"name": "Ballotpedia News", "homepage": "https://news.ballotpedia.org/",
                          "feeds": ["https://news.ballotpedia.org/feed/"], "kind": "nonprofit"}),
]

NEWS_OUTLETS = {}
for _key, _entry in _LOCAL_OUTLETS + _STATE_OUTLETS:
    NEWS_OUTLETS[_key] = _entry
for _key, _entry in _NATIONAL_OUTLETS:
    NEWS_OUTLETS[_key] = {**_entry, "scope": "national", "states": []}
for _key, _domain in _BLOX.items():
    NEWS_OUTLETS[_key]["feeds"] = [blox_feed(_domain)]
for _key, _reason in _DISABLED.items():
    NEWS_OUTLETS[_key]["disabled"] = _reason
for _entry in NEWS_OUTLETS.values():
    _entry.setdefault("verified", False)
    _entry.setdefault("disabled", None)

# Paths tried, in order, when an outlet has no configured feed and its homepage
# advertises none (or refuses the request). Common CMS defaults: WordPress,
# Grove, Arc XP, BLOX, generic.
COMMON_FEED_PATHS = ("/feed/", "/rss", "/rss.xml", "/index.rss", "/feed.xml", "/arc/outboundfeeds/rss/",
                     "/search/?f=rss&t=article&l=50&s=start_time&sd=desc")

SCOPE_ORDER = {"local": 0, "state": 1, "national": 2}


"""
Description: The outlets to scrape for a set of states, local first, then
    statewide, then national (sitePolicy.md's priority order).
Param[in] states:           Postal codes; None = every outlet
Param[in] include_national: Add the national outlets
Param[in] include_disabled: Also list outlets marked disabled
Param[out] keys:            Outlet keys in priority order
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def outlets_for_states(states=None, include_national: bool = True, include_disabled: bool = False) -> list:
    wanted = {s.upper() for s in states} if states else None
    keys = []
    for key, entry in NEWS_OUTLETS.items():
        if entry.get("disabled") and not include_disabled:
            continue
        if entry["scope"] == "national":
            if include_national:
                keys.append(key)
        elif wanted is None or wanted & set(entry["states"]):
            keys.append(key)
    return sorted(keys, key=lambda k: (SCOPE_ORDER[NEWS_OUTLETS[k]["scope"]], k))


"""
Description: Builds the NewsSpider site config for an outlet: feed mode,
    allowed to fetch from the outlet's own domain (and its feed hosts).
Param[in] key:     Key in NEWS_OUTLETS
Param[out] config: Dict for site_configs.get_site_config()
Owner: @open-analysis
LLM: claude-opus-5.5
"""
def outlet_site_config(key: str) -> dict:
    from urllib.parse import urlparse
    entry = NEWS_OUTLETS[key]
    hosts = {urlparse(entry["homepage"]).hostname}
    hosts |= {urlparse(f).hostname for f in entry.get("feeds") or []}
    domains = sorted({h[4:] if h.startswith("www.") else h for h in hosts if h})
    return {
        "mode": "feed",
        "allowed_domains": domains,
        "homepage": entry["homepage"],
        "feeds": list(entry.get("feeds") or []),
        "outlet": entry["name"],
        "scope": entry["scope"],
        "states": list(entry["states"]),
    }
