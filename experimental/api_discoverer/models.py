from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set


class FieldType(Enum):
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"
    ARRAY = "array"
    OBJECT = "object"
    ENUM = "enum"
    DATE = "date"
    DATETIME = "datetime"
    BINARY = "binary"
    REFERENCE = "reference"
    UNKNOWN = "unknown"


class HttpMethod(Enum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"
    HEAD = "HEAD"
    OPTIONS = "OPTIONS"


class ParameterLocation(Enum):
    PATH = "path"
    QUERY = "query"
    HEADER = "header"
    COOKIE = "cookie"
    BODY = "body"


@dataclass
class FieldDimension:
    name: str
    field_type: FieldType
    is_required: bool = False
    is_nullable: bool = False
    is_array: bool = False
    enum_values: Optional[List[str]] = None
    format_hint: Optional[str] = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    min_length: Optional[int] = None
    max_length: Optional[int] = None
    pattern: Optional[str] = None
    default_value: Optional[Any] = None
    example_value: Optional[Any] = None
    description: Optional[str] = None
    nested_fields: List[FieldDimension] = field(default_factory=list)
    array_item_type: Optional[FieldType] = None
    reference_schema: Optional[str] = None

    @property
    def constraint_count(self) -> int:
        constraints = [
            self.min_value is not None,
            self.max_value is not None,
            self.min_length is not None,
            self.max_length is not None,
            self.pattern is not None,
            self.enum_values is not None,
            self.is_required,
            self.is_nullable,
        ]
        return sum(constraints)


@dataclass
class SchemaDimension:
    name: str
    fields: List[FieldDimension] = field(default_factory=list)
    required_fields: List[str] = field(default_factory=list)
    all_of: List[str] = field(default_factory=list)
    one_of: List[str] = field(default_factory=list)
    any_of: List[str] = field(default_factory=list)
    discriminator: Optional[str] = None

    @property
    def total_fields(self) -> int:
        return len(self.fields)

    @property
    def nested_depth(self) -> int:
        if not self.fields:
            return 0
        return 1 + max(
            (_nested_depth_of(f) for f in self.fields),
            default=0,
        )

    @property
    def composition_types(self) -> List[str]:
        types = []
        if self.all_of:
            types.append("allOf")
        if self.one_of:
            types.append("oneOf")
        if self.any_of:
            types.append("anyOf")
        return types


def _nested_depth_of(dim: FieldDimension) -> int:
    if not dim.nested_fields:
        return 0
    return 1 + max(_nested_depth_of(f) for f in dim.nested_fields)


@dataclass
class ParameterDimension:
    name: str
    location: ParameterLocation
    field_type: FieldType
    is_required: bool = False
    enum_values: Optional[List[str]] = None
    default_value: Optional[Any] = None
    description: Optional[str] = None


@dataclass
class ResponseDimension:
    status_code: str
    content_types: List[str] = field(default_factory=list)
    schema_ref: Optional[str] = None
    schema_inline: Optional[SchemaDimension] = None
    headers: List[ParameterDimension] = field(default_factory=list)


@dataclass
class EndpointDimension:
    path: str
    method: HttpMethod
    operation_id: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    parameters: List[ParameterDimension] = field(default_factory=list)
    request_body_schema: Optional[str] = None
    request_content_types: List[str] = field(default_factory=list)
    responses: List[ResponseDimension] = field(default_factory=list)
    security_schemes: List[str] = field(default_factory=list)
    is_deprecated: bool = False

    @property
    def total_parameters(self) -> int:
        return len(self.parameters)

    @property
    def query_parameters(self) -> List[ParameterDimension]:
        return [p for p in self.parameters if p.location == ParameterLocation.QUERY]

    @property
    def path_parameters(self) -> List[ParameterDimension]:
        return [p for p in self.parameters if p.location == ParameterLocation.PATH]


@dataclass
class SecurityDimension:
    name: str
    scheme_type: str
    flows: List[str] = field(default_factory=list)
    scopes: List[str] = field(default_factory=list)


@dataclass
class ApiDimensions:
    title: str
    version: str
    base_url: Optional[str] = None
    schemas: List[SchemaDimension] = field(default_factory=list)
    endpoints: List[EndpointDimension] = field(default_factory=list)
    security: List[SecurityDimension] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)

    @property
    def total_schemas(self) -> int:
        return len(self.schemas)

    @property
    def total_endpoints(self) -> int:
        return len(self.endpoints)

    @property
    def total_fields_across_schemas(self) -> int:
        return sum(s.total_fields for s in self.schemas)

    @property
    def unique_field_types(self) -> Set[FieldType]:
        types: Set[FieldType] = set()
        for schema in self.schemas:
            for f in schema.fields:
                types.add(f.field_type)
        return types

    @property
    def endpoints_by_method(self) -> Dict[HttpMethod, List[EndpointDimension]]:
        by_method: Dict[HttpMethod, List[EndpointDimension]] = {}
        for ep in self.endpoints:
            by_method.setdefault(ep.method, []).append(ep)
        return by_method

    @property
    def endpoints_by_tag(self) -> Dict[str, List[EndpointDimension]]:
        by_tag: Dict[str, List[EndpointDimension]] = {}
        for ep in self.endpoints:
            for tag in ep.tags:
                by_tag.setdefault(tag, []).append(ep)
        return by_tag

    @property
    def schema_reference_graph(self) -> Dict[str, Set[str]]:
        graph: Dict[str, Set[str]] = {}
        for schema in self.schemas:
            refs: Set[str] = set()
            _collect_references(schema.fields, refs)
            refs.update(schema.all_of)
            refs.update(schema.one_of)
            refs.update(schema.any_of)
            graph[schema.name] = refs
        return graph


def _collect_references(fields: List[FieldDimension], refs: Set[str]) -> None:
    for f in fields:
        if f.reference_schema:
            refs.add(f.reference_schema)
        if f.nested_fields:
            _collect_references(f.nested_fields, refs)


@dataclass
class DataDimensionValue:
    id: str
    title: Optional[str] = None
    raw: Optional[Dict[str, Any]] = None


@dataclass
class DataDimension:
    name: str
    source_endpoint: str
    total_count: Optional[int] = None
    sample_values: List[DataDimensionValue] = field(default_factory=list)
    feeds_into: List[str] = field(default_factory=list)
    parameter_name: Optional[str] = None

    @property
    def sample_size(self) -> int:
        return len(self.sample_values)


@dataclass
class DataEndpoint:
    path: str
    operation_id: Optional[str] = None
    required_dimensions: List[str] = field(default_factory=list)
    optional_dimensions: List[str] = field(default_factory=list)
    response_schema: Optional[str] = None


@dataclass
class LiveApiDimensions:
    title: str
    version: str
    base_url: str
    data_dimensions: List[DataDimension] = field(default_factory=list)
    data_endpoints: List[DataEndpoint] = field(default_factory=list)

    @property
    def dimension_names(self) -> List[str]:
        return [d.name for d in self.data_dimensions]

    @property
    def total_dimension_values(self) -> int:
        return sum(d.total_count or d.sample_size for d in self.data_dimensions)
