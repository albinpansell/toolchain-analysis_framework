from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .models import (
    EndpointDimension,
    HttpMethod,
    ParameterDimension,
    ParameterLocation,
    ResponseDimension,
    SecurityDimension,
    FieldType,
)
from .schema_analyzer import _resolve_ref_name, _determine_field_type

logger = logging.getLogger(__name__)

LOCATION_MAP = {
    "path": ParameterLocation.PATH,
    "query": ParameterLocation.QUERY,
    "header": ParameterLocation.HEADER,
    "cookie": ParameterLocation.COOKIE,
    "body": ParameterLocation.BODY,
}

METHOD_MAP = {
    "get": HttpMethod.GET,
    "post": HttpMethod.POST,
    "put": HttpMethod.PUT,
    "patch": HttpMethod.PATCH,
    "delete": HttpMethod.DELETE,
    "head": HttpMethod.HEAD,
    "options": HttpMethod.OPTIONS,
}


def discover_endpoints(spec: Dict[str, Any]) -> List[EndpointDimension]:
    paths = spec.get("paths", {})
    endpoints: List[EndpointDimension] = []

    for path, path_item in paths.items():
        path_level_params = path_item.get("parameters", [])

        for method_str, operation in path_item.items():
            if method_str in ("parameters", "summary", "description", "$ref", "servers"):
                continue
            if method_str.lower() not in METHOD_MAP:
                continue
            if not isinstance(operation, dict):
                continue

            endpoint = _analyze_operation(path, method_str, operation, path_level_params, spec)
            endpoints.append(endpoint)

    return endpoints


def discover_security(spec: Dict[str, Any]) -> List[SecurityDimension]:
    security_defs = _extract_security_definitions(spec)
    dimensions: List[SecurityDimension] = []

    for name, definition in security_defs.items():
        dimension = _analyze_security_scheme(name, definition)
        dimensions.append(dimension)

    return dimensions


def extract_tags(spec: Dict[str, Any]) -> List[str]:
    tags = spec.get("tags", [])
    return [t["name"] for t in tags if isinstance(t, dict) and "name" in t]


def _analyze_operation(
    path: str,
    method_str: str,
    operation: Dict[str, Any],
    path_level_params: List[Dict[str, Any]],
    spec: Dict[str, Any],
) -> EndpointDimension:
    method = METHOD_MAP[method_str.lower()]

    all_params = list(path_level_params)
    all_params.extend(operation.get("parameters", []))

    parameters = [_analyze_parameter(p, spec) for p in all_params]

    request_body_schema = None
    request_content_types: List[str] = []
    request_body = operation.get("requestBody", {})
    if request_body:
        request_body_schema, request_content_types = _extract_request_body(request_body)

    responses = _analyze_responses(operation.get("responses", {}))

    security_schemes = _extract_operation_security(operation)

    return EndpointDimension(
        path=path,
        method=method,
        operation_id=operation.get("operationId"),
        tags=operation.get("tags", []),
        parameters=parameters,
        request_body_schema=request_body_schema,
        request_content_types=request_content_types,
        responses=responses,
        security_schemes=security_schemes,
        is_deprecated=operation.get("deprecated", False),
    )


def _analyze_parameter(param: Dict[str, Any], spec: Dict[str, Any]) -> ParameterDimension:
    if "$ref" in param:
        param = _resolve_parameter_ref(param["$ref"], spec)

    location_str = param.get("in", "query")
    location = LOCATION_MAP.get(location_str, ParameterLocation.QUERY)

    schema = param.get("schema", param)
    raw_type = schema.get("type", "string")
    fmt = schema.get("format")
    field_type = _determine_field_type(raw_type, fmt)

    return ParameterDimension(
        name=param.get("name", "unknown"),
        location=location,
        field_type=field_type,
        is_required=param.get("required", False),
        enum_values=schema.get("enum"),
        default_value=schema.get("default"),
        description=param.get("description"),
    )


def _analyze_responses(responses: Dict[str, Any]) -> List[ResponseDimension]:
    dimensions: List[ResponseDimension] = []

    for status_code, response_def in responses.items():
        if not isinstance(response_def, dict):
            continue

        content_types: List[str] = []
        schema_ref: Optional[str] = None

        content = response_def.get("content", {})
        if content:
            content_types = list(content.keys())
            for ct_def in content.values():
                if isinstance(ct_def, dict) and "schema" in ct_def:
                    schema = ct_def["schema"]
                    if "$ref" in schema:
                        schema_ref = _resolve_ref_name(schema["$ref"])
                    elif "items" in schema and "$ref" in schema.get("items", {}):
                        schema_ref = _resolve_ref_name(schema["items"]["$ref"])
                    break

        if not content and "schema" in response_def:
            schema = response_def["schema"]
            if "$ref" in schema:
                schema_ref = _resolve_ref_name(schema["$ref"])

        headers: List[ParameterDimension] = []
        for header_name, header_def in response_def.get("headers", {}).items():
            if isinstance(header_def, dict):
                headers.append(
                    ParameterDimension(
                        name=header_name,
                        location=ParameterLocation.HEADER,
                        field_type=_determine_field_type(header_def.get("type", "string")),
                        description=header_def.get("description"),
                    )
                )

        dimensions.append(
            ResponseDimension(
                status_code=str(status_code),
                content_types=content_types,
                schema_ref=schema_ref,
                headers=headers,
            )
        )

    return dimensions


def _extract_request_body(request_body: Dict[str, Any]) -> tuple:
    content = request_body.get("content", {})
    content_types = list(content.keys())
    schema_ref: Optional[str] = None

    for ct_def in content.values():
        if isinstance(ct_def, dict) and "schema" in ct_def:
            schema = ct_def["schema"]
            if "$ref" in schema:
                schema_ref = _resolve_ref_name(schema["$ref"])
            break

    return schema_ref, content_types


def _extract_operation_security(operation: Dict[str, Any]) -> List[str]:
    security = operation.get("security", [])
    schemes: List[str] = []
    for sec_item in security:
        if isinstance(sec_item, dict):
            schemes.extend(sec_item.keys())
    return schemes


def _extract_security_definitions(spec: Dict[str, Any]) -> Dict[str, Any]:
    if "securityDefinitions" in spec:
        return spec["securityDefinitions"]
    if "components" in spec and "securitySchemes" in spec["components"]:
        return spec["components"]["securitySchemes"]
    return {}


def _analyze_security_scheme(name: str, definition: Dict[str, Any]) -> SecurityDimension:
    scheme_type = definition.get("type", "unknown")
    flows: List[str] = []
    scopes: List[str] = []

    if "flows" in definition:
        flows = list(definition["flows"].keys())
        for flow_def in definition["flows"].values():
            if isinstance(flow_def, dict) and "scopes" in flow_def:
                scopes.extend(flow_def["scopes"].keys())

    if "scopes" in definition:
        scopes = list(definition["scopes"].keys())

    return SecurityDimension(
        name=name,
        scheme_type=scheme_type,
        flows=flows,
        scopes=scopes,
    )


def _resolve_parameter_ref(ref: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    parts = ref.lstrip("#/").split("/")
    current = spec
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return {"name": "unknown", "in": "query", "type": "string"}
    if isinstance(current, dict):
        return current
    return {"name": "unknown", "in": "query", "type": "string"}
