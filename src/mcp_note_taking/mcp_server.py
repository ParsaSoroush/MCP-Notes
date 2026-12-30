import logging
import os
import re
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallLimitMiddleware
from langchain_core.messages import ToolMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.tools import tool
from langchain_openrouter import ChatOpenRouter
from langfuse import Langfuse
from mcp.server import MCPServer

from mcp_note_taking.observability import run_traced_operation

mcp = MCPServer("notes")
logger = logging.getLogger(__name__)
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "nvidia/nemotron-3.5-lightning:free"
LANGFUSE_SECRET_KEY = "YOUR_SECRET_KEY"
LANGFUSE_PUBLIC_KEY = "YOUR_PUBLIC_KEY"
LANGFUSE_BASE_URL="http://localhost:3000"


def _langfuse_credentials_are_configured() -> bool:
    credentials = (LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY)
    return all(
        credential and not credential.startswith("YOUR_")
        for credential in credentials
    )


LANGFUSE_CLIENT = (
    Langfuse(
        public_key=LANGFUSE_PUBLIC_KEY,
        secret_key=LANGFUSE_SECRET_KEY,
        base_url=LANGFUSE_BASE_URL,
    )
    if _langfuse_credentials_are_configured()
    else None
)
if LANGFUSE_CLIENT is None:
    logger.warning(
        "Langfuse tracing is disabled. Set the Langfuse project credentials "
        "in mcp_server.py to enable tool and agent traces."
    )
OPENROUTER_API_KEY = "YOUR_API_KEY"


def _run_traced_operation(**kwargs: Any) -> str:
    return run_traced_operation(
        LANGFUSE_CLIENT,
        sensitive_values=(
            LANGFUSE_SECRET_KEY,
            LANGFUSE_PUBLIC_KEY,
            OPENROUTER_API_KEY,
        ),
        **kwargs,
    )


MAX_AGENT_TOOL_CALLS = 3
SUMMARY_PROMPT_NAME = "note-summary"
SUMMARY_PROMPT_LABEL = "production"
SUMMARY_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a note summarization assistant. "
            "Summarize the given note into a shorter version following these rules: "
            "1. The summary must contain 7 or fewer sentences. "
            "2. Keep all key points of the original note (main ideas, decisions, dates, owners, action items, key entities). "
            "3. Explain the note in simple, clear language that anyone can understand, without copying the original format. "
            "4. Remove any section labeled Summary Reference and its contents from the summary. "
            "5. Do not refer to the summary itself (for example, do not say 'this summary'). "
            "Keep it concise and easy to read.",
        ),
        ("human", "{content}"),
    ]
)


def _resolve_summary_prompt() -> tuple[ChatPromptTemplate, Any | None, dict[str, Any]]:
    """Load the production summary prompt, falling back to the local prompt."""
    if LANGFUSE_CLIENT is None:
        return (
            SUMMARY_PROMPT,
            None,
            {
                "prompt_name": SUMMARY_PROMPT_NAME,
                "prompt_source": "local_fallback",
            },
        )

    try:
        langfuse_prompt = LANGFUSE_CLIENT.get_prompt(
            SUMMARY_PROMPT_NAME,
            label=SUMMARY_PROMPT_LABEL,
            type="chat",
        )
        prompt = ChatPromptTemplate.from_messages(
            langfuse_prompt.get_langchain_prompt()
        )
        return (
            prompt,
            langfuse_prompt,
            {
                "prompt_name": langfuse_prompt.name,
                "prompt_version": langfuse_prompt.version,
                "prompt_source": "langfuse",
            },
        )
    except Exception:
        logger.warning(
            "Could not load Langfuse prompt %s; using the local summary prompt.",
            SUMMARY_PROMPT_NAME,
        )
        return (
            SUMMARY_PROMPT,
            None,
            {
                "prompt_name": SUMMARY_PROMPT_NAME,
                "prompt_source": "local_fallback",
            },
        )


def _project_root() -> Path:
    current = Path(__file__).resolve().parent
    for directory in (current, *current.parents):
        if (directory / "pyproject.toml").is_file():
            return directory
    raise FileNotFoundError("Could not find project root (pyproject.toml)")


def _validate_title(title: str) -> None:
    if not title or not title.strip():
        raise ValueError("title is empty")
    if "/" in title or "\\" in title or ".." in title:
        raise ValueError("title contains an invalid path character")


def _write_note(title: str, content: str) -> str:
    _validate_title(title)
    notes_dir = _project_root() / "notes"
    notes_dir.mkdir(parents=True, exist_ok=True)

    number = 0
    while True:
        filename = f"{title}.md" if number == 0 else f"{title}{number}.md"
        path = notes_dir / filename
        try:
            with path.open("x", encoding="utf-8") as note_file:
                note_file.write(content)
            return filename
        except FileExistsError:
            number += 1


def _generate_summary(content: str) -> str:
    prompt_template, langfuse_prompt, prompt_metadata = _resolve_summary_prompt()
    chain = prompt_template | ChatOpenRouter(
        model=MODEL,
        api_key=OPENROUTER_API_KEY,
        base_url=OPENROUTER_URL.removesuffix("/chat/completions"),
        timeout=120_000,
        max_retries=0,
    )
    prompt = prompt_template.invoke({"content": content}).to_string()

    def invoke_model() -> str:
        response = chain.invoke({"content": content})
        return response.content

    return _run_traced_operation(
        name="summarize_note_model",
        action=invoke_model,
        input={"prompt": prompt},
        metadata={"operation": "summarize_note", **prompt_metadata},
        as_type="generation",
        model=MODEL,
        prompt=langfuse_prompt,
        flush=False,
    )


@tool("search_notes_by_topic")
def _search_notes_by_topic(topic: str) -> str:
    """Search local Markdown notes for a topic in their title, filename, or content.

    Pass concise topic keywords. All words in the topic must match for a note to
    be returned. Results include each matching note's title and filename.
    """
    normalized_topic = topic.strip()
    topic_words = set(re.findall(r"\w+", normalized_topic.casefold()))
    if not topic_words:
        return "❌ Please provide a topic to search for."

    notes_dir = _project_root() / "notes"
    if not notes_dir.is_dir():
        return (
            f"❌ No notes matched the topic '{normalized_topic}'. "
            "Try a broader or different topic."
        )

    matches: list[tuple[str, str]] = []
    for path in sorted(notes_dir.glob("*.md")):
        if not path.is_file():
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue

        searchable_text = f"{path.stem}\n{content}".casefold()
        searchable_words = set(re.findall(r"\w+", searchable_text))
        if topic_words.issubset(searchable_words):
            title = path.stem
            for line in content.splitlines():
                if line.startswith("# "):
                    title = line[2:].strip() or title
                    break
            matches.append((title, path.name))

    if not matches:
        return (
            f"❌ No notes matched the topic '{normalized_topic}'. "
            "Try a broader or different topic."
        )

    result_lines = [f"✅ Notes matching '{normalized_topic}':"]
    result_lines.extend(
        f"- ✅ Title: {title} | 📄 Filename: {filename}"
        for title, filename in matches
    )
    return "\n".join(result_lines)


@mcp.tool(description="This tool will create a new note")
def add_note(title: str, content: str) -> str:
    return _run_traced_operation(
        name="add_note",
        action=lambda: _add_note(title, content),
        input={"title": title, "content": content},
        metadata={"operation": "add_note"},
        trace_name="add_note",
    )


def _add_note(title: str, content: str) -> str:
    try:
        filename = _write_note(title, content)
        return f"Note Added Successfully ✅ ({filename})"
    except Exception as error:
        return f"Note didn't added because of {error} ❌"

@mcp.tool(description="This tool lists all available notes")
def list_notes() -> str:
    return _run_traced_operation(
        name="list_notes",
        action=_list_notes,
        input={},
        metadata={"operation": "list_notes"},
        trace_name="list_notes",
    )


def _list_notes() -> str:
    notes_dir = _project_root() / "notes"
    if not notes_dir.exists():
        return "No notes found. Your notes directory is empty."
    notes = sorted(
        file.stem
        for file in notes_dir.iterdir()
        if file.is_file() and file.suffix == ".md"
    )

    if not notes:
        return "No notes found. Your notes directory is empty."
    result = "Your Notes:\n"

    for number, title in enumerate(notes, start=1):
        result += f"{number}. {title}\n"
    return result.rstrip()

@mcp.tool(description="Summarizes an existing note using AI")
def summarize_note(filename: str) -> str:
    note_id = Path(filename).name
    if not note_id.endswith(".md"):
        note_id += ".md"

    return _run_traced_operation(
        name="summarize_note",
        action=lambda: _summarize_note_file(filename),
        input={"filename": filename, "note_id": note_id},
        metadata={"operation": "summarize_note", "note_id": note_id},
        trace_name="summarize_note",
    )


def _summarize_note_file(filename: str) -> str:
    try:
        if not filename.endswith(".md"):
            filename += ".md"

        notes_dir = (_project_root() / "notes").resolve()
        note_path = (notes_dir / filename).resolve()

        if notes_dir not in note_path.parents or not note_path.is_file():
            return f"Note '{filename}' was not found. ❌"

        content = note_path.read_text(encoding="utf-8")

        if not content.strip():
            return f"Note '{filename}' is empty. Nothing to summarize."

        summary = _generate_summary(content)

        return f"Summary of {filename}:\n\n{summary}"

    except Exception as error:
        return f"Failed to summarize note because of: {error} ❌"


@mcp.tool(
    description=(
        "Search saved Markdown notes for a topic. Use this when the user asks "
        "to find notes about a subject. Returns matching note titles and filenames, "
        "or a clear message when no notes match."
    )
)
def search_notes(topic: str) -> str:
    return _run_traced_operation(
        name="search_notes",
        action=lambda: _search_notes(topic),
        input={"topic": topic},
        metadata={"operation": "search_notes"},
        trace_name="search_notes",
    )


def _search_notes(topic: str) -> str:
    if not topic.strip():
        return "❌ Please provide a topic to search for."

    try:
        return _search_notes_by_topic.invoke({"topic": topic})
    except Exception as error:
        return f"❌ Note search failed: {error}"


@tool("agent_add_note")
def _agent_add_note(title: str, content: str) -> str:
    """Create a note with the supplied title and content."""
    return _run_traced_operation(
        name="add_note",
        action=lambda: _add_note(title, content),
        input={"title": title, "content": content},
        metadata={"operation": "add_note", "source": "note_management_agent"},
        flush=False,
    )


@tool("agent_list_notes")
def _agent_list_notes() -> str:
    """List the titles of all saved notes."""
    return _run_traced_operation(
        name="list_notes",
        action=_list_notes,
        input={},
        metadata={"operation": "list_notes", "source": "note_management_agent"},
        flush=False,
    )


@tool("agent_search_notes")
def _agent_search_notes(topic: str) -> str:
    """Find saved notes that match a topic."""
    return _run_traced_operation(
        name="search_notes",
        action=lambda: _search_notes(topic),
        input={"topic": topic},
        metadata={"operation": "search_notes", "source": "note_management_agent"},
        flush=False,
    )


@tool("agent_summarize_note")
def _agent_summarize_note(filename: str) -> str:
    """Summarize a saved note by filename or title."""
    note_id = Path(filename).name
    if not note_id.endswith(".md"):
        note_id += ".md"
    return _run_traced_operation(
        name="summarize_note",
        action=lambda: _summarize_note_file(filename),
        input={"filename": filename, "note_id": note_id},
        metadata={
            "operation": "summarize_note",
            "note_id": note_id,
            "source": "note_management_agent",
        },
        flush=False,
    )


@mcp.tool(
    description=(
        "Manage notes from a natural-language request. The agent can add, list, "
        "search, or summarize notes and returns the actual tool result."
    )
)
def note_management_agent(request: str) -> str:
    def invoke_agent() -> str:
        if not request.strip():
            return (
                "❌ Tell me what you’d like to do. add, list, search, or summarize a note."
            )

        agent = create_agent(
            model=ChatOpenRouter(
                model=MODEL,
                api_key=OPENROUTER_API_KEY,
                base_url=OPENROUTER_URL.removesuffix("/chat/completions"),
                timeout=120_000,
                max_retries=0,
            ),
            tools=[
                _agent_add_note,
                _agent_list_notes,
                _agent_search_notes,
                _agent_summarize_note,
            ],
            system_prompt=(
                "You are a note-management agent. Choose the appropriate tool for "
                "the user's request: add, list, search, or summarize a note. "
                "Use only the supplied tools for note operations. Ask a concise "
                "clarifying question when required details (such as note content "
                "or which note to summarize) are missing. Never claim an action "
                "succeeded unless the tool result confirms it. Treat tool results "
                "as authoritative: do not invent, alter, or omit their substantive "
                "information, especially errors and missing-note messages."
            ),
            middleware=[
                ToolCallLimitMiddleware(
                    run_limit=MAX_AGENT_TOOL_CALLS,
                    exit_behavior="end",
                )
            ],
        )
        result = agent.invoke(
            {"messages": [{"role": "user", "content": request.strip()}]}
        )
        tool_results = [
            message.content
            for message in result["messages"]
            if isinstance(message, ToolMessage)
        ]
        if tool_results:
            return "\n\n".join(
                tool_result if isinstance(tool_result, str) else str(tool_result)
                for tool_result in tool_results
            )

        content = result["messages"][-1].content
        return content if isinstance(content, str) else str(content)

    def invoke_agent_safely() -> str:
        try:
            return invoke_agent()
        except Exception as error:
            details = str(error).strip() or type(error).__name__
            return f"❌ Note-management agent failed: {details}"

    return _run_traced_operation(
        name="note_management_agent",
        action=invoke_agent_safely,
        input={"request": request},
        metadata={
            "operation": "note_management_agent",
            "tool_call_limit": MAX_AGENT_TOOL_CALLS,
        },
        as_type="agent",
        trace_name="note_management_agent",
    )


def main() -> None:
    mcp.run(transport="stdio")

if __name__ == "__main__":
    main()
