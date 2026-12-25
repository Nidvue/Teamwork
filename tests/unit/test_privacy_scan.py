"""Unit tests for the published privacy scanner (``scripts/privacy_scan.py``).

The scanner is the gate that keeps private data out of this repository, so the
gate itself is tested - including negative controls that prove a clean line is
*not* reported. These tests import the script directly; it is stdlib-only and has
no side effects at import time.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
_ADDED = str(SCRIPTS) not in sys.path
if _ADDED:
    sys.path.insert(0, str(SCRIPTS))
try:
    import privacy_scan as ps  # noqa: E402
finally:
    if _ADDED:
        sys.path.remove(str(SCRIPTS))

_REAL_MAIL_DOMAIN = "gmail.com"
_RESERVED_MAIL_DOMAINS = (
    "example.com",
    "example.net",
    "example.org",
    "personal.example",
    "media.example",
    "app.test",
    "host.invalid",
    "dev.localhost",
)


def findings_for(text: str, path: str = "sample.py"):
    """Run every rule over ``text`` exactly as the scanner does."""
    return list(ps.scan_lines(text, path, "unit-test", ps.RULES, allow=[]))


def rules_hit(text: str) -> set:
    return {f["rule"] for f in findings_for(text)}


def test_planted_api_token_is_reported():
    token = "sk-" + "A1b2C3d4E5f6G7h8I9j0"  # noqa: S105
    assert "api-token" in rules_hit(f'API_KEY = "{token}"\n')


def test_planted_github_token_is_reported():
    token = "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"
    assert "api-token" in rules_hit(f"token = {token}\n")


def test_planted_private_key_header_is_reported():
    header = "-----BEGIN " + "RSA PRIVATE KEY-----"
    assert "private-key" in rules_hit(header + "\n")


def test_planted_home_path_is_reported():
    line = "path = /home/" + "realperson/projects/x"
    assert "home-path" in rules_hit(line + "\n")


def test_generic_home_user_is_not_reported():
    generic = "/home/" + "runner/work/repo"
    also_generic = "/home/" + "user/src"
    assert "home-path" not in rules_hit(generic + "\n")
    assert "home-path" not in rules_hit(also_generic + "\n")


def test_personal_email_is_reported():
    address = "someone@" + _REAL_MAIL_DOMAIN
    assert "personal-email" in rules_hit(f"contact: {address}\n")


@pytest.mark.parametrize("domain", _RESERVED_MAIL_DOMAINS)
def test_a_reserved_example_name_is_not_a_personal_email(domain):
    """RFC 2606 / RFC 6761 names identify nobody, so they are not personal data.

    Until T-0030 the rule read ``ping@personal.example`` in a decision record as a
    personal mailbox and turned the shipped tree gate red on the team's own
    documentation, so a fixture could only carry an address that was reported.
    """
    address = "alice@" + domain
    assert ps._email_allowed(address), address
    assert "personal-email" not in rules_hit(f"contact: {address}\n"), address


@pytest.mark.parametrize(
    "domain",
    [_REAL_MAIL_DOMAIN, "users.noreply.gitlab.com", "mailbox.org", "example" + ".dev"],
)
def test_a_real_domain_is_still_a_personal_email(domain):
    """The other direction: the exemption is the reserved name, not a rule switch.

    ``example.dev`` is the control that keeps the fix honest: a real TLD whose
    label merely contains the word ``example`` is still a personal address.
    """
    address = "alice@" + domain
    assert not ps._email_allowed(address), address
    assert "personal-email" in rules_hit(f"contact: {address}\n"), address


@pytest.mark.parametrize("domain", _RESERVED_MAIL_DOMAINS)
def test_the_reserved_name_exemption_leaves_the_other_rules_armed(domain, monkeypatch):
    """The exemption is the personal-email rule ONLY (T-0030).

    A configured private domain is still reported under a reserved name, because
    that rule reads the text and not the address, and a credential on the same
    line is still a credential.
    """
    monkeypatch.setenv("TEAMWORK_PRIVATE_DOMAINS", domain)
    token = "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"
    line = f"author: alice@{domain} with {token}\n"
    rules = {f["rule"] for f in ps.scan_lines(line, "x.md", "unit-test", ps.RULES, allow=[])}
    assert "personal-email" not in rules, sorted(rules)
    assert {"private-domain", "api-token"} <= rules, sorted(rules)


def test_the_reported_decision_record_line_is_not_a_finding():
    """The regression as it was reported: the identity evidence in Decisions.md."""
    assert ps._email_allowed("ping@" + "personal.example")
    assert "personal-email" not in rules_hit("not a role mailbox: ping@" + "personal.example\n")


def test_role_mailbox_is_allowed():
    assert ps._email_allowed("developer@agents.nidvue.com")
    assert "personal-email" not in rules_hit("author: Developer <developer@agents.nidvue.com>\n")


def test_forge_service_mailboxes_are_allowed():
    """A forge's noreply address is transport, not personal data.

    The committer guard already accepts ``noreply@gitlab.com`` as a host stamp
    (``engine._RE_FORGE_COMMITTER_EMAIL``), and the CLI guide names it, so the
    privacy scan must read the same allowlist or the gate fails on the page that
    documents it.
    """
    assert ps._email_allowed("noreply@github.com")
    assert ps._email_allowed("noreply@gitlab.com")
    assert "personal-email" not in rules_hit("committer: GitLab <noreply@gitlab.com>\n")


def test_a_personal_address_behind_the_service_mailbox_is_still_reported():
    """The service allowance is the exact host address, never its user domain."""
    address = "jane.doe" + "@" + "users.noreply.gitlab.com"
    assert "personal-email" in rules_hit(f"author: Jane <{address}>\n")


def test_clean_source_lines_report_nothing():
    clean = (
        "import os\n"
        "def add(a, b):\n"
        "    return a + b\n"
        "# a comment with a url: https://github.com/Nidvue/Teamwork\n"
        "TIMEOUT = 60\n"
        "name = 'teamwork'\n"
    )
    assert findings_for(clean) == []


def test_identical_findings_are_deduped():
    token = "sk-" + "Zz9Yy8Xx7Ww6Vv5Uu4Tt"
    raw = findings_for(f'k = "{token}"\n')
    assert len(raw) == 1
    assert len(ps.dedupe(raw + raw)) == 1


def test_findings_on_different_lines_are_kept_separately():
    token = "sk-" + "Zz9Yy8Xx7Ww6Vv5Uu4Tt"
    raw = findings_for(f'a = "{token}"\nb = "{token}"\n')
    assert len(ps.dedupe(raw)) == 2


def test_a_finding_publishes_no_character_of_the_value():
    """The evidence names the rule; it never carries a prefix or a suffix.

    A partly masked preview is still a disclosure: the first and last characters
    of a credential reach every reader of a CI log. The report therefore carries
    no character of the value at all, and the value lives on the Finding object
    (``.raw``) where no reporting sink serialises it.
    """
    import json

    secret = "sk-" + "abcdefghijklmnopqrstuvwxyz"
    (finding,) = findings_for(f'k = "{secret}"\n')
    assert finding["evidence"] == "<redacted-api-token>"
    assert finding.raw == secret
    assert "match" not in finding, "the raw value must not be a report item"
    report = json.dumps(finding)
    assert secret not in report
    assert secret[:3] not in report, "not even a prefix may reach a sink"
    assert secret[-3:] not in report, "not even a suffix may reach a sink"


def test_the_json_report_never_carries_a_value(tmp_path, capsys):
    """``--json`` serialises the findings, so it must hold no value either.

    This is the sink CodeQL reports on ``json.dumps(report)``: the raw value used
    to travel in the ``match`` item of every finding, so the report dict carried
    it into the log even though the human-readable line did not print it.
    """
    repo, planted = _repo_with_planted_credential(tmp_path)
    assert ps.main(["--tree", "--root", str(repo), "--json"]) == 1
    out, err = capsys.readouterr()
    assert planted not in out
    assert planted[:8] not in out, "a prefix of the value is still the value"
    assert "<redacted-api-token>" in out, "the rule must still be named"
    assert planted not in err


def test_summarize_counts_by_severity_and_rule():
    token = "sk-" + "Qq1Ww2Ee3Rr4Tt5Yy6Uu"
    summary = ps.summarize(findings_for(f'k = "{token}"\n'))
    assert summary["by_rule"].get("api-token") == 1
    assert summary["by_severity"].get("critical") == 1


def test_high_entropy_lookalike_is_not_a_false_positive():
    sha = "9f2c" * 16
    assert "high-entropy-secret" not in rules_hit(f"digest = {sha}\n")


def test_a_relative_path_is_not_a_high_entropy_secret():
    """The rule that fired on a path fragment: the measured false positive.

    The commit message of a7f24af quotes the path of a brief, and the
    high-entropy rule matched the first 33 characters of it - a path, not a
    secret. A gate that cries wolf on the team's own file names gets bypassed,
    so the path must not be reported.
    """
    line = (
        "Refs: T-0002; D-20261020-Architect-5 (git rev-parse --git-path hooks); "
        "ProductManager/Artifacts/Harness2-Brief.md section 5 (H4)\n"
    )
    assert "high-entropy-secret" not in rules_hit(line)


def test_a_real_high_entropy_secret_is_still_reported():
    """The other side of the same fix: a credential is still a credential.

    The path exemption is a property of the SHAPE (a name-like path the match
    was cut out of), not of the entropy, so a value that is a whole token keeps
    being reported - including one that ends in a period or a quote.
    """
    probe = "A1b2C3d4" + "E5f6G7h8" + "I9j0K1l2" + "M3n4O5p6"
    for line in (
        f"the key is {probe}\n",
        f"the secret {probe}.\n",
        f"value: {probe}\n",
        f'quoted "{probe}"\n',
    ):
        assert "high-entropy-secret" in rules_hit(line), line
    assert "env-secret" in rules_hit(f"API_KEY={probe}\n")


def test_a_secret_that_contains_a_slash_is_still_reported():
    """A base64 value may contain ``/``; that alone must not excuse it.

    The path exemption needs the whole token to read as a path AND the match to
    be a cut-off piece of it. A random base64 run has too many fragments to
    read as a name, so it stays reported.
    """
    probe = "A1b2C3d4" + "E5f6G7h8" + "I9j0K1l2" + "M3n4O5p6/Q7r8S9t0"
    assert "high-entropy-secret" in rules_hit(f"the value {probe} is here\n")


def test_a_path_that_is_a_whole_token_is_not_a_secret_either():
    """The same path, quoted whole, is a path too.

    The exemption is about the SHAPE - a name-like path - and not about where
    the match happened to stop, so a path the rule matches whole is exempt as
    well. A credential on the same line is still reported by its own rule.
    """
    long_path = "ProductManager/Artifacts/" + "Harness2"
    assert "high-entropy-secret" not in rules_hit(f"see {long_path}\n")

    token = "sk-" + "live-" + "0123456789abcdef0123456789abcdef"
    assert "api-token" in rules_hit(f"see ProductManager/Artifacts/Harness2 with {token}\n")


def test_a_lane_id_in_a_document_path_is_not_a_high_entropy_secret():
    """The measured false positive: ``M13`` used to split into ``M`` + ``13``.

    ``--history`` was red on main because a table row in ``docs/Team/Plan.md``
    names the report path below, and the high-entropy rule matched its first 34
    characters. Every segment is a normal name, but ``M13`` split into a
    one-letter fragment and a digit group, so the path did not read as a name.
    A lane, milestone or chapter id is one word (see ``ps._NAME_WORDS``).
    """
    line = (
        "| Security audit | `privacy_scan.py` rule coverage and the release "
        "trust boundary | `Agents/SecurityAuditor/Reports/M13-security-audit.md` |\n"
    )
    assert "high-entropy-secret" not in rules_hit(line)


@pytest.mark.parametrize(
    "token",
    [
        "docs/C5.md",
        "docs/M13/report.md",
        "docs/M13-security-audit.md",
        "Agents/SecurityAuditor/Reports/M13-security-audit.md",
        "ProductManager/Artifacts/Harness2-Brief.md",
    ],
)
def test_a_capital_letter_fused_to_digits_is_one_name_part(token):
    """The accepted direction, at the recogniser: an id is a word, not a fragment."""
    assert ps._is_path_name(token)


_RANDOM_32 = "A1b2C3d4" + "E5f6G7h8" + "I9j0K1l2" + "M3n4O5p6"


@pytest.mark.parametrize(
    "token",
    [
        "Abcdefghij/K/Lmnopqrst",
        _RANDOM_32 + "/Q7r8S9t0",
        _RANDOM_32 + "/" + "Q7r8S9t0Ab1",
    ],
)
def test_the_path_exemption_still_rejects_random_and_fragment_tokens(token):
    """The rejected direction: the id fix must not make every token a path."""
    assert not ps._is_path_name(token)


def test_a_secret_next_to_a_lane_id_is_still_reported():
    """A path on the line does not exempt a whole-token credential beside it."""
    assert "high-entropy-secret" in rules_hit(f"see docs/M13-notes.md and the key {_RANDOM_32}\n")


_SHA_40 = "04c8905e65d52988f32b7cb10bd6250e239fb307"


@pytest.mark.parametrize(
    "line",
    [
        f"P-0153 merged at {_SHA_40}/T-0053\n",
        f"see {_SHA_40[:7]}/T-0053\n",
        f"rev={_SHA_40}/T-0053\n",
        f"see docs/Team/Archive.md#L1 and {_SHA_40}/T-0053\n",
    ],
)
def test_a_revision_path_is_not_a_high_entropy_secret(line):
    """The measured false positive after the history rewrite.

    ``docs/Team/Archive.md:1063`` names the commit behind a task as
    ``<sha>/T-0053``. The high-entropy rule matches the 40 hex characters plus
    ``/T`` (``-`` is outside its charset), so a revision pointer read as a
    secret. The value is not a secret and gets no allowlist entry.
    """
    assert "high-entropy-secret" not in rules_hit(line)


@pytest.mark.parametrize(
    "value",
    [
        _RANDOM_32 + "/T-0053",
        _SHA_40 + "/" + "Q7r8S9t0Ab1c",
        _SHA_40 + "0" + "/T-0053",
        _SHA_40 + "/T-0053/extra",
    ],
)
def test_a_credential_shaped_like_a_revision_path_is_still_reported(value):
    """The other side of the same fix: only the narrow revision shape is exempt.

    A mixed-case base64 head is not a revision, a tail of 12+ characters or an
    empty tail is not the pointer this repository writes, and a third segment
    puts the token outside the shape. All of them stay reported.
    """
    assert "high-entropy-secret" in rules_hit(f"the value {value} is here\n")


@pytest.mark.parametrize(
    "line",
    [
        "API_KEY = re.compile(r'x+')",
        "token = os.environ.get('TOKEN')",
        "secret = self.secret",
        "api_key = None",
    ],
)
def test_source_expressions_are_not_treated_as_secrets(line):
    assert "env-secret" not in rules_hit(line + "\n")


def test_the_role_mailbox_domain_is_allowed_and_not_private():
    """The team's own mailbox domain is legitimate, not a leak (owner decision)."""
    assert ps.IDENTITY_DOMAIN == "agents.nidvue.com"
    assert ps.IDENTITY_DOMAIN not in ps._private_domains()
    assert ps._email_allowed("ceo@" + ps.IDENTITY_DOMAIN)
    assert ps._email_allowed("developer-1@" + ps.IDENTITY_DOMAIN)


def test_the_personal_domains_are_still_private():
    private = ps._private_domains()
    assert len(private) >= 2
    for domain in private:
        assert not ps._email_allowed("someone@" + domain)


def test_dotted_identifiers_are_not_secrets():
    """Regression: ``tokens = tokenize.generate_tokens(...)`` is code, not a key.

    CI's privacy job failed on the new hygiene test because the env-secret rule
    read the dotted callable on the right-hand side as a credential.
    """
    assert "env-secret" not in rules_hit("tokens = tokenize.generate_tokens(stream)\n")
    assert "env-secret" not in rules_hit("key = settings.api_key\n")
    assert "env-secret" not in rules_hit("token = self.client_token\n")


def test_a_real_assigned_secret_is_still_reported():
    secret = "Zx9" + "Qw8Er7Ty6Ui5Op4As3Df2Gh1Jk"
    assert "env-secret" in rules_hit(f'API_TOKEN = "{secret}"\n')


def test_a_function_call_is_not_a_credential():
    """Regression: a call on the right of ``=`` is code, not a credential.

    The env-secret rule read the callee name of
    ``token = _current_github_token()`` as a credential, so the privacy job's
    ``--history`` pass stayed red on every revision that contained the line,
    even though the tree was clean.
    """
    assert "env-secret" not in rules_hit("token = _current_github_token()\n")
    assert "env-secret" not in rules_hit("token = _current_github_token\n")
    assert "env-secret" not in rules_hit("token = token.strip\n")
    assert "env-secret" not in rules_hit("token = bearer.strip()\n")


def test_a_real_credential_value_is_still_reported_next_to_a_code_name():
    """The code-name guard must not hide a genuine credential."""
    key = "AKIA" + "IOSFODNN7EXAMPLE"
    assert "env-secret" in rules_hit(f'API_KEY = "{key}"\n')
    assert "env-secret" in rules_hit(f"API_KEY = {key}\n")
    assert "env-secret" in rules_hit("password = my_super_" + "secret_password\n")


def test_agent_host_config_path_in_a_line_is_reported():
    line = "token_file = ~/.pi/" + "agent/auth.json\n"
    assert "agent-config" in rules_hit(line)


def test_team_workspace_path_is_not_host_config():
    for path in (".tw/Teams/Demo", ".pi/Teamwork/Teams/Demo"):
        line = f"workspace: {path}\n"
        assert "agent-config" not in rules_hit(line), path


def test_other_agent_hosts_config_paths_are_reported():
    for path in (
        ".claude/" + "settings.local.json",
        ".codex/" + "auth.json",
        ".gemini/" + "oauth_creds.json",
    ):
        assert "agent-config" in rules_hit(f"config: {path}\n"), path


def test_json_config_with_a_live_credential_is_reported():
    payload = "A1b2C3d4" + "E5f6G7h8" + "I9j0K1l2"
    assert "json-secret" in rules_hit('{"apiKey": "' + payload + '"}\n')
    assert "json-secret" in rules_hit('{"access_token": "' + payload + '"}\n')
    for key in ("x-api-key", "apiToken", "authToken", "openaiApiKey", "private_key"):
        line = '{"' + key + '": "' + payload + '"}\n'
        assert "json-secret" in rules_hit(line), key


def test_pretty_printed_json_credential_is_reported():
    payload = "A1b2C3d4" + "E5f6G7h8" + "I9j0K1l2"
    text = '{\n  "apiKey":\n    "' + payload + '"\n}\n'
    findings = [f for f in findings_for(text) if f["rule"] == "json-secret"]
    assert findings and findings[0]["line"] == 2


def test_json_config_placeholders_are_not_reported():
    assert "json-secret" not in rules_hit('{"apiKey": "${PI_API_KEY}"}\n')
    assert "json-secret" not in rules_hit('{"token": "<your-token>"}\n')


def test_path_rules_ignore_case_differences():
    for path in (".PI/" + "agent/settings.json", ".Pi/" + "AGENT/SETTINGS.JSON"):
        assert ps.sensitive_path(path), path


def test_public_keys_and_source_keys_are_not_key_material():
    assert ps.sensitive_path("id_ed25519" + ".pub") is None
    assert ps.sensitive_path("i18n/de.key") is None
    assert ps.sensitive_path("web/content.key") is None


def test_path_findings_can_be_allowlisted():
    import re

    finding = ps.config_path_finding("tests/fixtures/secrets.json", "tree")
    assert finding is not None
    allowed = ps.config_path_finding(
        "tests/fixtures/secrets.json", "tree", [re.compile(r"fixtures/secrets\.json")]
    )
    assert allowed is None


def test_sensitive_tracked_paths_are_recognised():
    sensitive = (
        ".pi/" + "agent/auth.json",
        ".pi/" + "agent/settings.json",
        ".pi/" + "agent/sessions/2026.jsonl",
        ".claude/" + "projects/session.jsonl",
        ".claude/" + "settings.local.json",
        ".codex/" + "auth.json",
        ".codex/" + "sessions/2026.jsonl",
        ".config/" + "opencode/auth.json",
        ".aider." + "chat.history.md",
        ".env",
        ".env.local",
        "credentials.json",
        "id_" + "ed25519",
        "certs/server.pem",
        ".netrc",
        "docs/.bash_history",
        ".tw/Teams/Demo/Ledger.jsonl",
        ".pi/Teamwork/Teams/Demo/Ledger.jsonl",
        ".venv/lib/python3.12/site-packages/x.py",
        "node_modules/pkg/index.js",
        "site/index.html",
        "dist/teamwork_agents-1.0.0.whl",
        "__pycache__/cli.cpython-312.pyc",
        "src/cli.pyc",
        ".DS_Store",
        "docs/guide.md.orig",
        "Scratch/notes.md",
        "target/release/teamwork",
    )
    for path in sensitive:
        assert ps.sensitive_path(path), path


def test_project_files_are_not_sensitive_paths():
    allowed = (
        ".agents/skills/tw/SKILL.md",
        ".claude/skills/tw/SKILL.md",
        ".env.example",
        ".env.dist",
        ".env.sample",
        "src/auth.py",
        "docs/guide/install.md",
        "tests/unit/test_privacy_scan.py",
        "assets/demo.svg",
    )
    for path in allowed:
        assert ps.sensitive_path(path) is None, path


def test_wsl_and_mounted_home_paths_are_reported():
    for line in (
        "path = /mnt/c/Users/" + "realperson/code\n",
        "path = /mnt/d/home/" + "realperson/work\n",
    ):
        assert "home-path" in rules_hit(line), line


def test_provider_keys_are_reported():
    keys = (
        "gsk_" + "A1b2C3d4E5f6G7h8I9j0K1l2",
        "xai-" + "A1b2C3d4E5f6G7h8I9j0K1l2",
        "pplx-" + "A1b2C3d4E5f6G7h8I9j0K1l2",
        "glpat-" + "A1b2C3d4E5f6G7h8I9j0",
        "hf_" + "A1b2C3d4E5f6G7h8" + "I9j0K1l2M3n4O5p6",
        "sk_live_" + "A1b2C3d4E5f6G7h8I9j0K1l2",
    )
    for key in keys:
        assert "api-token" in rules_hit(f"key = {key}\n"), key


def test_gitignore_deny_entries_are_not_agent_config_findings():
    entry = ".claude/" + "settings.local.json\n"
    assert "agent-config" in rules_hit(entry)
    assert list(ps.scan_lines(entry, ".gitignore", "unit-test", ps.RULES, allow=[])) == []


def test_forge_merge_predicate_is_narrow():
    merge = "Merge " + "a" * 40 + " into " + "b" * 40
    parents = ["a" * 40, "b" * 40]
    github = "noreply@github.com"
    assert ps.is_forge_merge(merge, parents, github)
    assert ps.is_forge_merge(merge, parents, "noreply@" + "gitlab.com")
    assert not ps.is_forge_merge(merge, parents, "someone@" + _REAL_MAIL_DOMAIN)
    assert not ps.is_forge_merge(merge, parents, "")
    assert not ps.is_forge_merge("Merge branch 'feature'", ["a", "b"], github)
    assert not ps.is_forge_merge(merge, ["a" * 40], github)


def test_gitignore_still_scans_json_credentials():
    payload = "A1b2C3d4" + "E5f6G7h8"
    line = '{"apiKey": "' + payload + '"}\n'
    assert "json-secret" in rules_hit(line)
    assert list(ps.scan_lines(line, ".gitignore", "unit-test", ps.RULES, allow=[]))
    deny = ".claude/" + "settings.local.json\n"
    assert list(ps.scan_lines(deny, ".gitignore", "unit-test", ps.RULES, allow=[])) == []


def test_forge_merge_identity_is_skipped_but_its_message_is_scanned(tmp_path, monkeypatch):
    import os
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "GIT_AUTHOR_NAME": "Technical Writer",
        "GIT_AUTHOR_EMAIL": "technicalwriter@agents.nidvue.com",
        "GIT_COMMITTER_NAME": "Technical Writer",
        "GIT_COMMITTER_EMAIL": "technicalwriter@agents.nidvue.com",
    }
    private = {
        "GIT_AUTHOR_NAME": "Private Person",
        "GIT_AUTHOR_EMAIL": "someone@" + _REAL_MAIL_DOMAIN,
        "GIT_COMMITTER_NAME": "Private Person",
        "GIT_COMMITTER_EMAIL": "someone@" + _REAL_MAIL_DOMAIN,
    }

    def run(*args, extra_env=None):
        return subprocess.run(
            args,
            cwd=repo,
            env={**env, **(extra_env or {})},
            check=True,
            capture_output=True,
            text=True,
        )

    run("git", "init", "-q", "-b", "main", ".")
    (repo / "a.txt").write_text("x", encoding="utf-8")
    run("git", "add", ".")
    run("git", "commit", "-qm", "base")
    base = run("git", "rev-parse", "main").stdout.strip()

    run("git", "switch", "-qc", "feature")
    (repo / "b.txt").write_text("y", encoding="utf-8")
    run("git", "add", ".")
    run("git", "commit", "-qm", "feature")
    feature = run("git", "rev-parse", "feature").stdout.strip()

    token = "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"
    message = f"Merge {feature} into {base}\n\nleaked {token}"
    run("git", "switch", "-q", "main")
    forge = {
        "GIT_AUTHOR_NAME": private["GIT_AUTHOR_NAME"],
        "GIT_AUTHOR_EMAIL": private["GIT_AUTHOR_EMAIL"],
        "GIT_COMMITTER_NAME": "GitHub",
        "GIT_COMMITTER_EMAIL": "noreply@github.com",
    }
    run("git", "merge", "--no-ff", "-m", message, "feature", extra_env=forge)
    merge_sha = run("git", "rev-parse", "HEAD").stdout.strip()
    run("git", "commit", "-q", "--allow-empty", "-m", "ordinary", extra_env=private)
    control_sha = run("git", "rev-parse", "HEAD").stdout.strip()

    findings = ps.scan_commit_metadata(repo, allow=[])
    on_merge = {f["rule"] for f in findings if f.get("commit") == merge_sha}
    on_control = {f["rule"] for f in findings if f.get("commit") == control_sha}
    assert "personal-email" not in on_merge, "the forge merge identity must be skipped"
    assert "api-token" in on_merge, "the merge message must still be scanned"
    assert "personal-email" in on_control, "the control commit proves the assertion can fail"


def test_a_merge_subject_does_not_exempt_a_fabricated_identity(tmp_path, monkeypatch):
    """F-3/T-0035: the subject is attacker-controlled, the committer stamp is not.

    Two commits carry the *same* forge-merge subject shape. The first is a real
    host merge (pulled account as author, `GitHub <noreply@github.com>` as
    committer) and must stay exempt. The second is fabricated: a plain `-m`
    string and a two-parent merge under a private mailbox, with no host stamp.
    Before the fix that second commit made `privacy_scan --history` print
    `PASS - 0 finding(s)` and exit 0, so one message line hid an identity from the
    gate while the blob walker still scanned the same commit's tree.
    """
    import os
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "GIT_AUTHOR_NAME": "Technical Writer",
        "GIT_AUTHOR_EMAIL": "technicalwriter@agents.nidvue.com",
        "GIT_COMMITTER_NAME": "Technical Writer",
        "GIT_COMMITTER_EMAIL": "technicalwriter@agents.nidvue.com",
    }
    private = {
        "GIT_AUTHOR_NAME": "Private Person",
        "GIT_AUTHOR_EMAIL": "someone@" + _REAL_MAIL_DOMAIN,
        "GIT_COMMITTER_NAME": "Private Person",
        "GIT_COMMITTER_EMAIL": "someone@" + _REAL_MAIL_DOMAIN,
    }
    forge = {
        "GIT_AUTHOR_NAME": "Private Person",
        "GIT_AUTHOR_EMAIL": "someone@" + _REAL_MAIL_DOMAIN,
        "GIT_COMMITTER_NAME": "GitHub",
        "GIT_COMMITTER_EMAIL": "noreply@github.com",
    }
    monkeypatch.setenv("TEAMWORK_PRIVATE_DOMAINS", _REAL_MAIL_DOMAIN)

    def run(*args, extra_env=None):
        return subprocess.run(
            args,
            cwd=repo,
            env={**env, **(extra_env or {})},
            check=True,
            capture_output=True,
            text=True,
        )

    def merge_feature(name, ident):
        """Branch off the current tip, add a file, and merge it with `ident`."""
        base = run("git", "rev-parse", "HEAD").stdout.strip()
        run("git", "switch", "-qc", name)
        (repo / f"{name}.txt").write_text(name, encoding="utf-8")
        run("git", "add", ".")
        run("git", "commit", "-qm", f"work on {name}")
        feature = run("git", "rev-parse", name).stdout.strip()
        run("git", "switch", "-q", "main")
        run(
            "git",
            "merge",
            "--no-ff",
            "-m",
            f"Merge {feature} into {base}",
            name,
            extra_env=ident,
        )
        return run("git", "rev-parse", "HEAD").stdout.strip()

    run("git", "init", "-q", "-b", "main", ".")
    (repo / "a.txt").write_text("x", encoding="utf-8")
    run("git", "add", ".")
    run("git", "commit", "-qm", "base")

    real = merge_feature("real", forge)
    spoof = merge_feature("spoof", private)

    findings = ps.scan_commit_metadata(repo, allow=[])
    on_real = {f["rule"] for f in findings if f.get("commit") == real}
    on_spoof = {f["rule"] for f in findings if f.get("commit") == spoof}
    assert "personal-email" not in on_real, "a genuine host merge stays exempt"
    assert "personal-email" in on_spoof, "a forged subject must not hide an identity"
    assert "private-domain" in on_spoof, "the fabricated private domain is reported too"


def test_report_context_does_not_republish_a_neighbour_secret():
    first = "AAAA" + "BBBBCCCC1111222"
    second = "DDDD" + "EEEEFFFF3333444"
    text = f'{{"apiKey": "{first}", "clientSecret": "{second}"}}\n'
    findings = findings_for(text)
    assert findings
    assert all(f["context"] == "" for f in findings)


def test_paths_urls_and_digits_are_not_credentials():
    text = "PWD=/usr/local/bin\nAPI_KEY=https://api.example.com/v1/keys\nTOKEN=0000000000\n"
    assert "env-secret" not in rules_hit(text)


def test_quoted_passphrase_with_spaces_is_reported():
    passphrase = "correct " + "horse " + "battery " + "staple"
    assert "env-secret" in rules_hit(f'PASSWORD="{passphrase}"\n')


def test_base64_data_uri_and_integrity_hash_are_not_secrets():
    text = (
        "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAFgwJ/lQn5VwAAAABJRU5ErkJggg==\n"
        "sha512-K3f8Qw9vJ2mXpLdRtYuIoPaSdFgHjKlZxCvBnM7qWeRtY=\n"
    )
    assert "high-entropy-secret" not in rules_hit(text)


def test_utf16_text_is_scanned():
    token = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"
    data = f"GITHUB_TOKEN={token}\n".encode("utf-16")
    findings = ps._scan_bytes(data, "win.ps1", "unit-test", allow=[])
    assert any(f["rule"] == "api-token" for f in findings)


def test_cat_file_batch_skips_tree_payloads_without_desync(tmp_path: Path):
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", "."], cwd=repo, check=True)
    (repo / "hello.txt").write_text("hello blob\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.name=A", "-c", "user.email=a@example.com", "commit", "-qm", "x"],
        cwd=repo,
        check=True,
    )
    shas = subprocess.run(
        ["git", "-C", str(repo), "rev-list", "--objects", "--all"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    shas = [line.split()[0] for line in shas if line.strip()]
    blobs = ps._cat_file_batch(repo, shas)
    assert any(b"hello blob" in payload for payload in blobs.values())


def test_bom_less_utf16_text_is_scanned():
    token = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"
    data = f"GITHUB_TOKEN={token}\n".encode("utf-16-le")
    findings = ps._scan_bytes(data, "win.ps1", "unit-test", allow=[])
    assert any(f["rule"] == "api-token" for f in findings)


def test_allowlist_exempts_only_the_recorded_package_path():
    """The shipped exemption is one exact host-state prefix, not a rule switch."""
    allow = [re.compile(r"^\.pi/agent/npm$")]
    quoted = "verified against ~/.pi/agent/npm/node_modules/example-package"
    assert [f for f in ps.scan_lines(quoted, "x.md", "unit-test", ps.RULES, allow)] == []

    sibling = "token stored in ~/.pi/agent/auth.json"
    hits = ps.scan_lines(sibling, "x.md", "unit-test", ps.RULES, allow)
    assert {f["rule"] for f in hits} == {"agent-config"}


def _escape_literal(text: str) -> str:
    """Escape exactly the characters that would change a regex, and nothing else.

    ``re.escape`` also escapes ``-`` and `` `` which are literal outside a class,
    so comparing against it would reject a perfectly narrow entry such as
    ``^hunter2 passphrase$`` and push authors into unreadable over-escaping.
    """
    special = set("\\^$.|?*+()[]{}")
    return "".join("\\" + ch if ch in special else ch for ch in text)


def _is_one_escaped_literal(entry: str) -> bool:
    """An exemption must be exactly one anchored, fully escaped literal.

    A class, a wildcard or an alternation would widen the exemption past the one
    string it was justified for: a trailing unescaped any-character metacharacter
    would match a sibling user name as well as the recorded one.
    """
    if not (entry.startswith("^") and entry.endswith("$")):
        return False
    body = entry[1:-1]
    if not body:
        return False
    unescaped = re.sub(r"\\(.)", r"\1", body)
    return _escape_literal(unescaped) == body


def _entry_anchor_and_pattern(entry: str) -> tuple[tuple[str, ...], str]:
    """Split one shipped allowlist entry into its anchor directives and its pattern."""
    anchors = []
    while entry.startswith("@"):
        directive, separator, entry = entry.partition(" ")
        assert separator, entry
        anchors.append(directive)
    return tuple(sorted(anchors)), entry


def test_shipped_allowlist_entries_are_narrow_and_justified():
    path = ROOT / ".github" / "privacy-allow.txt"
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]

    entries = [ln for ln in lines if ln and not ln.startswith("#")]
    assert entries == [
        r"^\.pi/agent/npm$",
        r"^\.pi/agent/settings\.json$",
        r"^/home/operator$",
        r"^/home/operator\.$",
        r"^/home/agent$",
        r"^C:\\Users\\operator$",
        r"^sk-live-0123456789abcdef0123456789abcdef$",
        r"^hunter2 passphrase$",
        r"^changeme-placeholder$",
        r"^C:/Users/x$",
        r"^C:/Users/x\.py$",
        r"^planted-secret$",
        r"^HIDDEN-TOKEN$",
        r"^/home/tw$",
        r"^s3[cc]r3t@db\.internal$",
        r"^s3[cc]r3t@cache\.internal$",
        r"^postgresql://[^@]+@db\.internal/secret$",
        r"^postgresql://[^@]+@db\.internal:5432/teamwork$",
        r"^unit-test-secret$",
        r"^(?:token )?(?:ghp_)?01234567[8]9abcdefghijABCDEFGHIJ012345$",
        r"^/home/pingz$",
        r"^/home/alice$",
        r"^/home/live-probe$",
        r"^ghp_abcdefgh1234$",
        r"^ghp_[f]ixture$",
        r"^repos/Nidvue/Teamwork/actions/runs/48175559083/attempts/1/jobs$",
        r"@commit=5a850aed4ef7 ^ping@bulbitech\.com$",
        r"@commit=5a850aed4ef7 ^bulbitech\.com$",
        r"@commit=a2c8a0b76fa4 ^ping@bulbitech\.com$",
        r"@commit=a2c8a0b76fa4 ^bulbitech\.com$",
        r"@commit=e4c328e4 ^ping@bulbitech\.com$",
        r"@commit=e4c328e4 ^bulbitech\.com$",
        r"@path=tests/unit/test_enterprise_security_m7.py ^rare-word$",
        r"@path=commit:2c6ee87877d3 ^rare-word$",
        r"@path=tests/unit/test_universal_harnesses_m8.py ^placeholder-not-real$",
        r"@path=tests/unit/test_learn_hlg_m9.py ^RAW_TASK_BRIEF_SENTINEL $",
    ]
    historical = {
        r"^s3[cc]r3t@db\.internal$",
        r"^s3[cc]r3t@cache\.internal$",
        r"^postgresql://[^@]+@db\.internal/secret$",
        r"^postgresql://[^@]+@db\.internal:5432/teamwork$",
        r"^(?:token )?(?:ghp_)?01234567[8]9abcdefghijABCDEFGHIJ012345$",
        r"^ghp_[f]ixture$",
    }
    for entry in entries:
        _, pattern = _entry_anchor_and_pattern(entry)
        if pattern in historical:
            continue
        assert _is_one_escaped_literal(pattern), f"{entry!r} is not one escaped literal"
    assert any("T-0001" in ln for ln in lines if ln.startswith("#"))
    assert any("T-0034" in ln or "archived" in ln for ln in lines if ln.startswith("#"))
    assert any("T-0010" in ln for ln in lines if ln.startswith("#"))
    assert any("D-20261019-CEO" in ln for ln in lines if ln.startswith("#"))


def test_the_narrowness_check_rejects_loose_entries():
    """Probe the predicate itself, so the guard cannot pass by accident.

    The loose forms are constructed at runtime, not written out: a document that
    spells an absolute user path is itself a privacy finding.
    """
    user = "/home/" + "operat"
    escaped = re.escape(user)
    assert _is_one_escaped_literal(r"^\.pi/agent/npm$")
    assert _is_one_escaped_literal("^" + escaped + "$")
    loose = (
        "^" + escaped + ".$",
        "^" + escaped + ".*$",
        escaped,
        "^" + escaped[:-1] + "(z)?$",
        "^" + escaped + "$|^" + re.escape(".pi/agent/npm") + "$",
        "",
    )
    for entry in loose:
        assert not _is_one_escaped_literal(entry), entry


def test_a_fabricated_probe_value_is_exempted_but_its_neighbours_are_not():
    """The three probe literals are exempt; a sibling or a real credential is not.

    Round 10 of T-0047 shipped them as one-line evidence quotes in Archive.md, so
    the values themselves reached two unpublished blobs; exempting the exact
    string keeps the exemption bounded, which this asserts in both directions.
    """
    allow = ps.load_allow(ROOT / ".github" / "privacy-allow.txt")
    probe = "sk-live-" + "0123456789abcdef0123456789abcdef"

    assert [f for f in ps.scan_lines(probe, "x.md", "unit-test", ps.RULES, allow)] == []

    sibling = probe[:-1] + "Z"
    assert [f["rule"] for f in ps.scan_lines(sibling, "x.md", "unit-test", ps.RULES, allow)]
    both = probe + " GITHUB_TOKEN=" + "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"
    rules = {f["rule"] for f in ps.scan_lines(both, "x.md", "unit-test", ps.RULES, allow)}
    assert "api-token" in rules


def _repo_with_planted_credential(tmp_path: Path) -> tuple[Path, str]:
    """A throwaway git repo holding one planted credential, tracked."""
    import os
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    planted = "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"
    (repo / "leak.py").write_text(f'TOKEN = "{planted}"\n', encoding="utf-8")
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "GIT_AUTHOR_NAME": "Technical Writer",
        "GIT_AUTHOR_EMAIL": "technicalwriter@agents.nidvue.com",
        "GIT_COMMITTER_NAME": "Technical Writer",
        "GIT_COMMITTER_EMAIL": "technicalwriter@agents.nidvue.com",
    }
    for args in (
        ("git", "init", "-q", "-b", "main", "."),
        ("git", "add", "."),
        ("git", "commit", "-qm", "plant"),
    ):
        subprocess.run(args, cwd=repo, env=env, check=True, capture_output=True)
    return repo, planted


def test_reveal_never_prints_the_unmasked_secret(tmp_path, capsys):
    """A log sink must never receive the value, even under ``--reveal``."""
    repo, planted = _repo_with_planted_credential(tmp_path)
    code = ps.main(["--tree", "--root", str(repo), "--reveal"])
    out, err = capsys.readouterr()
    assert code == 1, "a planted credential must still fail the scan"
    assert planted not in out, "the unmasked secret must not reach stdout"
    assert planted not in err, "the unmasked secret must not reach stderr"
    assert ps._fingerprint(planted) in out, "--reveal must yield a stable fingerprint"
    assert planted[:12] not in out


def test_plain_report_omits_the_fingerprint(tmp_path, capsys):
    """Without --reveal the fingerprint is not emitted at all."""
    repo, planted = _repo_with_planted_credential(tmp_path)
    assert ps.main(["--tree", "--root", str(repo)]) == 1
    out, err = capsys.readouterr()
    assert planted not in out + err
    assert "sha256:" not in out


def test_reveal_to_writes_a_0600_file_and_keeps_the_log_clean(tmp_path, capsys):
    """``--reveal-to`` exports the raw value to a private file, not to the log."""
    import stat

    repo, planted = _repo_with_planted_credential(tmp_path)
    export = tmp_path / "revealed.tsv"
    code = ps.main(["--tree", "--root", str(repo), "--reveal-to", str(export)])
    out, err = capsys.readouterr()
    assert code == 1
    assert planted not in out, "the export must not be echoed to stdout"
    assert planted not in err, "the export must not be echoed to stderr"
    assert "WARNING" in err, "the operator must be warned that a secret file exists"
    mode = stat.S_IMODE(export.stat().st_mode)
    if os.name == "nt":
        assert mode in (0o600, 0o666), mode
    else:
        assert mode == 0o600, f"reveal file must be 0600, got {oct(mode)}"
    body = export.read_text(encoding="utf-8")
    assert planted in body
    assert ps._fingerprint(planted) in body


def test_reveal_to_refuses_to_clobber_an_existing_file(tmp_path, capsys):
    """An existing path is never silently overwritten with plaintext secrets."""
    repo, planted = _repo_with_planted_credential(tmp_path)
    export = tmp_path / "revealed.tsv"
    export.write_text("keep me", encoding="utf-8")
    code = ps.main(["--tree", "--root", str(repo), "--reveal-to", str(export)])
    capsys.readouterr()
    assert code == 2, "an existing reveal path must be a usage error"
    assert export.read_text(encoding="utf-8") == "keep me"
    assert planted not in export.read_text(encoding="utf-8")


def test_an_env_secret_on_the_line_does_not_disarm_the_path_rules():
    """The quote scope is one predicate, not a name an earlier rule can rebind.

    A line carrying an environment assignment can also carry a private path. The
    first version of the scope used a name the ``env-secret`` arm reassigned, so any
    env-secret match silently switched off ``agent-config`` and ``home-path`` in
    *every* file - a real regression that review caught.
    """
    allow: list = []
    home = "/home/" + "operat" + "/x.py"
    config = ".pi" + "/agent" + "/settings.json"
    value = "hunt" + "er2 passphrase"
    for path in ("docs/Team/Archive.md", "src/mod.py", "README.md"):
        line = f'Set PASSWORD="{value}" then built {home} and {config}'
        rules = {f["rule"] for f in ps.scan_lines(line, path, "history:blob", ps.RULES, allow)}
        assert {"agent-config", "env-secret", "home-path"} <= rules, (path, sorted(rules))


def test_the_quote_scope_is_what_drops_a_quoted_path_and_only_that():
    """A quoted evidence line loses its path findings; the same path elsewhere does not.

    The scope had no test at all in its first version: deleting the skip left the
    whole suite green while a quoted line started reporting paths it must not. This
    test drives the real prefix, so removing the skip fails it.
    """
    allow: list = []
    home = "/home/" + "operat" + "/x.py"
    config = ".pi" + "/agent" + "/settings.json"

    def hits(line: str, path: str) -> set:
        return {f["rule"] for f in ps.scan_lines(line, path, "history:blob", ps.RULES, allow)}

    for prefix in (
        "- self-check: ",
        "- author evidence: ",
        "- reviewer evidence: ",
        "- findings history: ",
    ):
        quoted = hits(f"{prefix}built {home} and {config}", "docs/Team/Archive.md")
        assert not {"agent-config", "home-path"} & quoted, (prefix, sorted(quoted))

    authored = hits(f"built {home} and {config}", "docs/Team/Board.md")
    assert {"agent-config", "home-path"} <= authored, sorted(authored)

    elsewhere = hits(f"- reviewer evidence: built {home}", "docs/Team/Board.md")
    assert "home-path" in elsewhere, sorted(elsewhere)


def test_a_credential_on_a_quoted_evidence_line_is_still_reported():
    """The scope silences path shapes, never a credential rule."""
    allow: list = []
    home = "/home/" + "operat" + "/x.py"
    token = "sk-" + "live-" + "0123456789abcdef0123456789abcdef"
    line = f"- reviewer evidence: built {home} with token {token}"
    rules = {
        f["rule"]
        for f in ps.scan_lines(line, "docs/Team/Archive.md", "history:blob", ps.RULES, allow)
    }
    assert "home-path" not in rules, sorted(rules)
    assert rules - {"home-path"}, "a credential on an exempted line must still be reported"


def entry_body(entry: str) -> str:
    """The escaped literal inside `^...$`, without the anchors."""
    assert entry.startswith("^") and entry.endswith("$"), entry
    return entry[1:-1]


def test_every_shipped_allowlist_entry_matches_a_real_finding():
    """An entry that matches nothing is dead decoration for an exemption.

    The first version of this file carried a third entry for the harness session
    directory; that path only ever appears on an Archive.md quoted-evidence line,
    which the scanner already scopes, so the entry exempted nothing.

    This test covers the PATH-shaped entries, which is what the dead-entry defect
    was about, and the check is synthetic: each entry's own literal is put on one
    line and scanned with an EMPTY allowlist, and the entry must match a finding
    that scan reports. A value the scanner would never report cannot be blessed
    this way. It is not a claim about the tree - the Windows shape (T-0018,
    ``D-20261101-CEO-3``) is a history-only exemption today, the tree being clean
    without it, and the shipped ``--tree --history`` gate plus the committed
    control are what prove it is still needed. The value-shaped entries are
    fabricated probe values that only match inside a larger line a credential rule
    keys on, so they are covered by ``test_a_fabricated_probe_value_is_exempted_but
    _its_neighbours_are_not`` instead of by a synthetic prefix here.
    """
    allow = ps.load_allow(ROOT / ".github" / "privacy-allow.txt")
    assert allow, "no allowlist entries to check"

    historical_only = {
        r"^postgresql://[^@]+@db\.internal/secret$",
        r"^postgresql://[^@]+@db\.internal:5432/teamwork$",
    }
    path_entries = [
        p
        for p in allow
        if p.pattern not in historical_only
        and any(sep in re.sub(r"\\(.)", r"\1", entry_body(p.pattern)) for sep in ("/", "\\"))
    ]
    assert len(path_entries) >= 3, "a path exemption disappeared"

    values: set[str] = set()
    for pattern in path_entries:
        literal = re.sub(r"\\(.)", r"\1", entry_body(pattern.pattern))
        line = f"built {literal}"
        values.update(f.raw for f in ps.scan_lines(line, "src/mod.py", "tree", ps.RULES, []))
    for pattern in path_entries:
        assert any(pattern.search(value) for value in values), (
            f"{pattern.pattern!r} exempts no finding that the scanner reports"
        )


def test_an_exempted_value_does_not_exempt_a_sibling_name():
    """The exemption is one string: a neighbouring user name must still be reported."""
    allow = [re.compile(r"^" + re.escape("/home/" + "operat") + "$")]
    sibling = "/home/" + "operat" + "2/x.py"
    rules = {
        f["rule"] for f in ps.scan_lines(f"built {sibling}", "src/a.py", "tree", ps.RULES, allow)
    }
    assert rules == {"home-path"}


def test_the_windows_home_entry_exempts_the_shape_and_not_its_neighbours():
    """T-0018: one Windows home prefix is exempt; a sibling user and a token are not.

    Two merged commit messages carry an absolute path that a PowerShell variable
    expanded into, so the shipped allowlist gained one anchored literal for that
    home prefix. The entry is read out of the file instead of written here - this
    test must not republish the path - and then probed in every direction that
    matters: the exempt prefix is quiet, a DIFFERENT windows user name of the same
    shape is still reported, a one-character sibling of the entry is still
    reported, and a real credential on the exempt line is still reported.
    """
    allow = ps.load_allow(ROOT / ".github" / "privacy-allow.txt")
    windows = [
        p for p in allow if re.sub(r"\\(.)", r"\1", entry_body(p.pattern)).startswith("C:" + "\\")
    ]
    assert len(windows) == 1, [p.pattern for p in allow]
    home = re.sub(r"\\(.)", r"\1", entry_body(windows[0].pattern))

    def rules(line: str) -> set:
        return {f["rule"] for f in ps.scan_lines(line, "commit:abc", "message", ps.RULES, allow)}

    assert rules(f"python {home}\\scripts\\teamwork.py") == set(), (
        "the exempted operator path must be quiet"
    )

    parent, _, operator = home.rpartition("\\")
    assert operator, home
    other_user = parent + "\\" + "jdoe"
    assert "home-path" in rules(f"python {other_user}\\scripts\\teamwork.py"), (
        "a different windows user name must still be reported"
    )

    assert "home-path" in rules(f"python {home}2\\scripts\\teamwork.py"), (
        "an entry that also exempts a one-character sibling is too loose"
    )

    forward = home.replace("\\", "/")
    assert "home-path" in rules(f"python {forward}/scripts/teamwork.py"), (
        "the forward-slash spelling is a different text and must still be reported"
    )

    token = "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"
    line = f"python {home}\\scripts\\teamwork.py {token}"
    assert rules(line) == {"api-token"}, (
        "a credential on the exempt line must still be reported: " + str(sorted(rules(line)))
    )


def test_an_elided_home_path_identifies_nobody_and_is_not_reported():
    """A quoted CI log elides the account name; reporting it is crying wolf.

    The scanner flagged a commit message that abbreviated a Windows path to its
    parent directories plus a bare ellipsis. That form carries no user name, so it
    identifies nobody. The exemption must be exactly the elision - a real name,
    even a partly masked one, still reports.
    """
    allow: list = []
    elided = ["C:/Users/.../gone", "/home/.../x", "C:\\Users\\...\\gone"]
    for path in elided:
        rules = {f["rule"] for f in ps.scan_lines(path, "commit:abc", "message", ps.RULES, allow)}
        assert "home-path" not in rules, (path, sorted(rules))

    for path in (
        "/home/" + "operat" + "/x",
        "C:\\Users\\op" + "erator\\x",
        "/home/" + "op***tor" + "/x",
    ):
        rules = {f["rule"] for f in ps.scan_lines(path, "commit:abc", "message", ps.RULES, allow)}
        assert "home-path" in rules, (path, sorted(rules))

    for name in (".hidden", "..", "." * 4 + "name"):
        assert not ps._user_is_elided(name), name
    assert ps._user_is_elided("...") and ps._user_is_elided("...\\gone")


def test_a_windows_user_name_ends_where_a_name_ends() -> None:
    """The reported value must be the name, not the punctuation after it.

    The Windows branch accepted every character but a separator, a space or a
    quote, so the value swallowed whatever followed it: a closing backtick, or the
    ``$`` of an anchored allowlist line. No anchored literal could then express the
    value it was written to exempt - not even this repository's own allowlist
    entry, which reported itself. The branch now uses the POSIX name charset.
    """
    for text, expected in (
        ("see `C:/Users/x.py` here", "C:/Users/x.py"),
        ("^C:/Users/x$", "C:/Users/x"),
        ("C:/Users/x.py,", "C:/Users/x.py"),
        ("C:\\Users\\first.last\\x", "C:\\Users\\first.last"),
    ):
        matched = [m.group(0) for m in ps._RE_HOME.finditer(text)]
        assert matched == [expected], (text, matched)

    allow: list = []
    line = "path `C:/Users/" + "op" + "erator/x.py`"
    rules = {f["rule"] for f in ps.scan_lines(line, "file:doc.md", "text", ps.RULES, allow)}
    assert "home-path" in rules, sorted(rules)


def test_an_allowlist_pattern_keeps_a_literal_hash(tmp_path: Path) -> None:
    """Only a whitespace-separated trailing comment is a comment (T-0024, H4).

    The first parser split on the first ``#`` before compiling, so ``^ab#cd$``
    silently became ``^ab`` - a shorter, *more permissive* expression that still
    compiles, so nothing anywhere said a word. A truncated anchor over-exempts
    every match of the prefix, which is the one direction a security gate must
    never fail in.
    """
    allow_file = tmp_path / "privacy-allow.txt"
    allow_file.write_text("^ab#cd$  # the reason goes here\n", encoding="utf-8")

    patterns = [p.pattern for p in ps.load_allow(allow_file)]

    assert patterns == ["^ab#cd$"], "the literal '#' must survive the parser"
    assert [p for p in ps.load_allow(allow_file) if p.search("ab#cd")], (
        "the entry must match itself"
    )
    assert not [p for p in ps.load_allow(allow_file) if p.search("abcde")], (
        "the prefix must not be exempted"
    )


def test_a_truncated_allowlist_entry_cannot_exempt_a_real_credential(tmp_path: Path) -> None:
    """The defect as it would be exploited: truncation exempts a live token.

    ``^ghp_abc#def$`` is a pattern for a *fabricated* probe value. Truncated at
    the ``#`` it becomes ``^ghp_abc``, which is a prefix of a real token - so the
    gate that exists to catch a leaked token silently passes it.
    """
    allow_file = tmp_path / "privacy-allow.txt"
    allow_file.write_text("^ghp_abc#def$  # a fabricated probe value\n", encoding="utf-8")
    allow = ps.load_allow(allow_file)
    token = "ghp_" + "abcdef" + "0123456789abcdefghijklmnopqrstuvwxyz"

    rules = {
        f["rule"] for f in ps.scan_lines(f"TOKEN={token}", "x.py", "unit-test", ps.RULES, allow)
    }

    assert "api-token" in rules, "a pattern for a different literal must not exempt this token"


def test_a_whitespace_separated_comment_is_still_stripped(tmp_path: Path) -> None:
    """The documented suffix keeps working: `^entry$  # reason` compiles to the entry."""
    allow_file = tmp_path / "privacy-allow.txt"
    allow_file.write_text(
        "^a\\.b$\n^c\\.d$  # reason after two spaces\n^e\\.f$\t# reason after a tab\n",
        encoding="utf-8",
    )

    assert [p.pattern for p in ps.load_allow(allow_file)] == ["^a\\.b$", "^c\\.d$", "^e\\.f$"]


def test_the_shipped_allowlist_entries_compile_byte_identically() -> None:
    """Every shipped entry is its own line, verbatim: the parser adds nothing.

    The three fabricated probe entries are what a truncating parser would have
    changed; a whole-file round-trip is the same assertion for every entry. An
    anchored entry's anchor is compared too, so a lost ``@commit=`` - which would
    widen the exemption back to every line - fails here.
    """
    allow_path = ROOT / ".github" / "privacy-allow.txt"
    lines = allow_path.read_text(encoding="utf-8").splitlines()
    expected = []
    for line in lines:
        if line.strip().startswith("#"):
            continue
        text = ps.allow_expression(line.strip())
        if not text:
            continue
        anchor, pattern = _entry_anchor_and_pattern(text)
        expected.append((anchor, pattern))
    actual = [
        (
            tuple(
                sorted(
                    directive
                    for directive in (
                        f"@commit={entry.commit}" if entry.commit else "",
                        f"@path={entry.path}" if entry.path else "",
                    )
                    if directive
                )
            ),
            entry.pattern,
        )
        for entry in ps.load_allow(allow_path)
    ]

    assert len(expected) >= 5, "the shipped allowlist lost its entries"
    assert actual == expected


def test_the_identity_exemption_is_one_commit_and_one_literal():
    """T-0021: no shipped entry exempts a value outside the commit it was written for."""
    allow = ps.load_allow(ROOT / ".github" / "privacy-allow.txt")
    anchored = [entry for entry in allow if entry.commit is not None]
    assert len(anchored) == 6
    assert {entry.commit for entry in anchored} == {
        "5a850aed4ef7",
        "a2c8a0b76fa4",
        "e4c328e4",
    }
    assert all(entry.path is None for entry in anchored)
    assert len({entry.pattern for entry in anchored}) == 2
    for entry in anchored:
        assert _is_one_escaped_literal(entry.pattern), entry.pattern


def test_a_commit_anchored_entry_exempts_only_that_commit(tmp_path: Path) -> None:
    allow_file = tmp_path / "privacy-allow.txt"
    allow_file.write_text("@commit=5a850aed ^probe@corp\\.internal$  # one commit\n")
    allow = ps.load_allow(allow_file)
    value = "probe@" + "corp" + ".internal"

    def rules(commit: str) -> set:
        return {
            f["rule"]
            for f in ps.scan_lines(
                value,
                f"commit:{commit[:12]}",
                "history:commit",
                ps.RULES,
                allow,
                commit=commit,
            )
        }

    assert rules("5a850aed" + "0" * 32) == set()
    assert "personal-email" in rules("9" * 40)
    assert "personal-email" in {
        f["rule"] for f in ps.scan_lines(value, "docs/Team/Project.md", "tree", ps.RULES, allow)
    }


def test_a_path_anchored_entry_exempts_only_that_path(tmp_path: Path) -> None:
    allow_file = tmp_path / "privacy-allow.txt"
    allow_file.write_text("@path=docs/Team/Project.md ^probe@corp\\.internal$  # one path\n")
    allow = ps.load_allow(allow_file)
    value = "probe@" + "corp" + ".internal"

    assert list(ps.scan_lines(value, "docs/Team/Project.md", "tree", ps.RULES, allow)) == []
    assert [
        f["rule"] for f in ps.scan_lines(value, "src/teamwork/config.py", "tree", ps.RULES, allow)
    ] == ["personal-email"]


def test_an_unknown_or_malformed_anchor_is_refused(tmp_path: Path, capsys) -> None:
    allow_file = tmp_path / "privacy-allow.txt"
    for text in ("@sha=abc ^x$  # unknown key\n", "@commit=nothex ^x$\n", "@commit=5a850aed\n"):
        allow_file.write_text(text, encoding="utf-8")
        with pytest.raises(SystemExit) as caught:
            ps.load_allow(allow_file)
        assert caught.value.code == 2
        assert "anchor" in capsys.readouterr().err


def test_an_allowlist_pattern_that_ends_mid_escape_is_refused(tmp_path: Path, capsys) -> None:
    """A trailing backslash means the comment strip ate part of the pattern.

    ``^ab\\ # reason`` - a space inside the pattern, then the comment marker. The
    remainder ends mid-escape, so the file is rejected instead of compiled into
    something nobody wrote.
    """
    allow_file = tmp_path / "privacy-allow.txt"
    allow_file.write_text("^ab\\ # reason\n", encoding="utf-8")

    with pytest.raises(SystemExit) as caught:
        ps.load_allow(allow_file)

    assert caught.value.code == 2
    assert "mid-escape" in capsys.readouterr().err


def _git(repo: Path, *argv: str, env=None) -> str:
    import subprocess

    done = subprocess.run(
        ["git", "-C", str(repo), *argv],
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(repo.parent), **(env or {})},
    )
    assert done.returncode == 0, (argv, done.stderr)
    return done.stdout.strip()


def _repo_with_a_rewritten_identity(tmp_path: Path) -> tuple:
    """A repo whose personal author survives only in the reflog, after an amend.

    This is exactly the state the documented repair leaves behind: the identity
    is rewritten out of the branch, and the old commit is still an object the
    reflog names - so a blob scan with ``--reflog`` finds it and a commit walk
    without ``--reflog`` does not.
    """
    role = {
        "GIT_AUTHOR_NAME": "Technical Writer",
        "GIT_AUTHOR_EMAIL": "technicalwriter@agents.nidvue.com",
        "GIT_COMMITTER_NAME": "Technical Writer",
        "GIT_COMMITTER_EMAIL": "technicalwriter@agents.nidvue.com",
    }
    leaked = {
        "GIT_AUTHOR_NAME": "Leaky Author",
        "GIT_AUTHOR_EMAIL": "leaky@" + _REAL_MAIL_DOMAIN,
        "GIT_COMMITTER_NAME": "Leaky Author",
        "GIT_COMMITTER_EMAIL": "leaky@" + _REAL_MAIL_DOMAIN,
    }
    repo = tmp_path / "rewritten"
    repo.mkdir()
    _git(repo.parent, "init", "-q", "-b", "main", str(repo))
    _git(repo, "config", "user.name", "Technical Writer")
    _git(repo, "config", "user.email", "technicalwriter@agents.nidvue.com")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-qm", "base", env=role)
    (repo / "b.txt").write_text("y\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-qm", "draft", env=leaked)
    rewritten = _git(repo, "rev-parse", "HEAD")
    _git(repo, "commit", "-q", "--amend", "--reset-author", "-m", "draft", env=role)
    current = _git(repo, "rev-parse", "HEAD")
    assert rewritten != current
    assert (
        _git(repo, "log", "--all", "--format=%ae")
        == "technicalwriter@agents.nidvue.com\ntechnicalwriter@agents.nidvue.com"
    )
    return repo, rewritten, current


def test_a_rewritten_away_identity_in_the_reflog_is_reported(tmp_path: Path) -> None:
    """``--history`` must cover the set its blob walk already covered (T-0024, H7).

    The blob walker ran ``rev-list --objects --all --reflog`` while the commit
    walker ran ``git log --all``: the reflog-only commit had its blobs scanned
    and its author/committer metadata skipped, so a personal mailbox survived the
    repair the scanner's own docstring recommends.
    """
    repo, rewritten, current = _repo_with_a_rewritten_identity(tmp_path)

    findings = ps.scan_commit_metadata(repo, allow=[])

    assert {f["commit"] for f in findings} == {rewritten}
    assert {f["rule"] for f in findings} == {"personal-email"}
    assert not [f for f in findings if f["commit"] == current], "a role mailbox is not a finding"


def test_the_history_scan_reports_the_reflog_identity_end_to_end(tmp_path: Path) -> None:
    """The full history scan agrees with the commit walker about the same set."""
    repo, rewritten, _current = _repo_with_a_rewritten_identity(tmp_path)

    findings = ps.scan_history(repo, allow=[])

    assert "personal-email" in {f["rule"] for f in findings}
    assert rewritten in {f.get("commit") for f in findings if f["rule"] == "personal-email"}


def test_an_expired_reflog_leaves_no_identity_to_report(tmp_path: Path) -> None:
    """The other direction: once the reflog is gone, nothing is left to find.

    The gate must be quiet about the repaired repository - a check that reports
    an identity nobody can recover is a check that cannot be made green.
    """
    repo, _rewritten, current = _repo_with_a_rewritten_identity(tmp_path)
    _git(repo, "reflog", "expire", "--expire=now", "--all")

    assert ps.scan_commit_metadata(repo, allow=[]) == []
    assert [f for f in ps.scan_history(repo, allow=[]) if f["rule"] == "personal-email"] == []
    assert current


_EQUALS_VALUE = "A1b2C3d4" + "E5f6G7h8" + "I9j0K1l2" + "M3n4O5p6"
_DB_PASSWORD = "Zq7Xt9" + "Lm2Pw4"
_AUTH_BLOB = "ZGVwbG95" + "OlpxN1h0" + "OUxtMlB3NA=="
_SLACK_WEBHOOK = (
    "https://hooks.slack.com/services/" + "T024BE7LD/B06ABCDEF/" + "XXxxXXxxXXxxXXxxXXxxXXxx"
)


@pytest.mark.parametrize(
    "line",
    [
        f"conn={_EQUALS_VALUE}",
        f"AccountKey={_EQUALS_VALUE}",
        f"SECRET={_EQUALS_VALUE}",
        f"conn={_EQUALS_VALUE} ",
    ],
)
def test_a_high_entropy_value_written_straight_after_the_equals_is_reported(line):
    """T-0023 S-4: the ``=`` lookbehind made ``NAME=<base64>`` invisible.

    ``_RE_HIGH_ENTROPY`` refused to start a match right after ``=``, so the same
    value was caught when it was written ``NAME = <value>`` and skipped when it
    was written ``NAME=<value>``. The lookbehind no longer excludes ``=``.
    """
    assert "high-entropy-secret" in rules_hit(line + "\n")


@pytest.mark.parametrize(
    "line",
    [f"conn = {_EQUALS_VALUE}", f"conn: {_EQUALS_VALUE}", f"conn= {_EQUALS_VALUE}"],
)
def test_the_spaced_forms_are_still_reported(line):
    """The fix must not trade the old miss for a new one in the other direction."""
    assert "high-entropy-secret" in rules_hit(line + "\n")


def test_an_equals_assignment_of_a_path_is_still_not_a_secret():
    """Dropping ``=`` from the lookbehind does not make every value a secret."""
    line = "root=ProductManager/Artifacts/" + "Harness2" + "\n"
    assert "high-entropy-secret" not in rules_hit(line)


def test_a_slack_incoming_webhook_is_reported():
    assert "api-token" in rules_hit(f"SLACK_WEBHOOK={_SLACK_WEBHOOK}\n")


def test_a_documented_slack_webhook_shape_is_not_reported():
    line = "https://hooks.slack.com/services/<id>/<id>/<token>\n"
    assert "api-token" not in rules_hit(line)


@pytest.mark.parametrize("scheme", ["Bearer", "Basic", "Token"])
def test_an_authorization_credential_is_reported(scheme):
    """``Basic`` was the measured hole; ``Token`` is the same shape."""
    assert "api-token" in rules_hit(f"Authorization: {scheme} {_AUTH_BLOB}\n")


@pytest.mark.parametrize(
    "line",
    [
        "Basic interoperability is explained in the next section.",
        "Token interoperability matters here.",
        "Bearer authentication is required.",
    ],
)
def test_the_scheme_word_in_prose_is_not_a_credential(line):
    """``Basic``/``Token`` are English words: a payload needs a credential signal."""
    assert "api-token" not in rules_hit(line + "\n")


@pytest.mark.parametrize(
    "scheme",
    [
        "postgresql",
        "postgres",
        "mysql",
        "mariadb",
        "mongodb",
        "mongodb+srv",
        "redis",
        "rediss",
        "amqp",
        "amqps",
        "mssql",
        "sqlserver",
    ],
)
def test_a_database_url_with_an_inline_password_is_reported(scheme):
    url = f"{scheme}://app:{_DB_PASSWORD}@db.internal:5432/app"
    assert "api-token" in rules_hit(f"DATABASE_URL={url}\n")


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://user:password@localhost:5432/app",
        "postgresql://app:<password>@db.internal:5432/app",
        "postgresql://${DB_USER}:${DB_PASSWORD}@db.internal:5432/app",
        "postgresql://app" + "@db.internal:5432/app",
        "redis://cache.internal:6379/0",
        "https://example.com/a/b?c=d",
    ],
)
def test_a_documented_connection_string_is_not_a_credential(url):
    """Every example in a manual is one of these: no credential signal, no finding."""
    assert "api-token" not in rules_hit(f"DATABASE_URL={url}\n")


def test_the_allowlist_still_exempts_a_new_shape_and_only_what_it_matches():
    """The allowlist contract is unchanged: it exempts the matched TEXT, no more."""
    url = "postgresql://app:" + _DB_PASSWORD + "@10.0.0.5:5432/app"
    allow = [re.compile("^" + re.escape(url) + "$")]
    assert list(ps.scan_lines(f"DATABASE_URL={url}\n", "x.md", "unit-test", ps.RULES, allow)) == []
    sibling = "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"
    hits = ps.scan_lines(f"URL={url} HANDLE={sibling}\n", "x.md", "unit-test", ps.RULES, allow)
    assert [f["rule"] for f in hits] == ["api-token"]


_PRE_EXISTING_SHAPES = (
    ("api-token", "AWS_ACCESS_KEY_ID=" + "AKIA" + "IOSFODNN7EXAMPLE"),
    ("api-token", "GH_TOKEN=ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"),
    (
        "api-token",
        "GITHUB_TOKEN=github_pat_" + "11ABCDEFG0" + "123456789_abcdefghijklmnopqrstuvwxyz",
    ),
    ("api-token", "CI_JOB_TOKEN=glpat-" + "0123456789abcdefghij"),
    (
        "api-token",
        "//registry.npmjs.org/:_authToken=npm_" + "0123456789abcdefghijklmnopqrstuvwxyz01",
    ),
    ("api-token", "HF_TOKEN=hf_" + "0123456789abcdefghijklmnopqrstuvwxyz0123"),
    ("api-token", "STRIPE=sk_live_" + "0123456789abcdefghijABCD"),
    ("api-token", "MAIL=SG." + "0123456789abcdefghijkl" + "." + "0123456789abcdefghijABCD"),
    ("api-token", "xoxb-" + "1234567890-1234567890123-" + "AbCdEfGhIjKlMnOpQrStUvWx"),
    ("api-token", 'API_KEY="AIza' + "SyA1b2C3d4" + "E5f6G7h8" + "I9j0K1l2" + '"'),
    ("api-token", "OPENAI_API_KEY=sk-" + "A1b2C3d4E5f6G7h8I9j0"),
    (
        "high-entropy-secret",
        "eyJhbGciOiJIUzI1"
        + "NiIsInR5cCI6IkpXVCJ9."
        + "eyJzdWIiOiIxMjM0"
        + "NTY3ODkwIn0."
        + "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ),
    (
        "env-secret",
        'AWS_SECRET_ACCESS_KEY="' + "wJalrXUtnFEMI" + "/K7MDENG/" + "bPxRfiCYEXAMPLEKEY" + '"',
    ),
    ("json-secret", '{"client_secret": "' + "AbCdEf0123456789GhIjKlMn" + '"}'),
    ("private-key", "-----BEGIN " + "RSA PRIVATE KEY-----"),
    ("home-path", "path = /home/" + "realperson/projects/x"),
    ("personal-email", "mail = ping@" + _REAL_MAIL_DOMAIN),
)


@pytest.mark.parametrize("rule,line", _PRE_EXISTING_SHAPES)
def test_a_shape_the_gate_already_caught_is_still_caught(rule, line):
    """The four new holes must be closed without opening one in the old coverage."""
    assert rule in rules_hit(line + "\n")


def store_tree(
    root: Path,
    team: str = "Teamwork",
    role: str = "Developer",
    base: tuple[str, ...] = (".tw", "Teams"),
) -> Path:
    """A minimal team workspace: the layout ``--stores`` discovers by."""
    workspace = root.joinpath(*base) / team
    (workspace / "Global").mkdir(parents=True)
    (workspace / "Roles" / role).mkdir(parents=True)
    return workspace


def test_store_paths_cover_every_named_store(tmp_path: Path) -> None:
    workspace = store_tree(tmp_path)
    legacy = store_tree(tmp_path, base=(".pi", "Teamwork", "Teams"))
    written = {
        "Knowledge.md",
        "Global/GlobalMemory.md",
        "Roles/Developer/ShortTermMemory.md",
        "Roles/Developer/LongTermMemory.md",
        "Roles/Developer/ArchivedMemory.md",
        "Roles/Developer/Lessons.md",
    }
    for rel in written:
        (workspace / rel).write_text("# store\n")
        (legacy / rel).write_text("# store\n")
    assert set(ps.store_paths(tmp_path)) == {f".tw/Teams/Teamwork/{rel}" for rel in written} | {
        f".pi/Teamwork/Teams/Teamwork/{rel}" for rel in written
    }


def test_a_workspace_with_no_team_directory_yields_no_store(tmp_path: Path) -> None:
    assert ps.store_paths(tmp_path) == []
    assert ps.scan_stores(tmp_path, allow=[]) == []


def test_a_secret_in_a_memory_store_is_reported(tmp_path: Path) -> None:
    workspace = store_tree(tmp_path)
    (workspace / "Global" / "GlobalMemory.md").write_text(
        "the deploy key is ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz" + "\n"
    )
    findings = ps.scan_stores(tmp_path, allow=[])
    assert [f["rule"] for f in findings] == ["api-token"]
    assert findings[0]["source"] == "stores"
    assert findings[0]["location"].endswith("Global/GlobalMemory.md:1")


def test_a_personal_address_in_a_role_store_is_reported(tmp_path: Path) -> None:
    workspace = store_tree(tmp_path)
    (workspace / "Roles" / "Developer" / "Lessons.md").write_text(
        "mail " + "someone@" + _REAL_MAIL_DOMAIN + "\n"
    )
    assert {f["rule"] for f in ps.scan_stores(tmp_path, allow=[])} >= {"personal-email"}


def test_a_clean_store_under_the_workspace_is_not_reported_for_its_location(
    tmp_path: Path,
) -> None:
    workspace = store_tree(tmp_path)
    (workspace / "Knowledge.md").write_text(
        "- [K-0001] evidence | scripts/privacy_scan.py --stores -> 0 findings\n"
    )
    assert ps.scan_stores(tmp_path, allow=[]) == []


def test_the_store_scan_counts_the_files_it_read(tmp_path: Path) -> None:
    workspace = store_tree(tmp_path)
    (workspace / "Knowledge.md").write_text("# knowledge\n")
    (workspace / "Roles" / "Developer" / "Lessons.md").write_text("# lessons\n")
    stats = {"store_files": 0}
    ps.scan_stores(tmp_path, allow=[], stats=stats)
    assert stats["store_files"] == 2


def test_a_host_path_cited_in_a_store_record_is_not_reported(tmp_path: Path) -> None:
    workspace = store_tree(tmp_path)
    cited = ps._host_state(".pi/", "agent/", "npm/") + "package.json"
    (workspace / "Knowledge.md").write_text(f"- statement: the extension was removed ({cited})\n")
    assert ps.scan_stores(tmp_path, allow=[]) == []


def test_the_same_host_path_outside_a_record_field_is_still_reported(tmp_path: Path) -> None:
    workspace = store_tree(tmp_path)
    cited = ps._host_state(".pi/", "agent/", "npm/") + "package.json"
    (workspace / "Knowledge.md").write_text(f"see {cited}\n")
    assert {f["rule"] for f in ps.scan_stores(tmp_path, allow=[])} >= {"agent-config"}


def test_a_secret_on_a_store_record_field_is_still_reported(tmp_path: Path) -> None:
    workspace = store_tree(tmp_path)
    token = "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"
    (workspace / "Knowledge.md").write_text(f"- evidence: export TOKEN={token}\n")
    assert {f["rule"] for f in ps.scan_stores(tmp_path, allow=[])} >= {"api-token"}


_CACHED_LINES = [
    "plain line with nothing to report",
    'TOKEN = "' + "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz" + '"',
    "author: Ping <" + "ping@" + _REAL_MAIL_DOMAIN + ">",
    "# TODO carry the " + "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz",
    "path /home/" + "someone/notes.txt",
    "",
]


def _scan_cached(text: str, path: str = "docs/Team/Archive.md", allow=()):
    return [
        (f["rule"], f["path"], f["line"], f.raw)
        for f in ps.scan_lines(text, path, "history:blob", ps.RULES, list(allow))
    ]


def test_the_line_memo_does_not_change_a_single_finding():
    """Equivalence: the memoised scan must equal the uncached one, line for line."""
    text = "\n".join(_CACHED_LINES) + "\n"
    limit = ps._LINE_CACHE_LIMIT
    try:
        ps.reset_line_cache()
        ps._LINE_CACHE_LIMIT = 0
        uncached = [(rule, path, raw) for rule, path, _line, raw in _scan_cached(text)]
        ps._LINE_CACHE_LIMIT = limit
        ps.reset_line_cache()
        cached = [(rule, path, raw) for rule, path, _line, raw in _scan_cached(text * 3)]
    finally:
        ps._LINE_CACHE_LIMIT = limit
        ps.reset_line_cache()
    assert cached, "the corpus must report something, or this proves nothing"
    assert cached == uncached * 3


def test_a_repeated_line_is_derived_once(monkeypatch):
    """The archive is re-rendered per merge: a repeated line is scanned once."""
    calls = []
    real = ps._line_verdicts

    def counted(line, flags, compiled, allow, private_re):
        calls.append(line)
        return real(line, flags, compiled, allow, private_re)

    monkeypatch.setattr(ps, "_line_verdicts", counted)
    ps.reset_line_cache()
    for _ in range(20):
        _scan_cached("\n".join(_CACHED_LINES) + "\n")
    assert len(calls) == len(_CACHED_LINES), "one derivation per distinct line, not per occurrence"
    ps.reset_line_cache()


def test_the_memo_is_per_allowlist():
    """An allowlisted hit must stay exempt when the same line recurs elsewhere."""
    line = _CACHED_LINES[1] + "\n"
    allow = [re.compile(re.escape("ghp_"))]
    ps.reset_line_cache()
    assert _scan_cached(line), "without the allowlist the planted token is reported"
    assert _scan_cached(line, allow=allow) == [], "with it, the same line is exempt"
    ps.reset_line_cache()


def test_the_memo_is_per_private_domain_set(monkeypatch):
    """A domain added to the environment must not be masked by a cached verdict."""
    domain = "freshly" + "-private.example"
    line = f"mail: someone@{domain}\n"
    monkeypatch.delenv("TEAMWORK_PRIVATE_DOMAINS", raising=False)
    ps.reset_line_cache()
    assert "private-domain" not in {rule for rule, *_ in _scan_cached(line)}
    monkeypatch.setenv("TEAMWORK_PRIVATE_DOMAINS", domain)
    assert "private-domain" in {rule for rule, *_ in _scan_cached(line)}
    ps.reset_line_cache()


def test_the_memo_stays_bounded():
    """A history of unique lines must not grow the memo without limit."""
    limit = ps._LINE_CACHE_LIMIT
    try:
        ps.reset_line_cache()
        ps._LINE_CACHE_LIMIT = 5
        _scan_cached("".join(f"unique line {n}\n" for n in range(50)))
        assert len(ps._LINE_CACHE) == 5
    finally:
        ps._LINE_CACHE_LIMIT = limit
        ps.reset_line_cache()


def test_a_credential_in_an_old_archive_render_survives_the_memo(tmp_path: Path):
    """The memo must not hide a hit that only one historical render carries."""
    repo = tmp_path / "archive-history"
    repo.mkdir()
    _git(repo.parent, "init", "-q", "-b", "main", str(repo))
    ident = {
        "GIT_AUTHOR_NAME": "Developer",
        "GIT_AUTHOR_EMAIL": "developer@agents.nidvue.com",
        "GIT_COMMITTER_NAME": "Developer",
        "GIT_COMMITTER_EMAIL": "developer@agents.nidvue.com",
    }
    planted = "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"
    body = ["# Archive", "", "| id | result |", "|---|---|"]
    for revision in range(6):
        if revision == 1:
            body.append(f"| leak | `TOKEN={planted}` |")
        else:
            body.append(f"| entry-{revision} | ok |")
        (repo / "Archive.md").write_text("\n".join(body) + "\n", encoding="utf-8")
        _git(repo, "add", ".", env=ident)
        _git(repo, "commit", "-qm", f"render {revision}", env=ident)

    findings = [f for f in ps.scan_history(repo, allow=[]) if f["rule"] == "api-token"]

    assert findings, "a credential in one historical render must still be reported"
    assert planted in {f.raw for f in findings}


def _summary_line(out: str) -> str:
    lines = [ln for ln in out.splitlines() if ln.startswith("privacy_scan: PASS")]
    lines += [ln for ln in out.splitlines() if ln.startswith("privacy_scan: FAIL")]
    assert len(lines) == 1, f"exactly one summary line expected, got {lines!r}"
    return lines[0]


def test_the_summary_names_the_allowlist_that_was_applied(tmp_path: Path, capsys) -> None:
    """M26 S-4: FAIL read identically with and without ``--allow``.

    The red gate was misread as a leak because the one-line summary never said
    whether an allowlist had been applied. Both arms must state it.
    """
    repo, _planted = _repo_with_planted_credential(tmp_path)
    allow = tmp_path / "allow.txt"
    allow.write_text("^no-such-value-here$\n", encoding="utf-8")
    capsys.readouterr()

    assert ps.main(["--tree", "--root", str(repo), "--quiet"]) == 1
    without = _summary_line(capsys.readouterr().out)
    assert without.startswith("privacy_scan: FAIL - ") and "in tree" in without
    assert "allow=none" in without, "a FAIL without an allowlist must say allow=none"

    assert ps.main(["--tree", "--root", str(repo), "--quiet", "--allow", str(allow)]) == 1
    with_allow = _summary_line(capsys.readouterr().out)
    assert with_allow.startswith("privacy_scan: FAIL - ") and "in tree" in with_allow
    assert f"allow={allow}" in with_allow, "a FAIL with an allowlist must name it"
    assert with_allow != without

    allow.write_text("^ghp_[0-9a-z]+$\n", encoding="utf-8")
    assert ps.main(["--tree", "--root", str(repo), "--quiet", "--allow", str(allow)]) == 0
    passing = _summary_line(capsys.readouterr().out)
    assert passing.startswith("privacy_scan: PASS - 0 finding(s) in tree")
    assert f"allow={allow}" in passing, "a PASS must state the allowlist too"


def test_the_summary_states_the_history_scope_and_ref_count(tmp_path: Path, capsys) -> None:
    """M26 S-3: the same revision got a different verdict per checkout.

    The history scope is ``--all --reflog``, so a local backup ref makes commits
    appear that a fresh CI clone never sees. A PASS must state what it covered.
    """
    repo, _planted = _repo_with_planted_credential(tmp_path)
    capsys.readouterr()

    assert ps.main(["--tree", "--root", str(repo), "--quiet"]) == 1
    head = _summary_line(capsys.readouterr().out)
    assert "scope=head" in head, "a tree-only run covers the checkout, not the history"
    assert "refs=" not in head

    import subprocess

    (repo / "staged_only.py").write_text(f'TOKEN = "{_planted}"\n', encoding="utf-8")
    subprocess.run(("git", "add", "staged_only.py"), cwd=repo, check=True, capture_output=True)
    assert ps.main(["--staged", "--root", str(repo), "--quiet"]) == 1
    staged = _summary_line(capsys.readouterr().out)
    assert "scope=index" in staged, "a --staged run reads the index, not HEAD"
    assert "scope=head" not in staged

    assert ps.main(["--tree", "--history", "--root", str(repo), "--quiet"]) == 1
    history = _summary_line(capsys.readouterr().out)
    assert "refs=1 scope=all+reflog" in history, "a fresh repo has exactly one ref"


_ROLE_ENV = {
    "GIT_AUTHOR_NAME": "Technical Writer",
    "GIT_AUTHOR_EMAIL": "technicalwriter@agents.nidvue.com",
    "GIT_COMMITTER_NAME": "Technical Writer",
    "GIT_COMMITTER_EMAIL": "technicalwriter@agents.nidvue.com",
}
_MARKER_TOKEN = "ghp_" + "0123456789abcdefghijklmnopqrstuvwxyz"


def _repo_with_files(tmp_path: Path, name: str, files: dict[str, str]) -> Path:
    repo = tmp_path / name
    repo.mkdir()
    for rel, text in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main", ".")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base", env=_ROLE_ENV)
    return repo


def _watermark_run(repo: Path, watermark: Path, *extra: str) -> tuple[int, dict]:
    import subprocess

    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "privacy_scan.py"),
            "--tree",
            "--root",
            str(repo),
            "--json",
            "--watermark",
            str(watermark),
            *extra,
        ],
        capture_output=True,
        text=True,
    )
    return done.returncode, json.loads(done.stdout)


def test_watermark_round_trip(tmp_path: Path) -> None:
    state = {
        "version": "rules-v1",
        "files": {
            "a.py": {"path": "a.py", "mtime_ns": 1, "size": 2, "digest": "abc"},
        },
    }
    path = tmp_path / "wm.json"
    ps.save_watermark(path, state)
    assert ps.load_watermark(path) == state


def test_a_corrupt_or_missing_watermark_loads_as_an_empty_state(tmp_path: Path) -> None:
    path = tmp_path / "wm.json"
    assert ps.load_watermark(path) == {}
    for text in ("{not json", "[]", '{"version": "v", "files": "bad"}', '{"version": "v"}'):
        path.write_text(text, encoding="utf-8")
        assert ps.load_watermark(path) == {}
    path.write_text(
        '{"version": "v", "files": {"a.py": {"path": "a.py", "mtime_ns": true, '
        '"size": 1, "digest": "x"}}}',
        encoding="utf-8",
    )
    assert ps.load_watermark(path) == {}


def test_watermark_save_is_atomic_and_readable_back(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "wm.json"
    ps.save_watermark(path, {"version": "v", "files": {}})
    assert list(tmp_path.glob("**/*.tmp")) == []
    assert ps.load_watermark(path) == {"version": "v", "files": {}}


@pytest.mark.skipif(os.name == "nt", reason="Windows chmod only toggles the read-only bit")
def test_watermark_save_is_mode_0600(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "wm.json"
    ps.save_watermark(path, {"version": "v", "files": {}})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_scan_fingerprint_tracks_content_size_and_mtime(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"hello\n")
    first = ps.scan_fingerprint(target)
    assert set(first) == {"path", "mtime_ns", "size", "digest"}
    assert len(first["digest"]) == 64
    assert first["size"] == 6

    target.write_bytes(b"hello!!\n")
    changed = ps.scan_fingerprint(target)
    assert changed["digest"] != first["digest"]
    assert changed["size"] != first["size"]

    target.write_bytes(b"hello\n")
    restored = ps.scan_fingerprint(target)
    assert restored["digest"] == first["digest"]

    later = first["mtime_ns"] + 2_000_000_000
    os.utime(target, ns=(later, later))
    touched = ps.scan_fingerprint(target)
    assert touched["mtime_ns"] == later
    assert touched["digest"] == first["digest"]


def test_a_rule_set_change_invalidates_every_entry(tmp_path: Path, monkeypatch, capsys) -> None:
    repo = _repo_with_files(tmp_path, "rules", {"ok.py": "MARKER = 1\n"})
    watermark = tmp_path / "wm.json"
    code, report = _watermark_run(repo, watermark)
    assert (code, report["finding_count"]) == (0, 0)
    assert "ok.py" in ps.load_watermark(watermark)["files"]

    before = ps._ruleset_version()
    monkeypatch.setattr(
        ps,
        "RULES",
        (*ps.RULES, {"id": "marker-rule", "severity": "low", "regex": re.compile("MARKER")}),
    )
    ps.reset_line_cache()
    assert ps._ruleset_version() != before
    capsys.readouterr()
    code = ps.main(["--tree", "--root", str(repo), "--json", "--watermark", str(watermark)])
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert [f["rule"] for f in report["findings"]] == ["marker-rule"]


def test_an_unchanged_tree_with_a_watermark_matches_a_full_scan(tmp_path: Path) -> None:
    repo, _planted = _repo_with_planted_credential(tmp_path)
    watermark = tmp_path / "wm.json"

    import subprocess

    full = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "privacy_scan.py"),
            "--tree",
            "--root",
            str(repo),
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert full.returncode == 1
    expected = json.loads(full.stdout)["findings"]

    first = _watermark_run(repo, watermark)
    second = _watermark_run(repo, watermark)
    assert first[0] == second[0] == 1
    assert first[1]["findings"] == expected
    assert second[1]["findings"] == expected
    state = ps.load_watermark(watermark)
    assert state["version"] == ps._ruleset_version()
    assert "leak.py" not in state["files"]


def test_a_changed_file_is_detected_with_a_watermark(tmp_path: Path) -> None:
    repo = _repo_with_files(tmp_path, "changed", {"ok.py": "VALUE = 42\n"})
    watermark = tmp_path / "wm.json"
    code, report = _watermark_run(repo, watermark)
    assert (code, report["finding_count"]) == (0, 0)
    assert "ok.py" in ps.load_watermark(watermark)["files"]

    (repo / "ok.py").write_text(f'TOKEN = "{_MARKER_TOKEN}"\n', encoding="utf-8")
    code, report = _watermark_run(repo, watermark)
    assert code == 1
    assert "api-token" in {f["rule"] for f in report["findings"]}
    assert "ok.py" not in ps.load_watermark(watermark)["files"]


def test_history_is_always_scanned_with_a_watermark(tmp_path: Path) -> None:
    repo = _repo_with_files(tmp_path, "history", {"ok.py": "VALUE = 42\n"})
    (repo / "past.py").write_text(f'TOKEN = "{_MARKER_TOKEN}"\n', encoding="utf-8")
    _git(repo, "add", "past.py")
    _git(repo, "commit", "-qm", "plant", env=_ROLE_ENV)
    (repo / "past.py").unlink()
    _git(repo, "add", "-u")
    _git(repo, "commit", "-qm", "remove", env=_ROLE_ENV)

    watermark = tmp_path / "wm.json"
    import subprocess

    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "privacy_scan.py"),
            "--tree",
            "--history",
            "--root",
            str(repo),
            "--json",
            "--watermark",
            str(watermark),
        ],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1
    findings = json.loads(done.stdout)["findings"]
    assert "api-token" in {f["rule"] for f in findings if f["path"] == "past.py"}
    assert "ok.py" in ps.load_watermark(watermark)["files"]


def test_reset_watermark_forces_a_full_rescan(tmp_path: Path) -> None:
    repo = _repo_with_files(tmp_path, "reset", {"ok.py": "VALUE = 42\n"})
    (repo / "ok.py").write_text(f'TOKEN = "{_MARKER_TOKEN}"\n', encoding="utf-8")
    fingerprint = ps.scan_fingerprint(repo / "ok.py")
    fingerprint["path"] = "ok.py"
    watermark = tmp_path / "wm.json"
    ps.save_watermark(
        watermark,
        {"version": ps._ruleset_version(), "files": {"ok.py": fingerprint}},
    )

    import subprocess

    command = [
        sys.executable,
        str(ROOT / "scripts" / "privacy_scan.py"),
        "--tree",
        "--root",
        str(repo),
        "--quiet",
        "--watermark",
        str(watermark),
    ]
    assert subprocess.run(command, capture_output=True, text=True).returncode == 0
    reset = subprocess.run([*command, "--reset-watermark"], capture_output=True, text=True)
    assert reset.returncode == 1
    assert "ok.py" not in ps.load_watermark(watermark)["files"]


def test_reset_watermark_requires_the_watermark_flag(tmp_path: Path, capsys) -> None:
    assert ps.main(["--tree", "--root", str(tmp_path), "--reset-watermark"]) == 2
    assert "requires --watermark" in capsys.readouterr().err


def test_no_watermark_cli_output_is_unchanged(tmp_path: Path, capsys) -> None:
    repo, _planted = _repo_with_planted_credential(tmp_path)
    capsys.readouterr()
    assert ps.main(["--tree", "--root", str(repo)]) == 1
    assert capsys.readouterr().out == (
        "leak.py:1: [critical/api-token] <redacted-api-token>\n"
        "leak.py:1: [critical/env-secret] <redacted-env-secret>\n"
        "privacy_scan: FAIL - 2 finding(s) in tree; allow=none scope=head\n"
    )

    clean = _repo_with_files(tmp_path, "snapshot-clean", {"ok.py": "VALUE = 42\n"})
    capsys.readouterr()
    assert ps.main(["--tree", "--root", str(clean)]) == 0
    assert capsys.readouterr().out == (
        "privacy_scan: PASS - 0 finding(s) in tree; allow=none scope=head\n"
    )
