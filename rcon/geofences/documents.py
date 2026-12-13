"""One strict JSON contract for browser and CLI configuration editing."""

import json
import math

from pydantic import ValidationError


class DocumentError(ValueError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(e["message"] for e in errors))


def strict_json(document: str):
    if not isinstance(document, str) or len(document.encode("utf-8")) > 2 * 1024 * 1024:
        raise DocumentError(
            [{"path": "$", "message": "Expected JSON text, at most 2 MiB"}]
        )

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"Duplicate object key: {key}")
            result[key] = value
        return result

    def constant(value):
        raise ValueError(f"Non-finite number is not valid JSON: {value}")

    def number(value):
        parsed = float(value)
        if not math.isfinite(parsed):
            return constant(value)
        return parsed

    try:
        return json.loads(
            document,
            object_pairs_hook=pairs,
            parse_constant=constant,
            parse_float=number,
        )
    except json.JSONDecodeError as error:
        raise DocumentError(
            [
                {
                    "path": "$",
                    "message": error.msg,
                    "line": error.lineno,
                    "column": error.colno,
                }
            ]
        ) from error
    except (ValueError, RecursionError) as error:
        raise DocumentError([{"path": "$", "message": str(error)}]) from error


def validate_document(document: str, game: str):
    from rcon.user_config.geofences import GeoFenceUserConfig

    try:
        return GeoFenceUserConfig.model_validate(
            strict_json(document), context={"game": game}
        )
    except ValidationError as error:
        errors = []
        for item in error.errors(include_input=False, include_context=False):
            path = ""
            for key in item["loc"]:
                path += (
                    f"[{key}]"
                    if isinstance(key, int)
                    else ("." if path else "") + str(key)
                )
            errors.append({"path": path or "$", "message": item["msg"]})
        raise DocumentError(errors) from error
