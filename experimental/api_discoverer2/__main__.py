#!/usr/bin/env python3

import argparse
import json
import sys

import requests


def fetch_swagger_spec(swagger_url: str) -> dict:
    response = requests.get(swagger_url, timeout=30)
    response.raise_for_status()
    return response.json()


def find_list_returning_get_endpoints(spec: dict, swagger_url: str) -> list[tuple[str, dict]]:
    base_url = _resolve_base_url(spec, swagger_url)
    paths = spec.get("paths", {})
    endpoints = []

    for path, path_item in paths.items():
        get_op = path_item.get("get")
        if not get_op:
            continue

        all_params = path_item.get("parameters", []) + get_op.get("parameters", [])
        has_required = any(p.get("required", False) for p in all_params)
        if has_required:
            continue

        if not _returns_list(get_op, spec):
            continue

        full_url = base_url.rstrip("/") + path
        endpoints.append((full_url, get_op))

    return endpoints


def _returns_list(operation: dict, spec: dict) -> bool:
    response_200 = operation.get("responses", {}).get("200", {})
    schema = _extract_response_schema(response_200)
    if not schema:
        return False
    return _schema_is_list(schema, spec)


def _extract_response_schema(response: dict) -> dict | None:
    if "schema" in response:
        return response["schema"]
    content = response.get("content", {})
    for media_type in ("application/json", "text/json", "text/plain"):
        if media_type in content:
            return content[media_type].get("schema")
    return None


def _schema_is_list(schema: dict, spec: dict) -> bool:
    if schema.get("type") == "array":
        return True

    ref = schema.get("$ref")
    if ref:
        resolved = _resolve_ref(ref, spec)
        if not resolved:
            return False
        if resolved.get("type") == "array":
            return True
        for prop in resolved.get("properties", {}).values():
            if prop.get("type") == "array" and prop.get("items", {}).get("$ref"):
                return True
    return False


def _resolve_ref(ref: str, spec: dict) -> dict | None:
    parts = ref.lstrip("#/").split("/")
    node = spec
    for part in parts:
        node = node.get(part, {})
    return node if node else None


def _resolve_base_url(spec: dict, swagger_url: str) -> str:
    if "servers" in spec:
        server_url = spec["servers"][0].get("url", "")
        if server_url.startswith("http"):
            return server_url
        from urllib.parse import urljoin

        return urljoin(swagger_url, server_url)

    scheme = "https"
    if "schemes" in spec:
        scheme = spec["schemes"][0]
    host = spec.get("host", "")
    base_path = spec.get("basePath", "")

    if host:
        return f"{scheme}://{host}{base_path}"

    from urllib.parse import urlparse

    parsed = urlparse(swagger_url)
    return f"{parsed.scheme}://{parsed.netloc}{base_path}"


def _find_first_array(data: object) -> tuple[str | None, list | None]:
    if isinstance(data, list):
        return None, data
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return key, value
    return None, None


def call_endpoint(url: str) -> None:
    print(f"\n{'=' * 80}")
    print(f"GET {url}")
    print("=" * 80)

    try:
        response = requests.get(url, timeout=30)
        print(f"Status: {response.status_code}")

        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError):
            print(response.text[:2000])
            return

        array_key, array_data = _find_first_array(data)
        if array_data is not None:
            label = f'"{array_key}"' if array_key else "root"
            print(f"Array field: {label} ({len(array_data)} elements)")
            print(json.dumps(array_data, indent=2, ensure_ascii=False))
        else:
            print("No array found in response")
            print(json.dumps(data, indent=2, ensure_ascii=False))

    except requests.RequestException as e:
        print(f"Error: {e}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="api_discoverer2")
    parser.add_argument("swagger_url", help="URL to swagger.json")
    args = parser.parse_args()

    try:
        spec = fetch_swagger_spec(args.swagger_url)
    except requests.RequestException as e:
        print(f"Failed to fetch swagger spec: {e}", file=sys.stderr)
        return 1

    endpoints = find_list_returning_get_endpoints(spec, args.swagger_url)
    print(f"Found {len(endpoints)} list-returning GET endpoints with no mandatory parameters\n")

    for url, _ in endpoints:
        call_endpoint(url)

    return 0


if __name__ == "__main__":
    sys.exit(main())
