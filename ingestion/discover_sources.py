#!/usr/bin/env python3

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from analysis_framework.experimental.api_discoverer2.discover import EndpointResult, discover_endpoints

CATALOG_PATH = Path(__file__).resolve().parent.parent / "data" / "data_sources" / "swedish_data_sources.csv"


def load_free_swagger_sources(catalog_path: Path = CATALOG_PATH) -> list[dict]:
    sources = []
    with catalog_path.open(encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            pricing = row.get("pricing", "").strip()
            swagger_url = row.get("swagger_url", "").strip()
            authentication = row.get("authentication", "").strip()
            if pricing.startswith("Free") and swagger_url and "None" in authentication:
                sources.append(row)
    return sources


def discover_all_sources(catalog_path: Path = CATALOG_PATH) -> dict[str, list[EndpointResult]]:
    sources = load_free_swagger_sources(catalog_path)
    results: dict[str, list[EndpointResult]] = {}

    for source in sources:
        name = source["name"]
        swagger_url = source["swagger_url"].strip()
        print(f"\n{'#' * 80}")
        print(f"Source: {name}")
        print(f"Swagger: {swagger_url}")
        print("#" * 80)

        try:
            endpoint_results = discover_endpoints(swagger_url)
            results[name] = endpoint_results
            print(f"Found {len(endpoint_results)} endpoints")
            for ep in endpoint_results:
                status = f"[{ep.status_code}]" if ep.status_code else "[ERR]"
                array_info = f"{ep.array_field} ({ep.array_count} elements)" if ep.array_field else "no array"
                error_info = f" - {ep.error}" if ep.error else ""
                print(f"  {status} {ep.url} -> {array_info}{error_info}")
        except Exception as e:
            print(f"Failed: {e}")
            results[name] = []

    return results


def main() -> int:
    results = discover_all_sources()
    print(f"\n\n{'=' * 80}")
    print("SUMMARY")
    print("=" * 80)
    total_endpoints = 0
    for name, endpoints in results.items():
        count = len(endpoints)
        total_endpoints += count
        array_endpoints = sum(1 for ep in endpoints if ep.array_field)
        print(f"  {name}: {count} endpoints ({array_endpoints} with arrays)")
    print(f"\nTotal: {len(results)} sources, {total_endpoints} endpoints")
    return 0


if __name__ == "__main__":
    sys.exit(main())
