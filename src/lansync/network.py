import socket

import psutil


def addresses(host, port):
    if host not in ("0.0.0.0", "::"):
        yield f"{host}: http://{'[' + host + ']' if ':' in host else host}:{port}"
        return
    family = socket.AF_INET6 if host == "::" else socket.AF_INET
    for name, entries in psutil.net_if_addrs().items():
        for entry in entries:
            if entry.family == family:
                ip = entry.address
                yield f"{name}: http://{'[' + ip + ']' if ':' in ip else ip}:{port}"
