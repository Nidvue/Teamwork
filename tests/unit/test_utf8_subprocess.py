"""Every parsed-text subprocess reader decodes UTF-8 explicitly.

A ``text=True`` call with no ``encoding=`` decodes with the host locale. On a
stock Windows host that is cp1252, which has no mapping for some UTF-8
continuation bytes: the reader thread raises ``UnicodeDecodeError``, the
subprocess result's ``stdout`` becomes ``None``, and the caller fails far from
the command that caused it. T-0004 and T-0006 fixed the readers under
``src/teamwork``; T-0008 fixed the two ``scripts`` trees. This file drives one
representative reader with a value that breaks cp1252 and guards the AST of both
trees so a new reader cannot be added without naming its encoding.

Owner: developer. Layer: unit. Area: utf8.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

from teamwork import names

ROOT = Path(__file__).resolve().parents[2]
SCAN_ROOTS = (ROOT / "src" / "teamwork", ROOT / "scripts")

NON_ASCII = "\u8001"
EMAIL = "lao@example.com"
SUBPROCESS_CALLS = {"run", "Popen", "check_output", "call", "check_call"}


def breaks_the_host_locale(text: str) -> bool:
    """Whether ``text``'s UTF-8 bytes contain a byte cp1252 cannot decode."""
    try:
        text.encode("utf-8").decode("cp1252")
    except UnicodeDecodeError:
        return True
    return False


def make_repo(tmp_path: Path, name: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", name], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", EMAIL], check=True)
    return repo


def test_a_non_ascii_git_config_value_is_read_as_utf8(tmp_path: Path) -> None:
    """`git config` emits the stored UTF-8 bytes; the reader must not assume cp1252."""
    assert breaks_the_host_locale(NON_ASCII), "the fixture must break the host locale"
    assert names.preset_identity(make_repo(tmp_path, NON_ASCII)) == (NON_ASCII, EMAIL)


def test_an_invalid_byte_is_replaced_instead_of_killing_the_reader(tmp_path: Path) -> None:
    """The stated policy is UTF-8 with ``errors="replace"``: a bad byte becomes U+FFFD."""
    repo = make_repo(tmp_path, "ok-name")
    config = repo / ".git" / "config"
    config.write_bytes(config.read_bytes().replace(b"name = ok-name", b"name = bad-\xff-name", 1))

    got = names.preset_identity(repo)

    assert got == ("bad-\ufffd-name", EMAIL)


def text_readers_without_encoding(tree: ast.Module) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "subprocess"
            and func.attr in SUBPROCESS_CALLS
        ):
            continue
        kwargs = {kw.arg: kw for kw in node.keywords if kw.arg}
        text = kwargs.get("text")
        if text is None or not isinstance(text.value, ast.Constant) or text.value.value is not True:
            continue
        if "encoding" not in kwargs:
            lines.append(node.lineno)
    return lines


def test_every_text_subprocess_reader_names_its_encoding() -> None:
    """A new ``text=True`` reader without ``encoding=`` reintroduces the host-locale crash."""
    offenders = {
        str(path.relative_to(ROOT)): text_readers_without_encoding(
            ast.parse(path.read_text(encoding="utf-8"))
        )
        for root in SCAN_ROOTS
        for path in sorted(root.rglob("*.py"))
    }
    found = {path: lines for path, lines in offenders.items() if lines}
    assert found == {}, f"text-mode subprocess readers without encoding=: {found}"
