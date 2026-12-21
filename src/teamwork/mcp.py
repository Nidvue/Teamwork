"""JSON-RPC 2.0 MCP stdio server exposing four read-only Teamwork tools."""

from __future__ import annotations

import io
import json
import math
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, BinaryIO, TextIO, cast

from . import logging as event_log
from .version import __version__

PROTOCOL_VERSION = "2024-11-05"
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
MAX_MESSAGE_BYTES = 1024 * 1024
MAX_HEADER_LINES = 64

_HEADER_LINE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9-]*\s*:")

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
_TOOL_SCHEMAS: dict[str, dict[str, Any]] = {tool["name"]: tool["inputSchema"] for tool in TOOLS}


def _text_result(data: Any) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(data, sort_keys=True, ensure_ascii=False)}]
    }


def _error_result(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _rpc_error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _validate_arguments(name: str, arguments: dict[str, Any]) -> str | None:
    schema = _TOOL_SCHEMAS[name]
    properties: dict[str, Any] = schema.get("properties", {})
    if schema.get("additionalProperties") is False:
        extra = sorted(key for key in arguments if key not in properties)
        if extra:
            return f"unexpected argument(s) for {name}: {', '.join(extra)}"
    for key, value in arguments.items():
        prop = properties.get(key)
        if not isinstance(prop, dict):
            continue
        expected = prop.get("type")
        if expected == "string" and not isinstance(value, str):
            return f"{key} must be a string"
        if expected == "boolean" and not isinstance(value, bool):
            return f"{key} must be a boolean"
    if name == "task_list" and arguments.get("all") is False and arguments.get("agent") is None:
        return "agent is required when all is false"
    return None


def _read_exact_text_bytes(stream_in: TextIO, length: int) -> str | None:
    chunks: list[str] = []
    byte_count = 0
    while byte_count < length:
        remaining = length - byte_count
        step = max(1, remaining // 4)
        chunk = stream_in.read(step)
        if not chunk:
            return None
        chunks.append(chunk)
        byte_count += len(chunk.encode("utf-8"))
        if byte_count > length:
            return None
    return "".join(chunks)


def _drain_text_headers(stream_in: TextIO) -> None:
    while True:
        more = stream_in.readline(8192)
        if not more or not more.strip():
            return
        while len(more.encode("utf-8")) >= 8192 and not more.endswith("\n"):
            more = stream_in.readline(8192)
            if not more:
                return


def _drain_byte_headers(buf: BinaryIO) -> None:
    while True:
        more = buf.readline(8192)
        if not more or not more.strip():
            return
        while len(more) >= 8192 and not more.endswith(b"\n"):
            more = buf.readline(8192)
            if not more:
                return


def _iter_framed_text(stream_in: TextIO) -> Iterator[tuple[str, str | None, int | None]]:
    while True:
        line = stream_in.readline(MAX_MESSAGE_BYTES + 1)
        if not line:
            return
        if len(line.encode("utf-8")) > MAX_MESSAGE_BYTES and not line.endswith("\n"):
            while True:
                rest = stream_in.readline(MAX_MESSAGE_BYTES + 1)
                if not rest or rest.endswith("\n"):
                    break
            yield ("ndjson", None, INVALID_REQUEST)
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith(("{", "[")) and _HEADER_LINE_RE.match(stripped):
            headers: dict[str, str] = {}
            header_line = stripped
            header_count = 1
            oversized = False
            while header_line:
                if ":" in header_line:
                    hname, hval = header_line.split(":", 1)
                    headers[hname.strip().lower()] = hval.strip()
                nxt = stream_in.readline(8192)
                if not nxt:
                    break
                if len(nxt.encode("utf-8")) >= 8192 and not nxt.endswith("\n"):
                    oversized = True
                    while True:
                        rest = stream_in.readline(8192)
                        if not rest or rest.endswith("\n"):
                            break
                    _drain_text_headers(stream_in)
                    break
                header_line = nxt.strip()
                if header_line:
                    header_count += 1
                    if header_count > MAX_HEADER_LINES:
                        oversized = True
                        _drain_text_headers(stream_in)
                        break
            if oversized:
                yield ("content-length", None, INVALID_REQUEST)
                continue
            raw_len = headers.get("content-length")
            if raw_len is None:
                yield ("content-length", None, INVALID_REQUEST)
                continue
            try:
                content_length = int(raw_len)
            except ValueError:
                yield ("content-length", None, INVALID_REQUEST)
                continue
            if content_length < 0 or content_length > MAX_MESSAGE_BYTES:
                yield ("content-length", None, INVALID_REQUEST)
                continue
            if content_length == 0:
                yield ("content-length", "", None)
                continue
            body = _read_exact_text_bytes(stream_in, content_length)
            if body is None:
                yield ("content-length", None, PARSE_ERROR)
                return
            yield ("content-length", body, None)
            continue
        if len(line.encode("utf-8")) > MAX_MESSAGE_BYTES:
            yield ("ndjson", None, INVALID_REQUEST)
            continue
        yield ("ndjson", line, None)


def _iter_framed_bytes(stream_in: io.TextIOWrapper) -> Iterator[tuple[str, str | None, int | None]]:
    buf = cast(BinaryIO, stream_in.buffer)
    while True:
        raw_line = buf.readline(MAX_MESSAGE_BYTES + 1)
        if not raw_line:
            return
        if len(raw_line) > MAX_MESSAGE_BYTES and not raw_line.endswith(b"\n"):
            while True:
                rest = buf.readline(MAX_MESSAGE_BYTES + 1)
                if not rest or rest.endswith(b"\n"):
                    break
            yield ("ndjson", None, INVALID_REQUEST)
            continue
        stripped = raw_line.strip()
        if not stripped:
            continue
        text_head = stripped.decode("utf-8", "replace")
        if not text_head.startswith(("{", "[")) and _HEADER_LINE_RE.match(text_head):
            headers: dict[str, str] = {}
            header_line = text_head
            header_count = 1
            oversized = False
            while header_line:
                if ":" in header_line:
                    hname, hval = header_line.split(":", 1)
                    headers[hname.strip().lower()] = hval.strip()
                nxt = buf.readline(8192)
                if not nxt:
                    break
                if len(nxt) >= 8192 and not nxt.endswith(b"\n"):
                    oversized = True
                    while True:
                        rest = buf.readline(8192)
                        if not rest or rest.endswith(b"\n"):
                            break
                    _drain_byte_headers(buf)
                    break
                header_line = nxt.decode("utf-8", "replace").strip()
                if header_line:
                    header_count += 1
                    if header_count > MAX_HEADER_LINES:
                        oversized = True
                        _drain_byte_headers(buf)
                        break
            if oversized:
                yield ("content-length", None, INVALID_REQUEST)
                continue
            raw_len = headers.get("content-length")
            if raw_len is None:
                yield ("content-length", None, INVALID_REQUEST)
                continue
            try:
                content_length = int(raw_len)
            except ValueError:
                yield ("content-length", None, INVALID_REQUEST)
                continue
            if content_length < 0 or content_length > MAX_MESSAGE_BYTES:
                yield ("content-length", None, INVALID_REQUEST)
                continue
            if content_length == 0:
                yield ("content-length", "", None)
                continue
            body_bytes = buf.read(content_length)
            if not body_bytes or len(body_bytes) != content_length:
                yield ("content-length", None, PARSE_ERROR)
                return
            try:
                body = body_bytes.decode("utf-8")
            except UnicodeDecodeError:
                yield ("content-length", None, PARSE_ERROR)
                continue
            yield ("content-length", body, None)
            continue
        if len(raw_line) > MAX_MESSAGE_BYTES:
            yield ("ndjson", None, INVALID_REQUEST)
            continue
        try:
            yield ("ndjson", raw_line.decode("utf-8"), None)
        except UnicodeDecodeError:
            yield ("ndjson", None, PARSE_ERROR)


def _write_response(
    stream_out: TextIO, framing: str, response: dict[str, Any] | list[dict[str, Any]]
) -> None:
    encoded_str = json.dumps(response, sort_keys=True, ensure_ascii=False)
    if framing == "content-length":
        payload = encoded_str.encode("utf-8")
        frame = f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii") + payload
        if type(stream_out) is io.TextIOWrapper and getattr(stream_out, "buffer", None) is not None:
            out_buf = cast(BinaryIO, stream_out.buffer)
            out_buf.write(frame)
            out_buf.flush()
        else:
            stream_out.write(f"Content-Length: {len(payload)}\r\n\r\n" + encoded_str)
            stream_out.flush()
    else:
        stream_out.write(encoded_str + "\n")
        stream_out.flush()


class MCPServer:
    def __init__(self, root: Path, team: str | None = None) -> None:
        self.root = Path(root).resolve()
        self.team = team

    def _is_team_root(self, path: Path) -> bool:
        from . import config

        return (path / config.DIR_ROLES).is_dir() or (path / config.F_MAP).is_file()

    def _is_teams_layout(self, path: Path) -> bool:
        from . import config

        parts = path.parts
        if (
            len(parts) >= 4
            and parts[-2] == config.TEAMS_SUBDIR
            and parts[-3] == config.TEAM_ROOT_DIR
        ):
            return True
        return (
            len(parts) >= 5
            and parts[-2] == config.TEAMS_SUBDIR
            and parts[-3] == "Teamwork"
            and parts[-4] == ".pi"
        )

    def _team_root(self) -> Path:
        from . import config, names

        if self._is_team_root(self.root):
            return self.root
        slug = names.team_slug(self.root, self.team or "")
        primary = self.root / config.TEAM_ROOT_DIR / config.TEAMS_SUBDIR / slug
        if primary.exists():
            return primary
        legacy = self.root / config.LEGACY_TEAM_ROOT_DIR / config.TEAMS_SUBDIR / slug
        if legacy.exists():
            return legacy
        return primary

    def _project_root(self) -> Path:
        from . import config

        if self._is_team_root(self.root) and self._is_teams_layout(self.root):
            if (
                len(self.root.parents) >= 3
                and self.root.parent.name == config.TEAMS_SUBDIR
                and self.root.parents[1].name == config.TEAM_ROOT_DIR
            ):
                return self.root.parents[2]
            return self.root.parents[3]
        return self.root

    def _team_board(self) -> dict[str, Any]:
        from . import config, layout

        project_root = self._project_root()
        board = project_root.joinpath(*config.DIR_DOCS, "Board.md")
        if (board.exists() or board.is_symlink()) and not layout._inside(project_root, board):
            raise ValueError("Board.md escapes project root")
        text = board.read_text(encoding="utf-8") if board.is_file() else ""
        return {"team": self._team_root().name, "board": text}

    def _task_list(self, arguments: dict[str, Any]) -> dict[str, Any]:
        from . import config, layout, names, records

        error = _validate_arguments("task_list", arguments)
        if error is not None:
            raise ValueError(error)
        team_root = self._team_root()
        roles = layout.list_roles(team_root)
        agent = arguments.get("agent")
        status = arguments.get("status")
        if agent is not None:
            wanted = names.resolve_role(agent)
            roles = [role for role in roles if role == wanted]
        tasks: list[dict[str, Any]] = []
        for role in roles:
            path = layout.role_dir(team_root, role) / config.F_TASKS
            if (path.exists() or path.is_symlink()) and not layout._inside(team_root, path):
                raise ValueError(f"TaskQueue.md for {role} escapes team root")
            for task in records.parse_tasks(path):
                if status is not None and task["status"] != status:
                    continue
                tasks.append({**task, "role": role})
        tasks.sort(key=lambda task: (task["priority"], task["id"]))
        return {"tasks": tasks, "count": len(tasks), "roles": roles}

    def _criteria_list(self) -> dict[str, Any]:
        from . import layout, records

        team_root = self._team_root()
        path = layout.criteria_path(team_root)
        if (path.exists() or path.is_symlink()) and not layout._inside(team_root, path):
            raise ValueError("Criteria.md escapes team root")
        items = records.parse_criteria(path)
        return {
            "criteria": items,
            "count": len(items),
            "verified": sum(1 for item in items if item["status"] == "verified"),
        }

    def _health_check(self) -> dict[str, Any]:
        from . import health

        return health.run_health_check(
            self._project_root(),
            self._team_root(),
            skip_git_check=os.environ.get("TEAMWORK_SKIP_GIT_CHECK") == "1",
        ).to_dict()

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            if name in TOOL_NAMES:
                validation_error = _validate_arguments(name, arguments)
                if validation_error is not None:
                    return _error_result(validation_error)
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

    def _handle_one(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict):
            return _rpc_error(None, INVALID_REQUEST, "invalid JSON-RPC request")
        has_id = "id" in message
        msg_id = message.get("id")
        valid_id = (
            msg_id is None
            or isinstance(msg_id, str)
            or (isinstance(msg_id, int) and not isinstance(msg_id, bool))
            or (isinstance(msg_id, float) and math.isfinite(msg_id) and msg_id.is_integer())
        )
        if has_id and not valid_id:
            return _rpc_error(None, INVALID_REQUEST, "invalid JSON-RPC id")
        if message.get("jsonrpc") != "2.0":
            return _rpc_error(msg_id if has_id else None, INVALID_REQUEST, "jsonrpc must be '2.0'")
        method = message.get("method")
        if not isinstance(method, str) or not method.strip():
            return _rpc_error(
                msg_id if has_id else None, INVALID_REQUEST, "method must be a non-empty string"
            )
        if "params" in message:
            raw_params = message["params"]
            if raw_params is not None and not isinstance(raw_params, (dict, list)):
                return _rpc_error(
                    msg_id if has_id else None,
                    INVALID_REQUEST,
                    "params must be an object or array",
                )
        if not has_id:
            return None
        if method == "initialize":
            if not isinstance(message.get("params"), dict):
                return _rpc_error(msg_id, INVALID_PARAMS, "initialize requires params object")
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "teamwork", "version": __version__},
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": list(TOOLS)}}
        if method == "tools/call":
            params = message.get("params")
            if not isinstance(params, dict):
                return _rpc_error(msg_id, INVALID_PARAMS, "tools/call requires params")
            name = params.get("name")
            arguments = params.get("arguments", {})
            if not isinstance(name, str) or name not in TOOL_NAMES:
                return _rpc_error(msg_id, INVALID_PARAMS, f"unknown tool: {name}")
            if not isinstance(arguments, dict):
                return _rpc_error(msg_id, INVALID_PARAMS, "arguments must be an object")
            validation_error = _validate_arguments(name, arguments)
            if validation_error is not None:
                return _rpc_error(msg_id, INVALID_PARAMS, validation_error)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": self._call_tool(name, arguments),
            }
        return _rpc_error(msg_id, METHOD_NOT_FOUND, f"method not found: {method}")

    def handle(self, message: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
        if isinstance(message, list):
            if not message:
                return _rpc_error(None, INVALID_REQUEST, "empty batch")
            responses: list[dict[str, Any]] = []
            for item in message:
                reply = self._handle_one(item)
                if reply is not None:
                    responses.append(reply)
            return responses if responses else None
        return self._handle_one(message)

    def serve(self, stream_in: TextIO, stream_out: TextIO) -> int:
        if type(stream_in) is io.TextIOWrapper and getattr(stream_in, "buffer", None) is not None:
            messages = _iter_framed_bytes(stream_in)
        else:
            messages = _iter_framed_text(stream_in)
        for framing, raw_body, frame_error in messages:
            correlation_id = event_log.new_correlation_id()
            method = "<parse_error>"
            status = "error"
            response: dict[str, Any] | list[dict[str, Any]] | None
            if frame_error is not None:
                label = (
                    "message too large or invalid framing"
                    if frame_error == INVALID_REQUEST
                    else "parse error: incomplete frame"
                )
                response = _rpc_error(None, frame_error, label)
            else:
                try:
                    message = json.loads(str(raw_body))
                except (ValueError, TypeError) as exc:
                    response = _rpc_error(None, PARSE_ERROR, f"parse error: {exc}")
                else:
                    if isinstance(message, dict) and isinstance(message.get("method"), str):
                        method = str(message["method"])
                    elif isinstance(message, list):
                        method = "<batch>"
                    else:
                        method = "<invalid_request>"
                    response = self.handle(message)
                    if response is None:
                        status = "ok"
                    elif isinstance(response, list):
                        status = (
                            "error"
                            if any(
                                "error" in item
                                or (
                                    isinstance(item.get("result"), dict)
                                    and item["result"].get("isError") is True
                                )
                                for item in response
                            )
                            else "ok"
                        )
                    else:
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
            if response is not None:
                _write_response(stream_out, framing, response)
        return 0
