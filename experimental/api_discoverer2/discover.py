#!/usr/bin/env python3

import json
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import requests


@dataclass
class EndpointResult:
    url: str
    status_code: int
    array_field: str | None
    array_count: int
    error: str | None = None


def discover_endpoints(swagger_url: str, timeout: int = 30) -> list[EndpointResult]:
    spec = _fetch_swagger_spec(swagger_url, timeout)
    endpoints = _find_list_returning_get_endpoints(spec, swagger_url)
    results = []
    for url, _ in endpoints:
        results.append(_probe_endpoint(url, timeout))
    return results


def _fetch_swagger_spec(swagger_url: str, timeout: int) -> dict:
    response = requests.get(swagger_url, timeout=timeout)
    response.raise_for_status()
    return response.json()


def _find_list_returning_get_endpoints(spec: dict, swagger_url: str) -> list[tuple[str, dict]]:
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
        return urljoin(swagger_url, server_url)

    scheme = "https"
    if "schemes" in spec:
        scheme = spec["schemes"][0]
    host = spec.get("host", "")
    base_path = spec.get("basePath", "")

    if host:
        return f"{scheme}://{host}{base_path}"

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


def _probe_endpoint(url: str, timeout: int) -> EndpointResult:
    try:
        response = requests.get(url, timeout=timeout)
        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError):
            return EndpointResult(url=url, status_code=response.status_code, array_field=None, array_count=0)

        array_key, array_data = _find_first_array(data)
        if array_data is not None:
            return EndpointResult(
                url=url,
                status_code=response.status_code,
                array_field=array_key or "root",
                array_count=len(array_data),
            )
        return EndpointResult(url=url, status_code=response.status_code, array_field=None, array_count=0)

    except requests.RequestException as e:
        return EndpointResult(url=url, status_code=0, array_field=None, array_count=0, error=str(e))
