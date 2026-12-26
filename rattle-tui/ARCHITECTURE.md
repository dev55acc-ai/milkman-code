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
                    | keys  input  viewport  layout  scene  bench  ffi     |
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

## Scenes and workspace

The poll loop owns the scene clock. Intro starts alongside the server: pull out of the
galaxy by 900 ms, assemble the wordmark from 700 to 1700 ms, and move into Home by 2600 ms.
A decoded key ends it and goes through normal input. `/intro` uses the same clock and
returns to the previous layout without replacing the composer. With reduced motion, there
are no decorative deadlines. A small terminal skips the intro.

`tools/gen-art.py` bakes the homepage's galaxy cells, a weighted ellipse fit, and the approved
palette and wordmark masks. The renderer rotates on the unprojected disc, bilinearly samples
the source color, and reads the glyph from a finer lattice in that same space. The wordmark
uses the 66×8 serif mask or a smaller sans mask, with top-left light on the bevel. Home dims
the galaxy softly near its text. Below 104 columns the disc moves farther right, and below
72×18 it is omitted. Home stops turning
after ten quiet seconds. Animation shares the 33 ms frame budget, samples the clock rather
than counting frames, and finishes early after repeated presents over 90 ms.

A prompt, opened session or transcript notice starts the 450 ms move into Chat. The transcript
appears once the galaxy reaches the header rule. `/clear` returns Home and keeps the edit index;
a new session starts with an empty index. Chat puts art on its header and edges. A split gives
Chat 58% and animates the workbench for 200 ms without rewrapping the transcript each
frame. Edit cards collapse to one line in split; Ctrl-O opens them. Workbench diff lines are
clipped in the overview and wrap with a hanging indent in the expanded view. Below 104
columns it shows one pane at a time. The first edit or subagent can open
the workbench at 116 columns until the user chooses a layout. File rows and diffs come
from transcript cards; agents, MCP and usage use the same state as their pickers.

Questions and pickers get the keys first. Tab completes before it changes focus; Esc
returns to the composer, and text typed in the workbench goes to the composer. Resize
keeps the draft, transcript anchor and workbench selection. PTY tests cover scene timing,
input during motion, focus, real data, tiny resizes, busy and idle writes, and echo under
load. Runtime tests check art sampling and differential output. `tools/capture.py` uses the
same PTY screen to record PNGs and a video. The intro check measures bytes and present time
with the runtime's optional `MILKMAN_FRAME_LOG` trace.

## C and Rattle

The Linux binary links against `libc.so.6` and `libm.so.6`.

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
| `table.rt` | Markdown tables: finding them, column widths, borders |
| `highlight.rt` | Syntax colors for code fences and diffs |
| `modal.rt` | The filterable list behind every picker |
| `services.rt` | MCP servers, language servers and plugins: state, wording and one request at a time |
| `status.rt` | The rows of `/status` |
| `subagent.rt` | The main session and its subagents as a tree, with their state |
| `mention.rt` | The file list behind `@`, and the files a prompt names |
| `secret.rt` | The box that takes a provider key |
| `ask.rt` | Permission cards and question forms |
| `scene.rt` | Scene clock and camera, Home geometry and motion budget |
| `workbench.rt` | Split and focus state, edit index, selected diff and live sections |
| `layout.rt`, `theme.rt` | One frame: header, body, menu, composer, status |

## Markdown and cards

Each transcript block is laid out into rows of styled spans. A span is a range of the block's own
text, so a long reply isn't stored twice. A row also keeps the Markdown state it started in. When
text streams in, layout resumes from the last row, so the cost doesn't grow with the reply. While a
line is still arriving, an opening mark is assumed to close later. When the reply ends it is laid out
once more, and a mark without a partner is shown as written.

Code is colored by a lexer that takes one line at a time and passes a single byte on, such as "inside a
block comment". A diff passes on two, one for each side. Only the first 4096 bytes of a line get colors, so
one endless line stays cheap. The languages are Rust, TypeScript and JavaScript, Python, Go, C and C++,
shell, and JSON. In a diff the language comes from the file's name, the sign keeps its red or green, and
unchanged lines are dimmed.

The width of a table's columns depends on all of it. So its rows all start at the same place in the text,
and more text lays the whole table out again. When it is wider than the screen, the widest columns wrap.
When even three columns of text a cell don't fit, it is shown as written.

Tool cards show the file or command, `+N -M` for edits, and the first lines. An edit's preview comes
from the tool's input, so it appears before the edit runs.

## Subagents

A subagent is a session with a `parentID`. The tree starts from `GET /api/session?parentID=`, and
`session.created` and `session.execution.*` keep it current. `GET /api/session/active` settles who is
running after a load. The header counts the ones at work.

Opening a subagent loads its transcript like any other session's, but the tree and the questions that wait
stay. Prompts then go to the subagent. Going back loads the main session again.

## MCP, language servers and status

An MCP server is `connected`, `pending`, `disabled`, `failed` or `needs_auth`. The first `GET /api/mcp` for a
folder can be empty, because the server loads the config after it answers. The events that follow fill the list.
Only one request for it is on its way at a time, and news that comes meanwhile asks once more. Connecting can
take as long as the MCP server does. The row says so, and a second press is ignored. A disconnect isn't written to the
config. Signing in needs a browser, so the row names `milkman mcp auth` instead.

The v2 server has no language server runtime. It parses `lsp` in the config, but nothing in `packages/core` starts
one: `edit.ts`, `write.ts` and `file-mutation.ts` have a TODO in that place. There is no LSP or diagnostics route.
`lsp.updated` is declared in `packages/schema/src/lsp-event.ts`, but never published. So `/lsp` shows the configured
servers as not running, and there are no error or warning counts. Those need the runtime in the server first.

`/status` holds no state of its own. Its rows are built from the app's state for each frame while it is open.

## Files

`@` lists the files under the working directory. `rt_files.c` walks it when the list opens, nearest folders
first, without `.git`, `node_modules`, `target` and the like. It stops at 2000 files, 40,000 entries or
60 ms. When a prompt is sent, each listed file that it names goes along as an attachment, with its place in
the text counted in UTF-16 units.

## Keys and the balance

A provider key goes from the box straight into one request to the local server, which stores it. It isn't
echoed, kept in the prompt history, or put in an argument. An error that could quote it shows only its status.

`/credits` runs `curl` for `GET /me` of the MilkMan API with `MILKMAN_API_KEY`. The key reaches curl on
stdin, since other users can read arguments, and curl's output is one more pipe in the `poll()` loop. The
address follows `MILKMAN_BASE_URL`, and must be HTTPS or this machine.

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
| `GET /api/info` | | Server version, `pid` and `urls[]` |
| `GET /api/event` | | Event stream |
| `POST /api/session` | `{model, agent}`, both optional | New session, `data.id` |
| `GET /api/session?directory=&parentID=null` | | `/sessions`. With `parentID={id}`, subagents |
| `GET /api/session/{id}` | | Model and usage of an opened session |
| `GET /api/session/{id}/message?limit=200` | | History, with `order=desc` or `cursor` |
| `GET /api/session/active` | | Whether the session is running |
| `GET /api/session/{id}/diff?context=3` | | `/diff`: `data[] {file, patch, additions, deletions, status}` |
| `POST /api/session/{id}/prompt` | `{text}`, and `files[] {uri, name, mention}` | Send. During a reply, it steers that reply |
| `POST /api/session/{id}/interrupt` | `{}` | Ctrl-C |
| `GET /api/model`, `GET /api/model/default` | | `/models`, header |
| `POST /api/session/{id}/model` | `{model:{id,providerID}}` | `/models <id>`, 204 |
| `GET /api/agent` | | `/agent` |
| `POST /api/session/{id}/agent` | `{agent}` | Switches the agent, 204. A prompt has no field for it |
| `GET /api/mcp` | | `/mcp` and header: `data[] {name, title, status: {status, error}}` |
| `POST /api/experimental/mcp/{server}/connect`, `/disconnect` | | 204 once the server has settled, 404 for an unknown name |
| `GET /api/config` | | `/lsp`: `[] {type, path, info.lsp}`, lowest priority first |
| `GET /api/plugin`, `GET /api/provider` | | `/status`. Provider settings can hold keys, and are never read |
| `GET /api/integration` | | `/connect list` |
| `POST /api/integration/{id}/connect/key` | `{key}` | Saves a provider key, 204 |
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
| `session.created` | `parentID, agent, title` | Adds a subagent |
| `session.agent.selected` | `agent` | Header |
| `session.renamed` | `title` | Tree |
| `agent.updated`, `integration.updated` | | Fills a picker that opened before the server had its list |
| `mcp.status.changed` | | Asks for `GET /api/mcp` again. The event names the server, but not its state |
| `config.updated`, `plugin.updated`, `provider.updated` | | Refreshes an open `/lsp` or `/status` |
| `session.retry.scheduled` | `error.message` | Notice |

## Tests

`smoke.sh` builds, runs unit tests of the socket parsers under sanitizers, then drives the
binary in a pseudo-terminal. `tests/vt.py` is a strict terminal emulator that fails on any
sequence the renderer shouldn't send. The checks run against the real `milkman` with a fake
local model, and against `tests/mock_server.py`, which splits its stream at awkward places.

## Roadmap

1. **Core engine.** Done: the loop, renderer, client and server handling.
2. **Full OpenCode wiring.** Done: pickers, history, Markdown, diffs, questions and resync.
3. **Polish.** Done: subagent tree, syntax colors, tables, agents, file mentions, provider keys and
   the credit balance.
4. **Release.** A release build, and direct HTTPS when `milkman` isn't installed.

## Limits today

- No LSP diagnostics, since the server doesn't run language servers.
- x86-64 Linux and WSL only, with an unofficial Rattle compiler and unchecked proofs.
- Syntax colors come from a lexer, not a parser, so a type and a constant are told apart by their capitals.
- `@` lists the first 2000 files. A path beyond those can be typed, but isn't attached.
- `/diff` covers the last turn, and the server needs a Git folder to track changes.
- Prompts sent to the same session from another client show only after a load or a reconnect.
- The balance needs `MILKMAN_API_KEY` in the environment. A key saved with `/connect` isn't read back.
