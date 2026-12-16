#!/usr/bin/python3 -IB
"""Fail closed if APT's version 2 pre-install protocol differs from the simulation."""

import json
from pathlib import Path
import sys


def verify(stream, expected):
    if stream.readline().strip() != "VERSION 2":
        raise ValueError("Protokol APT tidak sesuai")
    for line in stream:
        if not line.strip():
            break
    seen = set()
    for line in stream:
        name, old, op, new, action = line.strip().split(maxsplit=4)
        if (
            action == "**REMOVE**"
            or op != ("=" if old == new else "<")
            or expected.get(name) != [old, new]
        ):
            raise ValueError("Rencana APT berubah sebelum dpkg: " + name)
        if action == "**CONFIGURE**" or action.startswith("/"):
            seen.add(name)
        else:
            raise ValueError("Tindakan APT tidak dikenali")
    if seen != expected.keys():
        raise ValueError("Daftar paket APT berubah sebelum dpkg")


if __name__ == "__main__":
    try:
        verify(sys.stdin, json.loads(Path(__file__).with_name("expected").read_text()))
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
