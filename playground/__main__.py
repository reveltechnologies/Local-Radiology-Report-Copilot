"""Command line: python -m playground [--lang en] [--port 8765] [--no-browser] [--rules-only] [--no-usage]"""

from __future__ import annotations

import argparse
import webbrowser
from pathlib import Path

from playground.server import make_server
from playground.service import USAGE_FILE, Playground


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m playground", description="Try the copilot in a local web page.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--lang", choices=("tr", "en"), default="tr", help="language of the page (reports stay Turkish)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page automatically")
    parser.add_argument("--rules-only", action="store_true", help="no AI: test Layer 1 rules and the sentence list")
    parser.add_argument("--usage-file", type=Path, default=USAGE_FILE,
                        help="where to keep usage counts, numbers only (default: data/usage.json)")
    parser.add_argument("--no-usage", action="store_true", help="do not keep usage counts")
    args = parser.parse_args()

    usage_file = None if args.no_usage else args.usage_file
    service = Playground(rules_only=args.rules_only, usage_file=usage_file)
    try:
        server = make_server(service, args.port)
    except OSError:
        service.close()
        parser.exit(1, f"Port {args.port} is in use. Try: python -m playground --port {args.port + 1}\n")

    if service.setup()["semantic"]["installed"]:
        service.preload_semantic()  # the first Layer 2 check then takes seconds, not half a minute
    url = f"http://127.0.0.1:{server.server_address[1]}/" + ("#en" if args.lang == "en" else "")
    print(f"Playground: {url}  (this computer only; Ctrl+C to stop)", flush=True)
    if usage_file is not None:
        print(f"Usage counts, numbers only: {usage_file}  (see them: python -m eval.usage)", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        service.close()


if __name__ == "__main__":
    main()
