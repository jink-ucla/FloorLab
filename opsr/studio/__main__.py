"""Serve the FloorLab studio.

``python -m opsr.studio [--port 8765] [--host 127.0.0.1] [--open]``
"""

from __future__ import annotations

import argparse
import webbrowser

from .server import serve


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FloorLab studio")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--open", action="store_true",
                        help="Open the app in the default browser.")
    args = parser.parse_args(argv)
    url = f"http://{args.host}:{args.port}/#compare"
    if args.open:
        webbrowser.open(url)
    print(f"FloorLab studio on {url}")
    serve(args.host, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
