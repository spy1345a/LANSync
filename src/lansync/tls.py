from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


def _names(hosts):
    names = {x509.DNSName("localhost")}
    for host in ("127.0.0.1", "::1", *hosts):
        try:
            # IPv6 interface scopes are local routing hints, not part of the SAN.
            address = ip_address(host.split("%", 1)[0])
        except ValueError:
            names.add(x509.DNSName(host.encode("idna").decode("ascii")))
        else:
            if not address.is_unspecified:
                names.add(x509.IPAddress(address))
    return names


def _issue(names, now, path):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "LANSync")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    # One private PEM lets OpenSSL load a matching pair across atomic renewals.
    pem = serialization.Encoding.PEM
    with TemporaryDirectory(dir=path.parent) as directory:
        tmp = Path(directory) / "server.pem"
        tmp.write_bytes(
            cert.public_bytes(pem)
            + key.private_bytes(
                pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
        tmp.chmod(0o600)
        tmp.replace(path)
    return cert


def certificate(directory, hosts):
    """Return the private PEM path and the public certificate fingerprint."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "server.pem"
    names = _names(hosts)
    now = datetime.now(UTC)
    try:
        cert = x509.load_pem_x509_certificate(path.read_bytes())
        existing = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        renew = not (
            names.issubset(existing.value)
            and cert.not_valid_before_utc <= now
            and cert.not_valid_after_utc > now + timedelta(days=7)
        )
    except (FileNotFoundError, x509.ExtensionNotFound):
        renew = True
    if renew:
        cert = _issue(names, now, path)
    return path, cert.fingerprint(hashes.SHA256()).hex(":").upper()
