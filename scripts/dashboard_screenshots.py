"""Full-page screenshots of the main dashboard pages (run against a local server, e.g. the demo DB).

Usage: uv run python scripts/dashboard_screenshots.py [base_url] [out_dir]
Signs in with DEMO_EMAIL / DEMO_PASSWORD from the environment (the demo database's test login by default).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/status/screenshots")
EMAIL = os.environ.get("DEMO_EMAIL", "demo@paralax.local")
PASSWORD = os.environ.get("DEMO_PASSWORD", "demo-password")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(f"{BASE}/login")
        page.fill("input[name=email]", EMAIL)
        page.fill("input[name=password]", PASSWORD)
        page.click("button[type=submit]")
        page.wait_for_load_state("networkidle")

        page.goto(f"{BASE}/")
        page.screenshot(path=str(OUT / "home.png"), full_page=True)

        page.goto(f"{BASE}/campaigns")
        page.screenshot(path=str(OUT / "campaign-list-and-new-form.png"), full_page=True)

        link = page.get_by_role("link", name="Dubai used-car dealers, December").first
        if link.count() == 0:
            link = page.locator("table a[href^='/campaigns/']").first
        link.click()
        page.wait_for_load_state("networkidle")
        page.screenshot(path=str(OUT / "campaign-page.png"), full_page=True)

        # the brief form opened, with a name typed (signature fills itself) and one mistake to show errors
        # a campaign without a brief yet (the form starts open); only a sender name is typed, so the
        # submit fails validation and nothing is stored
        page.goto(f"{BASE}/campaigns")
        rows = page.locator("table tbody tr")
        target = None
        for i in range(rows.count()):
            if "0 of 8" in rows.nth(i).inner_text():
                target = rows.nth(i).locator("a").first
                break
        (target or page.locator("table a[href^='/campaigns/']").last).click()
        page.wait_for_load_state("networkidle")
        if not page.locator("details.form-toggle").evaluate("d => d.open"):
            page.click("details.form-toggle > summary")
        page.fill("#f-sender", "Sam Rivers")
        page.locator("#brief-form").screenshot(path=str(OUT / "brief-form.png"))
        page.click("#brief-form button[type=submit]")
        page.wait_for_load_state("networkidle")
        page.locator("#brief-form").screenshot(path=str(OUT / "brief-form-errors.png"))
        browser.close()
    print(f"saved to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
