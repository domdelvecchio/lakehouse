"""One-shot: prepares Trino's TLS certificate and password file in the trino-auth volume.

- trino.pem: private key + self-signed certificate for the names trino and localhost
  (Trino accepts passwords only over HTTPS). Created once, kept on later runs.
- trino.crt: the certificate alone, for clients to trust.
- password.db: bcrypt hashes for the lab's Trino users, rewritten on every run from .env.
"""
import datetime
import ipaddress
import os
from pathlib import Path

import bcrypt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

AUTH = Path("/auth")
USERS = {  # Trino user -> env var holding its password
    "engineer": "TRINO_ENGINEER_PASSWORD",
    "analyst": "TRINO_ANALYST_PASSWORD",
    "openmetadata": "TRINO_OPENMETADATA_PASSWORD",
    "superset": "TRINO_SUPERSET_PASSWORD",
    "ontop": "TRINO_ONTOP_PASSWORD",
    "ai": "TRINO_AI_PASSWORD",
}

pem, crt = AUTH / "trino.pem", AUTH / "trino.crt"
if not pem.exists():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "trino")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName([
            x509.DNSName("trino"), x509.DNSName("localhost"),
            x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        ]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    pem.write_bytes(key_pem + cert_pem)
    crt.write_bytes(cert_pem)
    print("Created self-signed certificate for trino, localhost.")
else:
    print("Certificate exists, kept.")

lines = []
for user, var in USERS.items():
    password = os.environ.get(var, "")
    if not password:
        raise SystemExit(f"{var} is not set in .env (run `just init`)")
    # Trino's file authenticator expects the $2y$ bcrypt prefix (same algorithm as $2b$).
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=10)).decode().replace("$2b$", "$2y$", 1)
    lines.append(f"{user}:{hashed}")
(AUTH / "password.db").write_text("\n".join(lines) + "\n")
for f in AUTH.iterdir():
    f.chmod(0o644)  # the volume is mounted only into lab containers; Trino runs as a non-root user
print(f"Wrote password file for: {', '.join(USERS)}.")
