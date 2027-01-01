import secrets
import socket
import threading
import time
import uvicorn
from prototype.certificate import issue
from prototype.server import create, Forward


def test_tls_sync(tmp_path):
    issue("127.0.0.1", tmp_path)
    keys = {k: secrets.token_urlsafe(32) for k in ("viewer", "industrial")}
    hub = create("central", keys, root=tmp_path, workers=False)
    local = create(
        "virtual",
        {"operator": secrets.token_urlsafe(32)},
        {"industrial": None},
        root=tmp_path,
        workers=False,
    )
    cert = str(tmp_path / "dashboard.crt")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(
            uvicorn.Config(
                hub,
                ssl_keyfile=str(tmp_path / "dashboard.key"),
                ssl_certfile=cert,
                log_level="error",
            )
        )
        t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        t.start()
        url = f"https://127.0.0.1:{sock.getsockname()[1]}"
        sender = Forward(
            local.state.store, url, {"industrial": keys["industrial"]}, cert
        )
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            local.state.edges["industrial"].tick()
            sender.flush()
            assert sender.count == 1
            response = sender.client.get(
                url + "/prototype/status",
                headers={"Authorization": "Bearer " + keys["viewer"]},
            )
            assert response.json()["history"]["industrial"][-1]["source"] == "virtual"
            assert "rpm" not in response.text
            assert (
                sender.client.post(url + "/prototype/command", json={}).status_code
                == 401
            )
        finally:
            sender.client.close()
            server.should_exit = True
            t.join(5)
