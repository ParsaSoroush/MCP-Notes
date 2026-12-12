Python Implementation — add_note Tool

File: src/mcp_note_taking/mcp_server.py

```python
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
```

Key behaviors:
- Title validation rejects empty titles and path-separator characters.
- Uses exclusive file creation mode ("x") to avoid overwriting existing notes.
- Auto-increments a numeric suffix when a filename already exists.
- Writes UTF-8 encoded Markdown content.

The MCP tool wrapper:
```python
@mcp.tool(description="This tool will create a new note")
def add_note(title: str, content: str) -> str:
    try:
        filename = _write_note(title, content)
        return f"Note Added Successfully ✅ ({filename})"
    except Exception as error:
        return f"Note didn't added because of {error} ❌"
```

## Summary Reference
Code reference for the add_note tool implementation, showing title validation, exclusive file creation with auto-incremented suffixes, UTF-8 Markdown writing, and the MCP tool wrapper with success/error handling.