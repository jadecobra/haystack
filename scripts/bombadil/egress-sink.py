#!/usr/bin/env python3
"""Minimal local proxy sink that logs and rejects outbound HTTP/CONNECT attempts."""

from __future__ import annotations

import socketserver
import sys


class SinkHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        line = self.rfile.readline(4096).decode("utf-8", errors="replace").strip()
        if line:
            print(f"BLOCKED outbound request: {line}", flush=True)
        self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")


class ReusableTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True


def main() -> None:
    if len(sys.argv) != 2:
        print("usage: egress-sink.py PORT", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    with ReusableTCPServer(("127.0.0.1", port), SinkHandler) as srv:
        srv.serve_forever()


if __name__ == "__main__":
    main()
