# MilkMan Rattle TUI architecture

A native terminal client for MilkMan. The interface is written in Rattle, a small
C runtime talks to the operating system, and the OpenCode v2 server from this
repository does the agent work: models, tools, sessions and permissions.

~~~text
 terminal                milkman-rattle (one process, one thread)                    child process
+--------+  bytes   +-------------------- runtime/ (C) --------------------+       +---------------+
|        | -------> | rt_term    raw mode, signals, restore                | stdin | milkman serve |
|        |          | rt_loop    poll(): keys, signals, server, sockets    |<=====>|   --stdio     |
|        |          | rt_http    HTTP/1.1, chunked bodies, Basic auth      | lease |   --port 0    |
|        |          | rt_sse     event framing      rt_json, rt_base64     |       |               |
|        |          | rt_server  starts, watches and stops the server      | HTTP  |  /api/*       |
|        | <------- | rt_render  cell buffers, sends differences only      |<----->|  127.0.0.1    |
+--------+   diff   +----------^------------------------------+------------+       +---------------+
                        draw   |                              | events
                    +----------+----------- src/ (Rattle) ----v------------+
                    | app       state, event loop, commands                |
                    | protocol  API calls out, server events in            |
                    | keys  input  viewport  layout  orbit  theme  ffi     |
                    +------------------------------------------------------+
~~~

## The loop

There is one thread and one `poll()` call, in `rt_loop.c`. It watches the keyboard, a
self-pipe for `SIGWINCH` and `SIGCHLD`, the server's output pipes, and every socket. All
of them are non-blocking except the terminal itself.

1. `rt_poll` turns readiness into queued events: keys, resizes, HTTP replies, SSE frames
   and server exits.
2. `app.rt` drains the queue and updates its state. Requests return at once, and their
   results come back later as events.
3. `layout.rt` draws the whole frame into the back buffer. Typing redraws immediately.
   Everything else shares a 33 ms frame.

A socket is read at most four times per wakeup, so a fast stream can't starve the
keyboard. When nothing moves, the loop sleeps and writes nothing.

## Rendering

`rt_render.c` keeps two arrays of cells. A cell holds a code point, up to three combining
marks, a width, 24-bit colors and attributes. `present` compares the arrays and sends only
changed runs, inside a synchronized update (`?2026`). The screen is cleared for the first
frame and after a resize, and never otherwise.

- Widths come from generated Unicode tables (`tools/gen-width.py`). Wrapping and drawing
  call the same function, so they can't disagree.
- After a wide or combined character the cursor is moved explicitly, since terminals differ
  on how far it advances.
- Model and tool text is untrusted. Escape sequences are stripped, and the renderer replaces
  any control character that remains.

## C and Rattle

Only `src/ffi.rt` contains `unsafe`. The rules for the boundary:

- Integers, raw pointers with a length, and a pointer to the `RtEvent` struct cross it.
  `String`, `Vec` and floats don't.
- C copies what it is given. Rattle copies event payloads out before asking for the next one.
- JSON stays in C. Rattle holds a handle, freed by `Drop`, and reads values by path, such
  as `data.tokens.input`. Costs are read as integer micro-dollars.
- A Rattle panic raises `SIGILL` and runs no destructors. So the C signal handlers restore the
  terminal on `SIGILL`, `SIGABRT`, `SIGSEGV`, `SIGBUS`, `SIGFPE`, `SIGINT`, `SIGTERM`,
  `SIGHUP` and `SIGQUIT`.

| Module | Job |
| --- | --- |
| `main.rt` | Arguments and environment |
| `app.rt` | State, main loop, connection, commands |
| `protocol.rt` | Request paths and bodies, event decoding. The only module that knows the JSON |
| `keys.rt` | Bytes to keys: UTF-8, VT and kitty sequences, bracketed paste |
| `input.rt` | Multi-line composer, history, slash completion |
| `viewport.rt` | Transcript, cached wrapping, scrollback |
| `layout.rt`, `orbit.rt`, `theme.rt` | One frame: header, body, menu, composer, status |

## The server

By default the client runs its own server:

~~~text
OPENCODE_PASSWORD=<256 random bits> milkman serve --stdio --port 0 --hostname 127.0.0.1
~~~

- The program is `$MILKMAN_BIN`, then `milkman` on `PATH`, then `~/.local/bin/milkman`.
- The first line of output is `{"url":"http://127.0.0.1:<port>"}`.
- The password goes in the environment, because other users can read arguments.
- The server exits when its stdin closes. The kernel closes that pipe however the client
  dies, including `SIGKILL`, so the server can't be orphaned. On a normal exit the client
  also waits, then sends `SIGTERM` after 2 seconds and `SIGKILL` after 3.

`--server URL` or `OPENCODE_SERVER_URL` attaches to a running server instead. Only loopback
addresses are accepted, since the password is sent in clear text.

## Protocol

The fork serves the v2 API under `/api`. The classic v1 paths return 404. Each request
carries `Authorization: Basic base64(opencode:<password>)` and `x-opencode-directory` with
the URI-encoded working directory.

| Request | Body | Used for |
| --- | --- | --- |
| `GET /api/info` | | Server version |
| `GET /api/event` | | Event stream |
| `POST /api/session` | `{}` | New session, `data.id` |
| `GET /api/session` | | `/sessions` |
| `POST /api/session/{id}/prompt` | `{text}` | Send. During a reply, it steers that reply |
| `POST /api/session/{id}/interrupt` | `{}` | Ctrl-C |
| `GET /api/model`, `GET /api/model/default` | | `/models`, header |
| `POST /api/session/{id}/model` | `{model:{id,providerID}}` | `/models <id>`, 204 |
| `POST /api/session/{id}/permission/{request}/reply` | `{decision}` | `once`, `always` or `reject`, 204 |

Events arrive as `data: {id, type, data}` frames in a chunked response, with a
`: heartbeat` comment every 15 seconds. There is no `event:` line. After 45 silent
seconds the client reconnects. `data.sessionID` says which session an event belongs to.

| Event | Fields used | Effect |
| --- | --- | --- |
| `server.connected` | | LIVE. Creates the session the first time |
| `session.execution.started` | | Working |
| `session.execution.succeeded`, `.failed`, `.interrupted` | `error.message` | Turn over |
| `session.step.started` | `model` | Header |
| `session.text.delta`, `.ended` | `assistantMessageID, ordinal, delta` or `text` | Reply. `ended` replaces the streamed text |
| `session.reasoning.delta`, `.ended` | the same | Thinking |
| `session.tool.input.started` | `id, name` | Tool line. `called` doesn't repeat the name |
| `session.tool.called` | `id, input` | The tool's main argument |
| `session.tool.success`, `.failed` | `content[0].text`, `error.message` | Result |
| `session.usage.updated` | `cost, tokens` | Session totals |
| `permission.asked`, `.replied` | `id, action, resources` | Question, including from subagents |
| `session.created` | `parentID` | Finds subagent sessions |
| `session.retry.scheduled` | `error.message` | Notice |

## Tests

`smoke.sh` builds, runs unit tests of the socket parsers under sanitizers, then drives the
binary in a pseudo-terminal. `tests/vt.py` is a strict terminal emulator that fails on any
sequence the renderer shouldn't send. The checks run against the real `milkman` with a fake
local model, and against `tests/mock_server.py`, which splits its stream at awkward places.

## Roadmap

1. **Core engine (this change).** Everything above.
2. **Full OpenCode wiring.** Open an earlier session with its history, diff cards, an
   interactive model picker, Markdown and syntax highlighting, and a resync of missed events
   after a reconnect.
3. **Polish and release.** Account sign-in and credit balance, a subagent tree, direct HTTPS
   when `milkman` isn't installed, and a release build.

## Limits today

- x86-64 Linux and WSL only, with an unofficial Rattle compiler and unchecked proofs.
- After a reconnect, events sent in between are missing from the screen.
- The balance and sign-in commands only point to the website and environment variables.
