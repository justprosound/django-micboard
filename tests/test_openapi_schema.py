"""The v1 REST schema generates cleanly, so the committed OpenAPI file can be trusted."""

import pytest
from drf_spectacular.drainage import GENERATOR_STATS
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.validation import validate_schema


@pytest.mark.unit
def test_v1_schema_has_paths_and_no_warnings() -> None:
    GENERATOR_STATS.reset()
    schema = SchemaGenerator().get_schema(request=None, public=True)
    validate_schema(schema)

    assert schema["paths"]
    assert all(path.startswith("/api/v1/") for path in schema["paths"])
    assert not GENERATOR_STATS._warn_cache
    assert not GENERATOR_STATS._error_cache
