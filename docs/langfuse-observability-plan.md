# MCP Notes — Langfuse observability plan

**Status:** Design only. No Langfuse SDK instrumentation or application runtime
changes are included in this training task.

## Purpose and inspection

Use the local **MCP Notes** Langfuse project and the Langfuse Dashboard as the
inspection interface for future MCP Notes assistant traces. The local setup and
Dashboard instructions are in [`infra/langfuse/README.md`](../infra/langfuse/README.md).

The project is initially empty: creating it does not automatically trace the MCP
server. Instrumentation is a later task.

## Langfuse concepts and request boundary

- **Trace:** One self-contained MCP request/agent run, from handling one tool
  invocation through its result. For example, one `note_management_agent` call
  or one direct `summarize_note` call is one trace. Separate MCP requests get
  separate traces.
- **Observation:** A recorded step in a trace. Observations can be nested and
  have timing, status, metadata, and (when safe) input/output.
- **Span:** One observation type, used for a duration-bearing unit of application
  work. It is not a synonym for all observations.
- **Generation:** An observation type for one model invocation. Record each
  model call separately, including each call in an agent/tool loop; do not
  collapse the whole agent run into one generation.
- **Session:** An optional grouping of multiple traces that belong to one
  continuing interaction, such as several turns in one chat. A session is not a
  trace and does not replace per-request traces.

In the current Langfuse v4 data model, traces are represented in the
observations-first interface by root span observations; observations in the
trace share a trace ID. The Dashboard's observations/tracing view is therefore
the place to inspect the trace root and its nested work.

## Proposed trace shape

Use a root request span to mark the single MCP invocation. For the natural
language agent, nest the agent, model, and note-tool work under that request.
For a direct MCP tool call, use the same request root and represent the called
MCP operation as a tool observation.

```text
Trace: one MCP invocation (one trace ID; session ID only when available)
└── Span: mcp.request (root observation / request boundary)
    ├── Agent: note_management_agent (only for natural-language requests)
    │   ├── Generation: one observation per model call
    │   ├── Tool: add_note | list_notes | search_notes | summarize_note
    │   │   └── Span: validation and/or local note-file work, as applicable
    │   └── Generation: next model call, if the agent makes one
    └── Event: optional point-in-time outcome, such as validation rejected
```

The exact nesting should follow execution order. In an agent trace, model
generations and tool calls are separate observations so the Dashboard can show
which model call led to which note operation.

## Activities and observation types

| MCP Notes activity | Proposed observation | Safe trace detail |
| --- | --- | --- |
| One incoming MCP request | Root `span` named `mcp.request` | Tool name, duration, status, and a non-sensitive request category |
| Natural-language routing and tool selection | `agent` observation named `note_management_agent` | Outcome category and tool-call count; not the user's request |
| An OpenRouter/LangChain model call in the agent | `generation` for each individual model invocation | Provider/model identifier, latency, token usage, and status; omit prompt and completion content |
| `add_note` | `tool` observation; optional child `span` for validation/write | Success/failure category and duration; no title or body |
| `list_notes` | `tool` observation; optional `retriever` observation for local lookup | Result count only; no note titles or filenames |
| `search_notes` | `tool` observation with an optional child `retriever` observation | Result count and duration only; no query or matches |
| `summarize_note` | `tool` observation; child `span` for file read; child `generation` for the model call | Model metadata, token usage, status, and duration; no filename, note, prompt, or summary |
| Validation or operation outcome | Optional `event` for a discrete point in time; otherwise set status on the relevant observation | A fixed error category such as `invalid_title` or `note_not_found`, not raw error text |

`tool`, `agent`, and `retriever` are also Langfuse observation types. Use the
generic `span` where a duration-bearing application step does not fit a more
specific type. Do not invent observations for work that did not occur.

## Session grouping

The MCP server uses stdio and the current application does not establish a
conversation/session identifier. If the MCP host later supplies a stable,
non-sensitive conversation ID, use that same ID as the Langfuse session ID on
each request trace from that conversation. Otherwise omit the session ID.

Do not use a process ID, note title, filename, note content, or user prompt as a
session ID. Those values either fail to represent a conversation or risk
exposing private data. A direct, unrelated MCP call can have a trace without a
session.

## Data minimization

Never record these values as observation input/output, metadata, tags, or names:

- Note bodies, excerpts, summaries, titles, filenames, or local filesystem paths.
- Raw user requests, search terms, full tool arguments, tool results, prompts,
  model completions, or hidden model reasoning.
- API keys, passwords, authorization headers, or other credentials.
- Personal or confidential details that may appear in any note or request.

Prefer fixed operation names, tool names, status/error categories, durations,
token counts, result counts, and non-sensitive model/provider identifiers.
Sanitize error details before recording them; exception messages can contain
paths or user-controlled values. Do not record model reasoning or chain of
thought.

## Explicitly out of scope

- Langfuse SDK/framework instrumentation or any change to MCP Notes runtime
  behavior.
- Prompt management, evaluations/scores, or datasets.
- Sending real note contents or private user data to Langfuse.
- Storing Langfuse project API keys in this repository.

## Decision rationale

- **One trace per MCP request:** Keeps an invocation and its failures easy to
  inspect without mixing separate requests into an unreadable trace.
- **Sessions only for known related turns:** Groups conversational traces while
  avoiding false relationships when the stdio client provides no conversation
  identifier.
- **Operation observations plus model generations:** Separates note storage
  activity from model latency/token usage, so later trace inspection can show
  which stage was slow or failed.
- **No raw content:** Note requests and model inputs/outputs may contain private
  information. Omitting them reduces exposure in the Dashboard and stored trace
  data while retaining useful operational diagnostics.
- **No instrumentation now:** Keeps this task focused on learning the Langfuse
  project and data model; the application remains unchanged until the later
  instrumentation exercise.

## References

- [Langfuse data model](https://langfuse.com/docs/observability/data-model)
- [Langfuse observation types](https://langfuse.com/docs/observability/features/observation-types)
- [Official local Docker Compose deployment](https://langfuse.com/self-hosting/deployment/docker-compose)
