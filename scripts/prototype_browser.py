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

                login("operator")
                motor = page.locator("article").first

                def act(label, result):
                    motor.get_by_role("button", name=label, exact=True).click()
                    expect(motor).to_contain_text(result)

                act("Reset latch", "reset · ack")
                act("Start motor", "on1 · ack")
                motor.locator("select").select_option("vibration")
                expect(motor).to_contain_text("warning")
                act("Stop", "off · ack")
                page.get_by_role("button", name="Disconnect view").click()
                login("viewer")
                expect(page.get_by_role("button", name="Start motor")).to_have_count(0)
                expect(motor).not_to_contain_text("rms_g")
                expect(page.get_by_text("Rajkamal Chowk", exact=False)).to_be_visible()
                assert not errors, errors
                browser.close()
                print(
                    "PASS virtual dashboard, commands, chart, warning, civic and viewer boundary"
                )
        finally:
            server.should_exit = True
            worker.join(6)


if __name__ == "__main__":
    main()
