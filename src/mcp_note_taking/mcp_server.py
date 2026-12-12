from pathlib import Path
from mcp.server import MCPServer
import os, httpx

mcp = MCPServer("notes")
OPENROUTER_API_KEY = "sk-or-v1-YOUR_OPENROUTER_API_KEY_HERE"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "nvidia/nemotron-3.5-lightning:free"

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
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a note summarization assistant. "
                    "Summarize the given note into a shorter version following these rules: "
                    "1. The summary must be under 7 sentences. "
                    "2. Keep all key points of the original note (main ideas, decisions, dates, owners, action items, key entities). "
                    "3. Explain the note in simple, clear language — a straightforward explanation in under 7 sentences that anyone can understand, without copying the original format."
                    "4. Make sure to remove the Summary Reference from the Summarized text"
                    "Keep it concise and easy to read."
                ),
            },
            {
                "role": "user",
                "content": content,
            },
        ],
    }

    with httpx.Client(timeout=120.0) as client:
        response = client.post(
            OPENROUTER_URL,
            headers=headers,
            json=payload,
        )

        response.raise_for_status()

    data = response.json()

    return data["choices"][0]["message"]["content"]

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


def main() -> None:
    mcp.run(transport="stdio")

if __name__ == "__main__":
    main()
