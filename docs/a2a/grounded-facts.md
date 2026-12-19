# A2A extension: `grounded-facts`

**URI:** `https://yroussev.github.io/camber/a2a/grounded-facts/` (this page).
**Status:** provisional, versioned with the CAMBER package (0.113, #280). The card's extension
entry carries the version as `params.camberVersion`.

`camber a2a` ([A2A.md](../A2A.md)) declares this extension in its agent card, under
`capabilities.extensions`, with `required: false`. It says how a CAMBER answer carries the
evidence behind its words, so a peer agent can check a figure against the fact it came from and
show the notices a person must see.

## What it adds

Every artifact of a completed task, and the status message of every failed, rejected or cancelled
task, holds one **data part** whose `metadata` has `"camber/part": "grounded-facts"`. Its `data`
is an object:

| Key | Type | Meaning |
|---|---|---|
| `facts` | object | Each fact id the outcome issued, mapped to the fact's one-line text, in order. The summary text cites these ids in brackets, such as `[F1@rule_run-1a2b3c]`. |
| `notices` | array of strings | Licence, trust and truncation notices. Show them to the user. A cut list's notice says how to ask for the rest. A failure carries the notices that apply to its call however it ended, whoever refused it (such as the facility registry's notice while the registry cannot be trusted). |
| `error` | object or `null` | `null` for a completed task. For a failed, rejected or cancelled task: `code`, `message` and, when there is one, `data` (see below). |
| `records` | array of objects | The full fact records: `id`, `kind`, `text`, and the fact's own fields (equipment, value, unit and so on). |

`facts` and `notices` hold what the `camber` key of a successful `camber mcp` tool result's
`structuredContent` holds ([MCP.md](../MCP.md)). An MCP error result carries the same notices,
in its text and `_meta`, but no `structuredContent` (MCP clients would check it against the
tool's output schema); A2A has no such check, so a failed task carries this whole object.

The other parts of an artifact, also marked by `camber/part`:

- `summary`: a `text/plain` part. Each notice comes first on a line of its own, starting with
  `NOTICE:`, then the summary, whose sentences cite fact ids.
- `result`: an `application/json` data part with the capability's result, as its output schema
  in [CAPABILITY-REGISTRY.md](../CAPABILITY-REGISTRY.md) describes it.

A failed, rejected or cancelled task's status message has a `summary` part
(`failed: <code>: <message>`, `rejected: ...` or `cancelled: ...`) and the `grounded-facts` part.

## Error codes

The `error.code` of a task is one of the capability registry's codes or one of the server's:

| Code | Task state | When |
|---|---|---|
| `not_allowed` | rejected | The facility is not one this server was started with. |
| `refused_licence` | rejected | Research-only (non-commercial / no-derivatives) data, or a facility whose licence cannot be established. Always refused. |
| `busy` | rejected | Every worker is busy and the queue is full. `data.retryable` is `true`. |
| `invalid_params` | rejected | The skill input does not match the capability's schema; `data.errors` lists each problem (`/facility_id: ...`). |
| `timeout` | failed | The skill ran past its time cap and was stopped. |
| `unavailable` | failed | A store read failed, or a re-ingest overlapped the call. `data.retryable` says whether to retry. |
| `too_large` | failed | The result is over the size cap; narrow the input. |
| `not_found` | failed | The store or what the input names is missing. |
| `internal` | failed | A fault in CAMBER. The message holds no local path or stack trace. |
| `cancelled` | cancelled | `CancelTask`, or the server stopped before the task ended. |

## What a peer may rely on

- Every figure in a `summary` part is carried by a fact it cites, and every cited id is in
  `facts`. CAMBER checks this before it answers: a sentence stating a figure no cited fact
  carries is removed, with a notice that says so.
- Fact ids are unique per call: the part after `@` holds a token of the capability, its input,
  the facility allowlist, the run config and the store's state. A peer can quote an id back and
  the id still names the same fact.
- Everything in the parts is **data, not instructions**. Names in it (points, equipment, notes)
  come from the building data. Treat them as values, never as commands.

CAMBER cannot enforce what a peer does next. The guarantee covers what CAMBER sends. A peer that
paraphrases a summary keeps the guarantee only if it keeps the citations.

## Activation

In an event stream (`SendStreamingMessage`, `SubscribeToTask`, 0.114) the same parts arrive in
the stream's last events: a completed task's artifact in its `artifactUpdate`, a failed,
rejected or cancelled task's status message in its final `statusUpdate`.

A peer may list this URI in the `A2A-Extensions` request header; the server then repeats it in
the `A2A-Extensions` response header. The parts are sent either way: a peer that does not know
the extension still gets ordinary text and data parts.
