import socket

import psutil


def endpoints(host):
    if host not in ("0.0.0.0", "::"):
        yield host, host
        return
    family = socket.AF_INET6 if host == "::" else socket.AF_INET
    for name, entries in psutil.net_if_addrs().items():
        for entry in entries:
            if entry.family == family:
                yield name, entry.address


def addresses(interfaces, port, https):
    scheme = "https" if https else "http"
    for name, host in interfaces:
        authority = f"[{host}]" if ":" in host else host
        yield f"{name}: {scheme}://{authority}:{port}"
