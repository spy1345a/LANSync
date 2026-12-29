import json
import os
import ssl
import threading
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection, HTTPSConnection
from ipaddress import ip_address
from pathlib import Path

import pytest
import uvicorn
from cryptography import x509
from websockets.sync.client import connect

from lansync import cli
from lansync.hardware.capabilities import Hardware
from lansync.network import addresses
from lansync.tls import certificate


def test_certificate_reuse_and_new_interfaces(tmp_path):
    hosts = ["192.168.1.3", "100.64.0.2", "fe80::1%eth0", "movie.local"]
    path, fingerprint = certificate(tmp_path, hosts)
    if os.name == "posix":
        assert path.stat().st_mode & 0o077 == 0
    cert = x509.load_pem_x509_certificate(path.read_bytes())
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    for ip in ["127.0.0.1", "::1", "192.168.1.3", "100.64.0.2", "fe80::1"]:
        assert x509.IPAddress(ip_address(ip)) in names
    assert x509.DNSName("localhost") in names
    assert x509.DNSName("movie.local") in names
    assert certificate(tmp_path, hosts[::-1]) == (path, fingerprint)
    assert certificate(tmp_path, hosts + ["10.0.0.5"])[1] != fingerprint
    assert list(addresses([("lan", "::1")], 8000, True)) == ["lan: https://[::1]:8000"]


def test_renew_before_expiry(tmp_path, monkeypatch):
    _, original = certificate(tmp_path, [])

    class Later(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return datetime.now(tz) + timedelta(days=360)

    monkeypatch.setattr("lansync.tls.datetime", Later)
    _, renewed = certificate(tmp_path, [])
    assert renewed != original
    assert certificate(tmp_path, [])[1] == renewed


@pytest.mark.parametrize("secure", [True, False])
def test_cli_transport(tmp_path, monkeypatch, capsys, secure):
    args = ["--host", "127.0.0.1", "--dir", str(tmp_path)]
    if not secure:
        args += ["--https", "false"]
    options = cli.options(args)
    options.port = 0  # Let the OS allocate an isolated loopback port.
    monkeypatch.setattr(cli, "options", lambda: options)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr("lansync.hardware.detect", lambda *_: Hardware())
    run = uvicorn.Server.run

    def check(server, sockets):
        host, port = sockets[0].getsockname()
        origin = f"{'https' if secure else 'http'}://{host}:{port}"
        pem = tmp_path / ".lansync" / "server.pem"
        assert pem.exists() == secure
        context = ssl.create_default_context(cafile=str(pem)) if secure else None
        client = (
            HTTPSConnection(host, port, timeout=5, context=context)
            if secure
            else HTTPConnection(host, port, timeout=5)
        )
        thread = threading.Thread(target=run, args=(server, sockets), daemon=True)
        thread.start()
        try:
            client.request("GET", "/api/library")
            assert json.loads(client.getresponse().read()) == []
            with connect(
                origin.replace("http", "ws") + "/ws",
                origin=origin,
                ssl=context,
                open_timeout=5,
            ) as ws:
                assert json.loads(ws.recv(timeout=5))["viewers"] == 1
        finally:
            client.close()
            server.should_exit = True
            thread.join(6)
            assert not thread.is_alive()

    monkeypatch.setattr(uvicorn.Server, "run", check)
    cli.main()
    output = capsys.readouterr().out
    assert ("SHA-256 fingerprint:" in output) == secure
    assert ("https://" if secure else "http://") + "127.0.0.1:" in output
