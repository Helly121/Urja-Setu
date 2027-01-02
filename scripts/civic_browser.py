"""Optional built-app browser rehearsal. Run npm run civic:demo first.
Install playwright and its Chromium browser if needed. Uses synthetic data only.
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5179"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 920}, accept_downloads=True)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base.rstrip("/") + "/#/civic-intelligence")
        demo = page.get_by_role("button", name="Run complete judge demo", exact=True)
        expect(demo).to_be_enabled(timeout=10000)
        demo.click()
        expect(page.get_by_role("heading", name="Measured traffic benchmark")).to_be_visible(timeout=30000)
        expect(page.get_by_text("Evidence ready · reproducible synthetic benchmark")).to_be_visible(timeout=15000)
        expect(page.get_by_text("Forbidden-field probe rejected", exact=True)).to_be_visible(timeout=10000)
        expect(page.get_by_text("edge advanced 120 simulated seconds", exact=False).first).to_be_visible(timeout=10000)
        page.get_by_role("button", name="Run +15 min", exact=True).click()
        expect(page.get_by_role("heading", name="Matched signal digital twins")).to_be_visible()
        with page.expect_download() as download:
            page.get_by_role("button", name="Export simulation report").click()
        result = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
        assert result["source"] == "synthetic"
        assert result["fl"]["deployed"] and result["fl"]["updates"] == 18
        assert len(result["benchmark"]) == 5
        assert result["privacy"]["probePassed"]
        assert "raw_frames" not in result["summary"]
        assert "weights" not in result["summary"]
        assert not errors, errors
        # Role gating is scoped to the local rehearsal, not a production login boundary.
        page.evaluate("""() => sessionStorage.setItem('urjasetu_auth_session', JSON.stringify({
          username:'auditor', accessToken:'replay-offline-auditor', role:'auditor',
          allowedNodes:[], allowedVerticals:[], selectedVertical:'civic', isReplayMode:true
        }))""")
        page.reload()
        expect(page.get_by_role("button", name="Run complete judge demo")).to_be_disabled()
        expect(page.get_by_role("button", name="Run +15 min")).to_be_disabled()
        browser.close()
    print("PASS: browser judge flow, evidence export and auditor controls")


if __name__ == "__main__":
    main()
