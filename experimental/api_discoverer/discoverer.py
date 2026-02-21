from __future__ import annotations

import logging
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from .data_dimension_discoverer import discover_data_dimensions
from .endpoint_discoverer import discover_endpoints, discover_security, extract_tags
from .models import ApiDimensions, LiveApiDimensions
from .schema_analyzer import analyze_schemas
from .spec_fetcher import detect_spec_version, fetch_spec, discover_and_fetch

logger = logging.getLogger(__name__)


def discover_api(source: str, auto_discover: bool = False) -> ApiDimensions:
    if auto_discover:
        spec = discover_and_fetch(source)
    else:
        spec = fetch_spec(source)

    spec_version = detect_spec_version(spec)
    logger.info(f"Analyzing spec version: {spec_version}")

    info = spec.get("info", {})
    title = info.get("title", "Unknown API")
    version = info.get("version", "unknown")
    base_url = _extract_base_url(spec)

    schemas = analyze_schemas(spec)
    endpoints = discover_endpoints(spec)
    security = discover_security(spec)
    tags = extract_tags(spec)

    return ApiDimensions(
        title=title,
        version=version,
        base_url=base_url,
        schemas=schemas,
        endpoints=endpoints,
        security=security,
        tags=tags,
    )


def discover_live(
    source: str,
    auto_discover: bool = False,
    sample_size: int = 10,
    timeout: int = 30,
) -> LiveApiDimensions:
    if auto_discover:
        spec = discover_and_fetch(source)
    else:
        spec = fetch_spec(source)

    spec_version = detect_spec_version(spec)
    logger.info(f"Analyzing spec version: {spec_version}")

    base_url = _extract_base_url(spec) or ""
    if base_url and not base_url.startswith("http"):
        spec_parsed = urlparse(source)
        base_url = f"{spec_parsed.scheme}://{spec_parsed.netloc}{base_url}"

    endpoints = discover_endpoints(spec)

    return discover_data_dimensions(
        spec=spec,
        endpoints=endpoints,
        base_url=base_url,
        sample_size=sample_size,
        timeout=timeout,
    )


def _extract_base_url(spec: Dict[str, Any]) -> Optional[str]:
    if "servers" in spec:
        servers = spec["servers"]
        if servers and isinstance(servers[0], dict):
            return servers[0].get("url")

    if "host" in spec:
        scheme = "https"
        schemes = spec.get("schemes", [])
        if schemes:
            scheme = schemes[0]
        base_path = spec.get("basePath", "")
        return f"{scheme}://{spec['host']}{base_path}"

    return None
