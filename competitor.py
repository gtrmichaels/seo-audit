"""
Dan & Michaels — Competitor Comparison  v2.3
competitor.py

Runs a lightweight audit on the client + up to 3 competitors,
then produces a side-by-side comparison table showing exactly
where the client wins, loses, and has quick-win opportunities.

Usage:
    from competitor import CompetitorAnalyzer

    ca = CompetitorAnalyzer(
        client_url    = "https://lakelandcargo.co.ke",
        competitors   = [
            "https://fargocourier.co.ke",
            "https://g4s.com/en-ke",
        ],
        business_type = "courier",
        city          = "Eldoret",
    )
    results = ca.run()
    ca.report()
    ca.quick_wins()     # prints what client can fix this week to beat competitors
"""

import time
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse

from audit_crawl import AuditCrawler, CategoryScorer, FindingsChecklist

BOLD   = "\033[1m"
DIM    = "\033[2m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
RED    = "\033[91m"
CYAN   = "\033[96m"
RESET  = "\033[0m"
TICK   = f"{GREEN}✓{RESET}"
CROSS  = f"{RED}✗{RESET}"
WARN   = f"{YELLOW}⚠{RESET}"
def signals_from_crawler(crawler):
    return CompetitorAnalyzer.signals_from_crawler(crawler)

# ─── Lightweight site probe ────────────────────────────────────────────────────
# Faster than a full AuditCrawler.run() — only fetches what we need for comparison

PROBE_PATHS = [
    ("robots_txt", "/robots.txt"),
    ("sitemap",    "/sitemap.xml"),
    ("homepage",   "/"),
    ("contact",    "/contact"),
]

FALLBACKS = {
    "contact": ["/contact-us", "/get-in-touch", "/contacts"],
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}


def _probe_site(base_url, delay=0.3):
    """
    Lightweight probe — fetches 4 pages, extracts 14 signals.
    Returns a signals dict. Much faster than a full 8-page audit.
    """
    parsed   = urlparse(base_url.rstrip("/"))
    base     = f"{parsed.scheme}://{parsed.netloc}"
    domain   = parsed.netloc
    session  = requests.Session()
    session.headers.update(HEADERS)

    raw = {}

    for label, path in PROBE_PATHS:
        url = base + path
        try:
            r = session.get(url, timeout=10, allow_redirects=True)
            if r.status_code == 200:
                raw[label] = {"status": "ok", "text": r.text,
                              "headers": dict(r.headers), "hops": len(r.history)}
            elif r.status_code == 404:
                # Try fallbacks for contact
                if label in FALLBACKS:
                    found = False
                    for alt in FALLBACKS[label]:
                        try:
                            r2 = session.get(base + alt, timeout=8, allow_redirects=True)
                            if r2.status_code == 200:
                                raw[label] = {"status": "ok", "text": r2.text,
                                              "headers": dict(r2.headers), "hops": 0}
                                found = True
                                break
                        except Exception:
                            pass
                    if not found:
                        raw[label] = {"status": "not_found", "text": "", "headers": {}}
                else:
                    raw[label] = {"status": "not_found", "text": "", "headers": {}}
            else:
                raw[label] = {"status": f"http_{r.status_code}", "text": "", "headers": {}}
        except requests.exceptions.Timeout:
            raw[label] = {"status": "timeout", "text": "", "headers": {}}
        except Exception as e:
            raw[label] = {"status": "error", "text": "", "headers": {}}

        time.sleep(delay)

    # ── Extract signals ────────────────────────────────────────────────────────
    sig = {
        "domain":          domain,
        "base_url":        base,
        "https":           base.startswith("https://"),
        "hsts":            False,
        "robots_open":     False,
        "sitemap_exists":  False,
        "sitemap_urls":    0,
        "title":           None,
        "title_len":       0,
        "has_meta_desc":   False,
        "has_h1":          False,
        "has_schema":      False,
        "has_og":          False,
        "has_twitter":     False,
        "has_pricing":     False,
        "has_email":       False,
        "has_phone":       False,
        "has_whatsapp":    False,
        "has_social":      False,
        "has_blog_link":   False,
        "word_count_home": 0,
        "img_count":       0,
        "script_count":    0,
        "internal_links":  0,
    }

    import re

    EMAIL_PAT = r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"
    PHONE_PAT = r"(\+254|07|01)[\d\s\-]{8,12}"
    PRICE_PAT = [r"kes\s*[\d,]+", r"ksh", r"price", r"rate[sd]?",
                 r"/month", r"per night", r"starting from"]

    # robots.txt
    rt = raw.get("robots_txt", {})
    if rt.get("status") == "ok":
        text = rt["text"].lower()
        has_disallow_all = bool(re.search(r"disallow:\s*/\s*$", text, re.M))
        has_allow        = bool(re.search(r"allow:\s*/", text))
        sig["robots_open"] = not (has_disallow_all and not has_allow)
    # robots_disallowed from web_fetch → closed
    elif rt.get("status") in ("robots_disallowed",):
        sig["robots_open"] = False

    # sitemap
    sm = raw.get("sitemap", {})
    if sm.get("status") == "ok":
        sig["sitemap_exists"] = True
        sig["sitemap_urls"]   = len(re.findall(r"<loc>", sm["text"], re.I))

    # homepage
    hp = raw.get("homepage", {})
    if hp.get("status") == "ok":
        soup = BeautifulSoup(hp["text"], "html.parser")
        text = soup.get_text(separator=" ")

        t = soup.find("title")
        if t:
            sig["title"]     = t.get_text().strip()
            sig["title_len"] = len(sig["title"])

        meta = soup.find("meta", attrs={"name": "description"})
        sig["has_meta_desc"] = bool(meta and meta.get("content", "").strip())

        h1s = soup.find_all("h1")
        sig["has_h1"] = bool(h1s)

        sig["has_schema"]   = bool(re.search(r"application/ld\+json", hp["text"], re.I))
        sig["has_og"]       = bool(soup.find("meta", property="og:title"))
        sig["has_twitter"]  = bool(soup.find("meta", attrs={"name": "twitter:card"}))

        sig["has_pricing"]  = any(re.search(p, text.lower()) for p in PRICE_PAT)
        sig["has_email"]    = bool(re.findall(EMAIL_PAT, hp["text"]))
        sig["has_phone"]    = bool(re.findall(PHONE_PAT, hp["text"]))
        sig["has_whatsapp"] = bool(re.search(r"wa\.me|whatsapp", hp["text"], re.I))

        for plat in ["instagram", "facebook", "twitter", "tiktok", "linkedin", "youtube"]:
            if plat + ".com" in hp["text"].lower():
                sig["has_social"] = True
                break

        for kw in ["/blog", "/news", "/articles", "/resources"]:
            if kw in hp["text"].lower():
                sig["has_blog_link"] = True
                break

        sig["word_count_home"] = len(text.split())
        sig["img_count"]       = len(soup.find_all("img"))
        sig["script_count"]    = len(soup.find_all("script"))
        sig["internal_links"]  = len([
            a for a in soup.find_all("a", href=True)
            if a["href"].startswith("/") or domain in a["href"]
        ])

        # HSTS from response headers
        hdr = hp.get("headers", {})
        sig["hsts"] = bool(
            hdr.get("Strict-Transport-Security") or
            hdr.get("strict-transport-security")
        )

    # contact page
    ct = raw.get("contact", {})
    if ct.get("status") == "ok":
        if not sig["has_email"]:
            sig["has_email"] = bool(re.findall(EMAIL_PAT, ct["text"]))
        if not sig["has_phone"]:
            sig["has_phone"] = bool(re.findall(PHONE_PAT, ct["text"]))
        if not sig["has_whatsapp"]:
            sig["has_whatsapp"] = bool(re.search(r"wa\.me|whatsapp", ct["text"], re.I))

    return sig


def _quick_score(sig):
    """
    Fast score estimate from probe signals.
    Not as detailed as CategoryScorer but consistent across all sites.
    """
    score = 100
    if not sig["https"]:          score -= 20
    if not sig["robots_open"]:    score -= 25
    if not sig["sitemap_exists"]: score -= 15
    if not sig["has_meta_desc"]:  score -= 12
    if not sig["has_h1"]:         score -= 8
    if not sig["has_schema"]:     score -= 10
    if not sig["has_og"]:         score -= 5
    if not sig["has_pricing"]:    score -= 8
    if not sig["has_email"]:      score -= 8
    if not sig["has_phone"]:      score -= 5
    if sig["word_count_home"] < 200: score -= 8
    if not sig["has_blog_link"]:  score -= 5
    if sig["title_len"] > 65:     score -= 4
    if sig["title_len"] < 30 and sig["title_len"] > 0: score -= 6
    return max(5, min(100, score))


# ═══════════════════════════════════════════════════════════════════════════════
# COMPETITOR ANALYZER
# ═══════════════════════════════════════════════════════════════════════════════

# The 18 signals we compare — label, dict key, description
COMPARISON_METRICS = [
    # Technical
    ("HTTPS",          "https",          "technical"),
    ("HSTS header",    "hsts",           "technical"),
    ("robots.txt open","robots_open",    "technical"),
    ("Sitemap exists", "sitemap_exists", "technical"),
    ("Sitemap URLs",   "sitemap_urls",   "technical"),
    # On-page
    ("Title tag",      "has_title",      "on_page"),
    ("Meta description","has_meta_desc", "on_page"),
    ("H1 tag",         "has_h1",         "on_page"),
    ("Schema markup",  "has_schema",     "technical"),
    ("OpenGraph tags", "has_og",         "on_page"),
    ("Twitter cards",  "has_twitter",    "on_page"),
    # Content
    ("Pricing visible","has_pricing",    "content"),
    ("Blog / content", "has_blog_link",  "content"),
    ("Word count home","word_count_home","content"),
    # Local / contact
    ("Email on site",  "has_email",      "local"),
    ("Phone on site",  "has_phone",      "local"),
    ("WhatsApp link",  "has_whatsapp",   "local"),
    ("Social links",   "has_social",     "local"),
]

CATEGORY_COLOURS = {
    "technical": CYAN,
    "on_page":   "\033[35m",   # magenta
    "content":   YELLOW,
    "local":     GREEN,
}


class CompetitorAnalyzer:
    """
    Probes the client site and up to 3 competitors.
    Produces a comparison table and quick-win analysis.
    """

    def __init__(self, client_url, competitors,
                 business_type="generic", city="Eldoret",
                 client_signals=None):
        """
        client_url:     the site we're selling to
        competitors:    list of 1-3 competitor URLs
        client_signals: optional — pass pre-probed signals to avoid re-fetching
                        (useful when AuditCrawler already ran on the client)
        """
        if len(competitors) > 3:
            competitors = competitors[:3]

        self.client_url    = client_url.rstrip("/")
        self.competitor_urls = [u.rstrip("/") for u in competitors]
        self.business_type = business_type
        self.city          = city
        self._client_sig   = client_signals   # pre-loaded if available

        self.all_signals   = {}   # domain → signals dict
        self.all_scores    = {}   # domain → int score

    # ── Run ───────────────────────────────────────────────────────────────────

    def run(self, delay=0.4):
        """Probe all sites. Returns dict of domain → signals."""
        all_urls = [self.client_url] + self.competitor_urls

        for url in all_urls:
            domain = urlparse(url).netloc
            is_client = (url == self.client_url)

            print(f"  Probing {domain} {'(CLIENT)' if is_client else '(competitor)'}...",
                  end=" ", flush=True)

            if is_client and self._client_sig:
                sig   = self._client_sig
                score = _quick_score(sig)
                print(f"loaded from existing audit")
            else:
                sig   = _probe_site(url, delay=delay)
                score = _quick_score(sig)
                print(f"score {score}/100")

            # Derive has_title from title value
            sig["has_title"] = bool(sig.get("title"))

            self.all_signals[domain] = sig
            self.all_scores[domain]  = score

        return self.all_signals

    # ── Signals from existing crawler ─────────────────────────────────────────

    @staticmethod
    def signals_from_crawler(crawler):
        """
        Convert a completed AuditCrawler's results into probe-compatible signals.
        Pass as client_signals= to avoid re-fetching the client site.
        """
        def ok(page): return crawler.results.get(page, {}).get("status") == "ok"
        def sig(page): return crawler.results.get(page, {}).get("signals", {})

        import re
        PRICE_PAT = [r"kes\s*[\d,]+", r"ksh", r"price", r"rate[sd]?",
                     r"/month", r"starting from"]

        has_pricing = any(
            any(re.search(p, (sig(page).get("snippet") or "").lower())
                for p in PRICE_PAT)
            for page in crawler.results if ok(page)
        )

        has_social = any(
            sig(page).get("socials")
            for page in crawler.results if ok(page)
        )

        has_blog = ok("blog") and (sig("blog").get("word_count", 0) > 50)

        title     = sig("homepage").get("title") or ""
        emails    = list(crawler.emails_found)

        # robots
        rt = crawler.results.get("robots_txt", {})
        if rt.get("status") == "ok":
            import re as re2
            txt = rt.get("signals", {})
            robots_open = not (txt.get("disallow_all") and not txt.get("allow_all"))
        elif rt.get("status") == "robots_disallowed":
            robots_open = False
        else:
            robots_open = True   # unknown — assume open

        sm         = crawler.results.get("sitemap", {})
        sm_exists  = sm.get("status") == "ok"
        sm_urls    = sm.get("signals", {}).get("url_count", 0) if sm_exists else 0

        return {
            "domain":          crawler.domain,
            "base_url":        crawler.base_url,
            "https":           crawler.base_url.startswith("https://"),
            "hsts":            False,  # not captured in base crawler
            "robots_open":     robots_open,
            "sitemap_exists":  sm_exists,
            "sitemap_urls":    sm_urls,
            "title":           title,
            "title_len":       len(title),
            "has_title":       bool(title),
            "has_meta_desc":   bool(sig("homepage").get("meta_description")),
            "has_h1":          bool(sig("homepage").get("h1")),
            "has_schema":      bool(sig("homepage").get("has_schema")),
            "has_og":          bool(sig("homepage").get("og_title")),
            "has_twitter":     bool(sig("homepage").get("twitter_card")),
            "has_pricing":     has_pricing,
            "has_email":       bool(emails),
            "has_phone":       bool(sig("contact").get("phones") or
                                    sig("homepage").get("phones")),
            "has_whatsapp":    any(
                sig(p).get("has_whatsapp") or sig(p).get("whatsapp_number")
                for p in crawler.results if ok(p)
            ),
            "has_social":      has_social,
            "has_blog_link":   has_blog,
            "word_count_home": sig("homepage").get("word_count", 0),
            "img_count":       sig("homepage").get("image_count", 0),
            "script_count":    sig("homepage").get("script_count", 0),
            "internal_links":  sig("homepage").get("internal_link_count", 0),
        }

    # ── Report ────────────────────────────────────────────────────────────────

    def report(self):
        """Print the full comparison table."""
        if not self.all_signals:
            print("Run run() first.")
            return

        domains      = list(self.all_signals.keys())
        client_domain = urlparse(self.client_url).netloc

        # Column widths
        col_w   = max(20, max(len(d) for d in domains) + 2)
        label_w = 20

        print(f"\n{BOLD}{'='*60}")
        print(f"  COMPETITOR COMPARISON")
        print(f"{'='*60}{RESET}\n")

        # Header row
        header = f"  {'Metric':<{label_w}}"
        for d in domains:
            marker = " ★" if d == client_domain else ""
            header += f"  {(d + marker):<{col_w}}"
        print(BOLD + header + RESET)
        print("  " + "─" * (label_w + (col_w + 2) * len(domains)))

        # Score row
        score_row = f"  {'SEO Score':<{label_w}}"
        for d in domains:
            s    = self.all_scores[d]
            col  = GREEN if s >= 60 else (YELLOW if s >= 40 else RED)
            mark = BOLD if d == client_domain else ""
            score_row += f"  {col}{mark}{s}/100{RESET:<{col_w - 5}}"
        print(score_row)
        print("  " + "─" * (label_w + (col_w + 2) * len(domains)))

        # Metric rows grouped by category
        current_cat = None
        for metric_label, key, category in COMPARISON_METRICS:
            # Category header
            if category != current_cat:
                current_cat = category
                cat_colour  = CATEGORY_COLOURS.get(category, "")
                print(f"\n  {cat_colour}{DIM}{category.upper().replace('_',' ')}{RESET}")

            row = f"  {metric_label:<{label_w}}"
            for d in domains:
                val  = self.all_signals[d].get(key)
                is_c = (d == client_domain)

                # Format value
                if isinstance(val, bool):
                    cell = (TICK + "  ") if val else (CROSS + "  ")
                elif isinstance(val, int) and key in ("sitemap_urls",
                                                       "word_count_home",
                                                       "internal_links",
                                                       "img_count",
                                                       "script_count"):
                    cell = f"{val}"
                elif val is None:
                    cell = f"{DIM}?{RESET}  "
                elif isinstance(val, str) and len(val) > col_w - 2:
                    cell = val[:col_w - 5] + "..."
                else:
                    cell = str(val) if val else f"{DIM}—{RESET}"

                prefix = BOLD if is_c else ""
                suffix = RESET if is_c else ""
                row   += f"  {prefix}{cell}{suffix:<{max(0, col_w - len(str(val or '')))}}"

            print(row)

        print(f"\n  {'─' * (label_w + (col_w + 2) * len(domains))}")

        # Win / lose summary
        client_sig = self.all_signals.get(client_domain, {})
        comp_sigs  = {d: s for d, s in self.all_signals.items() if d != client_domain}

        wins   = []
        losses = []

        for metric_label, key, category in COMPARISON_METRICS:
            client_val = client_sig.get(key)
            for cd, cs in comp_sigs.items():
                comp_val = cs.get(key)
                if isinstance(client_val, bool) and isinstance(comp_val, bool):
                    if client_val and not comp_val:
                        wins.append(f"{metric_label} (vs {cd})")
                    elif not client_val and comp_val:
                        losses.append(f"{metric_label} (vs {cd})")

        print(f"\n{BOLD}  CLIENT WINS vs competitors:{RESET}")
        if wins:
            for w in wins[:6]:
                print(f"  {TICK}  {w}")
        else:
            print(f"  {YELLOW}None found — competitors lead on all signals{RESET}")

        print(f"\n{BOLD}  CLIENT LOSES to competitors:{RESET}")
        if losses:
            for l in losses[:6]:
                print(f"  {CROSS}  {l}")
        else:
            print(f"  {GREEN}Client leads on all signals — strong position{RESET}")

        print(f"\n{BOLD}{'='*60}{RESET}\n")

    # ── Quick wins ────────────────────────────────────────────────────────────

    def quick_wins(self):
        """
        Prints specific fixes the client can do this week to beat competitors
        on signals where they're currently losing.
        """
        if not self.all_signals:
            print("Run run() first.")
            return

        client_domain = urlparse(self.client_url).netloc
        client_sig    = self.all_signals.get(client_domain, {})
        comp_sigs     = {d: s for d, s in self.all_signals.items() if d != client_domain}

        # Signals where at least one competitor is ahead
        losing_signals = []
        for metric_label, key, category in COMPARISON_METRICS:
            cv = client_sig.get(key)
            if isinstance(cv, bool) and not cv:
                comps_with = [d for d, s in comp_sigs.items() if s.get(key)]
                if comps_with:
                    losing_signals.append((metric_label, key, category, comps_with))

        # Fix prescriptions
        FIX_MAP = {
            "has_schema":    ("Add LocalBusiness schema to homepage <head>",  "10 min", "high"),
            "has_og":        ("Add og:title + og:description + og:image meta tags", "15 min", "medium"),
            "has_twitter":   ("Add twitter:card meta tag to homepage <head>",  "5 min",  "low"),
            "has_meta_desc": ("Write and add meta descriptions to all key pages", "20 min", "high"),
            "robots_open":   ("Fix robots.txt — remove Disallow: /",           "5 min",  "critical"),
            "sitemap_exists":("Install Yoast or generate sitemap, submit to GSC", "15 min", "high"),
            "has_pricing":   ("Add indicative pricing or 'from' rates to services page", "30 min", "high"),
            "has_whatsapp":  ("Add WhatsApp click-to-chat link to homepage",    "5 min",  "medium"),
            "has_social":    ("Link your social media profiles from the homepage", "10 min", "low"),
            "has_blog_link": ("Create a blog or news section with 2-3 initial posts", "2 hrs", "medium"),
            "has_h1":        ("Add a clear H1 heading to every page",           "20 min", "high"),
            "hsts":          ("Enable HSTS via server config or Cloudflare",    "30 min", "medium"),
        }

        print(f"\n{BOLD}{'='*60}")
        print(f"  QUICK WINS — fix these to beat competitors this week")
        print(f"{'='*60}{RESET}\n")

        if not losing_signals:
            print(f"  {GREEN}Client already leads competitors on all measured signals.{RESET}\n")
            return

        # Sort by impact
        impact_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        ranked = []
        for metric_label, key, category, comps_with in losing_signals:
            fix_info = FIX_MAP.get(key)
            if fix_info:
                fix_text, time_est, impact = fix_info
                ranked.append((impact_order.get(impact, 9),
                               metric_label, key, comps_with, fix_text, time_est, impact))

        ranked.sort(key=lambda x: x[0])

        for i, (_, metric_label, key, comps_with, fix, time_est, impact) in enumerate(ranked, 1):
            imp_colour = RED if impact == "critical" else (YELLOW if impact == "high" else DIM)
            comps_str  = ", ".join(comps_with)
            print(f"  {BOLD}#{i} — {metric_label}{RESET}")
            print(f"  {imp_colour}[{impact.upper()}]{RESET}  ⏱ {time_est}  "
                  f"{DIM}Competitors with this: {comps_str}{RESET}")
            print(f"  Fix: {fix}")
            print()

        total_time = sum(
            int(r[5].split()[0]) if r[5].split()[0].isdigit() else 0
            for r in ranked
        )
        print(f"  {DIM}Total estimated fix time: {total_time}+ minutes{RESET}")
        print(f"\n{BOLD}{'='*60}{RESET}\n")

    # ── Export ────────────────────────────────────────────────────────────────

    def export_csv(self, filepath=None):
        """Export comparison table to CSV for sharing with clients."""
        import csv
        if not self.all_signals:
            print("Run run() first.")
            return

        client_domain = urlparse(self.client_url).netloc
        domains       = list(self.all_signals.keys())
        filepath      = filepath or f"competitor_comparison_{client_domain.replace('.','_')}.csv"

        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            # Header
            header = ["Metric", "Category"] + [
                d + (" (CLIENT)" if d == client_domain else "") for d in domains
            ]
            writer.writerow(header)
            # Score row
            writer.writerow(
                ["SEO Score", "overall"] +
                [f"{self.all_scores[d]}/100" for d in domains]
            )
            # Metric rows
            for metric_label, key, category in COMPARISON_METRICS:
                row = [metric_label, category]
                for d in domains:
                    val = self.all_signals[d].get(key)
                    if isinstance(val, bool):
                        row.append("Yes" if val else "No")
                    elif val is None:
                        row.append("?")
                    else:
                        row.append(str(val))
                writer.writerow(row)

        print(f"{GREEN}Comparison exported to: {filepath}{RESET}")
        return filepath
