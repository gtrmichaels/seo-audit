"""
Dan & Michaels — Extended Technical Checks  v2.1
technical_checks.py

New checks added on top of the core crawler:

  ✓ Broken internal links    — HEAD request every internal link found
  ✓ Broken images            — HEAD request every img src found
  ✓ Redirect chains          — detect multi-hop redirects (301→301→200)
  ✓ HSTS header              — Strict-Transport-Security present?
  ✓ Duplicate page titles    — same title on 2+ pages
  ✓ Duplicate H1s            — same H1 text on 2+ pages
  ✓ Twitter cards            — twitter:card meta present?
  ✓ Canonical consistency    — canonical pointing somewhere unexpected?

Usage:
    from audit_crawl import AuditCrawler
    from technical_checks import TechnicalChecker

    crawler = AuditCrawler("https://site.co.ke", ...)
    crawler.run()

    tc = TechnicalChecker(crawler)
    extras = tc.run()          # runs all 8 checks
    tc.report()                # prints findings
    tc.score_penalty()         # returns int — deduct this from technical score
"""

import re
import time
import requests
from urllib.parse import urljoin, urlparse

TIMEOUT_LINK  = 6    # seconds per link HEAD request
TIMEOUT_IMG   = 5    # seconds per image HEAD request
MAX_LINKS     = 25   # max internal links to check
MAX_IMAGES    = 12   # max images to check

BOLD  = "\033[1m"
RED   = "\033[91m"
YELLOW = "\033[93m"
GREEN = "\033[92m"
DIM   = "\033[2m"
RESET = "\033[0m"


class TechnicalChecker:
    """
    Runs 8 extended technical checks against a completed AuditCrawler.
    Call after crawler.run() has finished.
    """

    def __init__(self, crawler):
        self.crawler = crawler
        self.domain  = crawler.domain
        self.base    = crawler.base_url
        self._session = requests.Session()
        self._session.headers.update(crawler._session.headers)

        # Results populated by run()
        self.extras = {
            "broken_links":     [],   # list of {"url", "status", "found_on"}
            "broken_images":    [],   # list of {"src", "status", "found_on"}
            "redirect_chains":  [],   # list of {"path", "hops", "chain"}
            "hsts":             None, # True / False / None (unknown)
            "duplicate_titles": [],   # list of {"title", "pages"}
            "duplicate_h1s":    [],   # list of {"h1", "pages"}
            "twitter_missing":  [],   # pages missing twitter:card
            "canonical_issues": [],   # pages with suspicious canonicals
        }

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _head(self, url, timeout=TIMEOUT_LINK):
        """HEAD request — returns (status_code, final_url, hop_count)."""
        try:
            r = self._session.head(
                url, timeout=timeout,
                allow_redirects=True,
                headers={"Accept": "text/html,*/*"}
            )
            return r.status_code, r.url, len(r.history)
        except requests.exceptions.Timeout:
            return None, url, 0
        except requests.exceptions.ConnectionError:
            return None, url, 0
        except Exception:
            return None, url, 0

    def _get_headers(self, path="/"):
        """GET request to capture response headers (for HSTS check)."""
        try:
            r = self._session.get(
                self.base + path, timeout=8,
                allow_redirects=True
            )
            return dict(r.headers), len(r.history)
        except Exception:
            return {}, 0

    def _sig(self, page):
        return self.crawler.results.get(page, {}).get("signals", {})

    def _ok(self, page):
        return self.crawler.results.get(page, {}).get("status") == "ok"

    def _collect_internal_links(self):
        """Gather all unique internal links from crawled pages."""
        seen  = set()
        links = []
        for page_name, result in self.crawler.results.items():
            if result.get("status") != "ok":
                continue
            # Re-extract from raw signals — internal_link_count is a number,
            # so we need to re-parse. Use snippet as proxy; do a fresh pass below.
        # Re-fetch internal links from homepage and services (most link-rich pages)
        for page_name in ["homepage", "services", "about"]:
            result = self.crawler.results.get(page_name, {})
            if result.get("status") != "ok":
                continue
            sig = result.get("signals", {})
            # We stored internal_link_count but not the actual URLs during parse
            # We'll rebuild from the signals snippet — limited but real
        return links  # populated below in _check_broken_links via re-crawl

    # ── Check 1: HSTS ─────────────────────────────────────────────────────────

    def _check_hsts(self):
        print(f"  Checking HSTS header...", end=" ", flush=True)
        if not self.base.startswith("https://"):
            self.extras["hsts"] = False
            print(f"SKIP (HTTP site)")
            return

        headers, _ = self._get_headers("/")
        hsts_header = headers.get("Strict-Transport-Security") or \
                      headers.get("strict-transport-security")
        self.extras["hsts"] = bool(hsts_header)
        print(f"{'present' if hsts_header else 'MISSING'}")

    # ── Check 2: Redirect chains ───────────────────────────────────────────────

    def _check_redirect_chains(self):
        print(f"  Checking for redirect chains...", end=" ", flush=True)
        chains_found = []
        paths_to_check = ["/", "/about", "/services", "/contact", "/blog"]

        for path in paths_to_check:
            try:
                r = self._session.get(
                    self.base + path, timeout=8,
                    allow_redirects=True
                )
                hop_count = len(r.history)
                if hop_count >= 2:
                    chain = [h.url for h in r.history] + [r.url]
                    chains_found.append({
                        "path":  path,
                        "hops":  hop_count,
                        "chain": chain,
                    })
            except Exception:
                pass
            time.sleep(0.2)

        self.extras["redirect_chains"] = chains_found
        print(f"{len(chains_found)} chain{'s' if len(chains_found) != 1 else ''} found")

    # ── Check 3: Broken internal links ────────────────────────────────────────

    def _check_broken_links(self):
        print(f"  Checking internal links (max {MAX_LINKS})...", end=" ", flush=True)

        # Collect links from homepage — re-fetch to get actual hrefs
        try:
            r = self._session.get(self.base + "/", timeout=10, allow_redirects=True)
            from bs4 import BeautifulSoup
            soup  = BeautifulSoup(r.text, "html.parser")
            hrefs = [a["href"] for a in soup.find_all("a", href=True)]
        except Exception:
            print("SKIP (homepage not reachable)")
            return

        # Filter to internal links only, normalise
        internal = []
        seen     = set()
        for href in hrefs:
            href = href.strip()
            # Skip anchors, js, mailto, tel
            if href.startswith(("#", "javascript:", "mailto:", "tel:", "whatsapp:")):
                continue
            # Build full URL
            if href.startswith("http"):
                if self.domain not in href:
                    continue   # external link
                full = href
            elif href.startswith("/"):
                full = self.base + href
            else:
                continue
            # Deduplicate
            clean = full.split("#")[0].rstrip("/")
            if clean in seen:
                continue
            seen.add(clean)
            internal.append(clean)

        # Check up to MAX_LINKS
        broken = []
        to_check = internal[:MAX_LINKS]
        for url in to_check:
            code, final, hops = self._head(url)
            if code and 400 <= code < 600:
                broken.append({
                    "url":      url,
                    "status":   code,
                    "found_on": "homepage",
                })
            time.sleep(0.15)

        self.extras["broken_links"] = broken
        print(f"{len(broken)} broken of {len(to_check)} checked")

    # ── Check 4: Broken images ────────────────────────────────────────────────

    def _check_broken_images(self):
        print(f"  Checking images (max {MAX_IMAGES})...", end=" ", flush=True)

        try:
            r = self._session.get(self.base + "/", timeout=10, allow_redirects=True)
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(r.text, "html.parser")
            srcs = [img.get("src","") for img in soup.find_all("img") if img.get("src")]
        except Exception:
            print("SKIP")
            return

        broken = []
        to_check = srcs[:MAX_IMAGES]
        for src in to_check:
            if src.startswith("data:"):
                continue  # inline base64 — skip
            full = src if src.startswith("http") else urljoin(self.base + "/", src)
            code, _, _ = self._head(full, timeout=TIMEOUT_IMG)
            if code and 400 <= code < 600:
                broken.append({"src": src, "status": code, "found_on": "homepage"})
            time.sleep(0.1)

        self.extras["broken_images"] = broken
        print(f"{len(broken)} broken of {len(to_check)} checked")

    # ── Check 5: Duplicate titles ─────────────────────────────────────────────

    def _check_duplicate_titles(self):
        print(f"  Checking for duplicate titles...", end=" ", flush=True)
        title_map = {}
        for page_name, result in self.crawler.results.items():
            if result.get("status") != "ok":
                continue
            title = result.get("signals", {}).get("title")
            if not title:
                continue
            title_map.setdefault(title, []).append(page_name)

        dupes = [{"title": t, "pages": pages}
                 for t, pages in title_map.items() if len(pages) > 1]
        self.extras["duplicate_titles"] = dupes
        print(f"{len(dupes)} duplicate set{'s' if len(dupes) != 1 else ''}")

    # ── Check 6: Duplicate H1s ────────────────────────────────────────────────

    def _check_duplicate_h1s(self):
        print(f"  Checking for duplicate H1s...", end=" ", flush=True)
        h1_map = {}
        for page_name, result in self.crawler.results.items():
            if result.get("status") != "ok":
                continue
            h1s = result.get("signals", {}).get("h1", [])
            for h1 in h1s:
                h1_clean = h1.strip().lower()
                if h1_clean:
                    h1_map.setdefault(h1_clean, []).append(page_name)

        dupes = [{"h1": h, "pages": pages}
                 for h, pages in h1_map.items() if len(pages) > 1]
        self.extras["duplicate_h1s"] = dupes
        print(f"{len(dupes)} duplicate set{'s' if len(dupes) != 1 else ''}")

    # ── Check 7: Twitter cards ────────────────────────────────────────────────

    def _check_twitter_cards(self):
        print(f"  Checking Twitter cards...", end=" ", flush=True)
        missing = []
        for page_name in ["homepage", "about", "services"]:
            if not self._ok(page_name):
                continue
            if not self._sig(page_name).get("twitter_card"):
                missing.append(page_name)
        self.extras["twitter_missing"] = missing
        print(f"missing on {len(missing)} page{'s' if len(missing) != 1 else ''}")

    # ── Check 8: Canonical consistency ────────────────────────────────────────

    def _check_canonicals(self):
        print(f"  Checking canonical tags...", end=" ", flush=True)
        issues = []
        for page_name, result in self.crawler.results.items():
            if result.get("status") != "ok":
                continue
            can = result.get("signals", {}).get("canonical")
            if not can:
                continue
            # Flag if canonical points to a completely different domain
            can_domain = urlparse(can).netloc
            if can_domain and can_domain != self.domain:
                issues.append({
                    "page":      page_name,
                    "canonical": can,
                    "issue":     f"Points to different domain: {can_domain}",
                })
            # Flag self-referencing canonical with wrong protocol
            elif can_domain == self.domain and not can.startswith("https://"):
                issues.append({
                    "page":      page_name,
                    "canonical": can,
                    "issue":     "Canonical uses HTTP not HTTPS",
                })
        self.extras["canonical_issues"] = issues
        print(f"{len(issues)} issue{'s' if len(issues) != 1 else ''}")

    # ── Run all checks ────────────────────────────────────────────────────────

    def run(self, check_links=True, check_images=True):
        """
        Run all extended technical checks.
        Set check_links=False or check_images=False to skip network-heavy checks.
        """
        print(f"\n{BOLD}Extended technical checks — {self.domain}{RESET}")
        self._check_hsts()
        self._check_redirect_chains()
        self._check_duplicate_titles()
        self._check_duplicate_h1s()
        self._check_twitter_cards()
        self._check_canonicals()

        if check_links:
            self._check_broken_links()
        else:
            print(f"  Broken links — SKIPPED (check_links=False)")

        if check_images:
            self._check_broken_images()
        else:
            print(f"  Broken images — SKIPPED (check_images=False)")

        print(f"Done.\n")
        return self.extras

    # ── Score penalty ─────────────────────────────────────────────────────────

    def score_penalty(self):
        """
        Returns the total penalty points to deduct from the Technical SEO score.
        Call after run().
        """
        penalty = 0
        e       = self.extras
        bd      = []  # breakdown of penalties

        # HSTS missing
        if e["hsts"] is False:
            penalty += 8
            bd.append((-8, "HSTS (Strict-Transport-Security) header missing"))

        # Redirect chains
        for chain in e["redirect_chains"]:
            deduct = 8 if chain["hops"] >= 3 else 4
            penalty += deduct
            bd.append((-deduct, f"Redirect chain on {chain['path']} ({chain['hops']} hops)"))

        # Broken links
        broken_link_penalty = min(25, len(e["broken_links"]) * 6)
        if broken_link_penalty:
            penalty += broken_link_penalty
            bd.append((-broken_link_penalty, f"{len(e['broken_links'])} broken internal link(s)"))

        # Broken images
        broken_img_penalty = min(15, len(e["broken_images"]) * 5)
        if broken_img_penalty:
            penalty += broken_img_penalty
            bd.append((-broken_img_penalty, f"{len(e['broken_images'])} broken image(s)"))

        # Duplicate titles
        if e["duplicate_titles"]:
            penalty += 12
            bd.append((-12, f"{len(e['duplicate_titles'])} set(s) of duplicate page titles"))

        # Duplicate H1s
        if e["duplicate_h1s"]:
            penalty += 8
            bd.append((-8, f"{len(e['duplicate_h1s'])} set(s) of duplicate H1 tags"))

        # Twitter cards missing
        if len(e["twitter_missing"]) >= 2:
            penalty += 4
            bd.append((-4, f"Twitter cards missing on {len(e['twitter_missing'])} pages"))

        # Canonical issues
        if e["canonical_issues"]:
            penalty += 10
            bd.append((-10, f"{len(e['canonical_issues'])} canonical tag issue(s)"))

        return penalty, bd

    # ── Report ────────────────────────────────────────────────────────────────

    def report(self):
        e       = self.extras
        penalty, bd = self.score_penalty()

        print(f"\n{BOLD}{'='*60}")
        print(f"  EXTENDED TECHNICAL CHECKS — {self.domain}")
        print(f"{'='*60}{RESET}\n")

        # HSTS
        hsts_icon = "✓" if e["hsts"] else ("✗" if e["hsts"] is False else "?")
        hsts_text = ("Present" if e["hsts"]
                     else "MISSING — add Strict-Transport-Security header" if e["hsts"] is False
                     else "Unknown (HTTPS not detected)")
        print(f"  {hsts_icon}  HSTS              {hsts_text}")

        # Redirect chains
        if e["redirect_chains"]:
            for c in e["redirect_chains"]:
                chain_str = " → ".join(c["chain"][:4])
                if len(c["chain"]) > 4:
                    chain_str += f" (+{len(c['chain'])-4} more)"
                print(f"  ✗  Redirect chain   {c['path']}  ({c['hops']} hops)")
                print(f"     {DIM}{chain_str}{RESET}")
        else:
            print(f"  ✓  Redirect chains  None found")

        # Broken links
        if e["broken_links"]:
            print(f"  ✗  Broken links     {len(e['broken_links'])} found")
            for link in e["broken_links"][:5]:
                print(f"     {DIM}{link['status']}  {link['url'][:65]}{RESET}")
            if len(e["broken_links"]) > 5:
                print(f"     {DIM}... and {len(e['broken_links'])-5} more{RESET}")
        else:
            print(f"  ✓  Broken links     None found (of links checked)")

        # Broken images
        if e["broken_images"]:
            print(f"  ✗  Broken images    {len(e['broken_images'])} found")
            for img in e["broken_images"][:3]:
                print(f"     {DIM}{img['status']}  {img['src'][:65]}{RESET}")
        else:
            print(f"  ✓  Broken images    None found (of images checked)")

        # Duplicate titles
        if e["duplicate_titles"]:
            print(f"  ✗  Duplicate titles {len(e['duplicate_titles'])} set(s)")
            for d in e["duplicate_titles"][:3]:
                print(f"     {DIM}'{d['title'][:50]}' → {', '.join(d['pages'])}{RESET}")
        else:
            print(f"  ✓  Duplicate titles None found")

        # Duplicate H1s
        if e["duplicate_h1s"]:
            print(f"  ✗  Duplicate H1s    {len(e['duplicate_h1s'])} set(s)")
            for d in e["duplicate_h1s"][:3]:
                print(f"     {DIM}'{d['h1'][:50]}' → {', '.join(d['pages'])}{RESET}")
        else:
            print(f"  ✓  Duplicate H1s    None found")

        # Twitter cards
        if e["twitter_missing"]:
            print(f"  ✗  Twitter cards    Missing on: {', '.join(e['twitter_missing'])}")
        else:
            print(f"  ✓  Twitter cards    Present on all checked pages")

        # Canonical issues
        if e["canonical_issues"]:
            print(f"  ✗  Canonical tags   {len(e['canonical_issues'])} issue(s)")
            for c in e["canonical_issues"]:
                print(f"     {DIM}{c['page']}: {c['issue']}{RESET}")
        else:
            print(f"  ✓  Canonical tags   No issues found")

        # Score penalty summary
        print(f"\n  {BOLD}Technical score penalty from extended checks: -{penalty} pts{RESET}")
        for deduct, reason in bd:
            print(f"  {DIM}  {deduct}  {reason}{RESET}")

        print(f"\n{BOLD}{'='*60}{RESET}\n")
        return e
