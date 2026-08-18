"""
Dan & Michaels — AI Recommendations  v2.2
ai_recommendations.py

Instead of:  "Missing meta description"
Generates:   "Lakeland Cargo — CAK licensed courier (CPR/2015/189383).
              Overnight parcel delivery to 10 branches across Kenya.
              From KES 180/parcel. Get a quote today."

Uses the Claude API (claude-sonnet-4-6) in one structured call.
Requires ANTHROPIC_API_KEY in your .env file.

Usage:
    from ai_recommendations import AIRecommender

    rec = AIRecommender(crawler, checklist, scores, tc_extras)
    recs = rec.generate()   # makes one API call
    rec.report()            # prints all suggestions
"""

import os
import json
import re
import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # dotenv optional — key can come from environment directly

BOLD   = "\033[1m"
DIM    = "\033[2m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
RED    = "\033[91m"
CYAN   = "\033[96m"
RESET  = "\033[0m"

CLAUDE_API_URL = "https://api.anthropic.com/v1/messages"
CLAUDE_MODEL   = "claude-sonnet-4-6"


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _sig(crawler, page):
    return crawler.results.get(page, {}).get("signals", {})

def _ok(crawler, page):
    return crawler.results.get(page, {}).get("status") == "ok"

def _snip(crawler, page, chars=300):
    return (_sig(crawler, page).get("snippet") or "")[:chars]


# ═══════════════════════════════════════════════════════════════════════════════
# AI RECOMMENDER
# ═══════════════════════════════════════════════════════════════════════════════

class AIRecommender:
    """
    Makes one Claude API call with full audit context.
    Returns specific, ready-to-paste copy fixes for every issue found.

    Requires: ANTHROPIC_API_KEY environment variable (or in .env file)
    """

    def __init__(self, crawler, checklist_results=None,
                 scores=None, tc_extras=None, business_name=None):
        self.crawler    = crawler
        self.domain     = crawler.domain
        self.city       = crawler.city
        self.btype      = crawler.business_type
        self.checklist  = checklist_results or {}
        self.scores     = scores or {}
        self.tc_extras  = tc_extras or {}
        self.bname      = business_name or self._guess_name()
        self.recs       = {}    # populated by generate()
        self._api_key   = os.environ.get("ANTHROPIC_API_KEY", "")

    def _guess_name(self):
        """Derive a business name from the domain."""
        base = self.domain.split(".")[0]
        return base.replace("-", " ").replace("_", " ").title()

    # ── Context builder ───────────────────────────────────────────────────────

    def _build_context(self):
        """Build a concise audit summary to send to Claude."""
        r = self.crawler.results

        # Existing content snippets
        snippets = {}
        for page in ["homepage", "about", "services", "contact"]:
            snip = _snip(self.crawler, page)
            if snip:
                snippets[page] = snip

        # Current titles and H1s
        titles = {}
        h1s    = {}
        for page in ["homepage", "about", "services", "contact"]:
            if _ok(self.crawler, page):
                t = _sig(self.crawler, page).get("title")
                h = _sig(self.crawler, page).get("h1", [])
                if t: titles[page] = t
                if h: h1s[page]   = h[0] if h else None

        # Issues found
        failed_checks = [c[1] for c in self.checklist.get("details", [])
                         if c[0] == "FAIL"]
        warned_checks = [c[1] for c in self.checklist.get("details", [])
                         if c[0] == "WARN"]

        # Emails and phones for context
        emails = list(self.crawler.emails_found)
        phones = []
        for page in ["homepage", "contact"]:
            phones += _sig(self.crawler, page).get("phones", [])

        # Technical extras summary
        tech_issues = []
        if self.tc_extras.get("broken_links"):
            tech_issues.append(f"{len(self.tc_extras['broken_links'])} broken link(s)")
        if self.tc_extras.get("duplicate_titles"):
            dupes = self.tc_extras["duplicate_titles"]
            tech_issues.append(f"Duplicate title: '{dupes[0]['title']}' on {dupes[0]['pages']}")
        if self.tc_extras.get("duplicate_h1s"):
            dupes = self.tc_extras["duplicate_h1s"]
            tech_issues.append(f"Duplicate H1: '{dupes[0]['h1']}' on {dupes[0]['pages']}")
        if self.tc_extras.get("hsts") is False:
            tech_issues.append("HSTS header missing")

        ctx = {
            "business_name":   self.bname,
            "domain":          self.domain,
            "business_type":   self.btype,
            "city":            self.city,
            "seo_scores":      self.scores,
            "contact_email":   emails[0] if emails else None,
            "contact_phone":   phones[0] if phones else None,
            "current_titles":  titles,
            "current_h1s":     h1s,
            "page_snippets":   snippets,
            "failed_checks":   failed_checks,
            "warned_checks":   warned_checks,
            "technical_issues": tech_issues,
        }
        return ctx

    # ── Prompt builder ────────────────────────────────────────────────────────

    def _build_prompt(self, ctx):
        return f"""You are an expert SEO copywriter for Dan & Michaels Digital Marketing, 
a Kenyan digital marketing agency. You write SEO copy for Kenyan businesses — 
clear, direct, locally relevant, optimised for Google Kenya search.

AUDIT CONTEXT:
{json.dumps(ctx, indent=2)}

Based on the audit above, generate specific, ready-to-paste SEO fixes.
Return ONLY valid JSON — no preamble, no explanation, no markdown fences.

Return exactly this structure:
{{
  "title_tag": {{
    "homepage": "<suggested title tag for homepage, 50-60 chars, includes city + main service>",
    "about":    "<suggested title for about page>",
    "services": "<suggested title for services page>",
    "contact":  "<suggested title for contact page>"
  }},
  "meta_descriptions": {{
    "homepage": "<suggested meta description, 140-160 chars, includes city, service, trust signal>",
    "about":    "<suggested meta for about page>",
    "services": "<suggested meta for services page>",
    "contact":  "<suggested meta for contact page>"
  }},
  "h1_tags": {{
    "homepage": "<suggested H1 for homepage — compelling, keyword-rich>",
    "about":    "<suggested H1 for about page>",
    "services": "<suggested H1 for services page>"
  }},
  "schema_markup": "<complete LocalBusiness JSON-LD script tag for this business, ready to paste into <head>>",
  "og_tags": "<4 complete og: meta tags for homepage, ready to paste into <head>>",
  "robots_txt": "<complete corrected robots.txt content if currently blocking crawlers, else null>",
  "priority_fixes": [
    {{
      "rank": 1,
      "issue": "<specific issue from the audit>",
      "fix":   "<exact step to fix it — specific, actionable>",
      "impact": "high",
      "time":  "<estimated time e.g. 10 minutes>"
    }}
  ],
  "content_suggestions": {{
    "homepage_intro": "<suggested 60-word homepage intro paragraph for this specific business>",
    "about_opening":  "<suggested opening sentence for the About page>",
    "services_intro": "<suggested intro paragraph for services page>"
  }},
  "keyword_opportunities": [
    {{
      "keyword":    "<specific keyword this site should target>",
      "monthly_volume": "<estimated monthly searches in Kenya>",
      "page_to_create": "<URL slug for a new page to rank for this keyword>",
      "page_title": "<title tag for that page>"
    }}
  ]
}}

Rules:
- Every title tag must include the city ({ctx['city']}) naturally
- Meta descriptions must be compelling, not generic — mention specific trust signals
  (CAK licence, years established, branch count, price, whatever the audit found)
- priority_fixes must list the top 5 issues in order of business impact
- keyword_opportunities must be real, relevant searches for a {ctx['business_type']} 
  business in {ctx['city']}, Kenya
- schema_markup must be a complete, valid JSON-LD script block
- If robots.txt is blocking crawlers, provide the corrected file content
- All copy must sound professional and natural — not keyword-stuffed"""

    # ── API call ──────────────────────────────────────────────────────────────

    def generate(self):
        """
        Makes one Claude API call and returns structured recommendations.
        Requires ANTHROPIC_API_KEY in environment or .env file.
        """
        if not self._api_key:
            print(f"\n{RED}ANTHROPIC_API_KEY not found.{RESET}")
            print(f"Add it to your .env file:")
            print(f"  ANTHROPIC_API_KEY=sk-ant-...")
            print(f"Get your key at: console.anthropic.com\n")
            return {}

        ctx    = self._build_context()
        prompt = self._build_prompt(ctx)

        print(f"\n{BOLD}Generating AI recommendations for {self.domain}...{RESET}", end=" ", flush=True)

        try:
            response = requests.post(
                CLAUDE_API_URL,
                headers={
                    "x-api-key":         self._api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type":      "application/json",
                },
                json={
                    "model":      CLAUDE_MODEL,
                    "max_tokens": 3000,
                    "messages":   [{"role": "user", "content": prompt}],
                },
                timeout=45,
            )

            if response.status_code != 200:
                print(f"{RED}API error {response.status_code}{RESET}")
                print(response.text[:200])
                return {}

            data    = response.json()
            content = data["content"][0]["text"].strip()

            # Strip any accidental markdown fences
            content = re.sub(r"^```json\s*", "", content)
            content = re.sub(r"\s*```$",     "", content)

            self.recs = json.loads(content)
            print(f"{GREEN}Done{RESET}")
            return self.recs

        except json.JSONDecodeError as e:
            print(f"{RED}JSON parse error — {e}{RESET}")
            return {}
        except requests.exceptions.Timeout:
            print(f"{RED}API timeout{RESET}")
            return {}
        except Exception as e:
            print(f"{RED}Error — {e}{RESET}")
            return {}

    # ── Report ────────────────────────────────────────────────────────────────

    def report(self):
        """Print all recommendations in a clean, readable format."""
        if not self.recs:
            print(f"\n{YELLOW}No recommendations generated. Run generate() first.{RESET}\n")
            return

        r = self.recs

        print(f"\n{BOLD}{'='*60}")
        print(f"  AI RECOMMENDATIONS — {self.domain}")
        print(f"{'='*60}{RESET}\n")

        # Priority fixes
        print(f"{BOLD}  PRIORITY FIXES — in order of business impact{RESET}")
        print(f"  {'─'*56}")
        for fix in r.get("priority_fixes", []):
            impact_colour = RED if fix.get("impact") == "high" else YELLOW
            print(f"\n  {BOLD}#{fix.get('rank','')} — {fix.get('issue','')}{RESET}")
            print(f"  {DIM}Impact: {impact_colour}{fix.get('impact','').upper()}{RESET}  "
                  f"{DIM}Time: {fix.get('time','')}{RESET}")
            print(f"  Fix: {fix.get('fix','')}")

        # Title tags
        print(f"\n{BOLD}  TITLE TAGS{RESET}")
        print(f"  {'─'*56}")
        for page, title in r.get("title_tag", {}).items():
            chars = len(title)
            col   = GREEN if 50 <= chars <= 60 else YELLOW
            print(f"  {page:10} ({col}{chars} chars{RESET})")
            print(f"  {CYAN}{title}{RESET}")

        # Meta descriptions
        print(f"\n{BOLD}  META DESCRIPTIONS{RESET}")
        print(f"  {'─'*56}")
        for page, meta in r.get("meta_descriptions", {}).items():
            chars = len(meta)
            col   = GREEN if 140 <= chars <= 160 else YELLOW
            print(f"  {page:10} ({col}{chars} chars{RESET})")
            print(f"  {CYAN}{meta}{RESET}")

        # H1 tags
        print(f"\n{BOLD}  H1 TAGS{RESET}")
        print(f"  {'─'*56}")
        for page, h1 in r.get("h1_tags", {}).items():
            print(f"  {page:10} {CYAN}{h1}{RESET}")

        # Content suggestions
        cs = r.get("content_suggestions", {})
        if cs:
            print(f"\n{BOLD}  CONTENT SUGGESTIONS{RESET}")
            print(f"  {'─'*56}")
            for section, text in cs.items():
                label = section.replace("_", " ").title()
                print(f"\n  {BOLD}{label}:{RESET}")
                print(f"  {CYAN}{text}{RESET}")

        # Keyword opportunities
        kwds = r.get("keyword_opportunities", [])
        if kwds:
            print(f"\n{BOLD}  KEYWORD OPPORTUNITIES — new pages to create{RESET}")
            print(f"  {'─'*56}")
            for kw in kwds:
                print(f"\n  Keyword : {BOLD}{kw.get('keyword')}{RESET}  "
                      f"{DIM}~{kw.get('monthly_volume')} searches/mo{RESET}")
                print(f"  Page    : {kw.get('page_to_create')}")
                print(f"  Title   : {CYAN}{kw.get('page_title')}{RESET}")

        # Schema snippet
        schema = r.get("schema_markup")
        if schema:
            print(f"\n{BOLD}  SCHEMA MARKUP — paste into homepage <head>{RESET}")
            print(f"  {'─'*56}")
            # Print first 8 lines then truncate
            lines = schema.split("\n")
            for line in lines[:8]:
                print(f"  {DIM}{line}{RESET}")
            if len(lines) > 8:
                print(f"  {DIM}... ({len(lines) - 8} more lines — use rec.recs['schema_markup'] for full code){RESET}")

        # robots.txt
        robots = r.get("robots_txt")
        if robots:
            print(f"\n{BOLD}  CORRECTED ROBOTS.TXT{RESET}")
            print(f"  {'─'*56}")
            for line in robots.strip().split("\n"):
                print(f"  {CYAN}{line}{RESET}")

        # OG tags
        og = r.get("og_tags")
        if og:
            print(f"\n{BOLD}  OPENGRAPH TAGS — paste into homepage <head>{RESET}")
            print(f"  {'─'*56}")
            for line in og.strip().split("\n")[:6]:
                print(f"  {DIM}{line}{RESET}")

        print(f"\n{BOLD}{'='*60}{RESET}\n")

    def export_copy_sheet(self, filepath=None):
        """
        Export all copy fixes to a plain text file.
        Easy to share with a client or paste into a doc.
        """
        if not self.recs:
            print("No recommendations to export. Run generate() first.")
            return

        filepath = filepath or f"{self.domain.replace('.','_')}_recommendations.txt"
        r        = self.recs

        lines = [
            f"DAN & MICHAELS — SEO COPY RECOMMENDATIONS",
            f"Site: {self.domain}",
            f"{'='*60}",
            "",
            "PRIORITY FIXES",
            "-"*40,
        ]

        for fix in r.get("priority_fixes", []):
            lines += [
                f"#{fix.get('rank')} {fix.get('issue')} [{fix.get('impact','').upper()}]",
                f"Fix: {fix.get('fix','')}",
                f"Time: {fix.get('time','')}",
                "",
            ]

        lines += ["", "TITLE TAGS", "-"*40]
        for page, title in r.get("title_tag", {}).items():
            lines += [f"{page}: {title}", ""]

        lines += ["", "META DESCRIPTIONS", "-"*40]
        for page, meta in r.get("meta_descriptions", {}).items():
            lines += [f"{page}: {meta}", ""]

        lines += ["", "H1 TAGS", "-"*40]
        for page, h1 in r.get("h1_tags", {}).items():
            lines += [f"{page}: {h1}", ""]

        cs = r.get("content_suggestions", {})
        if cs:
            lines += ["", "CONTENT SUGGESTIONS", "-"*40]
            for section, text in cs.items():
                lines += [f"{section.replace('_',' ').title()}:", text, ""]

        lines += ["", "KEYWORD OPPORTUNITIES", "-"*40]
        for kw in r.get("keyword_opportunities", []):
            lines += [
                f"Keyword : {kw.get('keyword')} (~{kw.get('monthly_volume')}/mo)",
                f"New page: {kw.get('page_to_create')}",
                f"Title   : {kw.get('page_title')}",
                "",
            ]

        if r.get("schema_markup"):
            lines += ["", "SCHEMA MARKUP (paste into <head>)", "-"*40,
                      r["schema_markup"], ""]

        if r.get("robots_txt"):
            lines += ["", "CORRECTED ROBOTS.TXT", "-"*40,
                      r["robots_txt"], ""]

        if r.get("og_tags"):
            lines += ["", "OPENGRAPH TAGS (paste into <head>)", "-"*40,
                      r["og_tags"], ""]

        lines += [
            "",
            "="*60,
            "Dan & Michaels Digital Marketing",
            "DanandMichaels@gmail.com | +254 746 066 884",
        ]

        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

        print(f"\n{GREEN}Recommendations exported to: {filepath}{RESET}")
        return filepath
