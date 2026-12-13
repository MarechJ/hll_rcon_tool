"""The browser and CLI must accept the same strict, scoped documents."""

import json

import pytest

from rcon.geofences.documents import DocumentError, strict_json, validate_document


@pytest.mark.parametrize(
    "document",
    [
        '{"enabled":true,"enabled":false}',
        '{"x":NaN}',
        '{"x":Infinity}',
        "{/*comment*/}",
        '{"enabled":true,}',
    ],
)
def test_reject_nonstandard_json(document):
    with pytest.raises(DocumentError):
        validate_document(document, "hll")


def test_syntax_location_and_semantic_path():
    with pytest.raises(DocumentError) as error:
        strict_json('{\n  "enabled":\n}')
    assert error.value.errors[0]["line"] == 3
    assert error.value.errors[0]["column"] == 1
    with pytest.raises(DocumentError) as error:
        validate_document('{"poll_seconds":0}', "hll")
    assert error.value.errors[0]["path"] == "poll_seconds"


def test_validation_game_and_roles(boundary):
    protection = {
        "key": {"source": "manual", "protection_id": "test"},
        "label": "Test",
        "boundary": boundary.model_dump(mode="json"),
    }
    document = json.dumps({"manual": [protection]})
    assert validate_document(document, "hll").manual[0].key.source == "manual"
    with pytest.raises(DocumentError, match="game must match"):
        validate_document(document, "hllv")
    protection["exemptions"] = {"roles": ["made-up-role"]}
    with pytest.raises(DocumentError, match="Unknown exemption roles"):
        validate_document(json.dumps({"manual": [protection]}), "hll")


def test_runtime_objects_and_module_sources_cannot_be_imported(boundary):
    with pytest.raises(DocumentError):
        validate_document('{"requests":[],"overrides":[]}', "hll")
    with pytest.raises(DocumentError, match="source 'manual'"):
        validate_document(
            json.dumps(
                {
                    "manual": [
                        {
                            "key": {"source": "seeding", "protection_id": "mid"},
                            "label": "Mid",
                            "boundary": boundary.model_dump(mode="json"),
                        }
                    ]
                }
            ),
            "hll",
        )


def test_json_text_size_and_type_limit():
    for value in ({}, " " * (2 * 1024 * 1024 + 1)):
        with pytest.raises(DocumentError):
            strict_json(value)
