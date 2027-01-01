"""Create a short-lived, explicitly trusted dashboard certificate for an isolated LAN."""

import argparse
from datetime import datetime, timedelta, timezone
import ipaddress
import os
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID


def issue(address, root):
    ip = ipaddress.ip_address(address)
    root.mkdir(exist_ok=True)
    cert = root / "dashboard.crt"
    key = root / "dashboard.key"
    if key.exists() or cert.exists():
        raise FileExistsError("Provision into an empty directory")
    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(ip))])
    now = datetime.now(timezone.utc)
    signed = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ip)]), critical=False
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .sign(private, hashes.SHA256())
    )
    with os.fdopen(
        os.open(key, os.O_EXCL | os.O_WRONLY | os.O_CREAT, 0o600), "wb"
    ) as f:
        f.write(
            private.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
    cert.write_bytes(signed.public_bytes(serialization.Encoding.PEM))
    return signed.fingerprint(hashes.SHA256()).hex()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("ip")
    print("Dashboard SHA-256", issue(parser.parse_args().ip, Path(".prototype")))
