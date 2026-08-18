"""
Dan & Michaels — SEO Audit System
audit_crawl.py  v2.0  |  Category Scoring Edition

Classes:
  AuditCrawler       — structured 8-page crawl, 12 signals per page
  FindingsChecklist  — 12 fixed checks every audit
  KeywordRankChecker — 5 target keywords per business type
  ContactFinder      — 3-step contact discovery
  CategoryScorer     — 6-category scoring (Technical, On-Page, Content,
                       Local SEO, Performance, Accessibility) [NEW v2.0]
"""

import re
import time
import requests
from urllib.parse import urlparse
from bs4 import BeautifulSoup

# ─── HEADERS ──────────────────────────────────────────────────────────────────
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}
TIMEOUT = 12

# ─── DETECTION PATTERNS ───────────────────────────────────────────────────────
PLACEHOLDER_PATTERNS = [
    r"lorem ipsum", r"phasellus", r"consectetur adipiscing",
    r"sed do eiusmod", r"ut labore et dolore", r"click here to edit",
    r"your text here", r"sample text", r"a descriptive paragraph",
    r"write something about yourself", r"insert text here",
    r"everything your .+ business needs is already here",
]
PRICING_PATTERNS = [
    r"kes\s*[\d,]+", r"ksh\s*[\d,]+", r"from\s+kes",
    r"price[sd]?", r"rate[sd]?", r"fee[sd]?",
    r"package[sd]?", r"/month", r"/hr", r"per night", r"starting from",
]
SCHEMA_PATTERNS = [
    r"application/ld\+json", r'"@type"',
]
EMAIL_PATTERN    = r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"
PHONE_PATTERN    = r"(\+254|07|01)[\d\s\-]{8,12}"
WHATSAPP_PATTERN = r"wa\.me|whatsapp"

# ─── CRAWL SEQUENCE ───────────────────────────────────────────────────────────
CRAWL_SEQUENCE = [
    ("robots_txt", "/robots.txt",  "Crawler access"),
    ("sitemap",    "/sitemap.xml", "Sitemap coverage"),
    ("homepage",   "/",            "Homepage — main signals"),
    ("about",      "/about",       "About — credentials and trust"),
    ("services",   "/services",    "Services — dedicated pages?"),
    ("contact",    "/contact",     "Contact — email, phone, address"),
    ("blog",       "/blog",        "Blog — real content or filler?"),
    ("listing",    None,           "Product/listing page"),
]
FALLBACK_PATHS = {
    "about":    ["/about-us", "/about_us", "/who-we-are", "/company"],
    "services": ["/our-services", "/what-we-do", "/solutions", "/products"],
    "contact":  ["/contact-us", "/get-in-touch", "/reach-us"],
    "blog":     ["/news", "/articles", "/resources", "/updates"],
}


# ═══════════════════════════════════════════════════════════════════════════════
# AUDIT CRAWLER
# ═══════════════════════════════════════════════════════════════════════════════

class AuditCrawler:
    def __init__(self, base_url, business_type="generic", city="Eldoret",
                 listing_path=None):
        parsed = urlparse(base_url.rstrip("/"))
        self.base_url      = f"{parsed.scheme}://{parsed.netloc}"
        self.domain        = parsed.netloc
        self.business_type = business_type
        self.city          = city
        self.results       = {}
        self.emails_found  = set()
        self._session      = requests.Session()
        self._session.headers.update(HEADERS)
        seq = list(CRAWL_SEQUENCE)
        if listing_path:
            seq[-1] = ("listing", listing_path, "Product/listing page")
        self._sequence = seq

    def _fetch(self, path):
        url = self.base_url + path
        try:
            r = self._session.get(url, timeout=TIMEOUT, allow_redirects=True)
            if r.status_code == 200:   return "ok", r.text
            elif r.status_code == 404: return "not_found", ""
            elif r.status_code == 403: return "robots_disallowed", ""
            else:                      return "server_error", ""
        except requests.exceptions.Timeout:      return "server_error", ""
        except requests.exceptions.ConnectionError: return "server_error", ""
        except Exception:                        return "server_error", ""

    def _fetch_with_fallback(self, label, primary):
        status, content = self._fetch(primary)
        if status == "ok":
            return status, content, primary
        for alt in FALLBACK_PATHS.get(label, []):
            status, content = self._fetch(alt)
            if status == "ok":
                return status, content, alt
            time.sleep(0.3)
        return status, content, primary

    def _parse(self, label, content):
        soup   = BeautifulSoup(content, "html.parser")
        sig    = {}
        issues = []
        text   = soup.get_text(separator=" ")
        tl     = text.lower()
        raw    = content

        # Title
        tt = soup.find("title")
        sig["title"] = tt.get_text().strip() if tt else None
        if not sig["title"]:
            issues.append("MISSING title tag")
        elif len(sig["title"]) < 30:
            issues.append(f"Title too short ({len(sig['title'])} chars)")
        elif len(sig["title"]) > 65:
            issues.append(f"Title too long ({len(sig['title'])} chars)")

        # Meta description
        meta = (soup.find("meta", attrs={"name": "description"}) or
                soup.find("meta", attrs={"name": "Description"}))
        sig["meta_description"] = meta["content"].strip() if (meta and meta.get("content")) else None
        if not sig["meta_description"]:
            issues.append("MISSING meta description")
        elif len(sig["meta_description"]) < 80:
            issues.append(f"Meta description short ({len(sig['meta_description'])} chars)")

        # H tags
        sig["h1"] = [h.get_text().strip() for h in soup.find_all("h1")]
        sig["h2_count"] = len(soup.find_all("h2"))
        sig["h3_count"] = len(soup.find_all("h3"))
        if not sig["h1"]:
            issues.append("MISSING H1 tag")
        elif len(sig["h1"]) > 1:
            issues.append(f"MULTIPLE H1 tags ({len(sig['h1'])})")

        # Heading hierarchy — h3 without h2
        if sig["h3_count"] > 0 and sig["h2_count"] == 0:
            issues.append("Heading hierarchy broken — H3 present but no H2")

        # Placeholder text
        found_ph = [p for p in PLACEHOLDER_PATTERNS if re.search(p, tl)]
        sig["placeholder_text"] = found_ph
        if found_ph:
            issues.append(f"PLACEHOLDER TEXT: {found_ph[0]}")

        # Pricing
        sig["has_pricing"] = any(re.search(p, tl) for p in PRICING_PATTERNS)

        # Schema
        sig["has_schema"] = any(re.search(p, raw, re.IGNORECASE) for p in SCHEMA_PATTERNS)
        if label == "homepage" and not sig["has_schema"]:
            issues.append("No schema markup on homepage")

        # OpenGraph
        og_title = soup.find("meta", property="og:title")
        og_desc  = soup.find("meta", property="og:description")
        og_image = soup.find("meta", property="og:image")
        sig["og_title"]       = bool(og_title)
        sig["og_description"] = bool(og_desc)
        sig["og_image"]       = bool(og_image)
        if label == "homepage" and not og_title:
            issues.append("Missing OpenGraph tags (og:title, og:description, og:image)")

        # Twitter cards
        tw_card = soup.find("meta", attrs={"name": "twitter:card"})
        sig["twitter_card"] = bool(tw_card)

        # Canonical
        can = soup.find("link", rel="canonical")
        sig["canonical"] = can["href"] if (can and can.get("href")) else None

        # Viewport meta
        viewport = soup.find("meta", attrs={"name": "viewport"})
        sig["has_viewport"] = bool(viewport)
        if not viewport:
            issues.append("Missing viewport meta tag — site may not be mobile-friendly")

        # Favicon
        fav = soup.find("link", rel=lambda r: r and "icon" in r)
        sig["has_favicon"] = bool(fav)

        # Emails, phones, WhatsApp, socials
        emails = list(set(re.findall(EMAIL_PATTERN, content)))
        phones = list(set(re.findall(PHONE_PATTERN, content)))
        sig["emails"]        = emails
        sig["phones"]        = phones
        sig["has_whatsapp"]  = bool(re.search(WHATSAPP_PATTERN, content, re.IGNORECASE))
        self.emails_found.update(emails)
        wa = re.search(r"wa\.me/(\d+)", content)
        sig["whatsapp_number"] = wa.group(1) if wa else None
        socials = {}
        for platform, pattern in [
            ("instagram", r"instagram\.com/([^\s'\"<>/][^\s'\"<>]*)"),
            ("tiktok",    r"tiktok\.com/@([^\s'\"<>]+)"),
            ("facebook",  r"facebook\.com/([^\s'\"<>?]+)"),
            ("youtube",   r"youtube\.com/@?([^\s'\"<>?]+)"),
        ]:
            m = re.search(pattern, content, re.IGNORECASE)
            if m:
                socials[platform] = m.group(0)
        sig["socials"] = socials

        # Images
        imgs = soup.find_all("img")
        sig["image_count"]        = len(imgs)
        sig["images_missing_alt"] = sum(1 for i in imgs if not i.get("alt"))
        if sig["images_missing_alt"] > 3:
            issues.append(f"{sig['images_missing_alt']} images missing alt text")

        # Internal links
        links    = soup.find_all("a", href=True)
        internal = [l["href"] for l in links
                    if l["href"].startswith("/") or self.domain in l["href"]]
        sig["internal_link_count"] = len(internal)

        # External links
        external = [l["href"] for l in links
                    if l["href"].startswith("http") and self.domain not in l["href"]]
        sig["external_link_count"] = len(external)

        # Word count
        sig["word_count"] = len(text.split())
        if label not in ("robots_txt", "sitemap") and sig["word_count"] < 200:
            issues.append(f"Thin content (~{sig['word_count']} words)")

        # Page size estimate
        sig["html_size_kb"] = round(len(content) / 1024, 1)

        # Script / style counts (performance indicator)
        sig["script_count"] = len(soup.find_all("script"))
        sig["style_count"]  = len(soup.find_all("link", rel="stylesheet"))

        # ARIA signals (accessibility)
        sig["has_aria"]    = bool(re.search(r'aria-', content))
        sig["has_role"]    = bool(re.search(r'role=["\']', content))
        form_labels        = len(soup.find_all("label"))
        form_inputs        = len(soup.find_all(["input", "textarea", "select"]))
        sig["unlabelled_inputs"] = max(0, form_inputs - form_labels)

        # robots.txt specific
        if label == "robots_txt":
            sig["disallow_all"]      = bool(re.search(r"Disallow:\s*/\s*$", content, re.M))
            sig["allow_all"]         = bool(re.search(r"Allow:\s*/", content))
            sig["sitemap_in_robots"] = bool(re.search(r"Sitemap:", content, re.I))
            if sig["disallow_all"] and not sig["allow_all"]:
                issues.append("CRITICAL: Disallow: / in robots.txt — blocks GoogleBot")

        # sitemap specific
        if label == "sitemap":
            url_count = len(re.findall(r"<loc>", content, re.I))
            sig["url_count"] = url_count
            if url_count == 0:
                issues.append("Sitemap empty — no <loc> entries")
            elif url_count < 5:
                issues.append(f"Sitemap only {url_count} URLs")

        sig["snippet"] = " ".join(text.split())[:300]
        return sig, issues

    def print_queue(self):
        print(f"\n{'='*60}\nCRAWL QUEUE — {self.domain}\n{'='*60}")
        for i, (label, path, reason) in enumerate(self._sequence, 1):
            url = (self.base_url + path) if path else "SKIP"
            print(f"  {i}. [{label:12s}] {url}")
            print(f"             ↳ {reason}")
        print(f"{'='*60}\n")

    def run(self, delay=0.5):
        print(f"\nCrawling {self.domain} ...")
        for label, path, _ in self._sequence:
            if path is None:
                self.results[label] = {"status": "skip", "signals": {}, "issues": []}
                print(f"  [{label:12s}] SKIP")
                continue
            if label in FALLBACK_PATHS:
                status, content, used = self._fetch_with_fallback(label, path)
            else:
                status, content = self._fetch(path)
                used = path
            if status == "ok":
                signals, issues = self._parse(label, content)
                self.results[label] = {"status": "ok", "path": used,
                                       "signals": signals, "issues": issues}
                print(f"  [{label:12s}] OK  ({len(issues)} issue{'s' if len(issues)!=1 else ''})")
            else:
                self.results[label] = {"status": status, "signals": {}, "issues": [status]}
                print(f"  [{label:12s}] {status.upper()}")
            time.sleep(delay)
        ok = sum(1 for r in self.results.values() if r["status"] == "ok")
        print(f"Done — {ok}/8 pages fetched.\n")

    def ingest(self, label, content, fetch_status="ok"):
        """Manual feed — for use inside Claude or testing."""
        if fetch_status != "ok":
            self.results[label] = {"status": fetch_status, "signals": {}, "issues": [fetch_status]}
            return
        signals, issues = self._parse(label, content)
        self.results[label] = {"status": "ok", "signals": signals, "issues": issues}

    def report(self):
        all_issues, critical, high, medium = [], [], [], []
        print(f"\n{'='*60}\nAUDIT FINDINGS — {self.domain}\n{'='*60}")
        for label, path, _ in self._sequence:
            r = self.results.get(label, {})
            if not r:
                continue
            print(f"\n  [{label.upper():13s}] {r['status']}")
            if r["status"] != "ok":
                continue
            s = r["signals"]
            if s.get("title"):
                print(f"    Title   : {s['title'][:70]}")
            if s.get("h1"):
                print(f"    H1      : {', '.join(s['h1'])[:70]}")
            if s.get("emails"):
                print(f"    Emails  : {', '.join(s['emails'][:2])}")
            if s.get("whatsapp_number"):
                print(f"    WA      : +{s['whatsapp_number']}")
            if label == "robots_txt":
                print(f"    Block   : disallow_all={s.get('disallow_all')}  allow={s.get('allow_all')}")
            if label == "sitemap":
                print(f"    URLs    : {s.get('url_count', 0)}")
            print(f"    Pricing : {s.get('has_pricing')}  Schema: {s.get('has_schema')}  Words: {s.get('word_count')}  OG: {s.get('og_title')}")
            for issue in r["issues"]:
                print(f"    ✗ {issue}")
                all_issues.append(f"[{label}] {issue}")
                if any(k in issue for k in ["CRITICAL","MISSING","PLACEHOLDER","robots","Disallow"]):
                    critical.append(f"[{label}] {issue}")
                elif any(k in issue.lower() for k in ["short","thin","schema","multiple","og:","viewport","hierarchy"]):
                    high.append(f"[{label}] {issue}")
                else:
                    medium.append(f"[{label}] {issue}")
        print(f"\n{'='*60}")
        print(f"  Critical: {len(critical)}  High: {len(high)}  Medium: {len(medium)}")
        print(f"  Emails  : {', '.join(self.emails_found) or 'None'}")
        print(f"{'='*60}\n")
        return {"domain": self.domain, "critical": critical, "high": high,
                "medium": medium, "all": all_issues,
                "emails": list(self.emails_found), "results": self.results}


# ═══════════════════════════════════════════════════════════════════════════════
# UPGRADE 1 — CATEGORY SCORER  (v2.0 NEW)
# Six sub-scores replace the single number.
# ═══════════════════════════════════════════════════════════════════════════════

# Category weights — must sum to 1.0
CATEGORY_WEIGHTS = {
    "technical":    0.25,
    "on_page":      0.25,
    "content":      0.20,
    "local_seo":    0.15,
    "performance":  0.10,
    "accessibility": 0.05,
}


class CategoryScorer:
    """
    Scores the site across 6 categories.
    Each returns 0–100. The weighted average is the overall score.

    Usage:
        cs = CategoryScorer(crawler)
        scores = cs.score_all()
        cs.report()
    """

    def __init__(self, crawler, city="Eldoret", business_type="generic",
                 extra_technical_penalty=0, extra_technical_breakdown=None):
        self.crawler                   = crawler
        self.city                      = city
        self.business_type             = business_type
        self.r                         = crawler.results
        self.scores                    = {}
        self.breakdowns                = {}   # category → list of (label, deduction, reason)
        self._extra_tech_penalty       = extra_technical_penalty
        self._extra_tech_breakdown     = extra_technical_breakdown or []

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _sig(self, page):
        return self.r.get(page, {}).get("signals", {})

    def _ok(self, page):
        return self.r.get(page, {}).get("status") == "ok"

    def _deduct(self, score, amount, reason, breakdown_list):
        breakdown_list.append((f"-{amount}", reason))
        return max(0, score - amount)

    def _add(self, score, amount, reason, breakdown_list):
        breakdown_list.append((f"+{amount}", reason))
        return min(100, score + amount)

    # ── 1. Technical SEO (25%) ────────────────────────────────────────────────

    def score_technical(self):
        score = 100
        bd    = []

        # robots.txt
        rt = self.r.get("robots_txt", {})
        if rt.get("status") == "robots_disallowed":
            score = self._deduct(score, 40, "robots.txt blocks all crawlers (ROBOTS_DISALLOWED)", bd)
        elif rt.get("status") == "ok":
            s = rt.get("signals", {})
            if s.get("disallow_all") and not s.get("allow_all"):
                score = self._deduct(score, 40, "robots.txt contains Disallow: / — blocks GoogleBot", bd)
            elif not s.get("sitemap_in_robots"):
                score = self._deduct(score, 5, "robots.txt doesn't reference sitemap", bd)
        else:
            score = self._deduct(score, 15, f"robots.txt inaccessible ({rt.get('status')})", bd)

        # Sitemap
        sm = self.r.get("sitemap", {})
        if sm.get("status") != "ok":
            score = self._deduct(score, 20, "No sitemap.xml found", bd)
        else:
            url_count = sm.get("signals", {}).get("url_count", 0)
            if url_count == 0:
                score = self._deduct(score, 15, "Sitemap exists but is empty", bd)
            elif url_count < 5:
                score = self._deduct(score, 8, f"Sitemap only has {url_count} URLs", bd)

        # HTTPS
        if not self.crawler.base_url.startswith("https://"):
            score = self._deduct(score, 20, "Site is on HTTP not HTTPS", bd)

        # Schema markup on homepage
        hp_sig = self._sig("homepage")
        if self._ok("homepage") and not hp_sig.get("has_schema"):
            score = self._deduct(score, 15, "No schema markup on homepage", bd)
        elif self._ok("homepage"):
            score = self._add(score, 0, "Schema markup present", bd)

        # Canonical tags
        has_canonical = any(
            self.r.get(p, {}).get("signals", {}).get("canonical")
            for p in ["homepage", "about", "services"]
            if self._ok(p)
        )
        if not has_canonical:
            score = self._deduct(score, 10, "No canonical tags found on any page", bd)

        # OpenGraph
        if self._ok("homepage"):
            if not hp_sig.get("og_title"):
                score = self._deduct(score, 8, "Missing OpenGraph tags on homepage", bd)

        # Viewport meta (mobile)
        pages_without_viewport = [
            p for p in ["homepage", "about", "services", "contact"]
            if self._ok(p) and not self._sig(p).get("has_viewport")
        ]
        if pages_without_viewport:
            score = self._deduct(score, 10,
                f"Missing viewport meta on: {', '.join(pages_without_viewport)}", bd)

        # Apply penalties from TechnicalChecker (broken links, HSTS, etc.)
        if self._extra_tech_penalty:
            for deduct, reason in self._extra_tech_breakdown:
                bd.append((f"{deduct}", reason))
            score = max(0, score - self._extra_tech_penalty)

        self.scores["technical"] = max(0, min(100, score))
        self.breakdowns["technical"] = bd
        return self.scores["technical"]

    # ── 2. On-Page SEO (25%) ─────────────────────────────────────────────────

    def score_on_page(self):
        score = 100
        bd    = []
        key_pages = ["homepage", "about", "services", "contact"]

        for page in key_pages:
            if not self._ok(page):
                score = self._deduct(score, 5, f"{page}: page not accessible", bd)
                continue
            s = self._sig(page)

            # Title
            title = s.get("title") or ""
            if not title:
                score = self._deduct(score, 12, f"{page}: missing title tag", bd)
            elif len(title) < 30:
                score = self._deduct(score, 5, f"{page}: title too short ({len(title)} chars)", bd)
            elif len(title) > 65:
                score = self._deduct(score, 4, f"{page}: title too long ({len(title)} chars)", bd)

            # Meta description
            meta = s.get("meta_description") or ""
            if not meta:
                score = self._deduct(score, 8, f"{page}: missing meta description", bd)
            elif len(meta) < 80:
                score = self._deduct(score, 3, f"{page}: meta description short ({len(meta)} chars)", bd)

            # H1
            h1s = s.get("h1", [])
            if not h1s:
                score = self._deduct(score, 8, f"{page}: missing H1 tag", bd)
            elif len(h1s) > 1:
                score = self._deduct(score, 6, f"{page}: multiple H1 tags ({len(h1s)})", bd)

            # Heading hierarchy
            if s.get("h3_count", 0) > 0 and s.get("h2_count", 0) == 0:
                score = self._deduct(score, 4, f"{page}: heading hierarchy broken (H3 without H2)", bd)

            # Images alt text
            missing_alt = s.get("images_missing_alt", 0)
            if missing_alt > 5:
                score = self._deduct(score, 6, f"{page}: {missing_alt} images missing alt text", bd)
            elif missing_alt > 2:
                score = self._deduct(score, 3, f"{page}: {missing_alt} images missing alt text", bd)

        # Keyword in title (homepage)
        if self._ok("homepage"):
            title = (self._sig("homepage").get("title") or "").lower()
            city  = self.city.lower()
            if city not in title:
                score = self._deduct(score, 8, f"Homepage title missing city '{self.city}'", bd)

        # Internal linking
        if self._ok("homepage"):
            links = self._sig("homepage").get("internal_link_count", 0)
            if links < 3:
                score = self._deduct(score, 5, f"Homepage has only {links} internal links", bd)

        self.scores["on_page"] = max(0, min(100, score))
        self.breakdowns["on_page"] = bd
        return self.scores["on_page"]

    # ── 3. Content (20%) ─────────────────────────────────────────────────────

    def score_content(self):
        score = 100
        bd    = []

        # Placeholder text — most severe content issue
        for page in self.r:
            if self.r[page].get("status") != "ok":
                continue
            ph = self.r[page].get("signals", {}).get("placeholder_text", [])
            if ph:
                score = self._deduct(score, 30, f"{page}: live placeholder text — '{ph[0]}'", bd)

        # Homepage word count
        if self._ok("homepage"):
            words = self._sig("homepage").get("word_count", 0)
            if words < 150:
                score = self._deduct(score, 15, f"Homepage thin — only {words} words", bd)
            elif words < 300:
                score = self._deduct(score, 6, f"Homepage light — {words} words (aim for 300+)", bd)

        # About page content quality
        if self._ok("about"):
            s     = self._sig("about")
            words = s.get("word_count", 0)
            snip  = s.get("snippet", "").lower()
            has_credentials = any(w in snip for w in [
                "registered", "licensed", "certified", "founded",
                "established", "years", "member", "vrb", "cak", "isk"
            ])
            if words < 100:
                score = self._deduct(score, 15, f"About page very thin — {words} words", bd)
            elif words < 200 and not has_credentials:
                score = self._deduct(score, 8, f"About page light ({words} words) and missing credentials", bd)
            elif not has_credentials:
                score = self._deduct(score, 6, "About page missing credentials / founding year", bd)
        else:
            score = self._deduct(score, 12, "About page not accessible", bd)

        # Services page content
        if self._ok("services"):
            words = self._sig("services").get("word_count", 0)
            if words < 150:
                score = self._deduct(score, 10, f"Services page thin — {words} words", bd)
        else:
            score = self._deduct(score, 12, "Services page not found — major gap", bd)

        # Blog / content
        if self._ok("blog"):
            words = self._sig("blog").get("word_count", 0)
            if words < 100:
                score = self._deduct(score, 8, "Blog section essentially empty", bd)
        else:
            score = self._deduct(score, 10, "No blog or content section found", bd)

        # Pricing somewhere on site
        has_pricing = any(
            self.r.get(p, {}).get("signals", {}).get("has_pricing")
            for p in self.r if self._ok(p)
        )
        if not has_pricing:
            score = self._deduct(score, 10, "No pricing information anywhere on site", bd)

        self.scores["content"] = max(0, min(100, score))
        self.breakdowns["content"] = bd
        return self.scores["content"]

    # ── 4. Local SEO (15%) ───────────────────────────────────────────────────

    def score_local_seo(self):
        score = 100
        bd    = []

        # City in homepage title
        if self._ok("homepage"):
            title = (self._sig("homepage").get("title") or "").lower()
            if self.city.lower() not in title:
                score = self._deduct(score, 20, f"City '{self.city}' not in homepage title", bd)

        # Contact email anywhere on site
        if self.crawler.emails_found:
            pass  # bonus not needed — full marks on this signal
        else:
            score = self._deduct(score, 20, "No contact email found on site", bd)

        # Phone number
        all_phones = []
        for page in ["homepage", "contact"]:
            all_phones += self._sig(page).get("phones", [])
        if not all_phones:
            score = self._deduct(score, 15, "No phone number found", bd)

        # WhatsApp (critical for Kenyan businesses)
        has_wa = any(
            self._sig(p).get("has_whatsapp") or self._sig(p).get("whatsapp_number")
            for p in self.r if self._ok(p)
        )
        if not has_wa:
            score = self._deduct(score, 10, "No WhatsApp link — critical for Kenyan B2C", bd)

        # Physical address signals
        if self._ok("contact"):
            snip = self._sig("contact").get("snippet", "").lower()
            has_address = any(w in snip for w in [
                "road", "street", "avenue", "building", "floor",
                "nairobi", "eldoret", "mombasa", "nakuru", "kericho",
                "estate", "house", "plaza", "mall", "centre", "center"
            ])
            if not has_address:
                score = self._deduct(score, 12, "Contact page missing physical address", bd)
        else:
            score = self._deduct(score, 15, "Contact page not found", bd)

        # Social media presence (local trust signal)
        all_socials = {}
        for page in self.r:
            if self._ok(page):
                all_socials.update(self._sig(page).get("socials", {}))
        if not all_socials:
            score = self._deduct(score, 8, "No social media links found on site", bd)
        elif len(all_socials) == 1:
            score = self._deduct(score, 3, f"Only one social platform linked ({list(all_socials.keys())[0]})", bd)

        self.scores["local_seo"] = max(0, min(100, score))
        self.breakdowns["local_seo"] = bd
        return self.scores["local_seo"]

    # ── 5. Performance (10%) ─────────────────────────────────────────────────
    # Basic checks without Playwright — upgraded in a later session

    def score_performance(self):
        score = 100
        bd    = []

        if self._ok("homepage"):
            s = self._sig("homepage")

            # HTML size
            html_kb = s.get("html_size_kb", 0)
            if html_kb > 500:
                score = self._deduct(score, 20, f"Homepage HTML very large ({html_kb}KB)", bd)
            elif html_kb > 200:
                score = self._deduct(score, 8, f"Homepage HTML large ({html_kb}KB)", bd)

            # Script count
            scripts = s.get("script_count", 0)
            if scripts > 15:
                score = self._deduct(score, 15, f"High script count ({scripts}) — likely slow load", bd)
            elif scripts > 8:
                score = self._deduct(score, 6, f"Moderate script count ({scripts})", bd)

            # Viewport (doubles as performance — mobile users get full desktop page)
            if not s.get("has_viewport"):
                score = self._deduct(score, 15, "No viewport meta — mobile users load full desktop page", bd)

            # Images without alt suggest unoptimised image handling
            imgs = s.get("image_count", 0)
            missing_alt = s.get("images_missing_alt", 0)
            if imgs > 0 and missing_alt / max(imgs, 1) > 0.5:
                score = self._deduct(score, 8, "More than half of images have no alt text — suggests unoptimised media handling", bd)

            # Favicon
            if not s.get("has_favicon"):
                score = self._deduct(score, 5, "No favicon — minor but affects professionalism signals", bd)

        else:
            score = self._deduct(score, 30, "Homepage not accessible — cannot assess performance", bd)

        # Note: Full LCP/CLS/INP measurement requires Playwright (coming in a later upgrade)
        bd.append(("note", "Full Core Web Vitals require Playwright — planned for upgrade #9"))

        self.scores["performance"] = max(0, min(100, score))
        self.breakdowns["performance"] = bd
        return self.scores["performance"]

    # ── 6. Accessibility (5%) ────────────────────────────────────────────────

    def score_accessibility(self):
        score = 100
        bd    = []

        for page in ["homepage", "about", "services", "contact"]:
            if not self._ok(page):
                continue
            s = self._sig(page)

            # Image alt text
            missing_alt = s.get("images_missing_alt", 0)
            image_count = s.get("image_count", 0)
            if image_count > 0 and missing_alt > 3:
                score = self._deduct(score, 12, f"{page}: {missing_alt} images missing alt text", bd)

            # Unlabelled form inputs
            unlabelled = s.get("unlabelled_inputs", 0)
            if unlabelled > 0:
                score = self._deduct(score, 8, f"{page}: {unlabelled} form inputs without labels", bd)

            # ARIA roles
            if not s.get("has_aria") and not s.get("has_role"):
                score = self._deduct(score, 3, f"{page}: no ARIA attributes found", bd)

            # Viewport
            if not s.get("has_viewport"):
                score = self._deduct(score, 10, f"{page}: missing viewport meta — not mobile accessible", bd)

        # Heading hierarchy check across site
        hier_issues = []
        for page in ["homepage", "services", "about"]:
            if self._ok(page):
                s = self._sig(page)
                if s.get("h3_count", 0) > 0 and s.get("h2_count", 0) == 0:
                    hier_issues.append(page)
        if hier_issues:
            score = self._deduct(score, 8,
                f"Heading hierarchy broken on: {', '.join(hier_issues)} (H3 without H2)", bd)

        self.scores["accessibility"] = max(0, min(100, score))
        self.breakdowns["accessibility"] = bd
        return self.scores["accessibility"]

    # ── Overall weighted score ────────────────────────────────────────────────

    def score_all(self):
        self.score_technical()
        self.score_on_page()
        self.score_content()
        self.score_local_seo()
        self.score_performance()
        self.score_accessibility()

        overall = sum(
            self.scores[cat] * weight
            for cat, weight in CATEGORY_WEIGHTS.items()
        )
        self.scores["overall"] = round(overall)
        return self.scores

    # ── Visual bar ───────────────────────────────────────────────────────────

    @staticmethod
    def _bar(score, width=20):
        filled = round(score / 100 * width)
        empty  = width - filled
        if score >= 70:   colour = "\033[92m"   # green
        elif score >= 45: colour = "\033[93m"   # yellow
        else:             colour = "\033[91m"   # red
        reset = "\033[0m"
        return f"{colour}{'█' * filled}{'░' * empty}{reset}"

    # ── Report ────────────────────────────────────────────────────────────────

    def report(self):
        if not self.scores:
            self.score_all()

        BOLD  = "\033[1m"
        RESET = "\033[0m"
        DIM   = "\033[2m"

        labels = {
            "technical":     ("Technical SEO",  "25%"),
            "on_page":       ("On-Page SEO",     "25%"),
            "content":       ("Content",         "20%"),
            "local_seo":     ("Local SEO",       "15%"),
            "performance":   ("Performance",     "10%"),
            "accessibility": ("Accessibility",    "5%"),
        }

        print(f"\n{BOLD}{'='*60}")
        print(f"  CATEGORY SCORES — {self.crawler.domain}")
        print(f"{'='*60}{RESET}\n")

        for cat, (label, weight) in labels.items():
            score = self.scores.get(cat, 0)
            bar   = self._bar(score)
            print(f"  {label:<18} {bar}  {BOLD}{score:>3}/100{RESET}  {DIM}{weight}{RESET}")

            # Show top 2 deductions per category
            bd = self.breakdowns.get(cat, [])
            deductions = [(v, r) for v, r in bd if v.startswith("-")]
            for val, reason in deductions[:2]:
                print(f"    {DIM}  {val}  {reason}{RESET}")

        # Divider + overall
        overall = self.scores.get("overall", 0)
        overall_bar = self._bar(overall, width=20)
        print(f"\n  {'─'*56}")
        print(f"  {'OVERALL':<18} {overall_bar}  {BOLD}{overall:>3}/100{RESET}  {DIM}weighted{RESET}")
        print(f"\n{BOLD}{'='*60}{RESET}\n")

        return self.scores

    def breakdown(self, category):
        """Print full breakdown for one category."""
        label_map = {
            "technical": "Technical SEO", "on_page": "On-Page SEO",
            "content": "Content", "local_seo": "Local SEO",
            "performance": "Performance", "accessibility": "Accessibility",
        }
        bd    = self.breakdowns.get(category, [])
        score = self.scores.get(category, 0)
        print(f"\n{'='*60}")
        print(f"  {label_map.get(category, category).upper()} BREAKDOWN — {score}/100")
        print(f"{'='*60}")
        for val, reason in bd:
            icon = "✓" if val.startswith("+") else ("→" if val == "note" else "✗")
            print(f"  {icon}  {val:>4}  {reason}")
        print(f"{'='*60}\n")


# ═══════════════════════════════════════════════════════════════════════════════
# FINDINGS CHECKLIST
# ═══════════════════════════════════════════════════════════════════════════════

class FindingsChecklist:
    BUSINESS_TYPES = {
        "courier":     ["courier", "delivery", "logistics", "parcel"],
        "real_estate": ["property", "real estate", "houses", "land"],
        "valuer":      ["valuation", "valuer", "property valuation"],
        "studio":      ["recording studio", "music", "content creation"],
        "motors":      ["cars", "vehicles", "motors", "auto", "dealer"],
        "hotel":       ["hotel", "accommodation", "rooms", "lodge"],
        "cleaning":    ["cleaning", "laundry", "domestic"],
        "generic":     [],
    }

    def __init__(self, crawler, business_type="generic", city="Eldoret"):
        self.crawler       = crawler
        self.business_type = business_type
        self.city          = city
        self.checks        = []
        self._r            = crawler.results

    def _ok(self, name, detail=""): self.checks.append(("PASS", name, detail))
    def _fail(self, name, detail=""): self.checks.append(("FAIL", name, detail))
    def _warn(self, name, detail=""): self.checks.append(("WARN", name, detail))

    def _sig(self, page): return self._r.get(page, {}).get("signals", {})
    def _accessible(self, page): return self._r.get(page, {}).get("status") == "ok"

    def run(self):
        self.checks = []
        r = self._r

        # 1. Crawler access
        rt = r.get("robots_txt", {})
        if rt.get("status") == "robots_disallowed":
            self._fail("Crawler access", "robots.txt DISALLOWED — fix immediately")
        elif rt.get("status") == "ok" and rt.get("signals", {}).get("disallow_all"):
            self._fail("Crawler access", "Disallow: / in robots.txt")
        elif rt.get("status") == "ok":
            self._ok("Crawler access")
        else:
            self._warn("Crawler access", f"Status: {rt.get('status', 'unknown')}")

        # 2. Sitemap
        sm = r.get("sitemap", {})
        n = sm.get("signals", {}).get("url_count", 0)
        if sm.get("status") == "ok" and n >= 5:
            self._ok("Sitemap", f"{n} URLs")
        elif sm.get("status") == "ok":
            self._warn("Sitemap", f"Only {n} URLs")
        else:
            self._fail("Sitemap", "No sitemap.xml found")

        # 3. Keyword in title
        if self._accessible("homepage"):
            title = (self._sig("homepage").get("title") or "").lower()
            kws   = self.BUSINESS_TYPES.get(self.business_type, [])
            hk = any(k in title for k in kws)
            hc = self.city.lower() in title
            if hk and hc: self._ok("Keyword in title")
            elif hk:      self._warn("Keyword in title", f"Has keyword, missing city '{self.city}'")
            elif hc:      self._warn("Keyword in title", "Has city, missing service keyword")
            else:         self._fail("Keyword in title", f"'{(self._sig('homepage').get('title') or '')[:50]}'")
        else:
            self._fail("Keyword in title", "Homepage not fetched")

        # 4. Meta descriptions
        pages    = ["homepage", "about", "services", "contact"]
        missing  = [p for p in pages if self._accessible(p) and not self._sig(p).get("meta_description")]
        if not missing:           self._ok("Meta descriptions", "All key pages covered")
        elif len(missing) == len([p for p in pages if self._accessible(p)]):
            self._fail("Meta descriptions", "None of the key pages have meta descriptions")
        else:
            self._warn("Meta descriptions", f"Missing on: {', '.join(missing)}")

        # 5. Placeholder text
        ph = [p for p in r if r[p].get("status") == "ok"
              and r[p].get("signals", {}).get("placeholder_text")]
        if not ph:
            self._ok("No placeholder text")
        else:
            details = [f"{p}: {r[p]['signals']['placeholder_text'][0]}" for p in ph]
            self._fail("Placeholder text found", " | ".join(details))

        # 6. Schema markup
        if self._accessible("homepage") and self._sig("homepage").get("has_schema"):
            self._ok("Schema markup")
        else:
            self._fail("Schema markup", "No schema on homepage")

        # 7. OpenGraph
        if self._accessible("homepage") and self._sig("homepage").get("og_title"):
            self._ok("OpenGraph tags")
        else:
            self._fail("OpenGraph tags", "Missing og:title / og:description on homepage")

        # 8. Pricing visible
        pricing_pages = [p for p in r if r[p].get("status") == "ok"
                         and r[p].get("signals", {}).get("has_pricing")]
        if pricing_pages:
            self._ok("Pricing visible", f"Found on: {', '.join(pricing_pages)}")
        else:
            self._fail("Pricing visible", "No pricing found — major conversion gap")

        # 9. Contact email
        emails = list(self.crawler.emails_found)
        if emails: self._ok("Contact email", emails[0])
        else:      self._fail("Contact email", "No email on site")

        # 10. Phone number
        phones = self._sig("contact").get("phones", []) + self._sig("homepage").get("phones", [])
        if phones: self._ok("Phone number", phones[0])
        else:      self._warn("Phone number", "None detected")

        # 11. H1 structure
        h1_issues = []
        for page in ["homepage", "about", "services", "contact"]:
            if not self._accessible(page): continue
            h1s = self._sig(page).get("h1", [])
            if not h1s:       h1_issues.append(f"{page}: missing")
            elif len(h1s) > 1: h1_issues.append(f"{page}: {len(h1s)} H1s")
        if not h1_issues: self._ok("H1 structure")
        else:             self._fail("H1 structure", " | ".join(h1_issues))

        # 12. SSL / HTTPS
        if self.crawler.base_url.startswith("https://"):
            self._ok("SSL / HTTPS")
        else:
            self._fail("SSL / HTTPS", "HTTP only — Google penalises non-HTTPS sites")

        return self.checks

    def report(self):
        passed = [c for c in self.checks if c[0] == "PASS"]
        warned = [c for c in self.checks if c[0] == "WARN"]
        failed = [c for c in self.checks if c[0] == "FAIL"]
        print(f"\n{'='*60}")
        print(f"FINDINGS CHECKLIST — {self.crawler.domain}")
        print(f"  Passed {len(passed)}/12  |  Warnings {len(warned)}  |  Failed {len(failed)}")
        print(f"{'='*60}")
        for status, name, detail in self.checks:
            icon = "✓" if status == "PASS" else ("⚠" if status == "WARN" else "✗")
            print(f"  {icon}  {name}")
            if detail and status != "PASS":
                print(f"       {detail}")
        print(f"{'='*60}\n")
        return {"passed": len(passed), "warned": len(warned),
                "failed": len(failed), "details": self.checks}


# ═══════════════════════════════════════════════════════════════════════════════
# KEYWORD RANK CHECKER
# ═══════════════════════════════════════════════════════════════════════════════

class KeywordRankChecker:
    KEYWORD_SETS = {
        "courier":     [("courier services {city}", "courier services {city} kenya"),
                        ("overnight delivery kenya", "overnight delivery kenya"),
                        ("parcel delivery {city}", "parcel delivery {city}"),
                        ("CAK licensed courier kenya", "CAK licensed courier kenya"),
                        ("ecommerce courier kenya", "ecommerce courier kenya")],
        "real_estate": [("property for sale {city}", "property for sale {city} kenya"),
                        ("houses for sale {city}", "houses for sale {city}"),
                        ("real estate agent {city}", "real estate agent {city} kenya"),
                        ("land for sale {city}", "land for sale {city} kenya"),
                        ("commercial property {city}", "commercial property {city} kenya")],
        "valuer":      [("property valuer {city}", "property valuer {city} kenya"),
                        ("mortgage valuation kenya", "mortgage valuation kenya"),
                        ("stamp duty valuation kenya", "stamp duty valuation kenya"),
                        ("agricultural land valuation", "agricultural land valuation kenya"),
                        ("property valuation cost kenya", "how much does property valuation cost kenya")],
        "studio":      [("recording studio {city}", "recording studio {city} kenya"),
                        ("music producer {city}", "music producer {city}"),
                        ("content creation {city}", "content creation {city} kenya"),
                        ("mixing mastering kenya", "mixing mastering kenya"),
                        ("artist merch kenya", "artist merch kenya")],
        "motors":      [("car dealer {city}", "car dealer {city} kenya"),
                        ("used cars {city}", "used cars for sale {city}"),
                        ("japanese used cars kenya", "japanese used cars kenya"),
                        ("car yard {city}", "car yard {city} kenya"),
                        ("cars for sale {city}", "cars for sale {city} kenya")],
        "hotel":       [("hotel {city}", "hotel {city} kenya"),
                        ("accommodation {city}", "accommodation {city} kenya"),
                        ("best hotel {city}", "best hotel {city}"),
                        ("conference venue {city}", "conference venue {city}"),
                        ("airbnb {city}", "airbnb {city} kenya")],
        "cleaning":    [("cleaning services {city}", "cleaning services {city} kenya"),
                        ("laundry service {city}", "laundry service {city}"),
                        ("domestic cleaning kenya", "domestic cleaning kenya"),
                        ("house cleaning {city}", "house cleaning {city}"),
                        ("cleaning school kenya", "cleaning school kenya")],
        "generic":     [("{city} services", "services {city} kenya"),
                        ("{domain} reviews", "{domain} reviews"),
                        ("{domain} contact", "{domain} contact kenya"),
                        ("{city} business", "business {city} kenya"),
                        ("{domain}", "{domain}")],
    }

    def __init__(self, domain, business_type="generic", city="Eldoret"):
        self.domain        = domain.replace("https://","").replace("http://","").rstrip("/")
        self.business_type = business_type
        self.city          = city
        self.rankings      = {}

    def get_keywords(self):
        pairs = self.KEYWORD_SETS.get(self.business_type, self.KEYWORD_SETS["generic"])
        return [(kw.replace("{city}", self.city).replace("{domain}", self.domain),
                 q.replace("{city}", self.city).replace("{domain}", self.domain))
                for kw, q in pairs]

    def print_searches(self):
        print(f"\n{'='*60}\nKEYWORD SEARCHES — {self.domain}\n{'='*60}")
        for i, (kw, query) in enumerate(self.get_keywords(), 1):
            print(f"  {i}. '{kw}'\n     → {query}")
        print(f"{'='*60}\n")

    def ingest(self, keyword, text):
        if not text:
            self.rankings[keyword] = {"position": None, "top_result": None, "status": "pending"}
            return
        urls    = re.findall(r"https?://[^\s'\"<>]+", text)
        domains = [re.sub(r"https?://", "", u).split("/")[0] for u in urls]
        pos     = next((i+1 for i, d in enumerate(domains)
                        if self.domain in d or d in self.domain), None)
        self.rankings[keyword] = {
            "position":   pos,
            "top_result": domains[0] if domains and domains[0] != self.domain else None,
            "status":     "found" if pos else "not_found",
        }

    def report(self):
        ranked, not_found, pending = 0, 0, 0
        print(f"\n{'='*60}\nKEYWORD RANKINGS — {self.domain}\n{'='*60}")
        for kw, data in self.rankings.items():
            s, pos, top = data.get("status"), data.get("position"), data.get("top_result","?")
            if s == "pending":
                pending += 1; print(f"  ?  '{kw}' — pending")
            elif s == "not_found":
                not_found += 1; print(f"  ✗  '{kw}'  |  Not found  |  #1: {top}")
            elif s == "found":
                ranked += 1
                icon = "✓" if pos and pos <= 3 else "⚠"
                print(f"  {icon}  '{kw}'  |  #{pos}  |  #1: {top}")
        print(f"{'='*60}")
        print(f"  Ranked: {ranked}  Not found: {not_found}  Pending: {pending}")
        print(f"{'='*60}\n")
        return {"ranked": ranked, "not_found": not_found, "pending": pending,
                "details": self.rankings}


# ═══════════════════════════════════════════════════════════════════════════════
# CONTACT FINDER
# ═══════════════════════════════════════════════════════════════════════════════

JUNK_EMAIL_PATTERNS = [
    r"noreply", r"no-reply", r"donotreply", r"wordpress", r"wix",
    r"squarespace", r"example\.com", r"test\.com", r"sentry", r"mailer",
]
EMAIL_TIERS = {
    1: ["info@", "hello@", "contact@", "enquiries@"],
    2: ["customercare@", "sales@", "booking@", "admin@"],
}


class ContactFinder:
    def __init__(self, domain, crawler=None):
        self.domain    = domain.replace("https://","").replace("http://","").rstrip("/")
        self.brand     = self.domain.split(".")[0].replace("-"," ").replace("_"," ").title()
        self._emails   = {}
        self._phones   = {}
        self._socials  = {}
        self._whatsapp = None

        if crawler:
            for email in crawler.emails_found:
                self._add(email, "site_crawl")
            for label, result in crawler.results.items():
                if result.get("status") != "ok": continue
                s = result.get("signals", {})
                for ph in s.get("phones", []):
                    self._phones[ph] = label
                if s.get("whatsapp_number") and not self._whatsapp:
                    self._whatsapp = s["whatsapp_number"]
                for plat, url in s.get("socials", {}).items():
                    if plat not in self._socials:
                        self._socials[plat] = url

    def _junk(self, e): return any(re.search(p, e.lower()) for p in JUNK_EMAIL_PATTERNS)
    def _tier(self, e):
        el = e.lower()
        for tier, prefixes in EMAIL_TIERS.items():
            if any(el.startswith(p) for p in prefixes): return tier
        return 3

    def _add(self, email, source="unknown", confidence="medium"):
        if not email or self._junk(email): return
        base = self.domain.split(".")[0].lower()
        if base in email.lower(): confidence = "high"
        if email not in self._emails:
            self._emails[email] = {"source": source, "tier": self._tier(email),
                                   "confidence": confidence}

    def _extract(self, text, source):
        for e in re.findall(EMAIL_PATTERN, text):
            self._add(e, source)
        for ph in re.findall(PHONE_PATTERN, text):
            clean = re.sub(r"\s+", "", ph)
            if len(clean) >= 9: self._phones[clean] = source
        wa = re.search(r"wa\.me/(\d+)", text)
        if wa and not self._whatsapp: self._whatsapp = wa.group(1)
        for plat, pat in [("instagram", r"instagram\.com/([^\s'\"<>/][^\s'\"<>]*)"),
                           ("tiktok",   r"tiktok\.com/@([^\s'\"<>]+)"),
                           ("facebook", r"facebook\.com/([^\s'\"<>?]+)")]:
            m = re.search(pat, text, re.IGNORECASE)
            if m and plat not in self._socials:
                self._socials[plat] = "https://" + m.group(0)

    def search_queries(self):
        queries = [
            ("site_contact", f'"{self.domain}" email contact'),
            ("brand_email",  f'"{self.brand}" email kenya contact'),
            ("directory",    f'"{self.brand}" site:yellowpages.co.ke OR site:cybo.com'),
        ]
        print(f"\nCONTACT FINDER — {self.domain}")
        if self._emails:
            print(f"  Step 1 found: {', '.join(self._emails)}")
        else:
            print(f"  Step 1: nothing. Running Step 2 searches:")
        for _, q in queries: print(f"  → {q}")
        return queries

    def ingest_search(self, text, source="search"): self._extract(text, source)
    def ingest_social(self, text, platform="social"): self._extract(text, platform)

    def best_contact(self):
        if not self._emails:
            return {"email": None, "phone": list(self._phones)[0] if self._phones else None,
                    "whatsapp": self._whatsapp, "socials": self._socials,
                    "confidence": "none", "status": "not_found"}
        order = {"high": 0, "medium": 1, "low": 2}
        best, meta = sorted(self._emails.items(),
                            key=lambda x: (order.get(x[1]["confidence"],2), -x[1]["tier"]))[0]
        return {"email": best, "all_emails": list(self._emails),
                "phone": list(self._phones)[0] if self._phones else None,
                "whatsapp": self._whatsapp, "socials": self._socials,
                "confidence": meta["confidence"], "source": meta["source"],
                "status": "found"}

    def report(self):
        c = self.best_contact()
        print(f"\n{'='*60}\nCONTACT FINDER — {self.domain}\n{'='*60}")
        if c["status"] == "not_found":
            print(f"  ✗ No email found")
            if c["phone"]:    print(f"  ✓ Phone    : {c['phone']}")
            if c["whatsapp"]: print(f"  ✓ WhatsApp : +{c['whatsapp']}")
            for p, u in c["socials"].items(): print(f"  ✓ {p.title():10}: {u}")
        else:
            print(f"  ✓ Email    : {c['email']}  [{c['confidence']}]")
            if c["phone"]:    print(f"  ✓ Phone    : {c['phone']}")
            if c["whatsapp"]: print(f"  ✓ WhatsApp : +{c['whatsapp']}")
            for p, u in c["socials"].items(): print(f"  ✓ {p.title():10}: {u}")
        print(f"{'='*60}\n")
        return c
