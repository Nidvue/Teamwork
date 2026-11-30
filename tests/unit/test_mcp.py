"""Owner: developer. Layer: unit. Area: mcp."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from teamwork import mcp

TEAM = "TestTeam"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    team = root / ".pi" / "Teamwork" / "Teams" / TEAM
    (team / "Roles" / "Developer").mkdir(parents=True)
    (team / "Roles" / "CEO").mkdir(parents=True)
    (team / "Agents").mkdir()
    (team / "Ledger.jsonl").write_text(json.dumps({"seq": 1}) + "\n", encoding="utf-8")
    (team / "Criteria.md").write_text(
        "# Criteria\n\n## AC-1 first criterion\n- status: verified\n\n"
        "## AC-2 second criterion\n- status: open\n",
        encoding="utf-8",
    )
    (team / "Roles" / "Developer" / "TaskQueue.md").write_text(
        "# Task queue - developer\n\n## T-0001 alpha\n- priority: P0\n- status: todo\n\n"
        "## T-0002 beta\n- priority: P1\n- status: doing\n",
        encoding="utf-8",
    )
    docs = root / "docs" / "Team"
    docs.mkdir(parents=True)
    (docs / "Board.md").write_text(
        "# Board\n\n| role | id | area | state | pr | merged revision |\n", encoding="utf-8"
    )
    return root


@pytest.fixture
def server(project: Path) -> mcp.MCPServer:
    return mcp.MCPServer(project, TEAM)


def _call(server: mcp.MCPServer, name: str, arguments: dict[str, Any] | None = None) -> dict:
    response = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
    )
    assert response["id"] == 7
    assert "error" not in response
    result = response["result"]
    assert result.get("isError") is not True
    return json.loads(result["content"][0]["text"])


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_tools_contract() -> None:
    assert isinstance(mcp.TOOLS, tuple)
    assert [tool["name"] for tool in mcp.TOOLS] == [
        "team_board",
        "task_list",
        "criteria_list",
        "health_check",
    ]
    for tool in mcp.TOOLS:
        assert tool["description"]
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert isinstance(schema["properties"], dict)
        assert schema["additionalProperties"] is False
    assert json.dumps(mcp.TOOLS)


def test_initialize(server: mcp.MCPServer) -> None:
    response = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert response["jsonrpc"] == "2.0"
    assert response["id"] == 1
    result = response["result"]
    assert result["protocolVersion"] == mcp.PROTOCOL_VERSION
    assert result["capabilities"]["tools"] == {}
    assert result["serverInfo"]["name"]
    assert result["serverInfo"]["version"]


def test_ping(server: mcp.MCPServer) -> None:
    assert server.handle({"jsonrpc": "2.0", "id": 2, "method": "ping"}) == {
        "jsonrpc": "2.0",
        "id": 2,
        "result": {},
    }


def test_tools_list(server: mcp.MCPServer) -> None:
    response = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert [tool["name"] for tool in response["result"]["tools"]] == [
        tool["name"] for tool in mcp.TOOLS
    ]


@pytest.mark.parametrize("name", ["team_board", "task_list", "criteria_list", "health_check"])
def test_tools_call(server: mcp.MCPServer, name: str) -> None:
    data = _call(server, name)
    assert isinstance(data, dict)
    if name == "team_board":
        assert data["board"].startswith("# Board")
    elif name == "task_list":
        assert data["count"] == 2
        assert [task["id"] for task in data["tasks"]] == ["T-0001", "T-0002"]
    elif name == "criteria_list":
        assert data["count"] == 2
        assert data["verified"] == 1
    else:
        assert data["status"] in ("ok", "degraded", "fail")
        assert data["checks"]


def test_task_list_filters(server: mcp.MCPServer) -> None:
    by_role = _call(server, "task_list", {"agent": "developer"})
    assert by_role["roles"] == ["developer"]
    assert by_role["count"] == 2
    by_status = _call(server, "task_list", {"status": "doing"})
    assert [task["id"] for task in by_status["tasks"]] == ["T-0002"]
    empty = _call(server, "task_list", {"agent": "reviewer"})
    assert empty["tasks"] == []


def test_unknown_method_and_tool(server: mcp.MCPServer) -> None:
    unknown = server.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
    assert unknown["error"]["code"] == -32601
    assert (
        server.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call"})["error"]["code"]
        == -32602
    )
    for params in (
        {"name": "nope"},
        {"name": 3},
        {"name": "ping", "arguments": []},
    ):
        assert (
            server.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": params})[
                "error"
            ]["code"]
            == -32602
        )


def test_tool_helper_failure_is_a_result(
    server: mcp.MCPServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    from teamwork import health

    def unavailable(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("helper unavailable")

    monkeypatch.setattr(health, "run_health_check", unavailable)
    response = server.handle(
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "health_check"}}
    )
    result = response["result"]
    assert result["isError"] is True
    assert result["content"][0]["text"]


def test_serve_parse_error_and_eof(server: mcp.MCPServer) -> None:
    stream_in = io.StringIO('{"broken"\n{"jsonrpc":"2.0","id":9,"method":"ping"}\n')
    stream_out = io.StringIO()
    assert server.serve(stream_in, stream_out) == 0
    lines = stream_out.getvalue().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["error"]["code"] == -32700
    assert json.loads(lines[1])["result"] == {}
    assert server.serve(io.StringIO(""), io.StringIO()) == 0


def test_module_import_has_no_side_effect(project: Path) -> None:
    src = Path(mcp.__file__).resolve().parents[2] / "src"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src)
    code = (
        "import os,sys,json;"
        "before=set(os.listdir('.'));"
        "import teamwork.mcp as module;"
        "after=set(os.listdir('.'));"
        "lazy=[n for n in ('teamwork.engine','teamwork.health','teamwork.records',"
        "'teamwork.layout','teamwork.config') if n in sys.modules];"
        "print(json.dumps({'new':sorted(after-before),'lazy':lazy,'tools':len(module.TOOLS)}))"
    )
    run = subprocess.run(
        [sys.executable, "-c", code],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == {"new": [], "lazy": [], "tools": 4}


def test_tools_never_mutate_the_team_tree(server: mcp.MCPServer, project: Path) -> None:
    before = _snapshot(project)
    for name in [tool["name"] for tool in mcp.TOOLS]:
        _call(server, name)
    assert _snapshot(project) == before


def test_team_root_can_be_passed_directly(project: Path) -> None:
    team = project / ".pi" / "Teamwork" / "Teams" / TEAM
    server = mcp.MCPServer(team)
    assert _call(server, "team_board")["board"].startswith("# Board")
