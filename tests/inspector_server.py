# Credential-free MCP Inspector target using isolated synthetic notes

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langchain_core.messages import AIMessage, ToolMessage

from mcp_note_taking import mcp_server


class InspectorAgent:
    # Deterministic adapter for checking the MCP request/response boundary

    def __init__(self, tools: list) -> None:
        self.tools = {tool.name: tool for tool in tools}

    def invoke(self, state: dict) -> dict:
        request = state["messages"][0]["content"].casefold()
        if "add the inspector smoke test note" in request:
            name = "agent_add_note"
            arguments = {
                "title": "Inspector Smoke Test",
                "content": "Synthetic MCP Inspector smoke-test content.",
            }
        elif "list notes" in request:
            name = "agent_list_notes"
            arguments = {}
        elif "search for inspector smoke" in request:
            name = "agent_search_notes"
            arguments = {"topic": "inspector smoke"}
        elif "summarize inspector summary fixture" in request:
            name = "agent_summarize_note"
            arguments = {"filename": "Inspector Summary Fixture.md"}
        elif "search for absent inspector fixture" in request:
            name = "agent_search_notes"
            arguments = {"topic": "absent inspector fixture"}
        else:
            return {
                "messages": [
                    AIMessage(
                        content=(
                            "Use one of the documented synthetic Inspector requests."
                        )
                    )
                ]
            }

        result = self.tools[name].invoke(arguments)
        return {
            "messages": [
                ToolMessage(content=result, tool_call_id="inspector-smoke-test")
            ]
        }


def main() -> None:
    with TemporaryDirectory(prefix="mcp-inspector-notes-") as temporary_root:
        project_root = Path(temporary_root)
        notes_directory = project_root / "notes"
        notes_directory.mkdir()
        (notes_directory / "Inspector Summary Fixture.md").write_text(
            "# Inspector Summary Fixture\n\n"
            "Synthetic material for MCP Inspector smoke tests.",
            encoding="utf-8",
        )
        with (
            patch.object(mcp_server, "_project_root", return_value=project_root),
            patch.object(
                mcp_server,
                "create_agent",
                side_effect=lambda **kwargs: InspectorAgent(kwargs["tools"]),
            ),
            patch.object(mcp_server, "ChatOpenRouter", return_value=object()),
            patch.object(
                mcp_server,
                "_generate_summary",
                return_value="Synthetic Inspector summary.",
            ),
            patch.object(mcp_server, "LANGFUSE_CLIENT", None),
        ):
            mcp_server.mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
