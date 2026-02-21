#!/usr/bin/env python3

import argparse
import logging
import sys
from pathlib import Path
from typing import Optional

from .discoverer import discover_api, discover_live
from .reporter import generate_report, generate_json_report, generate_live_report, generate_live_json_report


def main() -> int:
    args = _parse_args()
    _configure_logging(args.verbose)

    try:
        if args.live:
            dimensions = discover_live(
                args.source,
                auto_discover=args.discover,
                sample_size=args.sample_size,
            )
            if args.format == "json":
                output = generate_live_json_report(dimensions)
            else:
                output = generate_live_report(dimensions)
        else:
            dimensions = discover_api(args.source, auto_discover=args.discover)
            if args.format == "json":
                output = generate_json_report(dimensions)
            else:
                output = generate_report(dimensions)
    except Exception as e:
        logging.error(f"Discovery failed: {e}")
        return 1

    if args.output:
        output_path = Path(args.output)
        output_path.write_text(output, encoding="utf-8")
        print(f"Report written to {output_path}")
    else:
        print(output)

    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="api_discoverer")
    parser.add_argument("source", help="URL or file path to OpenAPI/Swagger spec")
    parser.add_argument(
        "-d",
        "--discover",
        action="store_true",
        help="Auto-discover spec by probing common paths",
    )
    parser.add_argument(
        "-l",
        "--live",
        action="store_true",
        help="Call API endpoints to discover actual data dimensions and values",
    )
    parser.add_argument(
        "-s",
        "--sample-size",
        type=int,
        default=10,
        help="Number of sample values to fetch per dimension (default: 10)",
    )
    parser.add_argument(
        "-f",
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Output file path (default: stdout)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Increase verbosity (-v for INFO, -vv for DEBUG)",
    )
    return parser.parse_args()


def _configure_logging(verbosity: int) -> None:
    if verbosity >= 2:
        level = logging.DEBUG
    elif verbosity >= 1:
        level = logging.INFO
    else:
        level = logging.WARNING

    logging.basicConfig(
        level=level,
        format="%(levelname)s %(name)s: %(message)s",
    )


if __name__ == "__main__":
    sys.exit(main())
