from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

from mcp_note_taking import mcp_server
from mcp_note_taking.observability import run_traced_operation
from tests.support.fake_chat_model import scripted_model, tool_call


class FakeObservation:
    def __init__(self, client, details: dict) -> None:
        self.details = details
        self.updates: list[dict] = []
        self.parent = client.stack[-1] if client.stack else None

    def update(self, **kwargs) -> None:
        self.updates.append(kwargs)


class FakeLangfusePrompt:
    name = "note-summary"
    version = 1

    @staticmethod
    def get_langchain_prompt():
        return [
            ("system", "Synthetic managed summary prompt: {content}"),
            ("human", "{content}"),
        ]


class FakeLangfuseClient:
    def __init__(self) -> None:
        self.observations: list[FakeObservation] = []
        self.stack: list[FakeObservation] = []
        self.flush_count = 0

    @contextmanager
    def start_as_current_observation(self, **kwargs):
        observation = FakeObservation(self, kwargs)
        self.observations.append(observation)
        self.stack.append(observation)
        try:
            yield observation
        finally:
            self.stack.pop()

    def flush(self) -> None:
        self.flush_count += 1

    def get_prompt(self, name: str, *, label: str, type: str):
        self.asserted_prompt_lookup = (name, label, type)
        return FakeLangfusePrompt()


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

    @staticmethod
    def trace_payload(client: FakeLangfuseClient) -> str:
        return repr(
            [
                (observation.details, observation.updates)
                for observation in client.observations
            ]
        )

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

    def test_add_note_trace_includes_body_but_redacts_credentials(self) -> None:
        client = FakeLangfuseClient()
        langfuse_secret = "TEST_LANGFUSE_SECRET_CREDENTIAL"
        langfuse_public = "TEST_LANGFUSE_PUBLIC_CREDENTIAL"
        openrouter_key = "TEST_OPENROUTER_CREDENTIAL"
        embedded_api_key = "TEST_NOTE_EMBEDDED_KEY"
        note_body = (
            f"UNIQUE_SYNTHETIC_NOTE_BODY_MARKER {langfuse_secret} "
            f"{langfuse_public} {openrouter_key} api_key={embedded_api_key}"
        )
        with (
            patch.object(mcp_server, "LANGFUSE_CLIENT", client),
            patch.object(mcp_server, "LANGFUSE_SECRET_KEY", langfuse_secret),
            patch.object(mcp_server, "LANGFUSE_PUBLIC_KEY", langfuse_public),
            patch.object(mcp_server, "OPENROUTER_API_KEY", openrouter_key),
        ):
            result = mcp_server.add_note("Safe Trace Title", note_body)

        self.assertIn("Safe Trace Title.md", result)
        self.assertEqual(len(client.observations), 1)
        observation = client.observations[0]
        self.assertEqual(observation.details["name"], "add_note")
        trace_payload = self.trace_payload(client)
        self.assertIn("UNIQUE_SYNTHETIC_NOTE_BODY_MARKER", trace_payload)
        self.assertIn("Safe Trace Title", trace_payload)
        self.assertNotIn(langfuse_secret, trace_payload)
        self.assertNotIn(langfuse_public, trace_payload)
        self.assertNotIn(openrouter_key, trace_payload)
        self.assertNotIn(embedded_api_key, trace_payload)
        self.assertEqual(
            observation.details["input"]["content"].count("[REDACTED_CREDENTIAL]"),
            4,
        )
        self.assertEqual(
            observation.updates[-1]["output"]["status"],
            "completed",
        )
        self.assertIn("Note Added Successfully", observation.updates[-1]["output"]["result"])
        self.assertEqual(client.flush_count, 1)

    def test_list_search_and_summarize_capture_inputs_and_outputs(self) -> None:
        client = FakeLangfuseClient()
        note_body = "UNIQUE_SYNTHETIC_DIRECT_TOOL_BODY_MARKER"
        model = scripted_model(AIMessage(content="Safe summary."))
        self.write_fixture_note("Direct Trace Fixture.md", note_body)
        with (
            patch.object(mcp_server, "LANGFUSE_CLIENT", client),
            patch.object(mcp_server, "ChatOpenRouter", return_value=model),
        ):
            mcp_server.list_notes()
            mcp_server.search_notes("Direct Trace")
            mcp_server.search_notes("No Matching Trace Topic")
            mcp_server.summarize_note("Direct Trace Fixture.md")

        self.assertEqual(
            [observation.details["name"] for observation in client.observations],
            [
                "list_notes",
                "search_notes",
                "search_notes",
                "summarize_note",
                "summarize_note_model",
            ],
        )
        self.assertIs(client.observations[4].parent, client.observations[3])
        self.assertEqual(
            client.observations[1].details["input"],
            {"topic": "Direct Trace"},
        )
        self.assertEqual(
            client.observations[2].updates[-1]["output"],
            {
                "result": (
                    "❌ No notes matched the topic 'No Matching Trace Topic'. "
                    "Try a broader or different topic."
                ),
                "status": "completed",
            },
        )
        self.assertIn(note_body, self.trace_payload(client))
        self.assertIn("Safe summary.", self.trace_payload(client))
        self.assertIn("Direct Trace Fixture.md", self.trace_payload(client))
        self.assertEqual(client.flush_count, 4)

    def test_summary_model_generation_captures_prompt_and_output_without_credentials(
        self,
    ) -> None:
        client = FakeLangfuseClient()
        langfuse_secret = "TEST_SUMMARY_LANGFUSE_SECRET"
        openrouter_key = "TEST_SUMMARY_OPENROUTER_KEY"
        note_body = f"UNIQUE_SYNTHETIC_SUMMARY_INPUT_MARKER {langfuse_secret}"
        summary_text = f"UNIQUE_SYNTHETIC_SUMMARY_OUTPUT {openrouter_key}"
        model = scripted_model(AIMessage(content=summary_text))
        with (
            patch.object(mcp_server, "LANGFUSE_CLIENT", client),
            patch.object(mcp_server, "LANGFUSE_SECRET_KEY", langfuse_secret),
            patch.object(mcp_server, "OPENROUTER_API_KEY", openrouter_key),
            patch.object(mcp_server, "ChatOpenRouter", return_value=model),
        ):
            result = mcp_server._generate_summary(note_body)

        self.assertEqual(result, summary_text)
        self.assertEqual(len(client.observations), 1)
        observation = client.observations[0]
        self.assertEqual(observation.details["name"], "summarize_note_model")
        self.assertEqual(observation.details["as_type"], "generation")
        self.assertEqual(observation.details["model"], mcp_server.MODEL)
        self.assertEqual(
            observation.details["metadata"],
            {
                "operation": "summarize_note",
                "prompt_name": "note-summary",
                "prompt_version": 1,
                "prompt_source": "langfuse",
            },
        )
        self.assertIsInstance(observation.details["prompt"], FakeLangfusePrompt)
        self.assertEqual(
            client.asserted_prompt_lookup,
            ("note-summary", "production", "chat"),
        )
        trace_payload = self.trace_payload(client)
        self.assertIn("UNIQUE_SYNTHETIC_SUMMARY_INPUT_MARKER", trace_payload)
        self.assertIn("UNIQUE_SYNTHETIC_SUMMARY_OUTPUT", trace_payload)
        self.assertNotIn(langfuse_secret, trace_payload)
        self.assertNotIn(openrouter_key, trace_payload)
        self.assertIn("[REDACTED_CREDENTIAL]", trace_payload)
        self.assertEqual(client.flush_count, 0)

    def test_summary_prompt_uses_local_fallback_without_langfuse(self) -> None:
        with patch.object(mcp_server, "LANGFUSE_CLIENT", None):
            prompt, linked_prompt, metadata = mcp_server._resolve_summary_prompt()

        self.assertIs(prompt, mcp_server.SUMMARY_PROMPT)
        self.assertIsNone(linked_prompt)
        self.assertEqual(
            metadata,
            {
                "prompt_name": "note-summary",
                "prompt_source": "local_fallback",
            },
        )

    def test_summary_prompt_uses_local_fallback_when_langfuse_lookup_fails(self) -> None:
        client = FakeLangfuseClient()
        with (
            patch.object(mcp_server, "LANGFUSE_CLIENT", client),
            patch.object(
                client,
                "get_prompt",
                side_effect=RuntimeError("synthetic prompt lookup failure"),
            ),
        ):
            prompt, linked_prompt, metadata = mcp_server._resolve_summary_prompt()

        self.assertIs(prompt, mcp_server.SUMMARY_PROMPT)
        self.assertIsNone(linked_prompt)
        self.assertEqual(metadata["prompt_source"], "local_fallback")

    def test_agent_trace_captures_request_and_tool_data_without_credentials(self) -> None:
        client = FakeLangfuseClient()
        openrouter_key = "TEST_AGENT_OPENROUTER_CREDENTIAL"
        note_body = f"UNIQUE_SYNTHETIC_AGENT_BODY_MARKER {openrouter_key}"
        request = f"Add a note containing {note_body}"
        model = scripted_model(
            tool_call(
                "agent_add_note",
                {"title": "Agent Trace Fixture", "content": note_body},
            ),
            AIMessage(content="The note was added."),
        )
        with (
            patch.object(mcp_server, "LANGFUSE_CLIENT", client),
            patch.object(mcp_server, "OPENROUTER_API_KEY", openrouter_key),
            patch.object(mcp_server, "ChatOpenRouter", return_value=model),
        ):
            result = mcp_server.note_management_agent(request)

        self.assertIn("Agent Trace Fixture.md", result)
        self.assertEqual(
            [observation.details["name"] for observation in client.observations],
            ["note_management_agent", "add_note"],
        )
        self.assertIs(client.observations[1].parent, client.observations[0])
        self.assertEqual(client.observations[0].details["as_type"], "agent")
        trace_payload = self.trace_payload(client)
        self.assertIn("Add a note containing", trace_payload)
        self.assertIn("UNIQUE_SYNTHETIC_AGENT_BODY_MARKER", trace_payload)
        self.assertIn("Agent Trace Fixture.md", trace_payload)
        self.assertNotIn(openrouter_key, trace_payload)
        self.assertIn("[REDACTED_CREDENTIAL]", trace_payload)
        self.assertEqual(client.flush_count, 1)

    def test_observation_start_failure_runs_operation_only_once(self) -> None:
        class FailingLangfuseClient(FakeLangfuseClient):
            def start_as_current_observation(self, **kwargs):
                raise RuntimeError("synthetic Langfuse startup failure")

        client = FailingLangfuseClient()
        calls = 0

        def action() -> str:
            nonlocal calls
            calls += 1
            return "operation completed"

        with patch("mcp_note_taking.observability.logger.exception"):
            result = run_traced_operation(
                client,
                name="synthetic_operation",
                action=action,
            )

        self.assertEqual(result, "operation completed")
        self.assertEqual(calls, 1)
        self.assertEqual(client.flush_count, 1)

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
            patch.object(mcp_server, "_list_notes", side_effect=count_list_calls),
        ):
            result = mcp_server.note_management_agent(
                "List notes repeatedly for the tool-limit test."
            )

        self.assertGreater(calls, 0)
        self.assertLessEqual(calls, mcp_server.MAX_AGENT_TOOL_CALLS)
        self.assertIn("Synthetic list result.", result)


if __name__ == "__main__":
    unittest.main()
