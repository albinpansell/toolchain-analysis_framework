import json
from unittest.mock import MagicMock, patch

import pytest

from analysis_framework.experimental.api_discoverer.data_dimension_discoverer import (
    _classify_endpoints,
    _extract_dimension_values,
    _find_consuming_endpoints,
    _infer_dimension_name,
    _singularize,
    discover_data_dimensions,
)
from analysis_framework.experimental.api_discoverer.endpoint_discoverer import discover_endpoints
from analysis_framework.experimental.api_discoverer.models import (
    DataDimension,
    DataDimensionValue,
    DataEndpoint,
    EndpointDimension,
    HttpMethod,
    LiveApiDimensions,
    ParameterDimension,
    ParameterLocation,
    ResponseDimension,
)
from analysis_framework.experimental.api_discoverer.reporter import (
    generate_live_report,
    generate_live_json_report,
)


KOLADA_LIKE_SPEC = {
    "openapi": "3.0.0",
    "info": {"title": "Test API", "version": "1.0"},
    "servers": [{"url": "https://api.example.com/v1"}],
    "tags": [{"name": "metadata"}, {"name": "data"}],
    "paths": {
        "/kpi": {
            "get": {
                "operationId": "list_kpi",
                "tags": ["metadata"],
                "parameters": [
                    {"name": "title", "in": "query", "schema": {"type": "string"}},
                    {"name": "per_page", "in": "query", "schema": {"type": "integer"}},
                ],
                "responses": {
                    "200": {
                        "content": {"application/json": {"schema": {"type": "object"}}},
                    }
                },
            }
        },
        "/kpi/{kpi_id}": {
            "get": {
                "operationId": "get_kpi",
                "tags": ["metadata"],
                "parameters": [
                    {"name": "kpi_id", "in": "path", "required": True, "schema": {"type": "string"}},
                ],
                "responses": {"200": {"content": {"application/json": {"schema": {"type": "object"}}}}},
            }
        },
        "/municipality": {
            "get": {
                "operationId": "list_municipality",
                "tags": ["metadata"],
                "parameters": [
                    {"name": "title", "in": "query", "schema": {"type": "string"}},
                    {"name": "per_page", "in": "query", "schema": {"type": "integer"}},
                ],
                "responses": {"200": {"content": {"application/json": {"schema": {"type": "object"}}}}},
            }
        },
        "/data/kpi/{kpi_id}/municipality/{municipality_id}/year/{year}": {
            "get": {
                "operationId": "get_data",
                "tags": ["data"],
                "parameters": [
                    {"name": "kpi_id", "in": "path", "required": True, "schema": {"type": "string"}},
                    {"name": "municipality_id", "in": "path", "required": True, "schema": {"type": "string"}},
                    {"name": "year", "in": "path", "required": True, "schema": {"type": "string"}},
                    {"name": "page", "in": "query", "schema": {"type": "integer"}},
                ],
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/DataResponse"},
                            }
                        }
                    }
                },
            }
        },
        "/data/": {
            "get": {
                "operationId": "query_data",
                "tags": ["data"],
                "parameters": [
                    {"name": "kpi_id", "in": "query", "schema": {"type": "array"}},
                    {"name": "municipality_id", "in": "query", "schema": {"type": "array"}},
                    {"name": "year", "in": "query", "schema": {"type": "array"}},
                    {"name": "page", "in": "query", "schema": {"type": "integer"}},
                    {"name": "per_page", "in": "query", "schema": {"type": "integer"}},
                ],
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/DataResponse"},
                            }
                        }
                    }
                },
            }
        },
    },
    "components": {
        "schemas": {
            "DataResponse": {
                "type": "object",
                "properties": {
                    "values": {"type": "array"},
                    "count": {"type": "integer"},
                },
            }
        }
    },
}


class TestClassifyEndpoints:
    def test_separates_listing_and_data(self):
        endpoints = discover_endpoints(KOLADA_LIKE_SPEC)
        listing, data = _classify_endpoints(endpoints)
        listing_ops = {ep.operation_id for ep in listing}
        data_ops = {ep.operation_id for ep in data}
        assert "list_kpi" in listing_ops
        assert "list_municipality" in listing_ops
        assert "get_data" in data_ops
        assert "query_data" in data_ops

    def test_id_lookup_excluded_from_listing(self):
        endpoints = discover_endpoints(KOLADA_LIKE_SPEC)
        listing, _ = _classify_endpoints(endpoints)
        listing_ops = {ep.operation_id for ep in listing}
        assert "get_kpi" not in listing_ops


class TestInferDimensionName:
    def test_simple_path(self):
        assert _infer_dimension_name("/kpi") == "kpi"

    def test_nested_path(self):
        assert _infer_dimension_name("/api/v1/municipality") == "municipality"

    def test_path_with_param(self):
        assert _infer_dimension_name("/kpi/{kpi_id}") == "kpi"

    def test_empty_path(self):
        assert _infer_dimension_name("/") is None


class TestSingularize:
    def test_regular_plural(self):
        assert _singularize("municipalities") == "municipality"

    def test_ies_plural(self):
        assert _singularize("categories") == "category"

    def test_already_singular(self):
        assert _singularize("kpi") == "kpi"

    def test_es_ending(self):
        assert _singularize("boxes") == "box"


class TestExtractDimensionValues:
    def test_paginated_response(self):
        data = {
            "count": 100,
            "values": [
                {"id": "N00001", "title": "Population"},
                {"id": "N00002", "title": "Income"},
            ],
        }
        values, total = _extract_dimension_values(data, 10)
        assert total == 100
        assert len(values) == 2
        assert values[0].id == "N00001"
        assert values[0].title == "Population"

    def test_list_response(self):
        data = [
            {"id": "1281", "title": "Lund"},
            {"id": "1280", "title": "Malmö"},
        ]
        values, total = _extract_dimension_values(data, 10)
        assert total is None
        assert len(values) == 2

    def test_items_key(self):
        data = {
            "total": 50,
            "items": [
                {"id": "A1", "name": "Item A"},
            ],
        }
        values, total = _extract_dimension_values(data, 10)
        assert total == 50
        assert values[0].title == "Item A"

    def test_empty_data(self):
        values, total = _extract_dimension_values([], 10)
        assert values == []

    def test_sample_size_limit(self):
        data = [{"id": str(i), "title": f"Item {i}"} for i in range(100)]
        values, _ = _extract_dimension_values(data, 5)
        assert len(values) == 5


class TestFindConsumingEndpoints:
    def test_finds_data_endpoints(self):
        endpoints = discover_endpoints(KOLADA_LIKE_SPEC)
        _, data_endpoints = _classify_endpoints(endpoints)
        consuming = _find_consuming_endpoints("kpi", data_endpoints)
        assert any("kpi" in path for path in consuming)

    def test_finds_municipality_consumers(self):
        endpoints = discover_endpoints(KOLADA_LIKE_SPEC)
        _, data_endpoints = _classify_endpoints(endpoints)
        consuming = _find_consuming_endpoints("municipality", data_endpoints)
        assert len(consuming) > 0


def _mock_response(data: dict, status_code: int = 200) -> MagicMock:
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = data
    response.raise_for_status.return_value = None
    return response


class TestDiscoverDataDimensions:
    @patch("analysis_framework.experimental.api_discoverer.data_dimension_discoverer.requests.get")
    def test_discovers_dimensions(self, mock_get):
        kpi_response = _mock_response(
            {
                "count": 5000,
                "values": [
                    {"id": "N00001", "title": "Population"},
                    {"id": "N00002", "title": "Income tax"},
                ],
            }
        )
        municipality_response = _mock_response(
            {
                "count": 290,
                "values": [
                    {"id": "1281", "title": "Lund"},
                    {"id": "1280", "title": "Malmö"},
                ],
            }
        )

        def side_effect(url, **kwargs):
            if "kpi" in url:
                return kpi_response
            if "municipality" in url:
                return municipality_response
            raise Exception(f"Unexpected URL: {url}")

        mock_get.side_effect = side_effect

        endpoints = discover_endpoints(KOLADA_LIKE_SPEC)
        result = discover_data_dimensions(
            spec=KOLADA_LIKE_SPEC,
            endpoints=endpoints,
            base_url="https://api.example.com/v1",
            sample_size=10,
        )

        assert isinstance(result, LiveApiDimensions)
        dim_names = result.dimension_names
        assert "kpi" in dim_names
        assert "municipality" in dim_names

    @patch("analysis_framework.experimental.api_discoverer.data_dimension_discoverer.requests.get")
    def test_dimension_total_counts(self, mock_get):
        mock_get.return_value = _mock_response(
            {
                "count": 5000,
                "values": [{"id": "N00001", "title": "Population"}],
            }
        )

        endpoints = discover_endpoints(KOLADA_LIKE_SPEC)
        result = discover_data_dimensions(
            spec=KOLADA_LIKE_SPEC,
            endpoints=endpoints,
            base_url="https://api.example.com/v1",
        )

        kpi_dim = next((d for d in result.data_dimensions if d.name == "kpi"), None)
        if kpi_dim:
            assert kpi_dim.total_count == 5000

    @patch("analysis_framework.experimental.api_discoverer.data_dimension_discoverer.requests.get")
    def test_data_endpoints_mapped(self, mock_get):
        mock_get.return_value = _mock_response(
            {
                "count": 10,
                "values": [{"id": "1", "title": "Test"}],
            }
        )

        endpoints = discover_endpoints(KOLADA_LIKE_SPEC)
        result = discover_data_dimensions(
            spec=KOLADA_LIKE_SPEC,
            endpoints=endpoints,
            base_url="https://api.example.com/v1",
        )

        assert len(result.data_endpoints) > 0
        get_data_ep = next((e for e in result.data_endpoints if e.operation_id == "get_data"), None)
        assert get_data_ep is not None
        assert len(get_data_ep.required_dimensions) > 0

    @patch("analysis_framework.experimental.api_discoverer.data_dimension_discoverer.requests.get")
    def test_handles_api_failure(self, mock_get):
        import requests as req

        mock_get.side_effect = req.ConnectionError("Connection refused")

        endpoints = discover_endpoints(KOLADA_LIKE_SPEC)
        result = discover_data_dimensions(
            spec=KOLADA_LIKE_SPEC,
            endpoints=endpoints,
            base_url="https://api.example.com/v1",
        )

        assert result.data_dimensions == []


class TestLiveReporter:
    def _make_dimensions(self) -> LiveApiDimensions:
        return LiveApiDimensions(
            title="Test API",
            version="1.0",
            base_url="https://api.example.com/v1",
            data_dimensions=[
                DataDimension(
                    name="kpi",
                    source_endpoint="/kpi",
                    total_count=5000,
                    sample_values=[
                        DataDimensionValue(id="N00001", title="Population"),
                        DataDimensionValue(id="N00002", title="Income"),
                    ],
                    feeds_into=["/data/kpi/{kpi_id}/year/{year}"],
                    parameter_name="kpi_id",
                ),
                DataDimension(
                    name="municipality",
                    source_endpoint="/municipality",
                    total_count=290,
                    sample_values=[
                        DataDimensionValue(id="1281", title="Lund"),
                    ],
                    feeds_into=["/data/kpi/{kpi_id}/municipality/{municipality_id}/year/{year}"],
                    parameter_name="municipality_id",
                ),
            ],
            data_endpoints=[
                DataEndpoint(
                    path="/data/kpi/{kpi_id}/municipality/{municipality_id}/year/{year}",
                    operation_id="get_data",
                    required_dimensions=["kpi", "municipality", "year"],
                    response_schema="DataResponse",
                ),
            ],
        )

    def test_text_report_contains_dimensions(self):
        dims = self._make_dimensions()
        report = generate_live_report(dims)
        assert "kpi" in report
        assert "municipality" in report
        assert "5000" in report
        assert "290" in report
        assert "N00001" in report
        assert "Population" in report

    def test_text_report_shows_data_endpoints(self):
        dims = self._make_dimensions()
        report = generate_live_report(dims)
        assert "DATA ENDPOINTS" in report
        assert "get_data" in report
        assert "Required:" in report

    def test_json_report_valid(self):
        dims = self._make_dimensions()
        report = generate_live_json_report(dims)
        parsed = json.loads(report)
        assert len(parsed["dimensions"]) == 2
        assert parsed["dimensions"][0]["name"] == "kpi"
        assert parsed["dimensions"][0]["total_count"] == 5000

    def test_json_report_has_data_endpoints(self):
        dims = self._make_dimensions()
        report = generate_live_json_report(dims)
        parsed = json.loads(report)
        assert len(parsed["data_endpoints"]) == 1
        assert "kpi" in parsed["data_endpoints"][0]["required_dimensions"]


class TestLiveApiDimensionsModel:
    def test_dimension_names(self):
        dims = LiveApiDimensions(
            title="T",
            version="1",
            base_url="http://x",
            data_dimensions=[
                DataDimension(name="kpi", source_endpoint="/kpi"),
                DataDimension(name="municipality", source_endpoint="/municipality"),
            ],
        )
        assert dims.dimension_names == ["kpi", "municipality"]

    def test_total_dimension_values(self):
        dims = LiveApiDimensions(
            title="T",
            version="1",
            base_url="http://x",
            data_dimensions=[
                DataDimension(name="kpi", source_endpoint="/kpi", total_count=100),
                DataDimension(name="muni", source_endpoint="/muni", total_count=50),
            ],
        )
        assert dims.total_dimension_values == 150

    def test_total_values_from_samples(self):
        dims = LiveApiDimensions(
            title="T",
            version="1",
            base_url="http://x",
            data_dimensions=[
                DataDimension(
                    name="kpi",
                    source_endpoint="/kpi",
                    sample_values=[DataDimensionValue(id="1"), DataDimensionValue(id="2")],
                ),
            ],
        )
        assert dims.total_dimension_values == 2
