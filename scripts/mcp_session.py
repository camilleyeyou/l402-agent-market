#!/usr/bin/env python3
"""Drive one MCP stdio session against a command and print what came back.

    mcp_session.py STEP [STEP ...] -- COMMAND [ARGS ...]

Spawns COMMAND, does the MCP handshake (initialize, notifications/initialized),
then runs each STEP in order and prints one JSON object:

    {"server": <serverInfo>, "steps": [{"step": "...", "isError": bool,
      "body": <the tool's JSON text, parsed>} ...], "stderr": "..."}

STEP is one of:
    list              tools/list (body = the list of tool names)
    search:<query>    tools/call search_notes
    buy:<doc_id>      tools/call buy_note
    buy#<n>           tools/call buy_note on the n-th hit of the last search

stdout of COMMAND must carry JSON-RPC only (newline-delimited); anything else
there fails the session. Used by scripts/check-mcp.sh; stdlib only.
"""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading

TIMEOUT = 120  # seconds per response (a regtest payment takes a few)


def main() -> int:
    if "--" not in sys.argv:
        print(__doc__, file=sys.stderr)
        return 2
    i = sys.argv.index("--")
    steps, cmd = sys.argv[1:i], sys.argv[i + 1 :]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, bufsize=1)
    lines: queue.Queue[str | None] = queue.Queue()
    err: list[str] = []

    def pump_out() -> None:
        for line in proc.stdout:  # type: ignore[union-attr]
            lines.put(line)
        lines.put(None)

    def pump_err() -> None:
        for line in proc.stderr:  # type: ignore[union-attr]
            err.append(line)

    threading.Thread(target=pump_out, daemon=True).start()
    threading.Thread(target=pump_err, daemon=True).start()

    next_id = 0

    def send(method: str, params: dict | None = None, notify: bool = False) -> dict | None:
        nonlocal next_id
        msg: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            next_id += 1
            msg["id"] = next_id
        proc.stdin.write(json.dumps(msg) + "\n")  # type: ignore[union-attr]
        proc.stdin.flush()  # type: ignore[union-attr]
        if notify:
            return None
        while True:
            line = lines.get(timeout=TIMEOUT)
            if line is None:
                raise RuntimeError("server closed stdout")
            resp = json.loads(line)  # non-JSON on stdout fails here, as it should
            if resp.get("id") == next_id:
                if "error" in resp:
                    raise RuntimeError(f"{method}: {resp['error']}")
                return resp["result"]

    out: dict = {"steps": []}
    try:
        init = send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                   "clientInfo": {"name": "check-mcp", "version": "0"}})
        out["server"] = init["serverInfo"]  # type: ignore[index]
        send("notifications/initialized", notify=True)
        hits: list[dict] = []
        for step in steps:
            if step == "list":
                tools = send("tools/list", {})["tools"]  # type: ignore[index]
                out["steps"].append({"step": step, "isError": False, "body": sorted(t["name"] for t in tools)})
                continue
            if step.startswith("search:"):
                name, args = "search_notes", {"query": step[len("search:"):]}
            elif step.startswith("buy:"):
                name, args = "buy_note", {"doc_id": step[len("buy:"):]}
            elif step.startswith("buy#"):
                name, args = "buy_note", {"doc_id": hits[int(step[4:])]["doc_id"]}
            else:
                raise ValueError(f"unknown step {step!r}")
            r = send("tools/call", {"name": name, "arguments": args})
            body = json.loads(r["content"][0]["text"])  # type: ignore[index]
            if name == "search_notes" and not r.get("isError"):  # type: ignore[union-attr]
                hits = body["results"]
            out["steps"].append({"step": step, "isError": bool(r.get("isError")), "body": body})  # type: ignore[union-attr]
    except Exception as e:  # report, then fail
        out["error"] = f"{type(e).__name__}: {e}"
    finally:
        proc.stdin.close()  # type: ignore[union-attr]
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        out["stderr"] = "".join(err)
    print(json.dumps(out))
    return 1 if "error" in out else 0


if __name__ == "__main__":
    sys.exit(main())
