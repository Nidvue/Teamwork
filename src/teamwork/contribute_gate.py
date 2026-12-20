"""The export gate E1..E5, fail-closed and offline.

E1 is the schema in ``contribute``; E2 closes the wording over the deployment
vocabulary; E3 rejects a token no upstream or consented deployment has seen;
E4 rejects any eight-word shingle of a private store; E5 applies the shipped
``privacy_scan.py`` rules. Any OSError, ValueError or missing store aborts.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import contribute
from .config import DIR_DOCS, DIR_ROLES, DIR_RUNTIME, F_KNOWLEDGE, F_LESSONS, F_TASKS

CONSENT_THRESHOLD = 3
SHINGLE_WORDS = 8
CONTRIBUTIONS_DIR = "Contributions"
CONSENT_DIR = "consent"


class GateFailure(RuntimeError):
    """A check failed and no draft may be written."""

    def __init__(self, check: str, message: str, report: list) -> None:
        super().__init__(f"{check} failed: {message}")
        self.check = check
        self.message = message
        self.report = report


def read_tokens(path: Path) -> list:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip()]


def vocabulary_hit(text: str, tokens: list) -> str | None:
    folded = text.casefold()
    for token in tokens:
        if token.casefold() in folded:
            return token
    return None


def consent_records(consent_dir: Path) -> list:
    if not consent_dir.exists():
        return []
    records = []
    for path in sorted(consent_dir.glob("*.json")):
        if path.name.endswith(".revoked.json"):
            continue
        if (consent_dir / f"{path.stem}.revoked.json").is_file():
            continue
        body = path.read_text(encoding="utf-8")
        data = json.loads(body)
        if not isinstance(data, dict):
            continue
        raw_deployment = data.get("deployment")
        if isinstance(raw_deployment, str) and raw_deployment.strip():
            deployment = raw_deployment.strip()
        else:
            raw_key = data.get("deployment_public_key")
            deployment = raw_key.strip() if isinstance(raw_key, str) and raw_key.strip() else ""
        if not deployment:
            continue
        records.append((deployment, body))
    return records


def rarity(text: str, upstream: list, consent_dir: Path) -> tuple:
    tokens = contribute.candidates(text)
    if not upstream:
        return False, "upstream corpus is empty"
    if not tokens:
        return True, ""
    records = consent_records(consent_dir)
    folded_corpus = {token.casefold() for token in upstream}
    for token in tokens:
        if token.casefold() in folded_corpus:
            continue
        seen = {deployment for deployment, body in records if token.casefold() in body.casefold()}
        if len(seen) < CONSENT_THRESHOLD:
            return False, (
                f"token '{token}' is not in the upstream corpus and appears in "
                f"{len(seen)} deployment consent record(s)"
            )
    return True, ""


def store_paths(root: Path, project: Path) -> list:
    knowledge = root / F_KNOWLEDGE
    if not knowledge.is_file():
        raise FileNotFoundError(f"missing private store {knowledge}")
    roles = root / DIR_ROLES
    if not roles.is_dir():
        raise FileNotFoundError(f"missing private store {roles}")
    docs = project.joinpath(*DIR_DOCS)
    if not docs.is_dir():
        raise FileNotFoundError(f"missing private store {docs}")
    paths = [knowledge]
    paths.extend(sorted(roles.glob(f"*/{F_LESSONS}")))
    paths.extend(sorted(roles.glob(f"*/{F_TASKS}")))
    paths.extend(sorted(docs.glob("*.md")))
    return paths


def shingles(text: str) -> set:
    words = contribute.words(text)
    return {
        tuple(words[index : index + SHINGLE_WORDS])
        for index in range(len(words) - SHINGLE_WORDS + 1)
    }


def containment(text: str, root: Path, project: Path) -> str | None:
    draft = shingles(text)
    if not draft:
        return None
    for path in store_paths(root, project):
        if draft & shingles(path.read_text(encoding="utf-8")):
            return str(path)
    return None


def privacy_findings(text: str, label: str) -> list:
    from .engine import _privacy_scan

    scanner = _privacy_scan()
    if scanner is None:
        raise RuntimeError("the shipped privacy_scan.py is missing")
    return list(scanner.scan_lines(text, label, "tree", scanner.RULES, []))


def evaluate(
    draft_path: Path, vocab_path: Path, corpus_path: Path, root: Path, project: Path
) -> dict:
    report: list = []
    try:
        draft = contribute.load_draft(draft_path)
        record = contribute.validate(draft)
    except (OSError, ValueError) as exc:
        raise GateFailure("E1 schema", str(exc), report) from exc
    report.append("E1 schema: pass")
    text = contribute.narrative_text(record)
    label = f"{DIR_RUNTIME}/{CONTRIBUTIONS_DIR}/{record['mechanism_id']}.yaml"
    try:
        tokens = read_tokens(vocab_path)
        if not tokens:
            raise ValueError("vocabulary file is empty")
        hit = vocabulary_hit(text, tokens)
    except (OSError, ValueError) as exc:
        raise GateFailure("E2 vocabulary", str(exc), report) from exc
    if hit is not None:
        raise GateFailure(
            "E2 vocabulary", f"token '{hit}' appears in the private vocabulary", report
        )
    report.append("E2 vocabulary: pass")
    consent_dir = root / DIR_RUNTIME / CONTRIBUTIONS_DIR / CONSENT_DIR
    try:
        exportable, reason = rarity(text, read_tokens(corpus_path), consent_dir)
    except (OSError, ValueError) as exc:
        raise GateFailure("E3 rarity", str(exc), report) from exc
    report.append(f"E3 rarity: {'pass' if exportable else f'unverified ({reason})'}")
    try:
        matched = containment(text, root, project)
    except (OSError, ValueError) as exc:
        raise GateFailure("E4 containment", str(exc), report) from exc
    if matched is not None:
        raise GateFailure("E4 containment", f"8-word shingle appears in {matched}", report)
    report.append("E4 containment: pass")
    try:
        findings = privacy_findings(text, label)
    except (OSError, ValueError, RuntimeError) as exc:
        raise GateFailure("E5 privacy", str(exc), report) from exc
    if findings:
        first = findings[0]
        raise GateFailure(
            "E5 privacy",
            f"rule '{first['rule']}' ({first['severity']}) at "
            f"{first.get('location') or first.get('path')}",
            report,
        )
    report.append("E5 privacy: pass")
    return {"record": record, "exportable": exportable, "report": report, "path": label}
