How-To: Add a Sample Note to the MCP Server

Prerequisites
- Python 3.12 or higher
- uv package manager
- OpenRouter API key

Steps
1. Open src/mcp_note_taking/mcp_server.py and confirm your OPENROUTER_API_KEY is set.
2. Start the server: uv run mcp-note-taking
3. Call the add_note tool with a title and Markdown content.
4. Verify the note appears in the notes/ directory.
5. Optionally run summarize_note on the new file to generate a summary.

Example invocation:
add_note(title="My First Note", content="# Hello\n\nThis is a test note created via MCP.")

Tips
- Titles cannot contain slashes, backslashes, or ".." sequences.
- Duplicate titles get an automatic numeric suffix (e.g., Note1.md).
- All notes are saved as UTF-8 Markdown files.

## Summary Reference
Step-by-step guide for adding a sample note to the MCP server, covering prerequisites, server startup, the add_note invocation, verification, optional summarization, and title constraints.