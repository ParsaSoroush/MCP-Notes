from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

from mcp_note_taking import mcp_server
from tests.support.fake_chat_model import scripted_model, tool_call


class NoteManagementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = TemporaryDirectory(prefix="mcp-notes-tests-")
        self.addCleanup(self.temp_directory.cleanup)
        self.project_root = Path(self.temp_directory.name)
        (self.project_root / "notes").mkdir()

        project_root_patch = patch.object(
            mcp_server, "_project_root", return_value=self.project_root
        )
        project_root_patch.start()
        self.addCleanup(project_root_patch.stop)

        langfuse_patch = patch.object(mcp_server, "LANGFUSE_CLIENT", None)
        langfuse_patch.start()
        self.addCleanup(langfuse_patch.stop)

    def write_fixture_note(self, filename: str, content: str) -> Path:
        path = self.project_root / "notes" / filename
        path.write_text(content, encoding="utf-8")
        return path

    def invoke_agent(self, request: str, tool_name: str, arguments: dict) -> str:
        model = scripted_model(
            tool_call(tool_name, arguments),
            AIMessage(content="The scripted tool call completed."),
        )
        with patch.object(mcp_server, "ChatOpenRouter", return_value=model):
            return mcp_server.note_management_agent(request)

    # Verifies adding a note writes its exact content only to the isolated test notes directory.
    def test_add_note_writes_only_to_isolated_notes_directory(self) -> None:
        result = mcp_server.add_note(
            "Synthetic Test Note",
            "# Synthetic Test Note\n\nSynthetic content for testing.",
        )

        note_path = self.project_root / "notes" / "Synthetic Test Note.md"
        self.assertIn("Note Added Successfully", result)
        self.assertEqual(
            note_path.read_text(encoding="utf-8"),
            "# Synthetic Test Note\n\nSynthetic content for testing.",
        )

    # Verifies listing notes returns their titles in sorted order.
    def test_list_notes_returns_sorted_note_titles(self) -> None:
        self.write_fixture_note("Zebra Fixture.md", "synthetic")
        self.write_fixture_note("Alpha Fixture.md", "synthetic")

        result = mcp_server.list_notes()

        self.assertLess(result.index("Alpha Fixture"), result.index("Zebra Fixture"))

    # Verifies search finds a matching synthetic note and clearly reports a no-match query.
    def test_search_notes_finds_matching_note_and_reports_no_match(self) -> None:
        self.write_fixture_note(
            "Synthetic Orbit.md",
            "# Synthetic Orbit\n\nA test-only note about orbital mechanics.",
        )

        match = mcp_server.search_notes("orbital mechanics")
        no_match = mcp_server.search_notes("private unmatched phrase")

        self.assertIn("Synthetic Orbit.md", match)
        self.assertIn("No notes matched", no_match)

    # Verifies summarization returns a stubbed result without contacting an external provider.
    def test_summarize_note_uses_stubbed_summary_without_network_access(self) -> None:
        self.write_fixture_note(
            "Synthetic Summary.md",
            "A synthetic note with two test-only points.",
        )
        with patch.object(
            mcp_server, "_generate_summary", return_value="Synthetic summary."
        ) as generate_summary:
            result = mcp_server.summarize_note("Synthetic Summary.md")

        self.assertIn("Synthetic summary.", result)
        generate_summary.assert_called_once_with(
            "A synthetic note with two test-only points."
        )

    # Verifies a missing note is reported without invoking summary generation.
    def test_summarize_missing_note_does_not_call_summary_provider(self) -> None:
        with patch.object(mcp_server, "_generate_summary") as generate_summary:
            result = mcp_server.summarize_note("Missing Synthetic Note.md")

        self.assertIn("was not found", result)
        generate_summary.assert_not_called()

    # Verifies an agent add request calls the add tool and creates the synthetic note.
    def test_agent_add_request_executes_add_tool(self) -> None:
        result = self.invoke_agent(
            "Add a synthetic note about test harnesses.",
            "agent_add_note",
            {
                "title": "Agent Add Fixture",
                "content": "Synthetic agent-added content.",
            },
        )

        self.assertIn("Agent Add Fixture.md", result)
        self.assertTrue(
            (self.project_root / "notes" / "Agent Add Fixture.md").is_file()
        )

    # Verifies an agent list request returns the list tool's note titles.
    def test_agent_list_request_returns_tool_result(self) -> None:
        self.write_fixture_note("Agent List Fixture.md", "synthetic content")

        result = self.invoke_agent(
            "List my notes.", "agent_list_notes", {}
        )

        self.assertIn("Agent List Fixture", result)

    # Verifies an agent search request returns the matching note from the search tool.
    def test_agent_search_request_returns_tool_result(self) -> None:
        self.write_fixture_note(
            "Agent Search Fixture.md",
            "# Agent Search Fixture\n\nContains synthetic comet observations.",
        )

        result = self.invoke_agent(
            "Search my notes for synthetic comet observations.",
            "agent_search_notes",
            {"topic": "synthetic comet"},
        )

        self.assertIn("Agent Search Fixture.md", result)

    # Verifies an agent summarize request returns a deterministic, stubbed summary.
    def test_agent_summarize_request_returns_stubbed_tool_result(self) -> None:
        self.write_fixture_note(
            "Agent Summary Fixture.md", "Synthetic content to summarize."
        )
        with patch.object(
            mcp_server, "_generate_summary", return_value="Agent summary fixture."
        ):
            result = self.invoke_agent(
                "Summarize Agent Summary Fixture.md.",
                "agent_summarize_note",
                {"filename": "Agent Summary Fixture.md"},
            )

        self.assertIn("Agent summary fixture.", result)

    # Verifies an add-tool failure is surfaced instead of the model's false success claim.
    def test_agent_preserves_tool_failure_instead_of_claiming_success(self) -> None:
        model = scripted_model(
            tool_call(
                "agent_add_note",
                {"title": "Failure Fixture", "content": "Synthetic content."},
            ),
            AIMessage(content="The operation succeeded."),
        )
        with (
            patch.object(mcp_server, "ChatOpenRouter", return_value=model),
            patch.object(
                mcp_server,
                "_write_note",
                side_effect=PermissionError("synthetic write failure"),
            ),
        ):
            result = mcp_server.note_management_agent(
                "Add the synthetic failure fixture."
            )

        self.assertIn("synthetic write failure", result)
        self.assertIn("❌", result)
        self.assertNotIn("succeeded", result.casefold())

    # Verifies agent execution never exceeds the configured tool-call limit.
    def test_agent_respects_configured_tool_call_limit(self) -> None:
        calls = 0

        def count_list_calls() -> str:
            nonlocal calls
            calls += 1
            return "Synthetic list result."

        repeated_tool_calls = [
            tool_call("agent_list_notes", {}, call_id=f"list-call-{number}")
            for number in range(mcp_server.MAX_AGENT_TOOL_CALLS + 2)
        ]
        model = scripted_model(
            *repeated_tool_calls,
            AIMessage(content="Finished scripted calls."),
        )
        with (
            patch.object(mcp_server, "ChatOpenRouter", return_value=model),
            patch.object(mcp_server, "list_notes", side_effect=count_list_calls),
        ):
            result = mcp_server.note_management_agent(
                "List notes repeatedly for the tool-limit test."
            )

        self.assertGreater(calls, 0)
        self.assertLessEqual(calls, mcp_server.MAX_AGENT_TOOL_CALLS)
        self.assertIn("Synthetic list result.", result)


if __name__ == "__main__":
    unittest.main()
