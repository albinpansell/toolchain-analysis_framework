from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urljoin, urlparse

import requests
import yaml

logger = logging.getLogger(__name__)

COMMON_SPEC_PATHS = [
    "/swagger.json",
    "/swagger.yaml",
    "/openapi.json",
    "/openapi.yaml",
    "/v2/api-docs",
    "/v3/api-docs",
    "/api/swagger.json",
    "/api/openapi.json",
    "/api-docs",
    "/docs/swagger.json",
]


class SpecFetchError(Exception):
    pass


def fetch_spec(source: str, timeout: int = 30) -> Dict[str, Any]:
    source_path = Path(source)
    if source_path.exists():
        return _load_from_file(source_path)
    return _fetch_from_url(source, timeout)


def discover_and_fetch(base_url: str, timeout: int = 30) -> Dict[str, Any]:
    parsed = urlparse(base_url)
    if not parsed.scheme:
        base_url = f"https://{base_url}"

    for spec_path in COMMON_SPEC_PATHS:
        url = urljoin(base_url.rstrip("/") + "/", spec_path.lstrip("/"))
        logger.debug(f"Probing {url}")
        try:
            spec = _fetch_from_url(url, timeout)
            if _is_valid_spec(spec):
                logger.info(f"Found spec at {url}")
                return spec
        except SpecFetchError:
            continue

    raise SpecFetchError(f"No OpenAPI/Swagger spec found at {base_url}")


def _fetch_from_url(url: str, timeout: int) -> Dict[str, Any]:
    try:
        response = requests.get(url, timeout=timeout, headers={"Accept": "application/json, application/yaml, */*"})
        response.raise_for_status()
    except requests.RequestException as e:
        raise SpecFetchError(f"Failed to fetch spec from {url}: {e}") from e

    return _parse_content(response.text, url)


def _load_from_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise SpecFetchError(f"File not found: {path}")

    content = path.read_text(encoding="utf-8")
    return _parse_content(content, str(path))


def _parse_content(content: str, source: str) -> Dict[str, Any]:
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass

    try:
        result = yaml.safe_load(content)
        if isinstance(result, dict):
            return result
    except yaml.YAMLError:
        pass

    raise SpecFetchError(f"Unable to parse content from {source} as JSON or YAML")


def _is_valid_spec(spec: Dict[str, Any]) -> bool:
    if "swagger" in spec and spec["swagger"].startswith("2."):
        return True
    if "openapi" in spec and spec["openapi"].startswith("3."):
        return True
    return False


def detect_spec_version(spec: Dict[str, Any]) -> Optional[str]:
    if "swagger" in spec:
        return f"swagger-{spec['swagger']}"
    if "openapi" in spec:
        return f"openapi-{spec['openapi']}"
    return None
