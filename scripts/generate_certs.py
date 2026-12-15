"""
Generate Development Security Artifacts for UrjaSetu (Phase 5):
  - Self-signed Dev CA (deploy/certs/ca.crt, ca.key)
  - Server TLS certificate (deploy/certs/server.crt, server.key) with localhost/mosquitto SANs
  - Per-node mTLS client certificates (deploy/certs/clients/{node_id}.crt, .key)
  - Per-node Ed25519 signing keypairs (deploy/certs/ed25519/{node_id}_priv.pem, _pub.pem)
  - Per-node JWT device tokens (deploy/certs/tokens/{node_id}.jwt)
  - Mosquitto topic ACL file (deploy/mosquitto/acl)

Pure Python using `cryptography.x509` (no external OpenSSL binary required).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import ipaddress
from pathlib import Path
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from security.acl import generate_mosquitto_acl
from security.signing import generate_ed25519_keypair
from security.tokens import generate_jwt_secret, issue_device_token
from sensors.config import PlatformConfig, load_platform_config


def _write_key_and_cert(
    key: rsa.RSAPrivateKey,
    cert: x509.Certificate,
    key_path: Path,
    cert_path: Path,
) -> None:
    key_path.parent.mkdir(parents=True, exist_ok=True)
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def generate_all_security_artifacts(config: PlatformConfig | None = None) -> dict[str, object]:
    """Generate Dev CA, TLS server/client certs, Ed25519 keys, JWT tokens, and ACLs."""
    cfg = config or load_platform_config()
    p5 = cfg.phase5
    certs_dir = ROOT / p5.tls.certs_dir
    clients_dir = ROOT / p5.tls.client_certs_dir
    ed_dir = ROOT / p5.signing.keys_dir
    tokens_dir = ROOT / p5.signing.tokens_dir

    certs_dir.mkdir(parents=True, exist_ok=True)
    clients_dir.mkdir(parents=True, exist_ok=True)
    ed_dir.mkdir(parents=True, exist_ok=True)
    tokens_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)

    # 1. Dev CA
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "UrjaSetu Dev CA"),
            x509.NameAttribute(NameOID.COMMON_NAME, "urjasetu-dev-ca"),
        ]
    )
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    _write_key_and_cert(ca_key, ca_cert, certs_dir / "ca.key", ROOT / p5.tls.ca_cert)

    # 2. Server TLS cert (MQTT & Flower gRPC)
    srv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    srv_name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "UrjaSetu Control Plane"),
            x509.NameAttribute(NameOID.COMMON_NAME, "localhost"),
        ]
    )
    san = x509.SubjectAlternativeName(
        [
            x509.DNSName("localhost"),
            x509.DNSName("mosquitto"),
            x509.DNSName("urjasetu-platform"),
            x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        ]
    )
    srv_cert = (
        x509.CertificateBuilder()
        .subject_name(srv_name)
        .issuer_name(ca_name)
        .public_key(srv_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(san, critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    _write_key_and_cert(srv_key, srv_cert, ROOT / p5.tls.server_key, ROOT / p5.tls.server_cert)

    # 3. JWT Secret
    jwt_secret_path = ROOT / p5.signing.jwt_secret_file
    jwt_secret = generate_jwt_secret()
    jwt_secret_path.write_text(jwt_secret, encoding="utf-8")

    # 4. Per-node mTLS client certs + Ed25519 keys + JWT tokens
    nodes: list[tuple[str, str]] = []
    for nid in cfg.verticals.energy.nodes:
        nodes.append((nid, "energy"))
    for fid in cfg.verticals.industrial.factories:
        nodes.append((fid, "industrial"))
    for fid in cfg.phase3.industrial.factories:
        if (fid, "industrial") not in nodes:
            nodes.append((fid, "industrial"))
    nodes.append((cfg.verticals.civic.node_id, "civic"))
    for junc in cfg.verticals.civic.junctions:
        nodes.append((junc.device_id, "civic"))

    for node_id, vertical in nodes:
        ckey = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cname = x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, f"UrjaSetu Edge ({vertical})"),
                x509.NameAttribute(NameOID.COMMON_NAME, node_id),
            ]
        )
        ccert = (
            x509.CertificateBuilder()
            .subject_name(cname)
            .issuer_name(ca_name)
            .public_key(ckey.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(ca_key, hashes.SHA256())
        )
        _write_key_and_cert(ckey, ccert, clients_dir / f"{node_id}.key", clients_dir / f"{node_id}.crt")
        generate_ed25519_keypair(node_id, ed_dir)
        token = issue_device_token(
            node_id=node_id,
            vertical=vertical,
            secret=jwt_secret,
            ttl_seconds=p5.signing.token_ttl_hours * 3600,
        )
        (tokens_dir / f"{node_id}.jwt").write_text(token, encoding="utf-8")

    # 5. Mosquitto ACL
    acl_path = generate_mosquitto_acl(cfg, ROOT / p5.acl.mosquitto_acl_path)
    return {
        "ca_cert": str((ROOT / p5.tls.ca_cert).relative_to(ROOT)),
        "server_cert": str((ROOT / p5.tls.server_cert).relative_to(ROOT)),
        "nodes_provisioned": len(nodes),
        "acl_path": str(acl_path.relative_to(ROOT)),
    }


if __name__ == "__main__":
    summary = generate_all_security_artifacts()
    print("[OK] Generated Phase 5 security artifacts:", summary)
