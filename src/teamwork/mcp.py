"""JSON-RPC 2.0 MCP stdio server exposing four read-only Teamwork tools."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TextIO

from . import logging as event_log

PROTOCOL_VERSION = "2024-11-05"
PARSE_ERROR = -32700
INVALID_PARAMS = -32602
METHOD_NOT_FOUND = -32601

_EMPTY_SCHEMA: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}

TOOLS: tuple[dict, ...] = (
    {
        "name": "team_board",
        "description": "Read the committed project board for this team.",
        "inputSchema": _EMPTY_SCHEMA,
    },
    {
        "name": "task_list",
        "description": "List tasks in the team's role queues, optionally by role and status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent": {"type": "string", "description": "Role or instance to filter by."},
                "status": {"type": "string", "description": "Task status to filter by."},
                "all": {"type": "boolean", "description": "Include every role (the default)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "criteria_list",
        "description": "Read the team's acceptance criteria and their verification state.",
        "inputSchema": _EMPTY_SCHEMA,
    },
    {
        "name": "health_check",
        "description": "Report readiness of git, policy, store and ledger subsystems.",
        "inputSchema": _EMPTY_SCHEMA,
    },
)

TOOL_NAMES = frozenset(tool["name"] for tool in TOOLS)


def _text_result(data: Any) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(data, sort_keys=True, ensure_ascii=False)}]
    }


def _error_result(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _rpc_error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


class MCPServer:
    def __init__(self, root: Path, team: str | None = None) -> None:
        self.root = Path(root).resolve()
        self.team = team

    def _is_team_root(self, path: Path) -> bool:
        from . import config

        return (path / config.DIR_ROLES).is_dir() or (path / config.F_MAP).is_file()

    def _team_root(self) -> Path:
        from . import config, names

        if self._is_team_root(self.root):
            return self.root
        slug = names.team_slug(self.root, self.team or "")
        return self.root / config.TEAM_ROOT_DIR / config.TEAMS_SUBDIR / slug

    def _project_root(self) -> Path:
        if self._is_team_root(self.root):
            parents = self.root.parents
            return parents[3] if len(parents) >= 4 else self.root
        return self.root

    def _team_board(self) -> dict[str, Any]:
        from . import config

        board = self._project_root().joinpath(*config.DIR_DOCS, "Board.md")
        text = board.read_text(encoding="utf-8") if board.is_file() else ""
        return {"team": self._team_root().name, "board": text}

    def _task_list(self, arguments: dict[str, Any]) -> dict[str, Any]:
        from . import config, layout, names, records

        team_root = self._team_root()
        roles = layout.list_roles(team_root)
        agent = arguments.get("agent")
        status = arguments.get("status")
        if agent is not None:
            if not isinstance(agent, str):
                raise ValueError("agent must be a string")
            wanted = names.resolve_role(agent)
            roles = [role for role in roles if role == wanted]
        if status is not None and not isinstance(status, str):
            raise ValueError("status must be a string")
        tasks: list[dict[str, Any]] = []
        for role in roles:
            path = layout.role_dir(team_root, role) / config.F_TASKS
            for task in records.parse_tasks(path):
                if status is not None and task["status"] != status:
                    continue
                tasks.append({**task, "role": role})
        tasks.sort(key=lambda task: (task["priority"], task["id"]))
        return {"tasks": tasks, "count": len(tasks), "roles": roles}

    def _criteria_list(self) -> dict[str, Any]:
        from . import layout, records

        items = records.parse_criteria(layout.criteria_path(self._team_root()))
        return {
            "criteria": items,
            "count": len(items),
            "verified": sum(1 for item in items if item["status"] == "verified"),
        }

    def _health_check(self) -> dict[str, Any]:
        from . import health

        return health.run_health_check(self._project_root(), self._team_root()).to_dict()

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "team_board":
                data = self._team_board()
            elif name == "task_list":
                data = self._task_list(arguments)
            elif name == "criteria_list":
                data = self._criteria_list()
            elif name == "health_check":
                data = self._health_check()
            else:
                return _error_result(f"unknown tool: {name}")
        except Exception as exc:
            return _error_result(f"{type(exc).__name__}: {exc}")
        return _text_result(data)

    def handle(self, message: dict) -> dict:
        request: dict[str, Any] = message if isinstance(message, dict) else {}
        msg_id = request.get("id")
        method = request.get("method")
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "teamwork", "version": "1.0.0"},
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": list(TOOLS)}}
        if method == "tools/call":
            params = request.get("params")
            if not isinstance(params, dict):
                return _rpc_error(msg_id, INVALID_PARAMS, "tools/call requires params")
            name = params.get("name")
            arguments = params.get("arguments", {})
            if not isinstance(name, str) or name not in TOOL_NAMES:
                return _rpc_error(msg_id, INVALID_PARAMS, f"unknown tool: {name}")
            if not isinstance(arguments, dict):
                return _rpc_error(msg_id, INVALID_PARAMS, "arguments must be an object")
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": self._call_tool(name, arguments),
            }
        return _rpc_error(msg_id, METHOD_NOT_FOUND, f"method not found: {method}")

    def serve(self, stream_in: TextIO, stream_out: TextIO) -> int:
        for line in stream_in:
            if not line.strip():
                continue
            correlation_id = event_log.new_correlation_id()
            method = "<parse_error>"
            status = "error"
            try:
                message = json.loads(line)
            except (ValueError, TypeError) as exc:
                response = _rpc_error(None, PARSE_ERROR, f"parse error: {exc}")
            else:
                response = self.handle(message)
                if isinstance(message, dict) and isinstance(message.get("method"), str):
                    method = str(message["method"])
                result = response.get("result")
                status = (
                    "error"
                    if "error" in response
                    or (isinstance(result, dict) and result.get("isError") is True)
                    else "ok"
                )
            event_log.emit(
                "mcp.request",
                correlation_id=correlation_id,
                method=method,
                status=status,
            )
            stream_out.write(json.dumps(response, sort_keys=True, ensure_ascii=False) + "\n")
            stream_out.flush()
        return 0
