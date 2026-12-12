Journal Entry — First Week with MCP

December 10, 2026

Today I built my first MCP server. It started as a simple idea — an AI that can create, list, and summarize notes — and ended up teaching me a lot about how models actually interact with external tools. The stdio transport felt almost magical: a local process speaking JSON-RPC to an LLM, reading and writing Markdown files on disk.

The hardest part wasn't the code; it was deciding what to expose. Should notes be resources or tools? Should summarization live in the server or the client? I went with tools for everything and an LLM-backed summary generated through OpenRouter. It works, but I keep wondering if there's a cleaner boundary.

Tomorrow I want to add sample notes so the evaluation set feels real. Ten notes, different lengths, each with its own summary reference at the bottom. Let's see how well the summarizer holds up.

## Summary Reference
Personal journal entry reflecting on building the first MCP note-taking server, the design choices around tools versus resources, using OpenRouter for summarization, and plans to create a ten-note evaluation set with summary references.