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
                    | modal  ask  markdown  tools  rows                    |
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
| `viewport.rt` | Transcript, cached rows, scrollback, merging history |
| `rows.rt` | Styled rows, word wrap, and cleaning of untrusted text |
| `markdown.rt` | Replies: headings, emphasis, code, lists, quotes, fences |
| `tools.rt` | Tool and diff cards |
| `modal.rt` | The filterable list behind `/models` and `/sessions` |
| `ask.rt` | Permission cards and question forms |
| `layout.rt`, `orbit.rt`, `theme.rt` | One frame: header, body, menu, composer, status |

## Markdown and cards

Each transcript block is laid out into rows of styled spans. A span is a range of the block's own
text, so a long reply isn't stored twice. A row also keeps the Markdown state it started in. When
text streams in, layout resumes from the last row, so the cost doesn't grow with the reply. While a
line is still arriving, an opening mark is assumed to close later. When the reply ends it is laid out
once more, and a mark without a partner is shown as written. Tables are shown as plain text.

Tool cards show the file or command, `+N -M` for edits, and the first lines. An edit's preview comes
from the tool's input, so it appears before the edit runs.

## Loading and resync

Opening a session and recovering from a dropped stream use the same steps:

1. Ask for the session, its messages (newest first, 200 at a time) and its running subagents.
2. Merge the messages into the transcript by id. Live events and stored messages lead to the same
   ids: `text:<message>:<ordinal>`, `think:<message>:<ordinal>` and the tool call's id. A block that is
   already there is updated in place, and a missing one goes in after its predecessor.
3. Ask which sessions are running, and what waits for an answer.

After a reconnect, paging stops at the first page with a message that is already on screen. Each load
has a number, and replies that belong to an older one are dropped. Reconnecting waits 250 ms, 500 ms,
1 s and then 2 s between tries.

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
| `POST /api/session` | `{}` or `{model}` | New session, `data.id` |
| `GET /api/session?directory=&parentID=null` | | `/sessions`. With `parentID={id}`, subagents |
| `GET /api/session/{id}` | | Model and usage of an opened session |
| `GET /api/session/{id}/message?limit=200` | | History, with `order=desc` or `cursor` |
| `GET /api/session/active` | | Whether the session is running |
| `GET /api/session/{id}/diff?context=3` | | `/diff`: `data[] {file, patch, additions, deletions, status}` |
| `POST /api/session/{id}/prompt` | `{text}` | Send. During a reply, it steers that reply |
| `POST /api/session/{id}/interrupt` | `{}` | Ctrl-C |
| `GET /api/model`, `GET /api/model/default` | | `/models`, header |
| `POST /api/session/{id}/model` | `{model:{id,providerID}}` | `/models <id>`, 204 |
| `POST /api/session/{id}/permission/{request}/reply` | `{decision}` | `once`, `always` or `reject`, 204 |
| `POST /api/session/{id}/form/{form}/reply` | `{answer: {key: value}}` | Answers a question, 204 |
| `DELETE /api/session/{id}/form/{form}` | | Dismisses it |
| `GET /api/permission/request`, `GET /api/form` | | What still waits, after a load |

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
| `session.tool.success`, `.failed` | `content[].text`, `metadata.exit`, `error.message` | Result |
| `session.usage.updated` | `cost, tokens` | Session totals |
| `permission.asked`, `.replied` | `id, action, resources, save` | Card, including from subagents |
| `form.created`, `.replied`, `.cancelled` | `form.fields` | Question form |
| `session.created` | `parentID` | Finds subagent sessions |
| `session.retry.scheduled` | `error.message` | Notice |

## Tests

`smoke.sh` builds, runs unit tests of the socket parsers under sanitizers, then drives the
binary in a pseudo-terminal. `tests/vt.py` is a strict terminal emulator that fails on any
sequence the renderer shouldn't send. The checks run against the real `milkman` with a fake
local model, and against `tests/mock_server.py`, which splits its stream at awkward places.

## Roadmap

1. **Core engine.** Done: the loop, renderer, client and server handling.
2. **Full OpenCode wiring.** Done: pickers, history, Markdown, diffs, questions and resync.
3. **Polish and release.** Account sign-in and credit balance, a subagent tree, direct HTTPS
   when `milkman` isn't installed, and a release build.

## Limits today

- x86-64 Linux and WSL only, with an unofficial Rattle compiler and unchecked proofs.
- No syntax highlighting, and Markdown tables aren't aligned.
- `/diff` covers the last turn, and the server needs a Git folder to track changes.
- Prompts sent to the same session from another client show only after a load or a reconnect.
- The balance and sign-in commands only point to the website and environment variables.
