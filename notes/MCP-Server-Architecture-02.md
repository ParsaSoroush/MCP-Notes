MCP Server Architecture — Technical Specification

Overview
The Model Context Protocol (MCP) standardizes how AI applications communicate with external systems such as databases, filesystems, and APIs. This document outlines the reference architecture for the mcp-note-taking server.

Components
1. Host — the AI application or client that initiates requests.
2. Client — manages protocol sessions and forwards messages to servers.
3. Server — exposes capabilities (tools, resources, prompts) to clients.
4. Transport — stdio or SSE-based message channel between client and server.

Communication Flow
- The host discovers server capabilities via initialization.
- Clients invoke tools exposed by the server.
- Servers return structured results back through the transport.
- Sampling allows the server to request LLM completions from the host.

Transports
- stdio: local process communication (default for this project).
- SSE: HTTP-based streaming for remote deployments.

Security Considerations
- Validate all input titles to prevent path traversal.
- Sanitize file paths before writing notes.
- Never hardcode secrets in production; use environment variables.

Implementation Status
- add_note tool: implemented.
- list_notes tool: implemented.
- summarize_note tool: implemented via OpenRouter.

## Summary Reference
Technical specification for the MCP note-taking server, detailing host/client/server architecture, transport options (stdio and SSE), security practices, and the current implementation status of the three core tools.