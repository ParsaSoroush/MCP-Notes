# 📝 MCP Note-Taking

> An **MCP (Model Context Protocol)** server for creating, listing, searching, and AI-summarizing notes — powered by [OpenRouter](https://openrouter.ai) + Nemotron.

---

## 🚀 About

This project is a lightweight **MCP server** that lets AI assistants interact with your personal notes. You can **add new notes**, **list all saved notes**, **search notes by topic**, and **summarize any existing note** using AI — all through the standardized Model Context Protocol. The `note_management_agent` tool also routes natural-language requests to these actions.

It also includes a **summary evaluation workflow** that checks generated summaries against five quality criteria and records results in Langfuse.

---

## 📁 Project Structure

```
mcp-note-taking/
├── README.md                      # This file
├── pyproject.toml                 # Project config & dependencies (uv)
├── uv.lock                        # Locked dependencies
├── .gitignore                     # Git ignore rules
├── .python-version                # Python version pin
├── evaluate_summary.py            # 🧪 Summary evaluation script (LLM-as-Judge)
├── summary_examples.json          # 🧪 Synthetic representative evaluation notes
├── run_summary_prompt_experiment.py # 🧪 Paired Langfuse prompt experiment
├── src/
│   └── mcp_note_taking/
│       ├── __init__.py            # Package entry point
│       ├── mcp_server.py          # 🖥️ MCP server and natural-language note agent
│       └── observability.py       # 📈 Langfuse tracing and credential redaction
├── tests/                         # ✅ Unit and integration-style tests with fakes
├── infra/langfuse/                # 🐳 Local Langfuse stack
└── notes/                         # 🗂️ Your notes live here (.md files)
    ├── MCP-Explained.md
    ├── Prompt-Engineering.md
    ├── Weekly-Engineering-Sync-01.md
    └── ...
```

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| 📝 **Add Note** | Create a new markdown note with a title and content |
| 📋 **List Notes** | View all saved notes in your notes directory |
| 🔎 **Search Notes** | Find notes by topic, either directly or through the natural-language agent |
| 🤖 **Summarize Note** | Generate an AI summary of any existing note via OpenRouter |
| 🧩 **Managed Summary Prompt** | Load the `note-summary` production prompt from Langfuse, with a local fallback |
| 🧪 **Evaluate Summary** | Check length and score four quality criteria with LLM-as-a-Judge |
| 📂 **Markdown Storage** | All notes stored as simple `.md` files in `notes/` |

---

## 🛠️ Installation

### 1️⃣ Clone the repo

```bash
git clone https://github.com/your-username/mcp-note-taking.git
cd mcp-note-taking
```

### 2️⃣ Install dependencies

This project uses [**uv**](https://github.com/astral-sh/uv) — a fast Python package installer and resolver.

```bash
uv sync
```

Or with pip:

```bash
pip install -e .
```

### 3️⃣ Set up your OpenRouter API key

The natural-language agent and summary generation use [OpenRouter](https://openrouter.ai)
with the Nemotron model. Create an API key in your OpenRouter account, then
replace the placeholder in `src/mcp_note_taking/mcp_server.py`:

```python
OPENROUTER_API_KEY = "YOUR_API_KEY"
```

`mcp_server.py` uses this key for `note_management_agent` and summary
generation. `evaluate_summary.py` uses a separate placeholder for its LLM judge
calls:

```python
OPENROUTER_API_KEY = "sk-or-v1-YOUR_OPENROUTER_API_KEY_HERE"
```

Replace each placeholder locally with your key. Keep real keys out of committed
source; restore the placeholders before committing or sharing.

---

## ▶️ Usage

### Run the MCP server

```bash
uv run mcp-note-taking
# or
python -m mcp_note_taking.mcp_server
```

The server runs over **stdio** transport, ready to be connected by any MCP-compatible client (e.g., Claude Desktop, Cursor, etc.).

### Example: Claude Desktop config (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "mcp-note-taking": {
      "command": "uv",
      "args": ["run", "mcp-note-taking"],
      "cwd": "/path/to/mcp-note-taking"
    }
  }
}
```

## 🔎 Trace tools and agents with Langfuse

The public MCP tools (`add_note`, `list_notes`, `search_notes`, and
`summarize_note`) and `note_management_agent` send trace metadata to the local
**MCP Notes** Langfuse project when the Langfuse credentials are configured in
`src/mcp_note_taking/mcp_server.py`:

1. Start the local Langfuse stack with `./infra/langfuse/start.sh`.
2. Set `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` to the **MCP Notes
   project** keys in `mcp_server.py`, then restart the MCP server.
   `LANGFUSE_BASE_URL` points to `http://localhost:3000` for the local stack.
3. Call a tool or `note_management_agent` in MCP Inspector with synthetic test
   data.
4. Open [http://localhost:3000](http://localhost:3000) and inspect
   **Observability / Tracing**. Direct tool calls have a trace named for the
   operation. An agent request has one `note_management_agent` trace with its
   tool operations nested beneath it. Summary traces include a nested model
   generation observation linked to the summary prompt name and version.

### Manage the summary prompt

The `summarize_note` tool loads the chat prompt named `note-summary` with the
`production` label. In Langfuse, create a **chat** prompt with the following
messages:

- **System:**

  ```text
  You are a note summarization assistant. Summarize the given note into a shorter version following these rules:
  1. The summary must contain 7 or fewer sentences.
  2. Keep all key points of the original note (main ideas, decisions, dates, owners, action items, key entities).
  3. Explain the note in simple, clear language that anyone can understand, without copying the original format.
  4. Remove any section labeled Summary Reference and its contents from the summary.
  5. Do not refer to the summary itself (for example, do not say "this summary").
  Keep it concise and easy to read.
  ```

- **Human:** `{{content}}`

- The `production` label on the version intended for normal use.

If that prompt cannot be loaded, the application uses its local summary prompt
so note summarization remains available. The generated-summary observation
records the prompt source; when the managed prompt is used, it also records and
links the Langfuse prompt version.

### Summary and evaluation architecture

1. `summarize_note` resolves the `note-summary` prompt with the `production`
   label. If Langfuse is unavailable or the prompt is missing, it uses the local
   prompt instead.
2. The summary generation is recorded as a nested Langfuse generation. Managed
   runs link the prompt version and include its name and version in metadata.
3. `evaluate_summary.py` can evaluate a supplied note and optional summary, or
   generate a summary first using the same prompt resolution.
4. `python evaluate_summary.py --representative` runs the synthetic notes
   from `summary_examples.json`. Each generated summary is judged on key-point
   retention, simple explanation, Summary Reference removal, and self-reference;
   the 7-or-fewer-sentences check is deterministic.
5. Evaluation output and scores are recorded on an evaluation trace. For
   generated summaries, that trace contains the prompt-linked generation, and
   each judge score includes its reasoning as feedback.

### Compare current and previous summary prompts

The small paired experiment uses the fixed synthetic cases in
`summary_examples.json` and the existing criteria in `evaluate_summary.py`. It
uses the local Langfuse project configured for the MCP server and the already
installed Langfuse SDK; it does not add a dependency or change the MCP workflow.

The runner synchronizes the current local prompt to the Langfuse chat prompt
`note-summary` with the `production` label if its content is missing or differs.
It then publishes the prompt from commit `85d773d` with the non-production
`comparison` label. This deliberately updates the local Langfuse prompt
configuration when needed; it never assigns the historical prompt to
`production`.

```bash
# Sync prompt labels and the fixed dataset without model calls
uv run python run_summary_prompt_experiment.py --prepare-only

# Run both prompt versions on every dataset item and write a per-case report
uv run python run_summary_prompt_experiment.py
```

The Langfuse dataset is named `note-summary-prompt-eval-v1`. Each case is run
once with each prompt in the same experiment, using the same model configuration.
The runner processes two cases concurrently and records the existing five
criteria, generation traces, and prompt versions. The report is written to
`summary-prompt-experiment-results.md`; review its case-by-case scores and
summaries, then fill in the prompt choice, rationale, and workflow-expectations
review. The project does not define a numeric pass threshold for the four
1–5 judge scores, so do not treat an average score alone as a pass/fail decision.
The experiment does not promote a prompt or act as a deployment gate.

Traces include tool and agent inputs and outputs, note bodies, model prompts,
generated summaries, and tool results. Configured Langfuse/OpenRouter keys and
common credential patterns are redacted before trace data is sent. Because note
content is included, use Langfuse only for data you are authorized to store
there. Replace local credentials with placeholders before committing or sharing
the source; changing a key after it has been committed does not remove it from
Git history.

### Available MCP Tools

| Tool | What it does |
|------|-------------|
| `add_note` | Creates a new note. Args: `title` (string), `content` (string) |
| `list_notes` | Lists all saved notes. No arguments |
| `search_notes` | Finds notes about a topic. Args: `topic` (string); returns matching titles and filenames |
| `summarize_note` | Summarizes a note. Args: `filename` (string, e.g. `"My Note.md"`) |
| `note_management_agent` | Accepts a natural-language request and routes it to add, list, search, or summarize. Limited to 3 tool calls per request; returns tool results and errors directly. |

---

## 🧪 Evaluate a Summary

The `evaluate_summary.py` script checks a summary against five criteria:

1. 📏 **7 or fewer sentences** — programmatic PASS/FAIL check
2. 🔑 **Key-point retention** — LLM-as-Judge, scored 1–5
3. 💬 **Simple explanation** — LLM-as-Judge, scored 1–5
4. 🧹 **Remove the “Summary Reference” section** — LLM-as-Judge, scored 1–5
5. 🪞 **Avoid self-reference** — LLM-as-Judge, scored 1–5

Each judge score includes reasoning. With Langfuse configured, results are
recorded as scores on an evaluation trace. When a summary is generated by the
script, the generation and evaluation share a trace, so the generated output
can be inspected with its prompt version.

### Run it

```bash
# Generate a summary via AI and evaluate it
python evaluate_summary.py notes/Some-Note.md

# Evaluate an existing summary file
python evaluate_summary.py notes/Some-Note.md summary.txt

# Generate and evaluate the synthetic representative cases
python evaluate_summary.py --representative
```

The representative cases are stored in `summary_examples.json`.
They are generated using the currently selected `note-summary` prompt version
and evaluated independently; the 7-or-fewer sentence check is included.

---

## 📦 Tech Stack

| Layer | Tech |
|-------|------|
| Language | 🐍 Python 3.12+ |
| Protocol | 📡 [Model Context Protocol (MCP)](https://modelcontextprotocol.io) |
| HTTP client | ⚡ [httpx](https://www.python-httpx.org) |
| AI inference | 🌐 [OpenRouter](https://openrouter.ai) (Nemotron-3.5-Lightning) |
| Packaging | 📦 [uv](https://github.com/astral-sh/uv) / [uv_build](https://github.com/astral-sh/uv-build) |
| Storage | 🗂️ Markdown files (`.md`) |

## 🧪 Run credential-free tests

The automated regression tests use Python's built-in `unittest` module and do
not require OpenRouter or Langfuse credentials:

```bash
uv run python -m unittest discover -s tests -v
```

Tests create synthetic notes in temporary directories and do not read or modify
the repository's `notes/` directory. Summary generation and agent model
responses are deterministic test doubles.

### Check the MCP-facing agent with MCP Inspector

Start the test-only MCP server target through MCP Inspector:

```bash
npx @modelcontextprotocol/inspector uv run python -m tests.inspector_server
```

In the Inspector, call `note_management_agent` with these synthetic requests:

- `Add the Inspector Smoke Test note.`
- `List notes.`
- `Search for Inspector Smoke.`
- `Summarize Inspector Summary Fixture.`
- `Search for absent inspector fixture.`

For a repeatable command-line MCP Inspector check, invoke one request like this:

```bash
npx @modelcontextprotocol/inspector --cli \
  uv run python -m tests.inspector_server \
  --method tools/call \
  --tool-name note_management_agent \
  --tool-args-json '{"request":"Add the Inspector Smoke Test note."}' \
  --format json
```

Each CLI invocation starts a fresh server process and isolated temporary
directory; the summary fixture is preloaded for list, search, and summarize
checks.

This launcher uses the real MCP server registration but a deterministic
test-only agent adapter. It creates a temporary notes directory, stubs summary
generation, and does not contact OpenRouter or Langfuse. Its preloaded fixture
is also synthetic and isolated. Its purpose is to smoke-test MCP tool exposure
and request/response handling; the automated `unittest` suite checks agent tool
execution and middleware behavior.

For a live MCP-facing trace, connect MCP Inspector to the actual server (not the
test-only adapter), call `summarize_note` on a temporary synthetic note, and
inspect the resulting trace under **Observability / Tracing** in Langfuse. Remove
only the temporary fixture created for that manual run afterward. The trace
should link the generation to `note-summary` with the `production` label/version.

---

## 🤝 Contributing

Contributions are welcome! Here's how to get started:

1. 🍴 Fork the repository
2. 🌿 Create a feature branch: `git checkout -b feature/your-feature`
3. ✨ Make your changes
4. ✅ Test thoroughly
5. 📤 Open a Pull Request

---

## 📄 License

This project is open-source. Feel free to use, modify, and distribute it.

---

## 🙌 Acknowledgements

- [Model Context Protocol](https://modelcontextprotocol.io) — for the standard that makes this possible
- [OpenRouter](https://openrouter.ai) — for LLM inference access
- [Nemotron-3.5-Lightning](https://build.nvidia.com) — the model powering summarization and evaluation

---

<div align="center">

**Built with ❤️ and ☕ by [Parsa Soroush](mailto:parsakingkp@gmail.com)**

</div>
