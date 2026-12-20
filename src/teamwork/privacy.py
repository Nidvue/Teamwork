"""Credential and personal-identity masking helpers shared across records and ledger."""

from __future__ import annotations

import importlib.util
import re
import sys

from . import resources as _resources
from .names import personal_name_needles
from .records import install_mask

__all__ = [
    "CREDENTIAL_RULES",
    "REDACTED_IDENTITY",
    "_every_occurrence_is_a_path",
    "_mask_token",
    "_path_shaped",
    "_privacy_scan",
    "_quoted",
    "mask_personal_names",
    "mask_secret_shapes",
]

CREDENTIAL_RULES = (
    "private-key",
    "api-token",
    "env-secret",
    "json-secret",
    "high-entropy-secret",
    "personal-email",
    "private-domain",
)

_UNLOADED = object()
_PRIVACY_SCAN = _UNLOADED
_PRIVACY_WARNED = False

_MASK_TOKEN_CHARS = re.compile(r"[A-Za-z0-9._/+=-]+")
REDACTED_IDENTITY = "<redacted-identity>"


def _privacy_scan():  # noqa: ANN202
    """The shipped scanner module, imported from the bundle.

    Loaded by path with no ``sys.path`` change, so a bundled ``scripts/``
    directory can neither shadow the ``teamwork`` package nor leak into the
    process. ``None`` means the bundle is incomplete (an install that dropped
    ``scripts/``); the caller then records the text unmasked rather than guessing.

    A scanner that is present but *fails to load* is a different case: it is a
    defect, not an incomplete install, and silently returning ``None`` would
    switch credential masking off in every record the team writes. Such a load
    failure is therefore a hard error naming the scanner path and the exception;
    the cache is restored to ``_UNLOADED`` so the gate stays closed on every
    call. An installation without the scanner file keeps the reduced-function
    warning path described below.
    """
    global _PRIVACY_SCAN, _PRIVACY_WARNED
    if _PRIVACY_SCAN is not _UNLOADED:
        return _PRIVACY_SCAN
    path = _resources.asset("scripts") / "privacy_scan.py"
    _PRIVACY_SCAN = None
    if path.is_file():
        try:
            spec = importlib.util.spec_from_file_location("_teamwork_privacy_scan", path)
            if spec is not None and spec.loader is not None:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                _PRIVACY_SCAN = module
        except Exception as exc:  # noqa: BLE001
            if path.is_file():
                _PRIVACY_SCAN = _UNLOADED
                raise RuntimeError(
                    f"teamwork: privacy scanner {path} failed to load "
                    f"({type(exc).__name__}: {exc}); refusing to write records "
                    "with credential masking DISABLED"
                ) from exc
            _PRIVACY_SCAN = None
            if not _PRIVACY_WARNED:
                _PRIVACY_WARNED = True
                print(
                    f"teamwork: WARNING the privacy scanner {path} is not shipped "
                    "with this installation: credential masking is unavailable",
                    file=sys.stderr,
                )
    return _PRIVACY_SCAN


def _mask_token(text: str, index: int, length: int) -> str:
    """The whole token a match at ``index`` sits in (the gate's ``_TOKEN_CHARS``)."""
    for match in _MASK_TOKEN_CHARS.finditer(text):
        if match.start() <= index and index + length <= match.end():
            return match.group(0)
    return text[index : index + length]


def _path_shaped(token: str) -> bool:
    """Does this whole token read as a path, rather than as a credential?"""
    scanner = _privacy_scan()
    check = getattr(scanner, "_is_path_name", None)
    if scanner is None or check is None or "/" not in token:
        return False
    return bool(check(token.lstrip("./")))


def _every_occurrence_is_a_path(text: str, value: str) -> bool:
    """True when every occurrence of ``value`` sits inside a path-shaped token."""
    if not value:
        return True
    start = 0
    while True:
        index = text.find(value, start)
        if index < 0:
            return True
        if not _path_shaped(_mask_token(text, index, len(value))):
            return False
        start = index + len(value)


def mask_secret_shapes(text: str) -> str:
    """Rewrite a value the privacy gate would report, and nothing else."""
    if not text:
        return text
    scanner = _privacy_scan()
    if scanner is None:
        return text
    rules = [rule for rule in scanner.RULES if rule["id"] in CREDENTIAL_RULES]
    values: list[tuple[str, str]] = []
    for finding in scanner.scan_lines(text, "", "archive", rules, ()):
        value = finding.raw or ""
        if not value:
            continue
        rule = finding["rule"]
        values = [pair for pair in values if pair[0] != value]
        values.append((value, rule))
    for value, rule in sorted(values, key=lambda pair, /: -len(pair[0])):
        if rule == "high-entropy-secret" and _every_occurrence_is_a_path(text, value):
            continue
        text = text.replace(value, f"<redacted-{rule}>")
    return text


install_mask(mask_secret_shapes)


def mask_personal_names(text: str) -> str:
    """Rewrite the assembled personal-name shapes with a visible marker."""
    for needle in personal_name_needles():
        text = re.sub(re.escape(needle), REDACTED_IDENTITY, text, flags=re.IGNORECASE)
    return text


def _quoted(t: dict, field: str) -> str:
    """One quoted field of an archive entry, credential and identity shapes masked."""
    return mask_personal_names(mask_secret_shapes(t.get(field) or ""))
