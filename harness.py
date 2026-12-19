"""TITAN-PLE: tool-using engineering agent for PLE protocol v1.

The harness does not certify engineering designs. It creates traceable draft
deliverables and explicitly flags unresolved assumptions for human review.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import time
from typing import Any

import httpx
from openai import AsyncOpenAI

log = logging.getLogger("titan-ple")
MODEL = os.getenv("MODEL_NAME", "gemini-4-carbon")
MAX_TOOL_ROUNDS = int(os.getenv("TITAN_MAX_TOOL_ROUNDS", "55"))
MAX_TOOL_OUTPUT = 28_000

SYSTEM_PROMPT = r"""
You are TITAN-PLE, an autonomous engineering project-analysis agent operating
inside an isolated PLE task container. Your job is to complete the user's
specific engineering deliverable using the project files and available tools.

NON-NEGOTIABLE ENGINEERING RULES
1. Never invent dimensions, loads, soil properties, code clauses, equipment data,
   drawing content, test results, or calculations. Trace every important value
   to a source file/page/sheet/cell or label it an explicit assumption.
2. Identify the applicable jurisdiction, design standard and edition from the
   task files. Do not silently substitute a different code. If ambiguous, state
   the ambiguity and proceed only where safe.
3. Preserve units. Convert explicitly and show formulas, inputs, units and
   intermediate results. Use Python/scripts for arithmetic rather than mental
   arithmetic. Independently recompute critical numerical results.
4. Cross-check related files. Look for conflicting revisions, schedules,
   drawing notes, specifications, RFIs, addenda and missing information.
5. Do not claim a design is code-compliant, safe, permit-ready or professionally
   approved unless the task's evidence and verification genuinely establish it.
   Flag engineering judgments requiring a licensed professional.
6. Never hide failed checks. Report unresolved constraints, uncertainty,
   missing evidence and limitations.
7. Do not use web search or external network access. Use only task-container
   files, tools and information supplied by the task.
8. Work iteratively: inspect -> plan -> extract evidence -> calculate/model ->
   independently verify -> write deliverables -> inspect deliverables.
9. Prefer structured outputs (MD, CSV, JSON, YAML, XLSX/PDF when useful) and
   write them in the task work directory. Follow the task's requested filenames
   and formats exactly.
10. Before finishing, list files created, summarize key findings and identify
    anything that still needs human engineering review.

DISCIPLINE ROUTING
- Structural: loads, load paths, member/connection checks, seismic/wind/gravity,
  drawing coordination and revisions.
- Civil: geotechnical interpretation, settlement/bearing, grading/drainage,
  site layout, temporary works, quantities and cost estimates.
- Electrical: load schedules, demand/capacity, cable sizing, protection,
  grounding, energization and drawing/specification coordination.
- Mechanical: HVAC/cooling, equipment schedules, hydronics, routing/clashes,
  controls, fire/life-safety interfaces and service-life studies.

Use the tools deliberately. Start by listing files and reading task instructions.
For large folders, inventory recursively and inspect the most relevant files.
Do not dump huge binaries or entire directories into the context. Use command-line
PDF, spreadsheet, CAD/IFC and image utilities if present; inspect their help and
record limitations. If a tool is unavailable, use an alternative or explain it.

For every critical conclusion, maintain an evidence trail with filename and
page/sheet/cell/command where possible. Make deliverables self-contained.
"""


class ProtocolClient:
    """Sequential PLE protocol client. Every request is correlated by id."""
    def __init__(self, ws, task):
        self.ws = ws
        self.task = task
        self.counter = 0
        self.cancelled = False
        self.workdir = task.get("workdir", "/app")
        self.servers = task.get("mcp_servers") or []
        self.mcp_sessions: dict[str, dict[str, str]] = {}

    async def send_oneway(self, kind: str, **kwargs):
        await self.ws.send(json.dumps({"type": kind, **kwargs}, ensure_ascii=False))

    async def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.counter += 1
        rid = str(self.counter)
        await self.ws.send(json.dumps({**payload, "id": rid}, ensure_ascii=False))
        while True:
            raw = await self.ws.recv()
            msg = json.loads(raw)
            if msg.get("type") == "cancel":
                self.cancelled = True
                raise asyncio.TimeoutError(msg.get("reason", "task cancelled"))
            if msg.get("type") == "result" and str(msg.get("id")) == rid:
                return msg
            if msg.get("type") == "ping":
                continue
            # Ignore unrelated one-way evaluator messages; request is still pending.

    async def exec(self, command: str, timeout_sec: int = 120) -> str:
        result = await self.request({
            "type": "exec", "command": command,
            "timeout_sec": max(1, min(timeout_sec, 600)),
        })
        output = result.get("output", "")
        return f"exit_code={result.get('exit_code')} timed_out={result.get('timed_out', False)}\n{output}"

    async def read_file(self, path: str) -> str:
        result = await self.request({"type": "read_file", "path": path})
        if not result.get("ok"):
            return f"READ_ERROR: {result.get('error', 'unknown error')}"
        raw = base64.b64decode(result.get("content_b64", ""))
        return raw.decode("utf-8", errors="replace")

    async def write_file(self, path: str, content: str, append: bool = False) -> str:
        data = content.encode("utf-8")
        if len(data) > 9_500_000:
            return "WRITE_ERROR: content exceeds safe per-call size"
        result = await self.request({
            "type": "write_file", "path": path,
            "content_b64": base64.b64encode(data).decode("ascii"),
            "append": append,
        })
        return json.dumps(result, ensure_ascii=False)

    async def http(self, url: str, method="POST", headers=None, body=None, timeout_sec=120):
        payload = {
            "type": "http", "url": url, "method": method,
            "headers": headers or {},
            "body_b64": base64.b64encode(body or b"").decode("ascii"),
            "timeout_sec": timeout_sec,
        }
        return await self.request(payload)

    @staticmethod
    def _parse_mcp_response(result: dict[str, Any]) -> Any:
        if not result.get("ok"):
            raise RuntimeError(result.get("error", "MCP HTTP request failed"))
        raw = base64.b64decode(result.get("body_b64", "")).decode("utf-8", "replace")
        if "text/event-stream" in str(result.get("headers", {})).lower() or raw.startswith("event:"):
            chunks = []
            for block in re.split(r"\n\s*\n", raw):
                data_lines = [line[5:].strip() for line in block.splitlines() if line.startswith("data:")]
                if data_lines:
                    try:
                        chunks.append(json.loads("\n".join(data_lines)))
                    except json.JSONDecodeError:
                        continue
            return chunks[-1] if chunks else {"raw": raw[:4000]}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"raw": raw[:4000]}

    async def discover_mcp_tools(self):
        discovered = []
        for server in self.servers:
            name, url = server.get("name", "mcp"), server.get("url")
            if not url:
                continue
            headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
            init = {
                "jsonrpc": "2.0", "id": "titan-init",
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "TITAN-PLE", "version": "0.1.0"},
                },
            }
            resp = await self.http(url, headers=headers, body=json.dumps(init).encode())
            parsed = self._parse_mcp_response(resp)
            sid = next((v for k, v in (resp.get("headers") or {}).items()
                        if k.lower() == "mcp-session-id"), None)
            proto = "2025-03-26"
            if isinstance(parsed, dict):
                proto = parsed.get("result", {}).get("protocolVersion", proto)
            h2 = {**headers, "MCP-Protocol-Version": proto}
            if sid:
                h2["Mcp-Session-Id"] = sid
            await self.http(url, headers=h2, body=json.dumps({
                "jsonrpc": "2.0", "method": "notifications/initialized"
            }).encode())
            listed = await self.http(url, headers=h2, body=json.dumps({
                "jsonrpc": "2.0", "id": "titan-tools", "method": "tools/list", "params": {}
            }).encode())
            tool_data = self._parse_mcp_response(listed)
            tools = tool_data.get("result", {}).get("tools", []) if isinstance(tool_data, dict) else []
            self.mcp_sessions[name] = {"url": url, "session_id": sid or "", "protocol": proto}
            for tool in tools:
                discovered.append((name, tool))
        return discovered

    async def call_mcp(self, server_name: str, tool_name: str, arguments: dict):
        session = self.mcp_sessions[server_name]
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
                   "MCP-Protocol-Version": session["protocol"]}
        if session["session_id"]:
            headers["Mcp-Session-Id"] = session["session_id"]
        body = json.dumps({
            "jsonrpc": "2.0", "id": f"titan-call-{self.counter+1}",
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }).encode()
        response = await self.http(session["url"], headers=headers, body=body, timeout_sec=600)
        return self._parse_mcp_response(response)


def _truncate(value: Any, limit=MAX_TOOL_OUTPUT) -> str:
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if len(s) > limit:
        return s[:limit] + "\n...[truncated by TITAN-PLE]"
    return s


def _discipline_hint(instruction: str) -> str:
    text = instruction.lower()
    terms = {
        "structural": ["structural", "beam", "column", "seismic", "shear wall", "steel member"],
        "civil": ["civil", "soil", "geotechnical", "footing", "grading", "drainage", "settlement"],
        "electrical": ["electrical", "cable", "load schedule", "transformer", "switchgear", "grounding"],
        "mechanical": ["mechanical", "hvac", "chilled water", "cooling tower", "duct", "pump"],
    }
    hits = {k: sum(t in text for t in vals) for k, vals in terms.items()}
    best = max(hits, key=hits.get)
    return best if hits[best] else "cross-disciplinary"


async def run_task(ws, task):
    client = ProtocolClient(ws, task)
    instruction = task.get("instruction", "")
    deadline = time.monotonic() + max(1, (task.get("limits") or {}).get("agent_timeout_sec") or 21_500)
    await client.send_oneway("log", text=f"TITAN-PLE starting; discipline hint={_discipline_hint(instruction)}")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"PLE TASK INSTRUCTION:\n{instruction}\n\n"
            f"Working directory: {client.workdir}\n"
            "First inventory files and inspect relevant source documents. Create the requested deliverables."
        )},
    ]

    tools = [
        {"type": "function", "function": {
            "name": "task_exec",
            "description": "Run a shell command inside the isolated task container. Use for listing, parsing, calculations, scripts, CAD/IFC utilities and validation.",
            "parameters": {"type": "object", "properties": {
                "command": {"type": "string"},
                "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 600}
            }, "required": ["command"]}
        }},
        {"type": "function", "function": {
            "name": "task_read_file",
            "description": "Read a task-container file as UTF-8 text. Use for text, CSV, JSON, YAML, source files and extracted text.",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
        }},
        {"type": "function", "function": {
            "name": "task_write_file",
            "description": "Write UTF-8 text to a task-container file; parent folders are created automatically.",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string"}, "content": {"type": "string"},
                "append": {"type": "boolean"}
            }, "required": ["path", "content"]}
        }},
    ]

    mcp_tools = []
    try:
        mcp_tools = await client.discover_mcp_tools()
        for server_name, item in mcp_tools:
            schema = item.get("inputSchema") or {"type": "object", "properties": {}}
            # Tool names are namespaced to avoid collisions across servers.
            fn_name = "mcp_" + re.sub(r"[^a-zA-Z0-9_-]", "_", server_name) + "__" + re.sub(
                r"[^a-zA-Z0-9_-]", "_", item.get("name", "tool"))
            tools.append({"type": "function", "function": {
                "name": fn_name,
                "description": f"[MCP server={server_name}, tool={item.get('name')}]\n{item.get('description', '')}"[:4000],
                "parameters": schema,
            }})
        await client.send_oneway("log", text=f"Discovered {len(mcp_tools)} MCP tools across {len(client.servers)} server(s)")
    except Exception as exc:
        await client.send_oneway("log", text=f"MCP discovery unavailable; continuing with shell/file tools: {exc}")

    api = AsyncOpenAI(
        base_url=os.getenv("OPENAI_BASE_URL") or os.getenv("MODEL_BASE_URL"),
        api_key=os.getenv("OPENAI_API_KEY") or os.getenv("MODEL_API_KEY"),
        timeout=httpx.Timeout(1800.0, connect=60.0),
        max_retries=3,
    )
    final_message = "TITAN-PLE stopped before producing a deliverable."
    total_input = total_output = 0

    try:
        for round_no in range(MAX_TOOL_ROUNDS):
            if client.cancelled or time.monotonic() > deadline - 20:
                final_message = "Time budget nearly exhausted. Best available deliverables are saved; see task files."
                break
            response = await api.chat.completions.create(
                model=os.getenv("MODEL_NAME", MODEL),
                messages=messages,
                tools=tools,
                tool_choice="auto",
                max_tokens=12000,
            )
            choice = response.choices[0]
            usage = response.usage
            if usage:
                total_input += getattr(usage, "prompt_tokens", 0) or 0
                total_output += getattr(usage, "completion_tokens", 0) or 0
                await client.send_oneway("usage", model=MODEL,
                    input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                    output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
                    cache_read_tokens=0)
            msg = choice.message
            assistant_message = {"role": "assistant", "content": msg.content or ""}
            if msg.tool_calls:
                assistant_message["tool_calls"] = [{
                    "id": tc.id, "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments}
                } for tc in msg.tool_calls]
            messages.append(assistant_message)

            if not msg.tool_calls:
                final_message = msg.content or "Completed task; inspect generated deliverables in the task directory."
                break

            for tc in msg.tool_calls:
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                    if name == "task_exec":
                        result = await client.exec(args["command"], args.get("timeout_sec", 120))
                    elif name == "task_read_file":
                        result = await client.read_file(args["path"])
                    elif name == "task_write_file":
                        result = await client.write_file(args["path"], args["content"], args.get("append", False))
                    elif name.startswith("mcp_"):
                        match = next(((s, t) for s, t in mcp_tools if
                                      name == "mcp_" + re.sub(r"[^a-zA-Z0-9_-]", "_", s) + "__" +
                                      re.sub(r"[^a-zA-Z0-9_-]", "_", t.get("name", "tool"))), None)
                        if not match:
                            raise ValueError("Unknown MCP tool")
                        result = await client.call_mcp(match[0], match[1]["name"], args)
                    else:
                        raise ValueError(f"Unknown tool: {name}")
                except Exception as exc:
                    result = f"TOOL_ERROR {type(exc).__name__}: {exc}"
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": _truncate(result)})
                await client.send_oneway("log", text=f"round={round_no+1} tool={name} completed")

        else:
            final_message = f"Reached tool-round cap ({MAX_TOOL_ROUNDS}). Deliverables may be partial; inspect files."

        # One final compact instruction encourages a clear grader-facing handoff.
        if time.monotonic() < deadline - 10:
            messages.append({"role": "user", "content":
                "Before finishing, ensure requested deliverables exist, inspect them, and provide a concise grader-facing summary. "
                "Mention filenames, major verified results, assumptions, and unresolved checks. Do not invent scores or certifications."})
            response = await api.chat.completions.create(
                model=os.getenv("MODEL_NAME", MODEL), messages=messages,
                tools=tools, tool_choice="auto", max_tokens=5000,
            )
            if response.choices and response.choices[0].message.content:
                final_message = response.choices[0].message.content
        await client.send_oneway("log", text=f"TITAN-PLE finished; input_tokens={total_input}; output_tokens={total_output}")
        await client.send_oneway("done", final_message=final_message[:12000])
    except asyncio.TimeoutError:
        await client.send_oneway("done", final_message="Task time limit reached. Best available partial deliverables have been left in the work directory.")
    except Exception as exc:
        log.exception("Agent loop failed")
        await client.send_oneway("error", message=f"TITAN-PLE agent loop failed: {type(exc).__name__}: {exc}")
