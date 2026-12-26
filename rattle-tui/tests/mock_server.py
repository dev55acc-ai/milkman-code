"""A local stand-in for the OpenCode v2 server, and a fake model provider.

The mock sends its event stream in chunks that ignore event and character
boundaries, which is what a client must survive."""

import base64
import json
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote

SID = "ses_mock"


class Mock(ThreadingHTTPServer):
    daemon_threads = True
    FLOOD = 200_000

    def __init__(self, password="mock-pass"):
        super().__init__(("127.0.0.1", 0), Handler)
        self.auth = "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()
        self.streams = []
        self.log = []
        self.bodies = []
        self.directories = set()
        self.directory = "/a b"
        self.sessions = {SID: {"title": "First session", "messages": []}}
        self.asks, self.forms, self.diffs, self.active = [], [], [], {}
        self.children = []
        self.files = []  # attachments of each prompt
        self.keys = []  # provider keys that were saved
        self.account = []  # Authorization headers of balance requests
        self.created = 0
        self.creates = []
        self.mcp = []  # as in GET /api/mcp
        self.mcp_errors = {}  # what connecting to a server ends with
        self.settle = threading.Event()  # connecting waits for this
        self.settle.set()
        self.config = []
        self.plugins = [{"source": {"type": "builtin"}, "state": {"status": "active"}, "id": f"b{i}"} for i in range(3)]
        self.providers = [{"id": "p", "name": "Mock AI", "activation": "enabled", "settings": {"apiKey": "sk-S3cret"}},
                          {"id": "q", "name": "Off AI", "activation": "disabled"}]
        self.models = None
        self.down = False  # refuse the event stream
        self.done = threading.Event()
        self.stop = threading.Event()
        self.reply = threading.Event()
        self.coding_edits = threading.Event()
        self.coding_finish = threading.Event()
        self.coding_edits.set()
        self.coding_finish.set()
        self.url = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def event(self, kind, **data):
        if kind.startswith("session."):
            data = {"sessionID": SID, **data}
        frame = {"id": "evt_x", "type": kind, "data": data}
        self.raw(f"data: {json.dumps(frame, ensure_ascii=False)}\n\n".encode())

    def mcp_set(self, name, status, error=None, title=None):
        row = {"name": name, "status": {"status": status, **({"error": error} if error else {})}, **({"title": title} if title else {})}
        self.mcp = sorted([r for r in self.mcp if r["name"] != name] + [row], key=lambda r: r["name"])
        self.event("mcp.status.changed", server=name)

    def mcp_move(self, name, verb):
        """Connect or disconnect as the real server does: the reply waits until it has settled."""
        if not any(r["name"] == name for r in self.mcp):
            return 404, {"message": f"MCP server not found: {name}"}
        if verb == "disconnect":
            self.mcp_set(name, "disabled")
            return 204, None
        self.mcp_set(name, "pending")
        self.settle.wait(10)
        error = self.mcp_errors.get(name)
        self.mcp_set(name, "failed" if error else "connected", error)
        return 204, None

    def add(self, kind, sid=SID, **data):
        """Store a message, as the real server does once it is complete."""
        messages = self.sessions[sid]["messages"]
        m = {"id": f"msg_{sid}_{len(messages)}", "type": kind, "time": {"created": len(messages)}, **data}
        messages.append(m)
        return m["id"]

    def raw(self, data):
        for q in list(self.streams):
            q.put(data)

    def drop(self):
        for q in list(self.streams):
            q.put(None)

    def run(self, text):
        m = {"assistantMessageID": "msg_a", "ordinal": 0}
        self.event("session.execution.started")
        self.event("session.step.started", model={"id": "vendor/model-x", "providerID": "mock"}, assistantMessageID="msg_a")
        if text == "scroll":
            body = "\n".join(f"row {i}" for i in range(200))
            self.event("session.text.delta", delta=body, **m)
            self.event("session.text.ended", text=body, **m)
        elif text == "flood":
            # One paragraph in many small events, built first so sending is fast.
            frames = [{"type": "session.text.delta", "data": {"sessionID": SID, "delta": f"w{n} ", **m}} for n in range(self.FLOOD)]
            blob = "".join(f"data: {json.dumps(f)}\n\n" for f in frames).encode()
            self.raw(blob[:50000])
            time.sleep(0.2)
            self.raw(blob[50000:])
            self.event("session.text.delta", delta="end", **m)
        elif text == "hostile":
            self.event("session.text.delta", delta="safe \x1b[2J\x1b]0;owned\x07\x9b31m\x00 end", **m)
        elif text == "stop me":
            self.event("session.text.delta", delta="going on", **m)
            self.stop.wait(10)
            self.event("session.execution.interrupted", reason="user")
            return
        elif text == "ask":
            self.event("session.tool.input.started", id="call_p", name="shell")
            self.event("session.tool.called", id="call_p", input={"command": "rm x"})
            self.event("permission.asked", id="per_1", sessionID=SID, action="shell", resources=["rm x"])
            self.reply.wait(10)
            self.event("permission.replied", sessionID=SID, requestID="per_1", reply="once")
            self.event("session.tool.failed", id="call_p", error={"type": "x", "message": "no such file"})
        elif text == "fail":
            error = {"type": "x", "message": 'quota "used" up'}
            self.event("session.execution.failed", error=error)
            self.add("idle", outcome="failed", error=error)
            return
        elif text == "edit":
            self.edit()
        elif text == "Polish the argument parser":
            self.coding_turn()
        elif text == "markdown":
            for i in range(0, len(MARKDOWN), 7):  # cuts marks and fences anywhere
                self.event("session.text.delta", delta=MARKDOWN[i : i + 7], **m)
            time.sleep(0.2)
            self.event("session.text.ended", text=MARKDOWN, **m)
        elif text in ("code", "table"):
            whole = CODE if text == "code" else TABLE
            for i in range(0, len(whole), 5):
                self.event("session.text.delta", delta=whole[i : i + 5], **m)
                time.sleep(0.002)
            time.sleep(0.2)
            self.event("session.text.ended", text=whole, **m)
        elif text == "swarm":
            self.swarm()
            return
        elif text == "question":
            self.ask_form()
        elif text == "cut off":
            return self.cut_off()
        else:
            self.event("session.reasoning.delta", delta="Thinking it over", **m)
            self.event("session.reasoning.ended", text="Thinking it over", **m)
            self.event("session.tool.input.started", id="call_1", name="shell")
            self.event("session.tool.called", id="call_1", input={"command": "echo hi"})
            time.sleep(0.2)
            self.event("session.tool.success", id="call_1", content=[{"type": "text", "text": "\x1b[32mhi from tool\x1b[0m\n"}])
            words = [f"tok{i}" for i in range(100)] + ["naïve", "日本語", "done."]
            for w in words:
                self.event("session.text.delta", delta=w + " ", **m)
                time.sleep(0.025)
            self.event("session.text.ended", text=" ".join(words), **m)
            self.event("session.usage.updated", cost=0.060134, tokens={"input": 1200, "output": 34, "reasoning": 0, "cache": {"read": 0, "write": 0}})
        self.event("session.execution.succeeded")
        self.done.set()


    def edit(self):
        old, new = "fn main() {\n    old();\n}", "fn main() {\n    new();\n    more();\n}"
        self.event("session.tool.input.started", id="call_e", name="edit")
        self.event("session.tool.called", id="call_e", input={"path": "src/main.rs", "oldString": old, "newString": new})
        self.event("session.tool.success", id="call_e", content=[{"type": "text", "text": "Edited src/main.rs"}])
        self.event("session.tool.input.started", id="call_w", name="write")
        self.event("session.tool.called", id="call_w", input={"path": "big.txt", "content": "".join(f"line {i}\n" for i in range(40))})
        self.event("session.tool.success", id="call_w", content=[{"type": "text", "text": "Created big.txt"}])
        self.event("session.tool.input.started", id="call_s", name="shell")
        self.event("session.tool.called", id="call_s", input={"command": "make"})
        self.event("session.tool.success", id="call_s", metadata={"exit": 2}, content=[{"type": "text", "text": "boom\n"}, {"type": "text", "text": "Exit code: 2"}])

    def tool(self, key, name, input):
        self.event("session.tool.input.started", id=key, name=name)
        self.event("session.tool.called", id=key, input=input)

    def tool_result(self, key, text):
        self.event("session.tool.success", id=key, content=[{"type": "text", "text": text}])

    def coding_turn(self):
        self.event("session.agent.selected", agent="build")
        self.event("session.renamed", title="Argument parser hardening")
        self.event("session.text.ended", assistantMessageID="msg_plan", ordinal=0,
                   text="## Parser boundary\n**Two flags** could swallow the next option. Keep `--` as a delimiter.")
        self.coding_edits.wait(8)
        self.tool("call_cases", "edit", {"path": "tests/args.rs", "oldString": "", "newString": 'assert_eq!(parse(["--", "-q"]).args, ["-q"]);'})
        self.tool_result("call_cases", "Added a regression case")
        task = {"agent": "explore", "description": "Trace parser callers", "prompt": "Check who uses parse_args"}
        self.tool("call_child", "subagent", task)
        self.child("ses_trace", "explore", "Trace parser callers")
        self.tool_result("call_child", "The subagent is working in the background (sessionID: ses_trace).\nDO NOT sleep, poll, or duplicate this subagent's work.")
        old = 'fn parse(args: &[&str]) -> Command {\n    let mut cmd = Command::default();\n    cmd.args.extend(args);\n    cmd\n}'
        new = 'fn parse(args: &[&str]) -> Command {\n    let mut cmd = Command::default();\n    let mut literal = false;\n    for arg in args.iter().copied() {\n        match (literal, arg) {\n            (false, "--") => literal = true,\n            (false, "-q") => cmd.quiet = true,\n            (_, val) => cmd.args.push(val),\n        }\n    }\n    cmd\n}'
        self.tool("call_parser", "edit", {"path": "src/args.rs", "oldString": old, "newString": new})
        self.coding_finish.wait(8)
        self.tool_result("call_parser", "Edited src/args.rs")
        self.event("session.text.ended", sessionID="ses_trace", assistantMessageID="msg_trace", ordinal=0,
                   text="Only the CLI calls this parser. The config reader is separate.")
        self.child_done("ses_trace")
        self.tool("call_test", "shell", {"command": "cargo test --test args"})
        self.tool_result("call_test", "test result: ok. 4 passed; 0 failed")
        self.event("session.text.ended", assistantMessageID="msg_result", ordinal=0,
                   text="## Verified\nValues after `--` stay literal. All four argument tests pass.")
        self.event("session.usage.updated", cost=.0116, tokens={"input": 4150, "output": 687})

    def ask_form(self):
        fields = [
            {"key": "q0", "title": "Color", "description": "Which color?", "type": "string", "required": True, "custom": True,
             "options": [{"value": "red", "label": "Red", "description": "warm"}, {"value": "blue", "label": "Blue"}]},
            {"key": "why", "title": "Why", "type": "string", "when": [{"key": "q0", "op": "eq", "value": "blue"}]},
            {"key": "never", "title": "Never shown", "type": "string", "required": True, "when": [{"key": "q0", "op": "eq", "value": "red"}]},
            {"key": "sizes", "title": "Sizes", "type": "multiselect", "options": [{"value": v, "label": v} for v in ("S", "M", "L")]},
            {"key": "count", "title": "How many", "type": "integer"},
            {"key": "sure", "title": "Sure", "type": "boolean"},
        ]
        self.reply.clear()
        self.event("form.created", form={"id": "frm_1", "sessionID": SID, "title": "Questions", "fields": fields})
        self.reply.wait(10)
        self.event("form.replied", id="frm_1", sessionID=SID, answer={})

    def child(self, sid, agent, title, parent=SID):
        """A subagent starts, as the subagent tool of the real server does it."""
        self.sessions[sid] = {"title": title, "messages": [], "agent": agent}
        self.children.append({"id": sid, "parentID": parent, "agent": agent, "title": title, "time": {"created": len(self.children), "updated": 1, "busy": 5}})
        self.active[sid] = {"type": "running"}
        self.event("session.created", sessionID=sid, parentID=parent, agent=agent, title=title)
        self.event("session.execution.started", sessionID=sid)

    def child_done(self, sid, ok=True):
        self.active.pop(sid)
        row = next(c for c in self.children if c["id"] == sid)
        row["time"]["idle"] = 9
        row["outcome"] = "succeeded" if ok else "failed"
        if ok:
            self.event("session.execution.succeeded", sessionID=sid)
        else:
            self.event("session.execution.failed", sessionID=sid, error={"type": "x", "message": "out of road"})

    def swarm(self):
        self.active = {SID: {"type": "running"}}
        self.event("session.text.delta", assistantMessageID="msg_a", ordinal=0, delta="Splitting the work up.")
        self.child("ses_kid1", "explore", "Map the parser")
        self.child("ses_kid2", "general", "Write the tests")
        self.child("ses_kid3", "explore", "Read the fixtures", parent="ses_kid2")
        self.add("user", "ses_kid1", text="Find every parser entry point.")
        self.add("assistant", "ses_kid1", content=[{"type": "text", "text": "Found three so far."}])

    def cut_off(self):
        """Lose the stream mid-reply, finish the turn meanwhile, then come back."""
        # The live part has the id that the stored message gets.
        n = len(self.sessions[SID]["messages"])
        m = {"assistantMessageID": f"msg_{SID}_{n}", "ordinal": 0}
        self.active = {SID: {"type": "running"}}
        self.event("session.text.delta", delta="It starts here", **m)
        time.sleep(0.3)
        self.down = True
        self.drop()
        tool = {"type": "tool", "id": "call_m", "name": "shell", "state": {"status": "completed", "input": {"command": "date"}, "content": [{"type": "text", "text": "missed output"}]}}
        self.add("assistant", content=[{"type": "text", "text": "It starts here and ends there."}, tool])
        self.add("assistant", content=[{"type": "text", "text": "A missed second reply."}])
        self.add("idle", outcome="succeeded")
        self.active = {}

    def page_of(self, sid, query):
        """Messages newest first, in pages, with an opaque cursor."""
        newest = self.sessions[sid]["messages"][::-1]
        at = int(query.get("cursor", ["0"])[0])
        n = int(query["limit"][0])
        return {"data": newest[at : at + n], "cursor": {"next": str(at + n)}}


CODE = '''```rust
// count the words
fn count(text: &str) -> Option<usize> {
    let total = 42; /* a note
    that goes on */ let c = 'x';
    println!("hi {}", MAX_SIZE);
}
```

```ts
const answer: number = await load(`a ${b}`); // done
```

```python
def area(r=1.5):
    """Doc
    string"""
    return None
```

```json
{"name": "milk", "size": 12, "ok": true}
```

```diff
--- a/x.go
+++ b/x.go
@@ -1 +1 @@
-return nil
+return "new"
```

```text
let plain = 42;
```'''

TABLE = r"""Before it.

| Model | Price | Notes |
| :--- | ---: | --- |
| **fast** | $0.10 | `a\|b` is cheap |
| 日本語 | $12.00 | a long note that has to wrap once the window is narrow |

After | it."""

MARKDOWN = """# Big plan

Some **bold words** and *slanted ones* with `inline_code()`, but 2 * 3 * 4 and snake_case_name stay.

## Steps
- first point that is long enough to need a second row, because it goes on and on and on until it wraps around
1. numbered

```rust
fn main() { **not bold** }
```

### End
Unclosed **mark and naïve 日本語 text."""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def answer(self, status, body=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Length", str(len(data)))
        try:
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # a PTY can close while session creation is on its way back

    def handle_one(self):
        s = self.server
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        s.log.append(f"{self.command} {self.path}")
        if self.path == "/v1/me":  # the account API, which has its own key
            s.account.append(self.headers.get("Authorization"))
            time.sleep(0.6)
            return self.answer(200, {"email": "a@b.c", "credit_balance_usd": 12.345678}) if s.account[-1] == "Bearer mm_live_ok" else self.answer(401, {"error": {"message": "Invalid API key."}})
        if self.headers.get("Authorization") != s.auth:
            return self.answer(401, {"message": "Unauthorized"})
        s.directories.add(self.headers.get("x-opencode-directory"))
        if self.path == "/api/info":
            return self.answer(200, {"version": "mock", "pid": 1, "urls": [], "paths": {"tmp": "/tmp"}})
        if self.path == "/api/mcp":
            return self.answer(200, {"data": s.mcp})
        if self.path.startswith("/api/experimental/mcp/"):
            name, verb = self.path.split("/")[4:]
            return self.answer(*s.mcp_move(unquote(name), verb))
        if self.path == "/api/config":
            return self.answer(200, s.config)
        if self.path == "/api/plugin":
            return self.answer(200, {"data": s.plugins})
        if self.path == "/api/provider":
            return self.answer(200, {"data": s.providers})
        if self.path == "/api/agent":
            agents = [("build", "Build", "primary", False, "Does the work"), ("explore", "Explore", "subagent", False, "Looks around"),
                      ("title", "Title", "primary", True, None), ("plan", "Plan", "primary", False, "Plans without changing files")]
            return self.answer(200, {"data": [{"id": i, "name": n, "mode": k, "hidden": h, "description": d} for i, n, k, h, d in agents]})
        if self.path == "/api/integration":
            rows = [{"id": f"p{i}", "name": f"Provider {i}", "methods": [{"type": "key"}], "connections": []} for i in range(50)]
            rows.append({"id": "sso", "name": "Only SSO", "methods": [{"type": "oauth"}], "connections": []})
            rows.append({"id": "milkman", "name": "MilkMan AI", "methods": [{"type": "env"}, {"type": "key"}], "connections": [{"type": "env"}]})
            return self.answer(200, {"data": rows})
        if self.path.startswith("/api/integration/"):
            name = self.path.split("/")[3]
            if name == "nope":
                return self.answer(404, {"message": "Integration not found: nope"})
            if name == "strict":
                return self.answer(400, {"message": f"bad key {json.loads(body)['key']}"})
            s.keys.append((name, json.loads(body)))
            return self.answer(204)
        if self.path == "/api/event":
            return self.answer(503) if s.down else self.events()
        path, _, query = self.path.partition("?")
        query = parse_qs(query)
        if path == "/api/session" and self.command == "POST":
            s.creates.append(json.loads(body))
            sid = SID if not s.created else f"ses_new{s.created}"
            s.created += 1
            s.sessions.setdefault(sid, {"title": "", "messages": []})
            model = json.loads(body).get("model") or {"id": "vendor/model-x", "providerID": "mock"}
            return self.answer(200, {"data": {"id": sid, "model": model, "location": {"directory": s.directory}}})
        if path == "/api/session":
            if "null" not in query["parentID"]:
                (parent,) = query["parentID"]
                return self.answer(200, {"data": [c for c in s.children if c.get("parentID", parent) == parent][::-1]})
            assert query["directory"] == [s.directory], query
            rows = [{"id": k, "title": v["title"], "time": {"updated": (time.time() - 7300) * 1000}} for k, v in s.sessions.items()]
            return self.answer(200, {"data": rows})
        if path == "/api/session/active":
            return self.answer(200, {"data": s.active})
        if path == "/api/permission/request":
            return self.answer(200, {"data": s.asks})
        if path == "/api/form":
            return self.answer(200, {"data": s.forms})
        if path.endswith("/diff"):
            return self.answer(200, {"data": s.diffs})
        if path.endswith("/message"):
            return self.answer(200, s.page_of(path.split("/")[3], query))
        if path.startswith("/api/session/") and path.count("/") == 3:
            tokens = {"input": 5, "output": 6, "reasoning": 0, "cache": {"read": 0, "write": 0}}
            sid = path.split("/")[3]
            known = {k: s.sessions[sid][k] for k in ("title", "agent") if s.sessions.get(sid, {}).get(k)}
            return self.answer(200, {"data": {"id": sid, "cost": 0.5, "tokens": tokens, **known}})
        if self.path == "/api/model":
            if s.models is not None:
                return self.answer(200, {"data": s.models})
            many = [{"id": f"m{i}", "providerID": "mock", "name": f"Model {i}", "limit": {"context": 200000}, "cost": [{"input": 3, "output": 15}]} for i in range(500)]
            many.append({"id": "vendor/model-x", "providerID": "mock", "name": "Model X", "cost": [{"input": 0, "output": 0}]})
            return self.answer(200, {"data": many})
        if self.path.endswith("/prompt"):
            text = json.loads(body)["text"]
            s.bodies.append(text)
            s.files.append(json.loads(body).get("files"))
            if text == "refuse":
                return self.answer(409, {"message": "session is archived"})
            self.answer(200, {"data": {"id": s.add("user", text=text), "sessionID": SID, "type": "user"}})
            threading.Thread(target=s.run, args=(text,), daemon=True).start()
            return
        if self.path.endswith("/interrupt"):
            s.stop.set()
            return self.answer(200, {"interrupted": True})
        if self.path.endswith("/reply"):
            s.bodies.append(json.loads(body))
            s.reply.set()
            return self.answer(204)
        if self.path.endswith("/model") or self.path.endswith("/agent"):
            s.bodies.append(json.loads(body))
            return self.answer(204)
        self.answer(404)

    do_GET = do_POST = do_DELETE = handle_one

    def events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        q = queue.Queue()
        q.put(b'data: {"id":"evt_0","type":"server.connected","data":{"stream":"s"}}\n\n: heartbeat\n\n')
        self.server.streams.append(q)
        try:
            while (data := q.get()) is not None:
                step = 23 if len(data) < 9000 else 16381  # cuts JSON and UTF-8 anywhere
                for i in range(0, len(data), step):
                    part = data[i : i + step]
                    self.wfile.write(b"%x\r\n" % len(part))
                    self.wfile.flush()
                    self.wfile.write(part + b"\r\n")
                    self.wfile.flush()
        except OSError:
            pass
        self.server.streams.remove(q)
        self.close_connection = True


class Provider(BaseHTTPRequestHandler):
    """An OpenAI-compatible chat endpoint, so the real milkman server can stream
    a reply without a key or a bill."""

    protocol_version = "HTTP/1.1"
    CALLS = {
        "use tools": [
            ("write", {"path": "a.txt", "content": "one\ntwo\n"}),
            ("edit", {"path": "a.txt", "oldString": "two", "newString": "2\n3"}),
            ("shell", {"command": "echo from the shell", "description": "say it"}),
            ("question", {"questions": [{"question": "Which one?", "header": "Pick", "options": [{"label": "Left", "description": "l"}, {"label": "Right", "description": "r"}]}]}),
        ]
    }

    CALLS["delegate it"] = [("subagent", {"agent": "explore", "description": "Look around", "prompt": "Look at everything"})]

    def next_call(self, asked):
        """The tool this prompt calls next, judging by the results so far."""
        messages = asked["messages"]
        last = max(i for i, m in enumerate(messages) if m["role"] == "user")
        for text, calls in self.CALLS.items():
            if text in json.dumps(messages[last]):
                done = sum(m["role"] == "tool" for m in messages[last:])
                return calls[done] if done < len(calls) else None

    WORDS = ["The ", "real ", "engine ", "streamed ", "this."]

    def log_message(self, *a):
        pass

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        self.server.asked.append(json.dumps(asked["messages"]))
        call = self.next_call(asked) if asked.get("tools") else None
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        base = {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": "fake"}
        if call:
            name, args = call
            one = {"index": 0, "id": f"call_{time.time_ns()}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
            for delta, why in (({"role": "assistant", "tool_calls": [one]}, None), ({}, "tool_calls")):
                c = {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": why}]}
                self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.close_connection = True
            return
        if "Look at everything" in self.server.asked[-1] and "delegate it" not in self.server.asked[-1]:
            time.sleep(2)  # long enough to be seen at work
        for w in self.WORDS:
            c = {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": w}, "finish_reason": None}]}
            self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.flush()
            time.sleep(0.05)
        c = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 7, "completion_tokens": 5, "total_tokens": 12}}
        self.wfile.write(f"data: {json.dumps(c)}\n\ndata: [DONE]\n\n".encode())
        self.close_connection = True


def provider():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    s.asked = []
    s.handle_error = lambda *a: None  # the server is killed in mid-request
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s
