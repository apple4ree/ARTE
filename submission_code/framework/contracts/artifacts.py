from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from ..config import clean, now_utc, read_json, sha256_json, write_json


SCHEMA = "framework_artifact.v1"


class ArtifactError(ValueError):
    pass


def _identity(kind: str, parents: Mapping[str, str], payload: Mapping[str, Any]) -> str:
    return sha256_json({"schema": SCHEMA, "kind": kind, "parents": dict(sorted(parents.items())),
                        "payload": clean(payload)})[:20]


def create_artifact(kind: str, payload: Mapping[str, Any], *,
                    parents: Mapping[str, str] | None = None) -> dict[str, Any]:
    
    clean_payload = clean(dict(payload))
    clean_parents = {str(key): str(value) for key, value in sorted((parents or {}).items())}
    return {
        "schema": SCHEMA,
        "kind": str(kind),
        "artifact_id": _identity(str(kind), clean_parents, clean_payload),
        "created_at": now_utc(),
        "parents": clean_parents,
        "payload": clean_payload,
    }


def _validate(value: Mapping[str, Any], *, kind: str | None = None) -> dict[str, Any]:
    if value.get("schema") != SCHEMA:
        raise ArtifactError(f"Unknown artifact schema: {value.get('schema')!r}")
    if kind is not None and value.get("kind") != kind:
        raise ArtifactError(f"{kind} artifact is required, but {value.get('kind')!r} is")
    payload, parents = value.get("payload"), value.get("parents")
    if not isinstance(payload, Mapping) or not isinstance(parents, Mapping):
        raise ArtifactError("artifact payload or parents shape does not match")
    expected = _identity(str(value.get("kind")), {str(k): str(v) for k, v in parents.items()}, payload)
    if value.get("artifact_id") != expected:
        raise ArtifactError("artifact_id does not match the contents")
    return dict(value)


def write_artifact(path: Path, artifact: Mapping[str, Any]) -> dict[str, Any]:
    
    checked = _validate(artifact)
    write_json(Path(path), checked)
    return checked


def read_artifact(path: Path, *, kind: str | None = None) -> dict[str, Any]:
    return _validate(read_json(Path(path)), kind=kind)


def artifact_reference(artifact: Mapping[str, Any]) -> dict[str, str]:
    checked = _validate(artifact)
    return {"kind": str(checked["kind"]), "artifact_id": str(checked["artifact_id"])}
