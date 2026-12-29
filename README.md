# 📝 MCP Note-Taking

> An **MCP (Model Context Protocol)** server for creating, listing, searching, and AI-summarizing notes — powered by [OpenRouter](https://openrouter.ai) + Nemotron.

---

## 🚀 About

This project is a lightweight **MCP server** that lets AI assistants interact with your personal notes. You can **add new notes**, **list all saved notes**, **search notes by topic**, and **summarize any existing note** using AI — all through the standardized Model Context Protocol. The `note_management_agent` tool also routes natural-language requests to these actions.

It also includes an **evaluation script** that scores AI-generated summaries on 4 quality criteria (length, key-point retention, simplicity, and reference removal) using an LLM-as-a-Judge approach.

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
├── src/
│   └── mcp_note_taking/
│       ├── __init__.py            # Package entry point
│       └── mcp_server.py          # 🖥️ MCP server and natural-language note agent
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
| 🧪 **Evaluate Summary** | Score summaries on 4 criteria using LLM-as-a-Judge |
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

The natural-language agent and AI summarization use [OpenRouter](https://openrouter.ai)
with the Nemotron model. Create an API key in your OpenRouter account, then open
`src/mcp_note_taking/mcp_server.py` and replace the placeholder:

```python
OPENROUTER_API_KEY = "YOUR_API_KEY"
```

Use your actual key in place of `YOUR_API_KEY`. Both `note_management_agent` and
`summarize_note` use it. Keep the key private: do not commit it, share it, or
include it in screenshots. Restore the placeholder before committing or sharing
the source.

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
   generation observation.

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

The `evaluate_summary.py` script checks a summary against 4 criteria:

1. 📏 **Under 7 sentences** — programmatic PASS/FAIL check
2. 🔑 **Key-point retention** — LLM-as-Judge, scored 1–5
3. 💬 **Simple explanation** — LLM-as-Judge, scored 1–5
4. 🧹 **Remove Summary Reference** — LLM-as-Judge, scored 1–5

### Run it

```bash
# Generate a summary via AI and evaluate it
python evaluate_summary.py notes/Some-Note.md

# Evaluate an existing summary file
python evaluate_summary.py notes/Some-Note.md summary.txt
```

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
