"""One-time local provisioning of one ESP32 and its corresponding edge listener."""

import argparse
import json
import os
import re
import time
import warnings
from datetime import UTC, datetime, timedelta
from getpass import GetPassWarning, getpass
from ipaddress import IPv4Address
from pathlib import Path

import serial
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .device import ZONES


def directory(root, zone, identity):
    if zone not in ZONES or not re.fullmatch("[a-z0-9][a-z0-9-]{0,30}", identity):
        raise ValueError("Use a lowercase device ID (letters, digits, hyphens, max 31)")
    return root / f"wifi-{zone}-{identity}"


def save(path, data):
    with os.fdopen(
        os.open(path, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600), "wb"
    ) as f:
        f.write(data)


def issue(root, zone, identity, ip, port):
    """Unique trust root per pairing. Only the laptop private key is persisted."""
    address = IPv4Address(ip)
    if address.is_unspecified or address.is_multicast or not address.is_private:
        raise ValueError("A local interface address is required")
    if not 0 <= port <= 65535:
        raise ValueError("Invalid port")
    folder = directory(root, zone, identity)
    folder.mkdir(parents=True, mode=0o700)
    now = datetime.now(UTC)
    host = f"{zone}.edge.invalid"
    ca_key = ec.generate_private_key(ec.SECP256R1())

    def name(value):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, value)])

    issuer = name(f"UrjaSetu-{zone}-{identity}")

    def sign(cn, key, usage=None):
        builder = (
            x509.CertificateBuilder()
            .subject_name(name(cn))
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=365))
            .add_extension(
                x509.BasicConstraints(ca=usage is None, path_length=None), critical=True
            )
        )
        if usage:
            builder = builder.add_extension(
                x509.ExtendedKeyUsage([usage]), critical=True
            )
        if usage == ExtendedKeyUsageOID.SERVER_AUTH:
            builder = builder.add_extension(
                x509.SubjectAlternativeName(
                    [x509.DNSName(host), x509.IPAddress(address)]
                ),
                False,
            )
        return builder.sign(ca_key, hashes.SHA256())

    pem = serialization.Encoding.PEM

    def private(key):
        return key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )

    ca = sign(f"UrjaSetu-{zone}-{identity}", ca_key).public_bytes(pem)
    server_key = ec.generate_private_key(ec.SECP256R1())
    device_key = ec.generate_private_key(ec.SECP256R1())
    server = sign(host, server_key, ExtendedKeyUsageOID.SERVER_AUTH)
    device = sign(identity, device_key, ExtendedKeyUsageOID.CLIENT_AUTH)
    save(folder / "ca.pem", ca)
    save(folder / "edge.pem", server.public_bytes(pem))
    save(folder / "edge.key", private(server_key))
    public = {"ip": str(address), "port": port, "zone": zone, "id": identity}
    save(
        folder / "listener.json",
        json.dumps(
            dict(public, pin=device.fingerprint(hashes.SHA256()).hex())
        ).encode(),
    )
    return dict(
        public,
        host=host,
        epoch=int(now.timestamp()),
        ca=ca.decode(),
        pin=server.fingerprint(hashes.SHA256()).hex(),
        cert=device.public_bytes(pem).decode(),
        key=private(device_key).decode(),
    )


def provision(link, config, ssid, password):
    if not 1 <= len(ssid.encode()) <= 32 or not 8 <= len(password.encode()) <= 63:
        raise ValueError("Check hotspot SSID and WPA passphrase lengths")
    if "\0" in ssid + password:
        raise ValueError("Invalid hotspot settings")
    packet = json.dumps(
        dict(config, ssid=ssid, password=password), separators=(",", ":")
    ).encode()
    if len(packet) >= 4095:
        raise ValueError("Provisioning packet too large")
    zone = config["zone"].encode()
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        line = link.read_until(size=128).strip()
        if line.startswith(b"PROVISION "):
            if line != b"PROVISION " + zone:
                raise ValueError("Wrong firmware zone")
            link.write(packet + b"\n")
            link.flush()
            for _ in range(5):
                if link.read_until(size=128).strip() == b"SAVED " + zone:
                    return
            break
    raise TimeoutError("No provisioning confirmation. Check port, zone and blank NVS.")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("zone", choices=ZONES)
    p.add_argument("identity")
    p.add_argument("--ip", required=True)
    p.add_argument("--serial", required=True)
    p.add_argument("--port", type=int, choices=range(1024, 65536), metavar="PORT")
    a = p.parse_args()
    if IPv4Address(a.ip).is_loopback:
        p.error("Select the laptop hotspot interface")
    ssid = input("Hotspot SSID: ")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        password = getpass("Hotspot passphrase: ")
    port = a.port or (9443 + ZONES.index(a.zone))
    with serial.Serial(a.serial, 115200, timeout=1, write_timeout=3) as link:
        config = issue(Path(".prototype"), a.zone, a.identity, a.ip, port)
        provision(link, config, ssid, password)
    print(
        f"Provisioned {a.zone}. Start python -m prototype.server physical --{a.zone} wifi:{a.identity}"
    )


if __name__ == "__main__":
    main()
