import os
import re
from pathlib import Path

from mcp.server import MCPServer
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.tools import tool
from langchain_openrouter import ChatOpenRouter

mcp = MCPServer("notes")
OPENROUTER_API_KEY = "sk-or-v1-YOUR_OPENROUTER_API_KEY_HERE"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "nvidia/nemotron-3.5-lightning:free"
SUMMARY_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a note summarization assistant. "
            "Summarize the given note into a shorter version following these rules: "
            "1. The summary must be under 7 sentences. "
            "2. Keep all key points of the original note (main ideas, decisions, dates, owners, action items, key entities). "
            "3. Explain the note in simple, clear language — a straightforward explanation in under 7 sentences that anyone can understand, without copying the original format."
            "4. Make sure to remove the Summary Reference from the Summarized text"
            "Keep it concise and easy to read.",
        ),
        ("human", "{content}"),
    ]
)
NOTE_SEARCH_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You help users find notes in their local notes directory. "
            "For every request to find notes, call the search_notes_by_topic tool "
            "with a concise topic. Do not invent note titles or filenames.",
        ),
        ("human", "{topic}"),
    ]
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
    chain = SUMMARY_PROMPT | ChatOpenRouter(
        model=MODEL,
        api_key=OPENROUTER_API_KEY,
        base_url=OPENROUTER_URL.removesuffix("/chat/completions"),
        timeout=120_000,
        max_retries=0,
    )
    response = chain.invoke({"content": content})
    return response.content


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
    try:
        filename = _write_note(title, content)
        return f"Note Added Successfully ✅ ({filename})"
    except Exception as error:
        return f"Note didn't added because of {error} ❌"

@mcp.tool(description="This tool lists all available notes")
def list_notes() -> str:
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
    try:
        if not filename.endswith(".md"):
            filename += ".md"

        note_path = _project_root() / "notes" / filename

        if not note_path.is_file():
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
    if not topic.strip():
        return "❌ Please provide a topic to search for."

    try:
        model = ChatOpenRouter(
            model=MODEL,
            api_key=os.environ.get("OPENROUTER_API_KEY", OPENROUTER_API_KEY),
            base_url=OPENROUTER_URL.removesuffix("/chat/completions"),
            timeout=120_000,
            max_retries=0,
        )
        response = (
            NOTE_SEARCH_PROMPT | model.bind_tools([_search_notes_by_topic])
        ).invoke({"topic": topic})

        for tool_call in response.tool_calls:
            if tool_call["name"] == _search_notes_by_topic.name:
                return _search_notes_by_topic.invoke(tool_call["args"])

        return (
            "❌ I couldn't search the notes because the model did not call the "
            "note-search tool. Please try again."
        )
    except Exception as error:
        return f"❌ Note search failed: {error}"


def main() -> None:
    mcp.run(transport="stdio")

if __name__ == "__main__":
    main()
