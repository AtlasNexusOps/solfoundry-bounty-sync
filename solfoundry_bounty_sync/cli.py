from __future__ import annotations

import argparse
import asyncio
import json
import logging

import uvicorn

from .app import app
from .config import load_settings
from .service import sync_once

logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync GitHub bounty issues into SolFoundry")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync", help="Run one polling sync")
    sub.add_parser("stats", help="Show sync database statistics")
    serve = sub.add_parser("serve", help="Run FastAPI webhook/API server")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    if args.cmd == "sync":
        settings = load_settings()
        counters = asyncio.run(sync_once(settings))
        print(json.dumps(counters, indent=2))
    elif args.cmd == "stats":
        from .state import SyncState

        settings = load_settings()
        state = SyncState(settings.database_url)
        print(json.dumps(state.stats(), indent=2))
    elif args.cmd == "serve":
        uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
