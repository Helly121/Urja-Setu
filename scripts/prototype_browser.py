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


def check_shell(page, base):
    """Exercise built routes with corrupt storage, then a synthetic API session."""
    page.set_viewport_size({"width": 1440, "height": 920})
    page.evaluate("sessionStorage.setItem('urjasetu_auth_session', 'null')")
    page.goto(base + "/#/constructor")
    page.reload()
    expect(page.locator("#root")).not_to_be_empty()
    for route in (
        "india-grid-explorer",
        "anomaly-intelligence",
        "experiments",
        "trust-model-health",
        "investigations",
        "data-sources",
        "settings",
        "state-analysis",
        "federated-learning",
    ):
        page.goto(base + "/#/" + route)
        page.wait_for_function(
            "route => location.hash === '#/' + route && document.querySelector('main')?.innerText.trim().length > 5",
            arg=route,
        )
        page.evaluate(
            "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        if route == "state-analysis":
            paths = page.locator('main svg[viewBox="0 0 520 580"] path')
            expect(paths.first).to_be_attached()
            page.locator("main select").first.select_option(index=1)
            expect(paths.first).to_be_attached()

    slider = page.get_by_label("Training round", exact=True)
    slider.press("End")
    expect(slider).to_have_value("20")
    page.get_by_text("Run Simulation", exact=True).click()
    page.get_by_text("Pause Training", exact=True).click()
    expect(slider).to_have_value("20")
    page.get_by_text("4x", exact=True).click()
    page.get_by_text("Run Simulation", exact=True).click()
    expect(page.get_by_text("Replay Training", exact=True)).to_be_visible()
    expect(slider).to_have_value("20")
    page.get_by_text("Live Flower API", exact=True).click()
    expect(page.get_by_text("Replay session.", exact=False)).to_be_visible()
    expect(page.get_by_text("Start Live FL", exact=False)).to_have_count(0)

    page.evaluate("""() => sessionStorage.setItem('urjasetu_auth_session', JSON.stringify({
      username: 'fixture', accessToken: 'fixture', role: 'platform_admin',
      allowedNodes: ['*'], allowedVerticals: ['*'], selectedVertical: 'energy', isReplayMode: false
    }))""")
    page.route("**/fl/rounds/*", lambda r: r.fulfill(status=403, json={}))
    page.route("**/fl/start", lambda r: r.fulfill(status=503, json={}))
    page.reload()
    page.get_by_text("Live Flower API", exact=True).click()
    expect(page.get_by_text("Unable to read rounds.", exact=False)).to_be_visible()
    page.get_by_text("Start Live FL", exact=False).click()
    expect(page.get_by_text("Start unconfirmed.", exact=False)).to_be_visible()
    page.get_by_label("Switch role", exact=True).click()
    assert page.evaluate("sessionStorage.getItem('urjasetu_auth_session')") is None
    print(
        "PASS shell routes, district maps, session recovery, FL playback and API failures"
    )


def main():
    assert Path("dist/index.html").is_file()
    with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        keys = {k: secrets.token_hex(32) for k in ["viewer", "operator"]}
        wifi = "--wifi" in sys.argv
        app = create(
            "virtual",
            keys,
            dict.fromkeys(("industrial", "energy"), "wifi" if wifi else None),
            root=Path(folder),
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
                origin = f"http://127.0.0.1:{sock.getsockname()[1]}/"
                page.route(
                    "**/*",
                    lambda r: (
                        r.continue_() if r.request.url.startswith(origin) else r.abort()
                    ),
                )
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
                if wifi:
                    expect(
                        page.get_by_text("Virtual Wi-Fi · Online", exact=True)
                    ).to_have_count(2)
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
                if wifi:
                    import re

                    for zone in ("industrial", "energy"):
                        panel = page.locator("section." + zone)
                        expect(panel).to_contain_text("Mutual TLS")
                        expect(panel).to_contain_text(
                            re.compile(r"ACK RTT\s*\d+\.\d+ ms")
                        )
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
                check_shell(page, f"http://127.0.0.1:{sock.getsockname()[1]}")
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
