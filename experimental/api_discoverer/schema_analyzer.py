from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set

from .models import (
    FieldDimension,
    FieldType,
    SchemaDimension,
)

logger = logging.getLogger(__name__)

TYPE_MAP = {
    "string": FieldType.STRING,
    "integer": FieldType.INTEGER,
    "number": FieldType.NUMBER,
    "boolean": FieldType.BOOLEAN,
    "array": FieldType.ARRAY,
    "object": FieldType.OBJECT,
}

FORMAT_TYPE_OVERRIDES = {
    "date": FieldType.DATE,
    "date-time": FieldType.DATETIME,
    "binary": FieldType.BINARY,
    "byte": FieldType.BINARY,
}


def analyze_schemas(spec: Dict[str, Any]) -> List[SchemaDimension]:
    raw_schemas = _extract_schema_definitions(spec)
    if not raw_schemas:
        logger.warning("No schema definitions found in spec")
        return []

    dimensions: List[SchemaDimension] = []
    for schema_name, schema_def in raw_schemas.items():
        dimension = _analyze_single_schema(schema_name, schema_def, raw_schemas)
        dimensions.append(dimension)

    return dimensions


def _extract_schema_definitions(spec: Dict[str, Any]) -> Dict[str, Any]:
    if "definitions" in spec:
        return spec["definitions"]
    if "components" in spec and "schemas" in spec["components"]:
        return spec["components"]["schemas"]
    return {}


def _analyze_single_schema(
    name: str,
    schema_def: Dict[str, Any],
    all_schemas: Dict[str, Any],
    visited: Optional[Set[str]] = None,
) -> SchemaDimension:
    if visited is None:
        visited = set()

    required_fields = schema_def.get("required", [])

    dimension = SchemaDimension(
        name=name,
        required_fields=required_fields,
        all_of=_extract_composition_refs(schema_def.get("allOf", [])),
        one_of=_extract_composition_refs(schema_def.get("oneOf", [])),
        any_of=_extract_composition_refs(schema_def.get("anyOf", [])),
        discriminator=_extract_discriminator(schema_def),
    )

    properties = _collect_properties(schema_def, all_schemas, visited | {name})

    for prop_name, prop_def in properties.items():
        field_dim = _analyze_field(prop_name, prop_def, all_schemas, visited | {name})
        field_dim.is_required = prop_name in required_fields
        dimension.fields.append(field_dim)

    return dimension


def _collect_properties(
    schema_def: Dict[str, Any],
    all_schemas: Dict[str, Any],
    visited: Set[str],
) -> Dict[str, Any]:
    properties = dict(schema_def.get("properties", {}))

    for composed in schema_def.get("allOf", []):
        if "$ref" in composed:
            ref_name = _resolve_ref_name(composed["$ref"])
            if ref_name in all_schemas and ref_name not in visited:
                ref_props = _collect_properties(all_schemas[ref_name], all_schemas, visited | {ref_name})
                properties.update(ref_props)
        elif "properties" in composed:
            properties.update(composed["properties"])

    return properties


def _analyze_field(
    name: str,
    field_def: Dict[str, Any],
    all_schemas: Dict[str, Any],
    visited: Set[str],
) -> FieldDimension:
    if "$ref" in field_def:
        ref_name = _resolve_ref_name(field_def["$ref"])
        return FieldDimension(
            name=name,
            field_type=FieldType.REFERENCE,
            reference_schema=ref_name,
            nested_fields=_resolve_ref_fields(ref_name, all_schemas, visited),
        )

    raw_type = field_def.get("type", "object")
    fmt = field_def.get("format")
    enum_values = field_def.get("enum")

    field_type = _determine_field_type(raw_type, fmt, enum_values)

    dimension = FieldDimension(
        name=name,
        field_type=field_type,
        is_nullable=field_def.get("nullable", False),
        is_array=raw_type == "array",
        enum_values=enum_values,
        format_hint=fmt,
        min_value=field_def.get("minimum"),
        max_value=field_def.get("maximum"),
        min_length=field_def.get("minLength"),
        max_length=field_def.get("maxLength"),
        pattern=field_def.get("pattern"),
        default_value=field_def.get("default"),
        example_value=field_def.get("example"),
        description=field_def.get("description"),
    )

    if raw_type == "array":
        items = field_def.get("items", {})
        dimension.array_item_type = _determine_field_type(items.get("type", "object"), items.get("format"))
        if "$ref" in items:
            ref_name = _resolve_ref_name(items["$ref"])
            dimension.reference_schema = ref_name
            dimension.nested_fields = _resolve_ref_fields(ref_name, all_schemas, visited)
        elif items.get("type") == "object" and "properties" in items:
            dimension.nested_fields = _analyze_inline_properties(items, all_schemas, visited)

    elif raw_type == "object" and "properties" in field_def:
        dimension.nested_fields = _analyze_inline_properties(field_def, all_schemas, visited)

    return dimension


def _analyze_inline_properties(
    schema_def: Dict[str, Any],
    all_schemas: Dict[str, Any],
    visited: Set[str],
) -> List[FieldDimension]:
    fields: List[FieldDimension] = []
    required = schema_def.get("required", [])
    for prop_name, prop_def in schema_def.get("properties", {}).items():
        field_dim = _analyze_field(prop_name, prop_def, all_schemas, visited)
        field_dim.is_required = prop_name in required
        fields.append(field_dim)
    return fields


def _resolve_ref_fields(
    ref_name: str,
    all_schemas: Dict[str, Any],
    visited: Set[str],
) -> List[FieldDimension]:
    if ref_name not in all_schemas or ref_name in visited:
        return []

    ref_schema = all_schemas[ref_name]
    fields: List[FieldDimension] = []
    required = ref_schema.get("required", [])

    properties = _collect_properties(ref_schema, all_schemas, visited | {ref_name})
    for prop_name, prop_def in properties.items():
        field_dim = _analyze_field(prop_name, prop_def, all_schemas, visited | {ref_name})
        field_dim.is_required = prop_name in required
        fields.append(field_dim)

    return fields


def _determine_field_type(
    raw_type: str,
    fmt: Optional[str] = None,
    enum_values: Optional[list] = None,
) -> FieldType:
    if enum_values:
        return FieldType.ENUM
    if fmt and fmt in FORMAT_TYPE_OVERRIDES:
        return FORMAT_TYPE_OVERRIDES[fmt]
    return TYPE_MAP.get(raw_type, FieldType.UNKNOWN)


def _resolve_ref_name(ref: str) -> str:
    return ref.split("/")[-1]


def _extract_composition_refs(composition_list: List[Dict[str, Any]]) -> List[str]:
    refs: List[str] = []
    for item in composition_list:
        if "$ref" in item:
            refs.append(_resolve_ref_name(item["$ref"]))
    return refs


def _extract_discriminator(schema_def: Dict[str, Any]) -> Optional[str]:
    disc = schema_def.get("discriminator")
    if isinstance(disc, str):
        return disc
    if isinstance(disc, dict):
        return disc.get("propertyName")
    return None
