"""The mechanism record and its draft schema.

A mechanism is the only shape a deployment may export. It carries no field for
a project fact: every narrative field holds one sentence, and the identity is a
hash of the canonical body. This module owns the schema and the deterministic
YAML render; the export gate lives in ``contribute_gate``.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

MECHANISM_FIELDS = (
    "mechanism_id",
    "invariant",
    "trigger",
    "check",
    "preconditions",
    "boundary",
    "price",
    "security",
    "falsifier",
    "observed_in",
    "replaces",
    "synthetic_repro",
    "consent",
)
REQUIRED_FIELDS = tuple(name for name in MECHANISM_FIELDS if name != "mechanism_id")
BOUNDARY_KEYS = ("empty", "duplicate", "concurrent", "failure")
OBSERVED_KEYS = ("deployments", "domains", "stacks")
CONSENT_KEYS = ("deployment", "granted_at", "policy_version")
NARRATIVE_FIELDS = ("invariant", "trigger", "check", "price", "security", "falsifier")
SIZE_CAP = 4096
MECHANISM_ID_RE = re.compile(r"^tw-m-[0-9a-f]{12}$")
_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*")
_TERMINAL_RE = re.compile(r"[.!?](?=\s|$)")
_DIGITS_RE = re.compile(r"[0-9]")


class SchemaError(ValueError):
    """The draft does not fit the mechanism schema."""


def canonical_body(record: dict) -> str:
    body = {name: record[name] for name in MECHANISM_FIELDS if name != "mechanism_id"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def mechanism_id(record: dict) -> str:
    digest = hashlib.sha256(canonical_body(record).encode("utf-8")).hexdigest()
    return f"tw-m-{digest[:12]}"


def load_draft(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError(f"cannot read the draft {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise SchemaError("the draft must be a JSON object")
    return data


def one_sentence(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    matches = list(_TERMINAL_RE.finditer(stripped))
    if not matches:
        return True
    return len(matches) == 1 and matches[0].end() == len(stripped)


def _text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SchemaError(f"field '{name}' must be a non-empty string")
    if "```" in value or "\n" in value or "\r" in value:
        raise SchemaError(f"field '{name}' contains a code block")
    return value


def _sentence(value, name: str) -> str:
    text = _text(value, name)
    if not one_sentence(text):
        raise SchemaError(f"field '{name}' has more than one sentence")
    return text


def _string_list(value, name: str, strict_sentence: bool) -> list:
    if not isinstance(value, list) or not value:
        raise SchemaError(f"field '{name}' must be a non-empty list")
    check = _sentence if strict_sentence else _text
    return [check(item, f"{name}[]") for item in value]


def _require_mapping(value, name: str, keys: tuple) -> dict:
    if not isinstance(value, dict):
        raise SchemaError(f"field '{name}' must be a mapping")
    unknown = sorted(set(value) - set(keys))
    if unknown:
        raise SchemaError(f"field '{name}' has unknown key '{unknown[0]}'")
    missing = [key for key in keys if key not in value]
    if missing:
        raise SchemaError(f"field '{name}' is missing key '{missing[0]}'")
    return value


def validate(draft: dict) -> dict:
    unknown = sorted(set(draft) - set(MECHANISM_FIELDS))
    if unknown:
        raise SchemaError(f"unknown field '{unknown[0]}'")
    missing = [name for name in REQUIRED_FIELDS if name not in draft]
    if missing:
        raise SchemaError(f"missing field '{missing[0]}'")
    record: dict = {}
    for name in ("invariant", "trigger", "check", "price", "security", "falsifier"):
        record[name] = _sentence(draft[name], name)
    record["preconditions"] = _string_list(draft["preconditions"], "preconditions", True)
    boundary = _require_mapping(draft["boundary"], "boundary", BOUNDARY_KEYS)
    record["boundary"] = {key: _sentence(boundary[key], f"boundary.{key}") for key in BOUNDARY_KEYS}
    observed = _require_mapping(draft["observed_in"], "observed_in", OBSERVED_KEYS)
    deployments = observed["deployments"]
    if isinstance(deployments, bool) or not isinstance(deployments, int) or deployments < 0:
        raise SchemaError("field 'observed_in.deployments' must be a non-negative integer")
    record["observed_in"] = {
        "deployments": deployments,
        "domains": _string_list(observed["domains"], "observed_in.domains", False),
        "stacks": _string_list(observed["stacks"], "observed_in.stacks", False),
    }
    record["replaces"] = _text(draft["replaces"], "replaces")
    record["synthetic_repro"] = _sentence(draft["synthetic_repro"], "synthetic_repro")
    consent = _require_mapping(draft["consent"], "consent", CONSENT_KEYS)
    record["consent"] = {
        "deployment": _text(consent["deployment"], "consent.deployment"),
        "granted_at": _text(consent["granted_at"], "consent.granted_at"),
        "policy_version": consent["policy_version"],
    }
    if isinstance(record["consent"]["policy_version"], bool) or not isinstance(
        record["consent"]["policy_version"], int
    ):
        raise SchemaError("field 'consent.policy_version' must be an integer")
    record["mechanism_id"] = mechanism_id(record)
    supplied = draft.get("mechanism_id")
    if supplied is not None and supplied != record["mechanism_id"]:
        raise SchemaError("field 'mechanism_id' does not match the canonical body")
    size = len(
        json.dumps(draft, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    if size > SIZE_CAP:
        raise SchemaError(f"draft is {size} bytes (cap {SIZE_CAP})")
    return record


def narrative_text(record: dict) -> str:
    parts = [record[name] for name in NARRATIVE_FIELDS]
    parts.extend(record["preconditions"])
    parts.extend(record["boundary"].values())
    parts.append(record["replaces"])
    parts.append(record["synthetic_repro"])
    parts.extend(record["observed_in"]["domains"])
    parts.extend(record["observed_in"]["stacks"])
    return "\n".join(str(part) for part in parts)


def candidates(text: str) -> list:
    seen = []
    for token in _TOKEN_RE.findall(text):
        if len(token) < 3:
            continue
        shaped = _DIGITS_RE.search(token) or token != token.lower() or "_" in token or "-" in token
        if shaped and token not in seen:
            seen.append(token)
    return seen


def words(text: str) -> list:
    return re.findall(r"[a-z0-9]+", text.casefold())


def _scalar(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def render(record: dict, exportable: bool) -> str:
    lines = [
        f"mechanism_id: {_scalar(record['mechanism_id'])}",
        f"invariant: {_scalar(record['invariant'])}",
        f"trigger: {_scalar(record['trigger'])}",
        f"check: {_scalar(record['check'])}",
        f"preconditions: [{', '.join(_scalar(item) for item in record['preconditions'])}]",
        "boundary:",
    ]
    lines.extend(f"  {key}: {_scalar(record['boundary'][key])}" for key in BOUNDARY_KEYS)
    lines.append(f"price: {_scalar(record['price'])}")
    lines.append(f"security: {_scalar(record['security'])}")
    lines.append(f"falsifier: {_scalar(record['falsifier'])}")
    lines.append("observed_in:")
    lines.append(f"  deployments: {record['observed_in']['deployments']}")
    for key in ("domains", "stacks"):
        values = ", ".join(_scalar(item) for item in record["observed_in"][key])
        lines.append(f"  {key}: [{values}]")
    lines.append(f"replaces: {_scalar(record['replaces'])}")
    lines.append(f"synthetic_repro: {_scalar(record['synthetic_repro'])}")
    lines.append("consent:")
    lines.append(f"  deployment: {_scalar(record['consent']['deployment'])}")
    lines.append(f"  granted_at: {_scalar(record['consent']['granted_at'])}")
    lines.append(f"  policy_version: {record['consent']['policy_version']}")
    lines.append(f"exportable: {'true' if exportable else 'false'}")
    return "\n".join(lines) + "\n"
