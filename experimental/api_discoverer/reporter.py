from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

from .models import (
    ApiDimensions,
    DataDimension,
    DataEndpoint,
    EndpointDimension,
    FieldDimension,
    FieldType,
    HttpMethod,
    LiveApiDimensions,
    SchemaDimension,
    SecurityDimension,
)

logger = logging.getLogger(__name__)


def generate_report(dimensions: ApiDimensions) -> str:
    sections: List[str] = []
    sections.append(_header_section(dimensions))
    sections.append(_summary_section(dimensions))
    sections.append(_schema_section(dimensions))
    sections.append(_endpoint_section(dimensions))
    sections.append(_security_section(dimensions))
    sections.append(_reference_graph_section(dimensions))
    return "\n".join(sections)


def generate_json_report(dimensions: ApiDimensions) -> str:
    report = {
        "api": {
            "title": dimensions.title,
            "version": dimensions.version,
            "base_url": dimensions.base_url,
        },
        "summary": _summary_dict(dimensions),
        "schemas": [_schema_to_dict(s) for s in dimensions.schemas],
        "endpoints": [_endpoint_to_dict(e) for e in dimensions.endpoints],
        "security": [_security_to_dict(s) for s in dimensions.security],
        "reference_graph": {k: list(v) for k, v in dimensions.schema_reference_graph.items()},
    }
    return json.dumps(report, indent=2, default=str)


def generate_live_report(dimensions: LiveApiDimensions) -> str:
    sections: List[str] = []
    sections.append(_live_header(dimensions))
    sections.append(_live_dimensions_section(dimensions))
    sections.append(_live_data_endpoints_section(dimensions))
    return "\n".join(sections)


def generate_live_json_report(dimensions: LiveApiDimensions) -> str:
    report = {
        "api": {
            "title": dimensions.title,
            "version": dimensions.version,
            "base_url": dimensions.base_url,
        },
        "dimensions": [_live_dimension_to_dict(d) for d in dimensions.data_dimensions],
        "data_endpoints": [_data_endpoint_to_dict(e) for e in dimensions.data_endpoints],
    }
    return json.dumps(report, indent=2, default=str)


def _live_header(dimensions: LiveApiDimensions) -> str:
    lines = [
        f"{'=' * 70}",
        f"DATA DIMENSIONS: {dimensions.title}",
        f"Version: {dimensions.version}",
        f"Base URL: {dimensions.base_url}",
        f"{'=' * 70}",
        "",
        f"  Discovered Dimensions:  {len(dimensions.data_dimensions)}",
        f"  Total Values:           {dimensions.total_dimension_values}",
        f"  Data Endpoints:         {len(dimensions.data_endpoints)}",
    ]
    return "\n".join(lines)


def _live_dimensions_section(dimensions: LiveApiDimensions) -> str:
    if not dimensions.data_dimensions:
        return "\n## DIMENSIONS\n  No data dimensions discovered."

    lines = ["\n## DATA DIMENSIONS"]
    for dim in dimensions.data_dimensions:
        count_str = str(dim.total_count) if dim.total_count else f"{dim.sample_size} (sampled)"
        lines.append(f"\n  ### {dim.name}")
        lines.append(f"      Source: {dim.source_endpoint}")
        lines.append(f"      Parameter: {dim.parameter_name}")
        lines.append(f"      Total Values: {count_str}")

        if dim.feeds_into:
            lines.append(f"      Used by: {', '.join(dim.feeds_into)}")

        if dim.sample_values:
            lines.append(f"      Sample Values ({min(len(dim.sample_values), 10)}):")
            for val in dim.sample_values[:10]:
                title_str = f" - {val.title}" if val.title else ""
                lines.append(f"        {val.id}{title_str}")

    return "\n".join(lines)


def _live_data_endpoints_section(dimensions: LiveApiDimensions) -> str:
    if not dimensions.data_endpoints:
        return "\n## DATA ENDPOINTS\n  No data endpoints found."

    lines = ["\n## DATA ENDPOINTS"]
    for ep in dimensions.data_endpoints:
        lines.append(f"\n  {ep.path}")
        if ep.operation_id:
            lines.append(f"      Operation: {ep.operation_id}")
        if ep.response_schema:
            lines.append(f"      Returns: {ep.response_schema}")
        if ep.required_dimensions:
            lines.append(f"      Required: {', '.join(ep.required_dimensions)}")
        if ep.optional_dimensions:
            lines.append(f"      Optional: {', '.join(ep.optional_dimensions)}")

    return "\n".join(lines)


def _live_dimension_to_dict(dim: DataDimension) -> Dict[str, Any]:
    return {
        "name": dim.name,
        "source_endpoint": dim.source_endpoint,
        "parameter_name": dim.parameter_name,
        "total_count": dim.total_count,
        "sample_size": dim.sample_size,
        "feeds_into": dim.feeds_into,
        "sample_values": [{"id": v.id, "title": v.title} for v in dim.sample_values[:10]],
    }


def _data_endpoint_to_dict(ep: DataEndpoint) -> Dict[str, Any]:
    return {
        "path": ep.path,
        "operation_id": ep.operation_id,
        "response_schema": ep.response_schema,
        "required_dimensions": ep.required_dimensions,
        "optional_dimensions": ep.optional_dimensions,
    }


def _header_section(dimensions: ApiDimensions) -> str:
    lines = [
        f"{'=' * 70}",
        f"API DIMENSION ANALYSIS: {dimensions.title}",
        f"Version: {dimensions.version}",
    ]
    if dimensions.base_url:
        lines.append(f"Base URL: {dimensions.base_url}")
    lines.append(f"{'=' * 70}")
    return "\n".join(lines)


def _summary_section(dimensions: ApiDimensions) -> str:
    methods = dimensions.endpoints_by_method
    by_tag = dimensions.endpoints_by_tag

    lines = [
        "\n## SUMMARY",
        f"  Total Schemas:    {dimensions.total_schemas}",
        f"  Total Endpoints:  {dimensions.total_endpoints}",
        f"  Total Fields:     {dimensions.total_fields_across_schemas}",
        f"  Unique Types:     {', '.join(t.value for t in dimensions.unique_field_types)}",
        f"  Tags:             {', '.join(dimensions.tags) if dimensions.tags else 'None'}",
        "",
        "  Endpoints by Method:",
    ]
    for method in HttpMethod:
        count = len(methods.get(method, []))
        if count:
            lines.append(f"    {method.value:8s} {count}")

    if by_tag:
        lines.append("")
        lines.append("  Endpoints by Tag:")
        for tag, eps in sorted(by_tag.items()):
            lines.append(f"    {tag:20s} {len(eps)}")

    return "\n".join(lines)


def _schema_section(dimensions: ApiDimensions) -> str:
    if not dimensions.schemas:
        return "\n## SCHEMAS\n  No schemas found."

    lines = ["\n## SCHEMAS"]
    for schema in dimensions.schemas:
        lines.append(f"\n  ### {schema.name}")
        lines.append(f"      Fields: {schema.total_fields}  |  Depth: {schema.nested_depth}")

        if schema.composition_types:
            lines.append(f"      Composition: {', '.join(schema.composition_types)}")
        if schema.all_of:
            lines.append(f"      Extends: {', '.join(schema.all_of)}")
        if schema.one_of:
            lines.append(f"      OneOf: {', '.join(schema.one_of)}")
        if schema.discriminator:
            lines.append(f"      Discriminator: {schema.discriminator}")

        lines.append("")
        for field in schema.fields:
            lines.extend(_format_field(field, indent=6))

    return "\n".join(lines)


def _format_field(field: FieldDimension, indent: int = 0) -> List[str]:
    prefix = " " * indent
    required_marker = "*" if field.is_required else " "
    nullable_marker = "?" if field.is_nullable else ""

    type_str = field.field_type.value
    if field.is_array:
        item_type = field.array_item_type.value if field.array_item_type else "any"
        type_str = f"array<{item_type}>"
    if field.reference_schema:
        type_str = f"$ref({field.reference_schema})"
    if field.format_hint:
        type_str = f"{type_str}({field.format_hint})"

    line = f"{prefix}{required_marker} {field.name:30s} {type_str}{nullable_marker}"

    constraints: List[str] = []
    if field.enum_values:
        enum_display = ", ".join(str(v) for v in field.enum_values[:5])
        if len(field.enum_values) > 5:
            enum_display += f" ... (+{len(field.enum_values) - 5})"
        constraints.append(f"enum=[{enum_display}]")
    if field.min_value is not None:
        constraints.append(f"min={field.min_value}")
    if field.max_value is not None:
        constraints.append(f"max={field.max_value}")
    if field.min_length is not None:
        constraints.append(f"minLen={field.min_length}")
    if field.max_length is not None:
        constraints.append(f"maxLen={field.max_length}")
    if field.pattern:
        constraints.append(f"pattern={field.pattern}")

    if constraints:
        line += f"  [{', '.join(constraints)}]"

    lines = [line]

    if field.nested_fields:
        for nested in field.nested_fields:
            lines.extend(_format_field(nested, indent + 4))

    return lines


def _endpoint_section(dimensions: ApiDimensions) -> str:
    if not dimensions.endpoints:
        return "\n## ENDPOINTS\n  No endpoints found."

    lines = ["\n## ENDPOINTS"]
    for ep in dimensions.endpoints:
        deprecated = " [DEPRECATED]" if ep.is_deprecated else ""
        lines.append(f"\n  {ep.method.value:7s} {ep.path}{deprecated}")
        if ep.operation_id:
            lines.append(f"          Operation: {ep.operation_id}")
        if ep.tags:
            lines.append(f"          Tags: {', '.join(ep.tags)}")

        if ep.parameters:
            lines.append("          Parameters:")
            for param in ep.parameters:
                req = "*" if param.is_required else " "
                lines.append(f"            {req} {param.name:25s} {param.location.value:8s} {param.field_type.value}")

        if ep.request_body_schema:
            lines.append(f"          Request Body: {ep.request_body_schema}")
        if ep.request_content_types:
            lines.append(f"          Content Types: {', '.join(ep.request_content_types)}")

        if ep.responses:
            lines.append("          Responses:")
            for resp in ep.responses:
                schema_info = f" -> {resp.schema_ref}" if resp.schema_ref else ""
                ct_info = f" [{', '.join(resp.content_types)}]" if resp.content_types else ""
                lines.append(f"            {resp.status_code:6s}{schema_info}{ct_info}")

        if ep.security_schemes:
            lines.append(f"          Security: {', '.join(ep.security_schemes)}")

    return "\n".join(lines)


def _security_section(dimensions: ApiDimensions) -> str:
    if not dimensions.security:
        return "\n## SECURITY\n  No security schemes found."

    lines = ["\n## SECURITY"]
    for sec in dimensions.security:
        lines.append(f"\n  {sec.name} ({sec.scheme_type})")
        if sec.flows:
            lines.append(f"    Flows: {', '.join(sec.flows)}")
        if sec.scopes:
            lines.append(f"    Scopes: {', '.join(sec.scopes)}")

    return "\n".join(lines)


def _reference_graph_section(dimensions: ApiDimensions) -> str:
    graph = dimensions.schema_reference_graph
    non_empty = {k: v for k, v in graph.items() if v}
    if not non_empty:
        return "\n## SCHEMA REFERENCES\n  No cross-schema references found."

    lines = ["\n## SCHEMA REFERENCES"]
    for schema_name, refs in sorted(non_empty.items()):
        lines.append(f"  {schema_name} -> {', '.join(sorted(refs))}")

    return "\n".join(lines)


def _summary_dict(dimensions: ApiDimensions) -> Dict[str, Any]:
    methods = dimensions.endpoints_by_method
    return {
        "total_schemas": dimensions.total_schemas,
        "total_endpoints": dimensions.total_endpoints,
        "total_fields": dimensions.total_fields_across_schemas,
        "unique_field_types": [t.value for t in dimensions.unique_field_types],
        "tags": dimensions.tags,
        "endpoints_by_method": {m.value: len(eps) for m, eps in methods.items()},
    }


def _schema_to_dict(schema: SchemaDimension) -> Dict[str, Any]:
    return {
        "name": schema.name,
        "total_fields": schema.total_fields,
        "nested_depth": schema.nested_depth,
        "required_fields": schema.required_fields,
        "composition": schema.composition_types,
        "fields": [_field_to_dict(f) for f in schema.fields],
    }


def _field_to_dict(field: FieldDimension) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "name": field.name,
        "type": field.field_type.value,
        "required": field.is_required,
    }
    if field.is_nullable:
        result["nullable"] = True
    if field.is_array:
        result["array"] = True
        if field.array_item_type:
            result["item_type"] = field.array_item_type.value
    if field.reference_schema:
        result["ref"] = field.reference_schema
    if field.enum_values:
        result["enum"] = field.enum_values
    if field.format_hint:
        result["format"] = field.format_hint
    if field.constraint_count > 0:
        constraints: Dict[str, Any] = {}
        if field.min_value is not None:
            constraints["min"] = field.min_value
        if field.max_value is not None:
            constraints["max"] = field.max_value
        if field.min_length is not None:
            constraints["min_length"] = field.min_length
        if field.max_length is not None:
            constraints["max_length"] = field.max_length
        if field.pattern:
            constraints["pattern"] = field.pattern
        if constraints:
            result["constraints"] = constraints
    if field.nested_fields:
        result["nested"] = [_field_to_dict(f) for f in field.nested_fields]
    return result


def _endpoint_to_dict(endpoint: EndpointDimension) -> Dict[str, Any]:
    return {
        "path": endpoint.path,
        "method": endpoint.method.value,
        "operation_id": endpoint.operation_id,
        "tags": endpoint.tags,
        "deprecated": endpoint.is_deprecated,
        "parameters": [
            {
                "name": p.name,
                "in": p.location.value,
                "type": p.field_type.value,
                "required": p.is_required,
            }
            for p in endpoint.parameters
        ],
        "request_body": endpoint.request_body_schema,
        "responses": [
            {
                "status": r.status_code,
                "schema": r.schema_ref,
                "content_types": r.content_types,
            }
            for r in endpoint.responses
        ],
    }


def _security_to_dict(security: SecurityDimension) -> Dict[str, Any]:
    return {
        "name": security.name,
        "type": security.scheme_type,
        "flows": security.flows,
        "scopes": security.scopes,
    }
