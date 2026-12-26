"""A local stand-in for the OpenCode v2 server, and a fake model provider.

The mock sends its event stream in chunks that ignore event and character
boundaries, which is what a client must survive."""

import base64
import json
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
        self.done = threading.Event()
        self.stop = threading.Event()
        self.reply = threading.Event()
        self.url = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def event(self, kind, **data):
        if kind.startswith("session."):
            data = {"sessionID": SID, **data}
        frame = {"id": "evt_x", "type": kind, "data": data}
        self.raw(f"data: {json.dumps(frame, ensure_ascii=False)}\n\n".encode())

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
            self.event("session.execution.failed", error={"type": "x", "message": 'quota "used" up'})
            return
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


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def answer(self, status, body=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_one(self):
        s = self.server
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        s.log.append(f"{self.command} {self.path}")
        if self.headers.get("Authorization") != s.auth:
            return self.answer(401, {"message": "Unauthorized"})
        s.directories.add(self.headers.get("x-opencode-directory"))
        if self.path == "/api/info":
            return self.answer(200, {"version": "mock", "pid": 1, "urls": [], "paths": {"tmp": "/tmp"}})
        if self.path == "/api/event":
            return self.events()
        if self.path == "/api/session" and self.command == "POST":
            return self.answer(200, {"data": {"id": SID, "model": {"id": "vendor/model-x", "providerID": "mock"}}})
        if self.path == "/api/model":
            many = [{"id": f"m{i}", "providerID": "mock", "name": f"Model {i}"} for i in range(500)]
            return self.answer(200, {"data": many})
        if self.path.endswith("/prompt"):
            text = json.loads(body)["text"]
            s.bodies.append(text)
            if text == "refuse":
                return self.answer(409, {"message": "session is archived"})
            self.answer(200, {"data": {"id": "msg_u", "sessionID": SID, "type": "user"}})
            threading.Thread(target=s.run, args=(text,), daemon=True).start()
            return
        if self.path.endswith("/interrupt"):
            s.stop.set()
            return self.answer(200, {"interrupted": True})
        if self.path.endswith("/reply"):
            s.bodies.append(json.loads(body))
            s.reply.set()
            return self.answer(204)
        if self.path.endswith("/model"):
            s.bodies.append(json.loads(body))
            return self.answer(204)
        self.answer(404)

    do_GET = do_POST = handle_one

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
    WORDS = ["The ", "real ", "engine ", "streamed ", "this."]

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        base = {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": "fake"}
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
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s
