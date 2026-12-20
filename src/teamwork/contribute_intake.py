"""Moderated intake and k-anonymous outcome rows for contributed mechanisms.

``intake`` is the receiving gate: the manifest must hash, the patch author must
pass the same E8 rule the exporter uses, and the patch may not delete a file or a
test, weaken a check, add a network call in a test or add an unpinned
dependency. A change to a gate surface needs an authorization recorded with the
intake row. ``outcome`` stores counts and public-key hashes only - never a
deployment name, path, host or person - and retires a mechanism that reports no
effect in K deployments.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import contribute, grades
from .config import DIR_RUNTIME
from .contribute import MECHANISM_ID_RE
from .contribute_consent import (
    CONTRIBUTIONS_DIR,
    Refused,
    load_policy,
    sha256_file,
    verify_file,
    verify_manifest_signature,
)
from .names import ROLE_DISPLAY, role_identity

INTAKE_DIR = "intake"
OUTCOMES_DIR = "outcomes"
RETIRED_DIR = "retired"
RESULTS = ("helped", "hurt", "none")
REQUIRED_BUNDLE_FILES = (
    "consent.json",
    "contribution.patch",
    "contribution.patch.sig",
    "mechanism.yaml",
    "public_key.pub",
)
_KEY_RE = re.compile(r"^[0-9a-f]{64}$")
_DELETE_MODE_RE = re.compile(r"^(?:deleted file mode|delete mode) \d+ (.+)$")
_DIFF_RE = re.compile(r"^diff --git a/(.+) b/(.+)$")
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_FROM_RE = re.compile(r"^(?:From|Author): (?P<name>.+) <(?P<email>[^<>]+)>\s*$")
_MBOX_RE = re.compile(r"^From [0-9a-f]{40} .*$", re.MULTILINE)
_CHANGE_RE = re.compile(
    r"^(?:@@ |Binary files |GIT binary patch|deleted file mode |delete mode "
    r"|new file mode |old mode |new mode |rename from |rename to )"
)
_NETWORK_RE = re.compile(r"\b(?:socket|urllib|requests|httpx)\b")
_ARRAY_START_RE = re.compile(r"^(?P<key>[A-Za-z0-9_.\"'-]+)\s*=\s*\[(?P<rest>.*)$")
_TABLE_RE = re.compile(r"^\[(?P<table>[^\]]+)\]$")
_SPEC_RE = re.compile(r"[\"']([^\"']+)[\"']")
_BOUND_RE = re.compile(r"(==|>=|<=|~=|!=|>|<|@)")
_RULE_CODE_RE = re.compile(r"^[A-Z]{1,3}\d{2,4}$")


def contributions(root: Path) -> Path:
    return root / DIR_RUNTIME / CONTRIBUTIONS_DIR


def intake_path(root: Path, mechanism: str) -> Path:
    return contributions(root) / INTAKE_DIR / f"{mechanism}.json"


def outcomes_path(root: Path, mechanism: str) -> Path:
    return contributions(root) / OUTCOMES_DIR / f"{mechanism}.json"


def retirement_path(root: Path, mechanism: str) -> Path:
    return contributions(root) / RETIRED_DIR / f"{mechanism}.json"


def is_retired(root: Path, mechanism: str) -> bool:
    return retirement_path(root, mechanism).is_file()


def _parse_mechanism_yaml(text: str) -> tuple[dict, bool]:
    """Parse the deterministic JSON-scalar YAML emitted by ``contribute.render``."""
    record: dict = {}
    section: str | None = None
    exportable: bool | None = None
    for raw_line in _lf(text).splitlines():
        if not raw_line.strip():
            continue
        if raw_line.startswith("  "):
            if section is None or ":" not in raw_line:
                raise Refused("mechanism.yaml has invalid indentation")
            subkey, subraw = raw_line.strip().split(":", 1)
            subkey = subkey.strip()
            subval = subraw.strip()
            if not subkey or not subval or subkey in record[section]:
                raise Refused(f"mechanism.yaml has invalid nested key '{subkey}'")
            try:
                record[section][subkey] = json.loads(subval)
            except ValueError as exc:
                raise Refused(f"mechanism.yaml has invalid value for '{section}.{subkey}'") from exc
            continue
        section = None
        if ":" not in raw_line:
            raise Refused("mechanism.yaml has a malformed line")
        key, raw_val = raw_line.split(":", 1)
        key = key.strip()
        val = raw_val.strip()
        if not key:
            raise Refused("mechanism.yaml has an empty key")
        if val == "":
            if key in record or key == "exportable":
                raise Refused(f"mechanism.yaml has invalid section '{key}'")
            record[key] = {}
            section = key
            continue
        try:
            parsed = json.loads(val)
        except ValueError as exc:
            raise Refused(f"mechanism.yaml has invalid value for '{key}'") from exc
        if key == "exportable":
            if exportable is not None:
                raise Refused("mechanism.yaml duplicates field 'exportable'")
            if not isinstance(parsed, bool):
                raise Refused("mechanism.yaml exportable must be a boolean")
            exportable = parsed
            continue
        if key in record:
            raise Refused(f"mechanism.yaml duplicates field '{key}'")
        record[key] = parsed
    if exportable is None:
        raise Refused("mechanism.yaml is missing exportable")
    return record, exportable


def _reconstruct_mechanism_yaml(patch_text: str) -> str | None:
    """Reconstruct ``mechanism.yaml`` from unified diff sections in ``patch_text`` if touched."""
    file_lines: list[str] | None = None
    has_trailing_nl = True
    touched = False
    in_section = False
    section_is_new = False
    section_has_hunk = False
    section_from_other = False
    hunks: list[tuple[int, int, int, int, list[tuple[str, str]]]] = []
    current_hunk: tuple[int, int, int, int, list[tuple[str, str]]] | None = None

    def _finish_section() -> None:
        nonlocal file_lines, has_trailing_nl, in_section, section_is_new
        nonlocal section_has_hunk, section_from_other, hunks, current_hunk
        if not in_section:
            return
        if current_hunk is not None:
            hunks.append(current_hunk)
            current_hunk = None
        if section_from_other and not section_has_hunk:
            raise Refused("contribution.patch renames or copies another file to mechanism.yaml")
        if section_is_new:
            file_lines = []
            has_trailing_nl = True
        if hunks:
            if file_lines is None:
                if hunks[0][0] == 0 and hunks[0][1] == 0:
                    file_lines = []
                    has_trailing_nl = True
                else:
                    raise Refused(
                        "contribution.patch modifies mechanism.yaml without a verifiable base"
                    )
            for old_start, old_count, _new_start, new_count, entries in hunks:
                if old_start == 0 and old_count == 0:
                    new_block: list[str] = []
                    block_trailing_nl = True
                    for tag, text in entries:
                        if tag == "+":
                            new_block.append(text)
                            block_trailing_nl = True
                        elif tag == "\\":
                            if new_block:
                                block_trailing_nl = False
                        else:
                            raise Refused("contribution.patch has an invalid mechanism.yaml hunk")
                    if len(new_block) != new_count:
                        raise Refused("contribution.patch has a truncated mechanism.yaml hunk")
                    file_lines = new_block
                    has_trailing_nl = block_trailing_nl
                    continue
                idx = old_start - 1
                if idx < 0:
                    raise Refused("contribution.patch has an invalid mechanism.yaml hunk header")
                replacement: list[str] = []
                last_tag = ""
                block_trailing_nl = has_trailing_nl
                consumed_old = 0
                produced_new = 0
                for tag, text in entries:
                    if tag == "\\":
                        if last_tag in ("+", " "):
                            block_trailing_nl = False
                        continue
                    if tag == " ":
                        if idx >= len(file_lines) or file_lines[idx] != text:
                            raise Refused("contribution.patch mechanism.yaml hunk mismatch")
                        replacement.append(text)
                        idx += 1
                        consumed_old += 1
                        produced_new += 1
                        last_tag = tag
                    elif tag == "-":
                        if idx >= len(file_lines) or file_lines[idx] != text:
                            raise Refused("contribution.patch mechanism.yaml hunk mismatch")
                        idx += 1
                        consumed_old += 1
                        last_tag = tag
                    elif tag == "+":
                        replacement.append(text)
                        produced_new += 1
                        last_tag = tag
                    else:
                        raise Refused("contribution.patch has an invalid mechanism.yaml hunk")
                if consumed_old != old_count or produced_new != new_count:
                    raise Refused("contribution.patch has a truncated mechanism.yaml hunk")
                at_eof = idx == len(file_lines)
                file_lines = file_lines[: old_start - 1] + replacement + file_lines[idx:]
                if at_eof:
                    has_trailing_nl = block_trailing_nl
        in_section = False
        section_is_new = False
        section_has_hunk = False
        section_from_other = False
        hunks = []

    for line in _lf(patch_text).splitlines():
        diff_match = _DIFF_RE.match(line)
        if diff_match is not None:
            _finish_section()
            src_path, dst_path = diff_match.group(1), diff_match.group(2)
            if dst_path == "mechanism.yaml":
                touched = True
                in_section = True
                section_from_other = src_path != "mechanism.yaml"
            continue
        if not in_section:
            continue
        if line == "-- ":
            _finish_section()
            continue
        if line.startswith("new file mode "):
            section_is_new = True
            section_from_other = False
            continue
        if line.startswith("--- /dev/null"):
            section_is_new = True
            section_from_other = False
            continue
        if line.startswith(("Binary files ", "GIT binary patch")):
            raise Refused("contribution.patch modifies mechanism.yaml in binary form")
        if line.startswith("@@ "):
            hunk_match = _HUNK_RE.match(line)
            if hunk_match is None:
                raise Refused("contribution.patch has an invalid mechanism.yaml hunk header")
            if current_hunk is not None:
                hunks.append(current_hunk)
            old_start = int(hunk_match.group(1))
            old_count = int(hunk_match.group(2)) if hunk_match.group(2) is not None else 1
            new_start = int(hunk_match.group(3))
            new_count = int(hunk_match.group(4)) if hunk_match.group(4) is not None else 1
            current_hunk = (old_start, old_count, new_start, new_count, [])
            section_has_hunk = True
            continue
        if current_hunk is None:
            continue
        if line.startswith("\\"):
            current_hunk[4].append(("\\", line[1:]))
        elif line.startswith("+"):
            current_hunk[4].append(("+", line[1:]))
        elif line.startswith("-"):
            current_hunk[4].append(("-", line[1:]))
        elif line.startswith(" "):
            current_hunk[4].append((" ", line[1:]))

    _finish_section()
    if not touched:
        return None
    if file_lines is None:
        return ""
    body = "\n".join(file_lines)
    if file_lines and has_trailing_nl:
        return body + "\n"
    return body


def verify_manifest(bundle: Path) -> tuple:
    manifest_path = bundle / "manifest.json"
    if not manifest_path.is_file():
        raise Refused(f"no manifest.json in {bundle}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise Refused(f"manifest.json is not valid JSON: {exc}") from exc
    if not isinstance(manifest, dict):
        raise Refused("manifest.json must be a JSON object")
    raw_version = manifest.get("manifest_version", 1)
    if isinstance(raw_version, bool) or not isinstance(raw_version, int) or raw_version < 1:
        raise Refused("manifest.json has an invalid manifest_version")
    manifest_sig = manifest.get("manifest_sig")
    if raw_version >= 2 and (not isinstance(manifest_sig, str) or not manifest_sig.strip()):
        raise Refused("manifest.json is missing required manifest_sig")
    if manifest_sig is not None and (not isinstance(manifest_sig, str) or not manifest_sig.strip()):
        raise Refused("manifest.json has an invalid manifest_sig")
    mechanism = str(manifest.get("mechanism_id", ""))
    if MECHANISM_ID_RE.fullmatch(mechanism) is None:
        raise Refused("manifest.json names no valid mechanism id")
    files = manifest.get("files")
    if not isinstance(files, dict):
        raise Refused("manifest.json files must be a JSON object")
    for required in REQUIRED_BUNDLE_FILES:
        if required not in files:
            raise Refused(f"manifest.json does not hash {required}")
    for name, digest in files.items():
        if (
            not isinstance(name, str)
            or not name
            or name in (".", "..")
            or "/" in name
            or "\\" in name
            or Path(name).name != name
        ):
            raise Refused(f"manifest.json names a path outside the bundle: {name}")
        if not isinstance(digest, str) or _KEY_RE.fullmatch(digest) is None:
            raise Refused(f"manifest.json has an invalid digest for {name}")
        target = bundle / name
        if target.is_symlink() or not target.is_file():
            raise Refused(f"the bundle is missing {name}")
        if sha256_file(target) != digest:
            raise Refused(f"manifest hash mismatch for {name}")
    try:
        consent = json.loads((bundle / "consent.json").read_text(encoding="utf-8"))
    except ValueError as exc:
        raise Refused(f"consent.json is not valid JSON: {exc}") from exc
    if not isinstance(consent, dict):
        raise Refused("consent.json must be a JSON object")
    consent_key = consent.get("deployment_public_key")
    if not isinstance(consent_key, str) or _KEY_RE.fullmatch(consent_key) is None:
        raise Refused("consent.json names no valid deployment_public_key")
    if consent.get("mechanism_id") != mechanism:
        raise Refused("consent.json names another mechanism")
    actual_key_hash = sha256_file(bundle / "public_key.pub")
    if actual_key_hash != consent_key:
        raise Refused("public_key.pub does not match consent deployment_public_key")
    if manifest_sig is not None:
        if (
            verify_manifest_signature(
                bundle / "public_key.pub",
                manifest,
                manifest_sig,
                consent_key,
            )
            is not True
        ):
            raise Refused("manifest.json signature verification failed")
    mechanism_text = (bundle / "mechanism.yaml").read_text(encoding="utf-8")
    mechanism_record, exportable = _parse_mechanism_yaml(mechanism_text)
    try:
        validated = contribute.validate(mechanism_record)
    except contribute.SchemaError as exc:
        raise Refused(f"mechanism.yaml failed schema validation: {exc}") from exc
    if validated["mechanism_id"] != mechanism:
        raise Refused("mechanism.yaml mechanism_id does not match manifest.json")
    if not exportable:
        raise Refused("mechanism.yaml is not marked exportable")
    if (
        verify_file(
            bundle / "public_key.pub",
            bundle / "contribution.patch",
            bundle / "contribution.patch.sig",
            consent_key,
        )
        is not True
    ):
        raise Refused("contribution.patch signature verification failed")
    patch_text = (bundle / "contribution.patch").read_text(encoding="utf-8")
    reconstructed = _reconstruct_mechanism_yaml(patch_text)
    if reconstructed is not None and _lf(reconstructed) != _lf(mechanism_text):
        raise Refused("mechanism.yaml does not match contribution.patch")
    return manifest, files


_SIMPLE_ESCAPES = {
    "\\": ord("\\"),
    '"': ord('"'),
    "a": ord("\a"),
    "b": ord("\b"),
    "f": ord("\f"),
    "n": ord("\n"),
    "r": ord("\r"),
    "t": ord("\t"),
    "v": ord("\v"),
}


def _parse_c_quoted(text: str, pos: int) -> tuple[str, int]:
    if pos >= len(text) or text[pos] != '"':
        raise Refused("malformed quoted path in patch header")
    out = bytearray()
    idx = pos + 1
    while idx < len(text):
        char = text[idx]
        if char == '"':
            try:
                return out.decode("utf-8"), idx + 1
            except UnicodeDecodeError as exc:
                raise Refused("invalid UTF-8 in quoted patch header path") from exc
        if char == "\\":
            idx += 1
            if idx >= len(text):
                raise Refused("unterminated escape in quoted patch header path")
            esc = text[idx]
            if esc in _SIMPLE_ESCAPES:
                out.append(_SIMPLE_ESCAPES[esc])
                idx += 1
                continue
            if "0" <= esc <= "7":
                end = idx + 1
                while end < len(text) and end < idx + 3 and "0" <= text[end] <= "7":
                    end += 1
                value = int(text[idx:end], 8)
                if value > 255:
                    raise Refused("out-of-range octal escape in quoted patch header path")
                out.append(value)
                idx = end
                continue
            raise Refused(f"unsupported escape '\\{esc}' in quoted patch header path")
        out.extend(char.encode("utf-8"))
        idx += 1
    raise Refused("unterminated quoted path in patch header")


def _strip_diff_prefix(raw: str, prefix: str) -> str:
    if raw == "/dev/null":
        return raw
    if not raw.startswith(prefix) or len(raw) <= len(prefix):
        raise Refused(f"malformed diff --git header path: {raw!r}")
    return raw[len(prefix) :]


def _parse_diff_git_header(line: str) -> tuple[str, str]:
    rest = line[len("diff --git ") :]
    if rest.startswith('"'):
        raw_src, idx = _parse_c_quoted(rest, 0)
        if idx >= len(rest) or rest[idx] != " ":
            raise Refused("malformed diff --git header separator")
        tail = rest[idx + 1 :]
        if tail.startswith('"'):
            raw_dst, end = _parse_c_quoted(tail, 0)
            if end != len(tail):
                raise Refused("unexpected trailing content in diff --git header")
        else:
            if not tail or '"' in tail:
                raise Refused("malformed destination path in diff --git header")
            raw_dst = tail
        return _strip_diff_prefix(raw_src, "a/"), _strip_diff_prefix(raw_dst, "b/")
    quote_sep = rest.find(' "')
    if quote_sep != -1:
        raw_src = rest[:quote_sep]
        raw_dst, end = _parse_c_quoted(rest, quote_sep + 1)
        if end != len(rest):
            raise Refused("unexpected trailing content in diff --git header")
        return _strip_diff_prefix(raw_src, "a/"), _strip_diff_prefix(raw_dst, "b/")
    if '"' in rest:
        raise Refused("malformed quoting in diff --git header")
    match = _DIFF_RE.match(line)
    if match is None:
        if rest.startswith("/dev/null b/") and len(rest) > len("/dev/null b/"):
            return "/dev/null", rest[len("/dev/null b/") :]
        if rest.startswith("a/") and rest.endswith(" /dev/null"):
            src = rest[2 : -len(" /dev/null")]
            if src:
                return src, "/dev/null"
        raise Refused(f"unparseable diff --git header: {line}")
    return match.group(1), match.group(2)


def _parse_rename_from(line: str) -> str:
    raw = line[len("rename from ") :]
    if not raw:
        raise Refused("empty rename from header in patch")
    if raw.startswith('"'):
        parsed, end = _parse_c_quoted(raw, 0)
        if end != len(raw) or not parsed:
            raise Refused("malformed quoted rename from header in patch")
        return parsed
    if '"' in raw:
        raise Refused("malformed quoting in rename from header in patch")
    return raw


def patch_sections(patch_text: str) -> list:
    """The facts intake needs, parsed from the unified diff itself.

    ``git apply`` is not consulted: its line-ending handling differs between
    platforms, and a CRLF or unterminated patch made Windows report ``corrupt
    patch`` where Linux parsed the same bytes. Counting the ``+`` and ``-`` lines
    of each ``diff --git`` section gives what ``--numstat`` gave, and the
    ``deleted file mode`` header gives what ``--summary`` gave.
    """
    sections: list = []
    current: dict | None = None
    for line in _lf(patch_text).splitlines():
        if line.startswith("diff --git "):
            src_path, dst_path = _parse_diff_git_header(line)
            current = {
                "path": dst_path,
                "src_path": src_path,
                "rename_from": None,
                "added": [],
                "removed": [],
                "lines": [],
                "deleted": False,
                "readable": False,
            }
            sections.append(current)
        elif current is not None:
            if line == "-- ":
                current = None
                continue
            if _CHANGE_RE.match(line) is not None:
                current["readable"] = True
            if line.startswith("rename from "):
                current["rename_from"] = _parse_rename_from(line)
            if _DELETE_MODE_RE.match(line.strip()) is not None:
                current["deleted"] = True
            elif line.startswith("+++ /dev/null"):
                current["deleted"] = True
            if line.startswith("@@"):
                current["lines"].append(("hunk", line))
            elif line.startswith("\\"):
                continue
            elif line.startswith("+++") or line.startswith("---"):
                continue
            elif line.startswith("+"):
                current["added"].append(line[1:])
                current["lines"].append(("+", line[1:]))
            elif line.startswith("-"):
                current["removed"].append(line[1:])
                current["lines"].append(("-", line[1:]))
            elif line.startswith(" "):
                current["lines"].append((" ", line[1:]))
    return sections


def _lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def deleted_files(patch_text: str) -> list:
    deleted: list[str] = []
    for section in patch_sections(patch_text):
        src = section["src_path"]
        dst = section["path"]
        rename_from = section["rename_from"]
        if rename_from:
            deleted.append(rename_from)
        if src != "/dev/null" and src != dst:
            deleted.append(src)
        if section["deleted"]:
            deleted.append(src if src != "/dev/null" else dst)
    return list(dict.fromkeys(deleted))


def changed_rows(patch_text: str, deleted: list) -> list:
    gone = set(deleted)
    rows: list = []
    for section in patch_sections(patch_text):
        src = section["src_path"]
        dst = section["path"]
        rows.append(
            (
                dst,
                len(section["added"]),
                len(section["removed"]),
                dst in gone,
            )
        )
        if src and src != "/dev/null" and src != dst:
            rows.append((src, 0, len(section["removed"]), src in gone))
        rename_from = section["rename_from"]
        if rename_from and rename_from not in (src, dst, "/dev/null"):
            rows.append((rename_from, 0, 0, rename_from in gone))
    return rows


def _package(spec: str) -> str:
    return re.split(r"[<>=!~\[;@ ]", spec.strip(), maxsplit=1)[0].lower()


def _pinned(spec: str) -> bool:
    return _BOUND_RE.search(spec) is not None


def _check_spec(spec: str, added: bool, removed_bounds: dict) -> None:
    if not added or not spec.strip() or _pinned(spec):
        return
    package = _package(spec)
    if removed_bounds.get(package):
        raise Refused(f"the patch removes a version bound: {package}")
    raise Refused(f"the patch adds an unpinned dependency: {spec}")


def check_requirements(path: str, lines: list) -> None:
    name = Path(path).name
    if name != "requirements.txt" and not (
        name.startswith("requirements") and name.endswith(".txt")
    ):
        return
    removed_bounds: dict = {}
    for sign, text in lines:
        if sign not in ("+", "-"):
            continue
        spec = text.split("#", 1)[0].strip()
        if not spec or spec.startswith("-"):
            continue
        if sign == "-":
            removed_bounds[_package(spec)] = _pinned(spec)
            continue
        _check_spec(spec, True, removed_bounds)


def _dependency_table(table: str) -> bool:
    return table in ("project", "project.optional-dependencies")


def _dependency_key(table: str, key: str) -> bool:
    return table == "project.optional-dependencies" or key == "dependencies"


def _entry_spec(text: str) -> str | None:
    """A quoted array entry line, e.g. ``  "requests>=2",``; paths are not entries."""
    stripped = text.strip()
    if not stripped or stripped.startswith("#"):
        return None
    match = re.match(r"^([\"'])(?P<spec>[^\"']+)\1\s*(?P<tail>,|\])", stripped)
    if match is None or match.group("tail") not in (",", "]"):
        return None
    spec = match.group("spec").strip()
    low = spec.lower()
    if _RULE_CODE_RE.match(spec):
        return None
    if low.startswith(("-e ", "file:", ".")) or low.startswith("/"):
        return None
    return spec


def _removed_bounds(lines: list) -> dict:
    bounds: dict = {}
    for sign, text in lines:
        if sign != "-":
            continue
        for spec in _SPEC_RE.findall(text):
            package = _package(spec)
            bounds[package] = bounds.get(package, False) or _pinned(spec)
    return bounds


def check_pyproject(lines: list) -> None:
    """Catch an unpinned entry even when the table header and opener are outside the hunk.

    A hunk that shows only indented quoted entries carries no ``[project]`` or
    ``dependencies = [`` line, so the table is unknown; the entry shape is then
    the signal. Removed bounds are collected first over the whole section, so a
    downgrade is caught whatever order the hunk lists its lines in.
    """
    table = ""
    inside = False
    removed_bounds = _removed_bounds(lines)
    for sign, text in lines:
        stripped = text.strip()
        if sign != "-":
            table_match = _TABLE_RE.match(stripped)
            if table_match is not None:
                table = table_match.group("table").strip()
                inside = False
                continue
        if sign == "-":
            continue
        if inside:
            chunk, closing = (stripped.split("]", 1) + [""])[:2]
            for spec in _SPEC_RE.findall(chunk):
                _check_spec(spec, True, removed_bounds)
            if closing:
                inside = False
            continue
        start = _ARRAY_START_RE.match(stripped)
        if start is not None:
            key = start.group("key").strip("\"'")
            known = _dependency_table(table) and _dependency_key(table, key)
            dependency_line = not table and key == "dependencies"
            if known or dependency_line:
                rest = start.group("rest")
                if "]" in rest:
                    for spec in _SPEC_RE.findall(rest.split("]", 1)[0]):
                        _check_spec(spec, True, removed_bounds)
                else:
                    inside = True
                    for spec in _SPEC_RE.findall(rest):
                        _check_spec(spec, True, removed_bounds)
                continue
        entry = _entry_spec(stripped) if not table else None
        if entry is not None:
            _check_spec(entry, True, removed_bounds)


def check_patch_text(patch_text: str, authorization: str) -> str:
    """Return the applied authorization (empty when none was needed), or raise."""
    patch_text = _lf(patch_text)
    sections = patch_sections(patch_text)
    if not sections or any(not section["readable"] for section in sections):
        raise Refused("the patch could not be read: no unified diff in the patch")
    gone = deleted_files(patch_text)
    if gone:
        raise Refused(f"the patch deletes a file: {gone[0]}")
    for section in sections:
        removed = set(re.findall(r"\bdef (test_\w+)", "\n".join(section["removed"])))
        added = set(re.findall(r"\bdef (test_\w+)", "\n".join(section["added"])))
        lost = sorted(removed - added)
        if lost:
            raise Refused(f"the patch deletes a test function without a replacement: {lost[0]}")
        removed_asserts = sum(1 for line in section["removed"] if re.search(r"\bassert\b", line))
        added_asserts = sum(1 for line in section["added"] if re.search(r"\bassert\b", line))
        if removed_asserts > added_asserts:
            raise Refused("the patch deletes an assertion without a replacement")
        if section["path"].startswith("tests/"):
            for line in section["added"]:
                match = _NETWORK_RE.search(line)
                if match is not None:
                    raise Refused(f"the patch adds a network call in tests: {match.group(0)}")
        check_requirements(section["path"], section["lines"])
        if section["path"].endswith("pyproject.toml"):
            check_pyproject(section["lines"])
    rows = changed_rows(patch_text, gone)
    undo_cls, undo_why = grades.undo_class(rows)
    if undo_cls != "revert":
        if not authorization.strip():
            raise Refused(f"the patch touches a gate surface: {undo_why}; pass --authorize")
        return authorization
    return ""


def _patch_authors(patch_text: str) -> list:
    """``(display name, email, commit body)`` for every commit in the patch.

    ``format-patch`` writes one ``From <sha>`` separator per commit and the author
    in the ``From:``/``Author:`` header below it; the message body runs from the
    ``Subject:`` line to the ``---`` separator. Reading the header keeps E8 on the
    bytes the contributor sent - ``git am`` only added a platform-dependent way
    for the patch to fail before the identity was even looked at.
    """
    authors: list = []
    for chunk in _MBOX_RE.split(_lf(patch_text)):
        lines = chunk.splitlines()
        cut = next(
            (index for index, line in enumerate(lines) if line.startswith("diff --git ")),
            len(lines),
        )
        header = next((match for line in lines[:cut] if (match := _FROM_RE.match(line))), None)
        if header is None:
            continue
        body_start = next(
            (index + 1 for index, line in enumerate(lines[:cut]) if line.startswith("Subject:")),
            0,
        )
        body = "\n".join(line for line in lines[body_start:cut] if line != "---").strip("\n")
        authors.append((header.group("name").strip(), header.group("email").strip(), body))
    return authors


def _role_mailboxes() -> dict:
    return {role_identity(role)[1]: role_identity(role)[0] for role in ROLE_DISPLAY}


def check_identity(patch_text: str) -> None:
    """E8 on the patch headers: every commit author is the acting role mailbox."""
    from . import engine

    canonical = _role_mailboxes()
    authors = _patch_authors(patch_text)
    if not authors:
        raise Refused("the patch names no author")
    for name, email, body in authors:
        if email not in canonical:
            raise Refused("E8: the patch author or committer is not a role mailbox")
        if not engine._matches_role_display(name, canonical[email]):
            raise Refused("E8: the patch author or committer is not a role mailbox")
        match = engine._RE_ACTING_ROLE.search(body)
        if match is None:
            match = engine._RE_ROLE_FIELD.search(body)
        if match is not None:
            declared = role_identity(engine.resolve_role(match.group(1)))
            if not engine._matches_role_display(name, declared[0]):
                raise Refused("E8: the patch author or committer is not a role mailbox")


def intake(root: Path, bundle: Path, authorization: str) -> int:
    try:
        manifest, _files = verify_manifest(bundle)
        mechanism = str(manifest["mechanism_id"])
        if is_retired(root, mechanism):
            raise Refused(f"{mechanism} is retired and cannot be taken again")
        patch_text = (bundle / "contribution.patch").read_text(encoding="utf-8")
        applied = check_patch_text(patch_text, authorization)
        check_identity(patch_text)
    except (OSError, ValueError, Refused) as exc:
        print(f"teamwork: contribute intake: {exc}", file=sys.stderr)
        return 1
    record = {
        "mechanism_id": mechanism,
        "bundle_manifest_sha256": sha256_file(bundle / "manifest.json"),
        "intake_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "verdict": "accepted",
        "authorization": applied,
    }
    target = intake_path(root, mechanism)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"contribute intake: {mechanism} accepted -> {target}")
    return 0


def outcome(root: Path, mechanism: str, result: str, deployments: int, keys: list) -> int:
    if MECHANISM_ID_RE.fullmatch(mechanism) is None:
        print(f"teamwork: contribute outcome: invalid mechanism id '{mechanism}'", file=sys.stderr)
        return 1
    if result not in RESULTS:
        print(
            f"teamwork: contribute outcome: --result must be one of {', '.join(RESULTS)}",
            file=sys.stderr,
        )
        return 1
    if deployments < 0:
        print("teamwork: contribute outcome: --deployments must be non-negative", file=sys.stderr)
        return 1
    for key in keys:
        if _KEY_RE.fullmatch(key) is None:
            print(
                "teamwork: contribute outcome: a deployment is named only by its public "
                f"key hash, got {key!r}",
                file=sys.stderr,
            )
            return 1
    try:
        policy = load_policy(root)
    except (OSError, ValueError) as exc:
        print(f"teamwork: contribute outcome: {exc}", file=sys.stderr)
        return 1
    row = {
        "mechanism_id": mechanism,
        "result": result,
        "deployments": deployments,
        "keys": sorted(set(keys)),
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    target = outcomes_path(root, mechanism)
    target.parent.mkdir(parents=True, exist_ok=True)
    history = []
    if target.is_file():
        loaded = json.loads(target.read_text(encoding="utf-8"))
        history = loaded if isinstance(loaded, list) else []
    history.append(row)
    target.write_text(json.dumps(history, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if result == "none" and deployments >= int(policy["k"]):
        marker = {
            "mechanism_id": mechanism,
            "retired_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "deployments": deployments,
            "policy_k": int(policy["k"]),
            "reason": "no observed effect in K deployments",
        }
        retired = retirement_path(root, mechanism)
        retired.parent.mkdir(parents=True, exist_ok=True)
        retired.write_text(json.dumps(marker, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"contribute outcome: {mechanism} retired after {deployments} deployment(s)")
        return 0
    print(f"contribute outcome: {mechanism} {result} at {deployments} deployment(s)")
    return 0


def audit(root: Path) -> int:
    """The T-0039 listing plus the intake and outcome rows."""
    from . import contribute_consent

    base = contributions(root)
    verdict = contribute_consent.audit(root)
    for record in sorted((base / INTAKE_DIR).glob("tw-m-*.json")):
        stamp = datetime.fromtimestamp(record.stat().st_mtime).date().isoformat()
        print(f"- intake {record.stem} sha256={sha256_file(record)} date={stamp}")
    for record in sorted((base / RETIRED_DIR).glob("tw-m-*.json")):
        print(f"- retired {record.stem} sha256={sha256_file(record)}")
    return verdict
