"""Optional built-app smoke test. Uses temporary storage and virtual boards only."""

import secrets
import socket
import sys
import tempfile
import threading
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from prototype.server import create


def main():
    assert Path("dist/index.html").is_file()
    with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        keys = {k: secrets.token_hex(32) for k in ["viewer", "operator"]}
        app = create(
            "virtual", keys, {"industrial": None, "energy": None}, root=Path(folder)
        )
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        worker = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        worker.start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    channel="msedge" if sys.platform == "win32" else None
                )
                page = browser.new_page()
                page.set_default_timeout(9000)
                page.route("https://**/*", lambda r: r.abort())
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("dialog", lambda d: d.accept())
                page.goto(f"http://127.0.0.1:{sock.getsockname()[1]}/#/live-prototype")

                def login(role):
                    page.get_by_label("Service key").fill(keys[role])
                    page.get_by_role("button", name="Connect", exact=True).click()
                    expect(page.locator("figure")).to_have_count(2)

                def tab(name):
                    page.get_by_role("navigation", name="Edge operations").get_by_role(
                        "button", name=name
                    ).click()

                def shot(name):
                    if "--capture" in sys.argv:
                        directory = Path(".prototype")
                        directory.mkdir(exist_ok=True)
                        page.screenshot(path=str(directory / (name + ".png")))

                def act(zone, label, result):
                    article = page.locator("article." + zone)
                    article.get_by_role("button", name=label, exact=True).click()
                    expect(article.locator(".response")).to_contain_text(
                        result, timeout=8000
                    )
                    expect(article.locator(".response")).to_contain_text(
                        "telemetry matched", timeout=8000
                    )

                def inject(zone, scene, expectation):
                    tab("Scenario lab")
                    panel = page.locator("section." + zone)
                    panel.get_by_role("button", name=scene).first.click()
                    expect(panel).to_contain_text(expectation, timeout=8000)

                def approve(zone, op):
                    tab("Decisions")
                    panel = page.locator("section." + zone)
                    panel.get_by_role("button", name="Approve action").click()
                    expect(panel.locator(".response")).to_contain_text(
                        op + " · ack", timeout=8000
                    )
                    expect(panel.locator(".response")).to_contain_text(
                        "telemetry matched", timeout=8000
                    )

                page.set_viewport_size({"width": 1500, "height": 1010})
                shot("entry")
                login("operator")
                act("industrial", "Reset latch", "reset · ack")
                act("industrial", "Start motor", "on1 · ack")
                act("energy", "Reset latch", "reset · ack")
                act("energy", "Enable 1", "on1 · ack")
                act("energy", "Enable 2", "on2 · ack")
                page.locator("article.industrial").get_by_role(
                    "button", name="MPU6050"
                ).click()
                expect(page.locator("article.industrial .trace").first).to_contain_text(
                    "Vibration"
                )
                shot("twin")
                inject("industrial", "vibration", "warning")
                approve("industrial", "off")
                inject("energy", "peak", "warning")
                approve("energy", "shed")
                tab("Digital twin")
                act("energy", "All off", "off · ack")
                tab("Privacy")
                page.get_by_role("button", name="Verify audit chains").click()
                expect(page.get_by_text("Chain intact")).to_have_count(2)
                tab("Models & FL")
                page.get_by_role("button", name="Train energy").click()
                expect(page.get_by_text("FedAvg", exact=False).last).to_contain_text(
                    "3 clients", timeout=12000
                )
                tab("Reports")
                page.get_by_role("button", name="Benchmark industrial").click()
                expect(
                    page.get_by_text("Reference profile", exact=False)
                ).to_be_visible()
                with page.expect_download() as download:
                    page.get_by_text("Demo & benchmark report").click()
                import json

                report = json.loads(download.value.path().read_text())
                assert (
                    len(report["experiments"]) == 2
                    and "nonce" not in str(report)
                    and "readings" not in str(report)
                )
                tab("Devices")
                expect(page.locator("section.industrial")).to_contain_text("MPU6050")
                page.set_viewport_size({"width": 390, "height": 840})
                tab("Digital twin")
                shot("mobile")
                assert page.locator(".ps06").evaluate(
                    "(el) => el.scrollWidth <= el.clientWidth+1"
                )
                page.get_by_role("button", name="Disconnect view").click()
                login("viewer")
                expect(page.get_by_role("button", name="Start motor")).to_have_count(0)
                expect(page.locator(".readings")).to_have_count(0)
                tab("Scenario lab")
                expect(page.get_by_text("Scenario Lab locked")).to_be_visible()
                assert not errors, errors
                browser.close()
                print(
                    "PASS two-zone approvals, fault lab, telemetry, audit, FL, benchmark, downloads, mobile and viewer"
                )
        finally:
            for zone, edge in app.state.edges.items():
                if edge.errors:
                    print(zone, edge.errors, edge.last_error)
            server.should_exit = True
            worker.join(6)


if __name__ == "__main__":
    main()
