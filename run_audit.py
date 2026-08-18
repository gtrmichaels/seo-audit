"""
Dan & Michaels — Audit Runner  v2.1
run_audit.py  |  Extended Technical Checks Edition

Usage:
  python run_audit.py https://site.co.ke
  python run_audit.py https://site.co.ke --type courier --city Eldoret
  python run_audit.py https://site.co.ke --type hotel   --city Nairobi --listing /rooms/
  python run_audit.py https://site.co.ke --breakdown technical
  python run_audit.py https://site.co.ke --skip-links       (skip broken link check)
  python run_audit.py https://site.co.ke --keywords-only
"""

import sys
import argparse
from audit_crawl import (
    AuditCrawler,
    CategoryScorer,
    FindingsChecklist,
    KeywordRankChecker,
    ContactFinder,
)
from technical_checks import TechnicalChecker
from ai_recommendations import AIRecommender
from competitor import CompetitorAnalyzer

BOLD   = "\033[1m"
DIM    = "\033[2m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
RED    = "\033[91m"
RESET  = "\033[0m"

VALID_TYPES = [
    "courier","real_estate","valuer","studio",
    "motors","hotel","cleaning","generic",
]

def banner():
    print(f"""
{BOLD}{'='*60}
  Dan & Michaels — SEO Audit System  v2.1
  Extended Technical Checks Edition
  danandmichaels@gmail.com  |  +254 746 066 884
{'='*60}{RESET}
""")

def parse_args():
    p = argparse.ArgumentParser(
        description="Dan & Michaels SEO Audit System v2.1",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run_audit.py https://lakelandcargo.co.ke --type courier --city Eldoret
  python run_audit.py https://denovomotors.com    --type motors  --city Eldoret
  python run_audit.py https://highlandsvaluers.com --type valuer  --city Eldoret
  python run_audit.py https://champcitycentral.co.ke --type studio --city Eldoret

  # Full breakdown for one category:
  python run_audit.py https://site.co.ke --type courier --breakdown technical

  # Skip slow link-checking (faster audit):
  python run_audit.py https://site.co.ke --skip-links

  # Only show keyword searches:
  python run_audit.py https://site.co.ke --type courier --keywords-only

Business types: courier | real_estate | valuer | studio | motors | hotel | cleaning | generic
        """
    )
    p.add_argument("url",                   help="Full URL including https://")
    p.add_argument("--type",  default="generic",  choices=VALID_TYPES)
    p.add_argument("--city",  default="Eldoret")
    p.add_argument("--listing", default=None,      help="Path to product/listing page")
    p.add_argument("--delay", default=0.5, type=float)
    p.add_argument("--breakdown", default=None,
        choices=["technical","on_page","content","local_seo","performance","accessibility"])
    p.add_argument("--skip-links",  action="store_true", help="Skip broken link checking")
    p.add_argument("--skip-images", action="store_true", help="Skip broken image checking")
    p.add_argument("--keywords-only", action="store_true")
    p.add_argument("--ai-recs",     action="store_true",
        help="Generate AI-powered copy recommendations (requires ANTHROPIC_API_KEY)")
    p.add_argument("--business-name", default=None,
        help="Business name override e.g. 'Lakeland Cargo Logistics Ltd'")
    p.add_argument("--export-copy",  action="store_true",
        help="Export AI recommendations to a text file (use with --ai-recs)")
    p.add_argument("--competitors", nargs="+", default=None, metavar="URL",
        help="1-3 competitor URLs to compare against e.g. --competitors https://fargo.co.ke https://g4s.com")
    p.add_argument("--export-csv", action="store_true",
        help="Export competitor comparison to CSV (use with --competitors)")
    return p.parse_args()

def sc(score):
    if score >= 70: return GREEN
    if score >= 45: return YELLOW
    return RED

def run(args):
    banner()

    # ── Keywords-only shortcut ─────────────────────────────────────────────────
    if args.keywords_only:
        domain = args.url.replace("https://","").replace("http://","").rstrip("/")
        krc    = KeywordRankChecker(domain, args.type, args.city)
        krc.print_searches()
        sys.exit(0)

    # ── Step 1: Core crawl ────────────────────────────────────────────────────
    print(f"{BOLD}[ STEP 1 ]  Crawling {args.url}{RESET}\n")
    crawler = AuditCrawler(
        args.url,
        business_type=args.type,
        city=args.city,
        listing_path=args.listing,
    )
    crawler.run(delay=args.delay)

    # ── Step 2: Extended technical checks ─────────────────────────────────────
    print(f"{BOLD}[ STEP 2 ]  Extended technical checks{RESET}")
    tc      = TechnicalChecker(crawler)
    extras  = tc.run(
        check_links  = not args.skip_links,
        check_images = not args.skip_images,
    )
    tc.report()
    penalty, penalty_bd = tc.score_penalty()

    # ── Step 3: Category scoring (with extra penalty applied) ─────────────────
    print(f"{BOLD}[ STEP 3 ]  Category scoring{RESET}")
    cs     = CategoryScorer(
        crawler,
        city=args.city,
        business_type=args.type,
        extra_technical_penalty=penalty,
        extra_technical_breakdown=penalty_bd,
    )
    scores = cs.score_all()
    cs.report()

    if args.breakdown:
        cs.breakdown(args.breakdown)

    # ── Step 4: Findings checklist ────────────────────────────────────────────
    print(f"{BOLD}[ STEP 4 ]  Findings checklist{RESET}")
    cl     = FindingsChecklist(crawler, business_type=args.type, city=args.city)
    cl.run()
    cl_res = cl.report()

    # ── Step 5: Keyword searches ──────────────────────────────────────────────
    print(f"{BOLD}[ STEP 5 ]  Keyword searches to run{RESET}")
    print(f"{DIM}  Run each in Google, paste URLs back with krc.ingest('keyword', text){RESET}\n")
    krc = KeywordRankChecker(crawler.domain, args.type, args.city)
    krc.print_searches()

    # ── Step 6: Contact discovery ─────────────────────────────────────────────
    print(f"{BOLD}[ STEP 6 ]  Contact discovery{RESET}")
    cf      = ContactFinder(crawler.domain, crawler)
    contact = cf.report()
    if not contact["email"]:
        cf.search_queries()

    # ── Step 7: AI recommendations (optional) ─────────────────────────────────
    ai_rec = None
    if args.ai_recs:
        print(f"{BOLD}[ STEP 7 ]  AI-powered copy recommendations{RESET}")
        ai_rec = AIRecommender(
            crawler,
            checklist_results = cl_res,
            scores            = scores,
            tc_extras         = extras,
            business_name     = args.business_name,
        )
        ai_rec.generate()
        ai_rec.report()
        if args.export_copy:
            ai_rec.export_copy_sheet()
    else:
        print(f"{DIM}[ STEP 7 ]  AI recommendations — add --ai-recs to enable{RESET}")

    # ── Step 8: Competitor comparison (optional) ───────────────────────────────
    ca = None
    if args.competitors:
        print(f"{BOLD}[ STEP 8 ]  Competitor comparison{RESET}\n")
        client_sig = CompetitorAnalyzer.signals_from_crawler(crawler)
        ca = CompetitorAnalyzer(
            client_url    = args.url,
            competitors   = args.competitors,
            business_type = args.type,
            city          = args.city,
            client_signals = client_sig,
        )
        ca.run()
        ca.report()
        ca.quick_wins()
        if args.export_csv:
            ca.export_csv()
    else:
        print(f"{DIM}[ STEP 8 ]  Competitor comparison — add --competitors URL URL to enable{RESET}")

    # ── Summary ───────────────────────────────────────────────────────────────
    overall  = scores["overall"]
    worst_k  = min((k for k in scores if k != "overall"), key=lambda k: scores[k])
    worst_v  = scores[worst_k]

    gap_map = {
        range(0,  30): "KES 8M–15M+/yr",
        range(30, 50): "KES 4M–8M/yr",
        range(50, 70): "KES 2M–4M/yr",
        range(70,101): "KES 500K–2M/yr",
    }
    gap = next((v for r, v in gap_map.items() if overall in r), "KES 2M+/yr")

    # Technical extras summary line
    tech_issues = []
    if extras["broken_links"]:
        tech_issues.append(f"{len(extras['broken_links'])} broken link(s)")
    if extras["broken_images"]:
        tech_issues.append(f"{len(extras['broken_images'])} broken image(s)")
    if extras["redirect_chains"]:
        tech_issues.append(f"{len(extras['redirect_chains'])} redirect chain(s)")
    if extras["duplicate_titles"]:
        tech_issues.append(f"{len(extras['duplicate_titles'])} duplicate title(s)")
    if extras["duplicate_h1s"]:
        tech_issues.append(f"{len(extras['duplicate_h1s'])} duplicate H1(s)")
    if extras["hsts"] is False:
        tech_issues.append("HSTS missing")
    tech_line = ", ".join(tech_issues) if tech_issues else "None found"

    print(f"""
{BOLD}{'='*60}
  AUDIT COMPLETE — {crawler.domain}
{'='*60}{RESET}

  {BOLD}Overall score  :{RESET}  {sc(overall)}{BOLD}{overall}/100{RESET}

  {BOLD}Technical SEO  :{RESET}  {sc(scores['technical'])}{scores['technical']}/100{RESET}
  {BOLD}On-Page SEO    :{RESET}  {sc(scores['on_page'])}{scores['on_page']}/100{RESET}
  {BOLD}Content        :{RESET}  {sc(scores['content'])}{scores['content']}/100{RESET}
  {BOLD}Local SEO      :{RESET}  {sc(scores['local_seo'])}{scores['local_seo']}/100{RESET}
  {BOLD}Performance    :{RESET}  {sc(scores['performance'])}{scores['performance']}/100{RESET}
  {BOLD}Accessibility  :{RESET}  {sc(scores['accessibility'])}{scores['accessibility']}/100{RESET}

  {BOLD}Tech issues    :{RESET}  {RED if tech_issues else GREEN}{tech_line}{RESET}
  {BOLD}Checklist      :{RESET}  {cl_res['passed']}/12 passed  |  {cl_res['failed']} failed
  {BOLD}Weakest area   :{RESET}  {RED}{worst_k.replace('_',' ').title()} ({worst_v}/100){RESET}
  {BOLD}Revenue gap    :{RESET}  {GREEN}{gap}{RESET}

  {BOLD}Contact email  :{RESET}  {contact.get('email') or f"{RED}not found{RESET}"}
  {BOLD}WhatsApp       :{RESET}  {('+' + cf._whatsapp) if cf._whatsapp else 'not found'}
  {BOLD}Social         :{RESET}  {', '.join(cf._socials.keys()) or 'none found'}

  {DIM}Use --breakdown {worst_k} to see the full fix list
  Use --ai-recs to generate ready-to-paste copy for every issue
  Use --competitors URL URL to compare against rivals{RESET}

{BOLD}{'='*60}{RESET}
""")

    return {
        "scores":   scores,
        "extras":   extras,
        "checklist": cl_res,
        "contact":  contact,
        "crawler":  crawler,
        "scorer":   cs,
        "tc":       tc,
        "krc":      krc,
        "cf":       cf,
        "ai_rec":   ai_rec,
        "ca":       ca,
    }

if __name__ == "__main__":
    args = parse_args()
    run(args)
