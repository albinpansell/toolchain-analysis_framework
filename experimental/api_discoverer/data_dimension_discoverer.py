from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin

import requests

from .models import (
    DataDimension,
    DataDimensionValue,
    DataEndpoint,
    EndpointDimension,
    HttpMethod,
    LiveApiDimensions,
    ParameterLocation,
)

logger = logging.getLogger(__name__)

PATH_PARAM_RE = re.compile(r"\{(\w+)\}")


def discover_data_dimensions(
    spec: Dict[str, Any],
    endpoints: List[EndpointDimension],
    base_url: str,
    sample_size: int = 10,
    timeout: int = 30,
) -> LiveApiDimensions:
    info = spec.get("info", {})
    title = info.get("title", "Unknown API")
    version = info.get("version", "unknown")

    listing_endpoints, data_endpoints_raw = _classify_endpoints(endpoints)

    dimensions: List[DataDimension] = []
    for ep in listing_endpoints:
        dimension = _probe_listing_endpoint(ep, base_url, data_endpoints_raw, sample_size, timeout)
        if dimension:
            dimensions.append(dimension)

    data_endpoints = _build_data_endpoints(data_endpoints_raw, dimensions)

    return LiveApiDimensions(
        title=title,
        version=version,
        base_url=base_url,
        data_dimensions=dimensions,
        data_endpoints=data_endpoints,
    )


def _classify_endpoints(
    endpoints: List[EndpointDimension],
) -> Tuple[List[EndpointDimension], List[EndpointDimension]]:
    listing: List[EndpointDimension] = []
    data: List[EndpointDimension] = []

    for ep in endpoints:
        if ep.method != HttpMethod.GET:
            continue

        path_params = [p for p in ep.parameters if p.location == ParameterLocation.PATH]
        has_data_tag = any(t.lower() in ("data", "ou_data", "oudata") for t in ep.tags)

        if has_data_tag:
            data.append(ep)
        elif not path_params and _looks_like_listing_endpoint(ep):
            listing.append(ep)
        elif len(path_params) == 1 and _is_id_lookup(ep.path):
            pass
        else:
            data.append(ep)

    return listing, data


SINGLETON_INDICATORS = {"config", "configuration", "status", "health", "info", "version", "settings"}


def _looks_like_listing_endpoint(ep: EndpointDimension) -> bool:
    name = _infer_dimension_name(ep.path)
    if name and name.lower() in SINGLETON_INDICATORS:
        return False
    return True


def _is_id_lookup(path: str) -> bool:
    segments = [s for s in path.split("/") if s]
    if len(segments) < 2:
        return False
    return segments[-1].startswith("{") and segments[-1].endswith("}")


def _probe_listing_endpoint(
    ep: EndpointDimension,
    base_url: str,
    data_endpoints: List[EndpointDimension],
    sample_size: int,
    timeout: int,
) -> Optional[DataDimension]:
    dimension_name = _infer_dimension_name(ep.path)
    if not dimension_name:
        return None

    url = _build_url(base_url, ep.path)
    params: Dict[str, Any] = {}

    per_page_param = next(
        (p for p in ep.parameters if p.name in ("per_page", "limit", "pageSize", "page_size")),
        None,
    )
    if per_page_param:
        params[per_page_param.name] = sample_size

    logger.info(f"Probing dimension '{dimension_name}' at {url}")

    try:
        response = requests.get(url, params=params, timeout=timeout)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"Failed to probe {url}: {e}")
        return None

    values, total_count = _extract_dimension_values(data, sample_size)
    if not values:
        return None

    feeds_into = _find_consuming_endpoints(dimension_name, data_endpoints)
    param_name = _infer_parameter_name(dimension_name, data_endpoints)

    return DataDimension(
        name=dimension_name,
        source_endpoint=ep.path,
        total_count=total_count,
        sample_values=values,
        feeds_into=feeds_into,
        parameter_name=param_name,
    )


def _extract_dimension_values(
    data: Any,
    sample_size: int,
) -> Tuple[List[DataDimensionValue], Optional[int]]:
    total_count: Optional[int] = None
    items: List[Dict[str, Any]] = []

    if isinstance(data, list):
        items = data[:sample_size]
    elif isinstance(data, dict):
        total_count = _extract_total_count(data)

        for key in (
            "values",
            "items",
            "data",
            "results",
            "records",
            "tables",
            "entries",
            "elements",
            "rows",
            "objects",
            "content",
        ):
            if key in data and isinstance(data[key], list):
                items = data[key][:sample_size]
                if total_count is None and f"total{key.title()}" in data:
                    total_count = data[f"total{key.title()}"]
                break

        if not items:
            for val in data.values():
                if isinstance(val, list) and val and isinstance(val[0], dict):
                    items = val[:sample_size]
                    break

    values: List[DataDimensionValue] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id", item.get("_id", item.get("code", ""))))
        item_title = item.get("title", item.get("name", item.get("label")))
        if item_id:
            values.append(
                DataDimensionValue(
                    id=item_id,
                    title=str(item_title) if item_title else None,
                    raw=item,
                )
            )

    return values, total_count


def _extract_total_count(data: Dict[str, Any]) -> Optional[int]:
    for key in ("count", "total", "total_count", "totalElements", "totalRecords", "totalItems"):
        if key in data and isinstance(data[key], int):
            return data[key]

    page_info = data.get("page", data.get("pageInfo", data.get("paging")))
    if isinstance(page_info, dict):
        for key in ("totalElements", "total", "totalRecords", "totalItems"):
            if key in page_info and isinstance(page_info[key], int):
                return page_info[key]

    return None


def _infer_dimension_name(path: str) -> Optional[str]:
    segments = [s for s in path.strip("/").split("/") if s and not s.startswith("{")]
    if not segments:
        return None
    return segments[-1]


def _infer_parameter_name(dimension_name: str, data_endpoints: List[EndpointDimension]) -> Optional[str]:
    singular = _singularize(dimension_name)
    for ep in data_endpoints:
        for p in ep.parameters:
            if p.location == ParameterLocation.PATH:
                param_base = p.name.replace("_id", "").replace("Id", "")
                if param_base.lower() == singular.lower() or param_base.lower() == dimension_name.lower():
                    return p.name
    return f"{singular}_id"


def _find_consuming_endpoints(
    dimension_name: str,
    data_endpoints: List[EndpointDimension],
) -> List[str]:
    singular = _singularize(dimension_name)
    consuming: List[str] = []

    for ep in data_endpoints:
        for p in ep.parameters:
            if p.location == ParameterLocation.PATH:
                param_base = p.name.replace("_id", "").replace("Id", "")
                if param_base.lower() == singular.lower() or param_base.lower() == dimension_name.lower():
                    consuming.append(ep.path)
                    break

        if ep.path not in consuming and f"/{singular}/" in ep.path.lower():
            consuming.append(ep.path)

    return consuming


def _build_data_endpoints(
    raw_endpoints: List[EndpointDimension],
    dimensions: List[DataDimension],
) -> List[DataEndpoint]:
    dimension_params: Dict[str, str] = {}
    for dim in dimensions:
        if dim.parameter_name:
            dimension_params[dim.parameter_name] = dim.name

    result: List[DataEndpoint] = []
    for ep in raw_endpoints:
        required_dims: List[str] = []
        optional_dims: List[str] = []

        for p in ep.parameters:
            dim_name = dimension_params.get(p.name)
            if dim_name:
                if p.is_required or p.location == ParameterLocation.PATH:
                    required_dims.append(dim_name)
                else:
                    optional_dims.append(dim_name)
            elif p.location == ParameterLocation.PATH:
                required_dims.append(p.name)
            elif p.name not in ("page", "per_page", "limit", "offset", "from_date"):
                optional_dims.append(p.name)

        response_schema = None
        if ep.responses:
            for r in ep.responses:
                if r.status_code.startswith("2") and r.schema_ref:
                    response_schema = r.schema_ref
                    break

        result.append(
            DataEndpoint(
                path=ep.path,
                operation_id=ep.operation_id,
                required_dimensions=required_dims,
                optional_dimensions=optional_dims,
                response_schema=response_schema,
            )
        )

    return result


def _build_url(base_url: str, path: str) -> str:
    if base_url.endswith("/"):
        base_url = base_url[:-1]
    if not path.startswith("/"):
        path = "/" + path
    return base_url + path


def _singularize(word: str) -> str:
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("ses") or word.endswith("xes") or word.endswith("zes"):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word
