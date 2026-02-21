import json

import pytest

from analysis_framework.experimental.api_discoverer.models import (
    ApiDimensions,
    EndpointDimension,
    FieldDimension,
    FieldType,
    HttpMethod,
    ParameterDimension,
    ParameterLocation,
    ResponseDimension,
    SchemaDimension,
    SecurityDimension,
)
from analysis_framework.experimental.api_discoverer.schema_analyzer import analyze_schemas
from analysis_framework.experimental.api_discoverer.endpoint_discoverer import (
    discover_endpoints,
    discover_security,
    extract_tags,
)
from analysis_framework.experimental.api_discoverer.spec_fetcher import (
    _is_valid_spec,
    _parse_content,
    detect_spec_version,
)
from analysis_framework.experimental.api_discoverer.reporter import (
    generate_report,
    generate_json_report,
)
from analysis_framework.experimental.api_discoverer.discoverer import discover_api


PETSTORE_SPEC = {
    "openapi": "3.0.0",
    "info": {"title": "Petstore", "version": "1.0.0"},
    "servers": [{"url": "https://api.petstore.io/v1"}],
    "tags": [{"name": "pets"}, {"name": "store"}],
    "paths": {
        "/pets": {
            "get": {
                "operationId": "listPets",
                "tags": ["pets"],
                "parameters": [
                    {
                        "name": "limit",
                        "in": "query",
                        "required": False,
                        "schema": {"type": "integer", "maximum": 100},
                    },
                    {
                        "name": "status",
                        "in": "query",
                        "required": False,
                        "schema": {"type": "string", "enum": ["available", "pending", "sold"]},
                    },
                ],
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "array",
                                    "items": {"$ref": "#/components/schemas/Pet"},
                                }
                            }
                        }
                    }
                },
            },
            "post": {
                "operationId": "createPet",
                "tags": ["pets"],
                "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Pet"}}}},
                "responses": {
                    "201": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Pet"}}}}
                },
                "security": [{"bearerAuth": []}],
            },
        },
        "/pets/{petId}": {
            "get": {
                "operationId": "getPet",
                "tags": ["pets"],
                "parameters": [
                    {
                        "name": "petId",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "integer"},
                    }
                ],
                "responses": {
                    "200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Pet"}}}},
                    "404": {},
                },
            },
            "delete": {
                "operationId": "deletePet",
                "tags": ["pets"],
                "deprecated": True,
                "parameters": [
                    {
                        "name": "petId",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "integer"},
                    }
                ],
                "responses": {"204": {}},
            },
        },
    },
    "components": {
        "schemas": {
            "Pet": {
                "type": "object",
                "required": ["id", "name"],
                "properties": {
                    "id": {"type": "integer", "format": "int64"},
                    "name": {"type": "string", "minLength": 1, "maxLength": 100},
                    "tag": {"type": "string", "nullable": True},
                    "status": {
                        "type": "string",
                        "enum": ["available", "pending", "sold"],
                        "default": "available",
                    },
                    "category": {"$ref": "#/components/schemas/Category"},
                    "photos": {
                        "type": "array",
                        "items": {"type": "string", "format": "binary"},
                    },
                    "created_at": {"type": "string", "format": "date-time"},
                },
            },
            "Category": {
                "type": "object",
                "required": ["id"],
                "properties": {
                    "id": {"type": "integer"},
                    "name": {"type": "string"},
                },
            },
            "Error": {
                "type": "object",
                "required": ["code", "message"],
                "properties": {
                    "code": {"type": "integer"},
                    "message": {"type": "string"},
                },
            },
        },
        "securitySchemes": {
            "bearerAuth": {
                "type": "http",
                "scheme": "bearer",
            },
            "oauth2": {
                "type": "oauth2",
                "flows": {
                    "implicit": {
                        "authorizationUrl": "https://example.com/oauth/authorize",
                        "scopes": {
                            "read:pets": "Read pets",
                            "write:pets": "Write pets",
                        },
                    }
                },
            },
        },
    },
}


SWAGGER_V2_SPEC = {
    "swagger": "2.0",
    "info": {"title": "Legacy API", "version": "0.1"},
    "host": "api.example.com",
    "basePath": "/v2",
    "schemes": ["https"],
    "paths": {
        "/users": {
            "get": {
                "operationId": "listUsers",
                "parameters": [
                    {"name": "page", "in": "query", "type": "integer"},
                ],
                "responses": {
                    "200": {
                        "schema": {"$ref": "#/definitions/UserList"},
                    }
                },
            }
        }
    },
    "definitions": {
        "User": {
            "type": "object",
            "required": ["email"],
            "properties": {
                "email": {"type": "string", "format": "email", "pattern": "^.+@.+$"},
                "age": {"type": "integer", "minimum": 0, "maximum": 150},
            },
        },
        "UserList": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {"$ref": "#/definitions/User"},
                },
                "total": {"type": "integer"},
            },
        },
    },
    "securityDefinitions": {
        "apiKey": {
            "type": "apiKey",
            "in": "header",
            "name": "X-API-Key",
        }
    },
}


COMPOSITION_SPEC = {
    "openapi": "3.0.0",
    "info": {"title": "Composition API", "version": "1.0"},
    "paths": {},
    "components": {
        "schemas": {
            "Base": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "type": {"type": "string"},
                },
            },
            "Extended": {
                "allOf": [
                    {"$ref": "#/components/schemas/Base"},
                    {
                        "type": "object",
                        "properties": {
                            "extra_field": {"type": "string"},
                        },
                    },
                ],
            },
            "Variant": {
                "oneOf": [
                    {"$ref": "#/components/schemas/Base"},
                    {"$ref": "#/components/schemas/Extended"},
                ],
                "discriminator": {"propertyName": "type"},
            },
        }
    },
}


class TestSpecValidation:
    def test_valid_openapi3(self):
        assert _is_valid_spec({"openapi": "3.0.0"})

    def test_valid_swagger2(self):
        assert _is_valid_spec({"swagger": "2.0"})

    def test_invalid_spec(self):
        assert not _is_valid_spec({"random": "data"})

    def test_detect_openapi_version(self):
        assert detect_spec_version({"openapi": "3.1.0"}) == "openapi-3.1.0"

    def test_detect_swagger_version(self):
        assert detect_spec_version({"swagger": "2.0"}) == "swagger-2.0"

    def test_detect_unknown_version(self):
        assert detect_spec_version({}) is None


class TestParseContent:
    def test_parse_json(self):
        result = _parse_content('{"openapi": "3.0.0"}', "test")
        assert result == {"openapi": "3.0.0"}

    def test_parse_yaml(self):
        result = _parse_content("openapi: '3.0.0'\ninfo:\n  title: Test", "test")
        assert result["openapi"] == "3.0.0"

    def test_parse_invalid_raises(self):
        with pytest.raises(Exception):
            _parse_content("not valid content <<<>>>", "test")


class TestSchemaAnalyzer:
    def test_openapi3_schemas(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        schema_names = {s.name for s in schemas}
        assert "Pet" in schema_names
        assert "Category" in schema_names
        assert "Error" in schema_names

    def test_pet_schema_fields(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        field_names = {f.name for f in pet.fields}
        assert "id" in field_names
        assert "name" in field_names
        assert "status" in field_names
        assert "category" in field_names
        assert "photos" in field_names
        assert "created_at" in field_names

    def test_required_fields(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        id_field = next(f for f in pet.fields if f.name == "id")
        name_field = next(f for f in pet.fields if f.name == "name")
        tag_field = next(f for f in pet.fields if f.name == "tag")
        assert id_field.is_required
        assert name_field.is_required
        assert not tag_field.is_required

    def test_enum_field(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        status_field = next(f for f in pet.fields if f.name == "status")
        assert status_field.field_type == FieldType.ENUM
        assert status_field.enum_values == ["available", "pending", "sold"]
        assert status_field.default_value == "available"

    def test_reference_field(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        category_field = next(f for f in pet.fields if f.name == "category")
        assert category_field.field_type == FieldType.REFERENCE
        assert category_field.reference_schema == "Category"
        assert len(category_field.nested_fields) > 0

    def test_array_field(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        photos_field = next(f for f in pet.fields if f.name == "photos")
        assert photos_field.is_array
        assert photos_field.array_item_type == FieldType.BINARY

    def test_datetime_field(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        created = next(f for f in pet.fields if f.name == "created_at")
        assert created.field_type == FieldType.DATETIME

    def test_nullable_field(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        tag_field = next(f for f in pet.fields if f.name == "tag")
        assert tag_field.is_nullable

    def test_string_constraints(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        name_field = next(f for f in pet.fields if f.name == "name")
        assert name_field.min_length == 1
        assert name_field.max_length == 100

    def test_swagger2_definitions(self):
        schemas = analyze_schemas(SWAGGER_V2_SPEC)
        schema_names = {s.name for s in schemas}
        assert "User" in schema_names
        assert "UserList" in schema_names

    def test_numeric_constraints(self):
        schemas = analyze_schemas(SWAGGER_V2_SPEC)
        user = next(s for s in schemas if s.name == "User")
        age_field = next(f for f in user.fields if f.name == "age")
        assert age_field.min_value == 0
        assert age_field.max_value == 150

    def test_pattern_constraint(self):
        schemas = analyze_schemas(SWAGGER_V2_SPEC)
        user = next(s for s in schemas if s.name == "User")
        email_field = next(f for f in user.fields if f.name == "email")
        assert email_field.pattern == "^.+@.+$"

    def test_composition_allof(self):
        schemas = analyze_schemas(COMPOSITION_SPEC)
        extended = next(s for s in schemas if s.name == "Extended")
        assert "Base" in extended.all_of
        field_names = {f.name for f in extended.fields}
        assert "id" in field_names
        assert "type" in field_names
        assert "extra_field" in field_names

    def test_composition_oneof(self):
        schemas = analyze_schemas(COMPOSITION_SPEC)
        variant = next(s for s in schemas if s.name == "Variant")
        assert "Base" in variant.one_of
        assert "Extended" in variant.one_of
        assert variant.discriminator == "type"

    def test_empty_spec(self):
        schemas = analyze_schemas({})
        assert schemas == []

    def test_nested_depth(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        assert pet.nested_depth >= 1

    def test_total_fields(self):
        schemas = analyze_schemas(PETSTORE_SPEC)
        pet = next(s for s in schemas if s.name == "Pet")
        assert pet.total_fields == 7


class TestEndpointDiscoverer:
    def test_discover_all_endpoints(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        assert len(endpoints) == 4

    def test_endpoint_methods(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        methods = {(ep.path, ep.method) for ep in endpoints}
        assert ("/pets", HttpMethod.GET) in methods
        assert ("/pets", HttpMethod.POST) in methods
        assert ("/pets/{petId}", HttpMethod.GET) in methods
        assert ("/pets/{petId}", HttpMethod.DELETE) in methods

    def test_operation_ids(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        op_ids = {ep.operation_id for ep in endpoints}
        assert "listPets" in op_ids
        assert "createPet" in op_ids

    def test_query_parameters(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        list_pets = next(ep for ep in endpoints if ep.operation_id == "listPets")
        assert len(list_pets.query_parameters) == 2
        limit_param = next(p for p in list_pets.parameters if p.name == "limit")
        assert limit_param.field_type == FieldType.INTEGER
        assert not limit_param.is_required

    def test_path_parameters(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        get_pet = next(ep for ep in endpoints if ep.operation_id == "getPet")
        assert len(get_pet.path_parameters) == 1
        pet_id = get_pet.path_parameters[0]
        assert pet_id.name == "petId"
        assert pet_id.is_required

    def test_request_body(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        create_pet = next(ep for ep in endpoints if ep.operation_id == "createPet")
        assert create_pet.request_body_schema == "Pet"
        assert "application/json" in create_pet.request_content_types

    def test_response_schema_ref(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        get_pet = next(ep for ep in endpoints if ep.operation_id == "getPet")
        resp_200 = next(r for r in get_pet.responses if r.status_code == "200")
        assert resp_200.schema_ref == "Pet"

    def test_deprecated_endpoint(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        delete_pet = next(ep for ep in endpoints if ep.operation_id == "deletePet")
        assert delete_pet.is_deprecated

    def test_tags(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        list_pets = next(ep for ep in endpoints if ep.operation_id == "listPets")
        assert "pets" in list_pets.tags

    def test_security_on_endpoint(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        create_pet = next(ep for ep in endpoints if ep.operation_id == "createPet")
        assert "bearerAuth" in create_pet.security_schemes

    def test_swagger2_endpoints(self):
        endpoints = discover_endpoints(SWAGGER_V2_SPEC)
        assert len(endpoints) == 1
        assert endpoints[0].operation_id == "listUsers"

    def test_enum_parameter(self):
        endpoints = discover_endpoints(PETSTORE_SPEC)
        list_pets = next(ep for ep in endpoints if ep.operation_id == "listPets")
        status_param = next(p for p in list_pets.parameters if p.name == "status")
        assert status_param.enum_values == ["available", "pending", "sold"]


class TestSecurityDiscovery:
    def test_openapi3_security(self):
        security = discover_security(PETSTORE_SPEC)
        scheme_names = {s.name for s in security}
        assert "bearerAuth" in scheme_names
        assert "oauth2" in scheme_names

    def test_oauth2_flows(self):
        security = discover_security(PETSTORE_SPEC)
        oauth = next(s for s in security if s.name == "oauth2")
        assert "implicit" in oauth.flows
        assert "read:pets" in oauth.scopes
        assert "write:pets" in oauth.scopes

    def test_swagger2_security(self):
        security = discover_security(SWAGGER_V2_SPEC)
        assert len(security) == 1
        assert security[0].name == "apiKey"
        assert security[0].scheme_type == "apiKey"

    def test_empty_security(self):
        security = discover_security({})
        assert security == []


class TestExtractTags:
    def test_extract_tags(self):
        tags = extract_tags(PETSTORE_SPEC)
        assert "pets" in tags
        assert "store" in tags

    def test_empty_tags(self):
        assert extract_tags({}) == []


class TestApiDimensions:
    @pytest.fixture
    def dimensions(self) -> ApiDimensions:
        schemas = analyze_schemas(PETSTORE_SPEC)
        endpoints = discover_endpoints(PETSTORE_SPEC)
        security = discover_security(PETSTORE_SPEC)
        tags = extract_tags(PETSTORE_SPEC)
        return ApiDimensions(
            title="Petstore",
            version="1.0.0",
            base_url="https://api.petstore.io/v1",
            schemas=schemas,
            endpoints=endpoints,
            security=security,
            tags=tags,
        )

    def test_total_schemas(self, dimensions: ApiDimensions):
        assert dimensions.total_schemas == 3

    def test_total_endpoints(self, dimensions: ApiDimensions):
        assert dimensions.total_endpoints == 4

    def test_total_fields(self, dimensions: ApiDimensions):
        assert dimensions.total_fields_across_schemas > 0

    def test_unique_field_types(self, dimensions: ApiDimensions):
        types = dimensions.unique_field_types
        assert FieldType.INTEGER in types
        assert FieldType.STRING in types

    def test_endpoints_by_method(self, dimensions: ApiDimensions):
        by_method = dimensions.endpoints_by_method
        assert len(by_method[HttpMethod.GET]) == 2
        assert len(by_method[HttpMethod.POST]) == 1
        assert len(by_method[HttpMethod.DELETE]) == 1

    def test_endpoints_by_tag(self, dimensions: ApiDimensions):
        by_tag = dimensions.endpoints_by_tag
        assert len(by_tag["pets"]) == 4

    def test_schema_reference_graph(self, dimensions: ApiDimensions):
        graph = dimensions.schema_reference_graph
        assert "Category" in graph["Pet"]


class TestReporter:
    @pytest.fixture
    def dimensions(self) -> ApiDimensions:
        schemas = analyze_schemas(PETSTORE_SPEC)
        endpoints = discover_endpoints(PETSTORE_SPEC)
        security = discover_security(PETSTORE_SPEC)
        tags = extract_tags(PETSTORE_SPEC)
        return ApiDimensions(
            title="Petstore",
            version="1.0.0",
            base_url="https://api.petstore.io/v1",
            schemas=schemas,
            endpoints=endpoints,
            security=security,
            tags=tags,
        )

    def test_text_report_contains_title(self, dimensions: ApiDimensions):
        report = generate_report(dimensions)
        assert "Petstore" in report
        assert "1.0.0" in report

    def test_text_report_contains_schemas(self, dimensions: ApiDimensions):
        report = generate_report(dimensions)
        assert "Pet" in report
        assert "Category" in report

    def test_text_report_contains_endpoints(self, dimensions: ApiDimensions):
        report = generate_report(dimensions)
        assert "/pets" in report
        assert "GET" in report
        assert "POST" in report

    def test_text_report_deprecated_marker(self, dimensions: ApiDimensions):
        report = generate_report(dimensions)
        assert "DEPRECATED" in report

    def test_text_report_contains_security(self, dimensions: ApiDimensions):
        report = generate_report(dimensions)
        assert "bearerAuth" in report

    def test_text_report_contains_references(self, dimensions: ApiDimensions):
        report = generate_report(dimensions)
        assert "SCHEMA REFERENCES" in report

    def test_json_report_valid_json(self, dimensions: ApiDimensions):
        report = generate_json_report(dimensions)
        parsed = json.loads(report)
        assert parsed["api"]["title"] == "Petstore"

    def test_json_report_has_schemas(self, dimensions: ApiDimensions):
        report = generate_json_report(dimensions)
        parsed = json.loads(report)
        schema_names = {s["name"] for s in parsed["schemas"]}
        assert "Pet" in schema_names

    def test_json_report_has_endpoints(self, dimensions: ApiDimensions):
        report = generate_json_report(dimensions)
        parsed = json.loads(report)
        assert len(parsed["endpoints"]) == 4

    def test_json_report_has_summary(self, dimensions: ApiDimensions):
        report = generate_json_report(dimensions)
        parsed = json.loads(report)
        assert parsed["summary"]["total_schemas"] == 3
        assert parsed["summary"]["total_endpoints"] == 4


class TestDiscoverApi:
    def test_discover_from_file(self, tmp_path):
        spec_file = tmp_path / "petstore.json"
        spec_file.write_text(json.dumps(PETSTORE_SPEC))
        dimensions = discover_api(str(spec_file))
        assert dimensions.title == "Petstore"
        assert dimensions.total_schemas == 3
        assert dimensions.total_endpoints == 4

    def test_discover_swagger2_from_file(self, tmp_path):
        spec_file = tmp_path / "legacy.json"
        spec_file.write_text(json.dumps(SWAGGER_V2_SPEC))
        dimensions = discover_api(str(spec_file))
        assert dimensions.title == "Legacy API"
        assert dimensions.base_url == "https://api.example.com/v2"

    def test_discover_yaml_from_file(self, tmp_path):
        yaml_content = (
            "openapi: '3.0.0'\ninfo:\n  title: YAML API\n  version: '1.0'\npaths: {}\ncomponents:\n  schemas: {}\n"
        )
        spec_file = tmp_path / "spec.yaml"
        spec_file.write_text(yaml_content)
        dimensions = discover_api(str(spec_file))
        assert dimensions.title == "YAML API"


class TestFieldDimensionConstraints:
    def test_constraint_count_all(self):
        field = FieldDimension(
            name="test",
            field_type=FieldType.STRING,
            is_required=True,
            is_nullable=True,
            min_value=0,
            max_value=100,
            min_length=1,
            max_length=50,
            pattern="^.+$",
            enum_values=["a", "b"],
        )
        assert field.constraint_count == 8

    def test_constraint_count_none(self):
        field = FieldDimension(name="test", field_type=FieldType.STRING)
        assert field.constraint_count == 0
