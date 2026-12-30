from contextlib import contextmanager
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

import evaluate_summary
from mcp_note_taking import mcp_server
from tests.support.fake_chat_model import scripted_model


class FakePrompt:
    name = "note-summary"
    version = 12

    @staticmethod
    def get_langchain_prompt():
        return [
            ("system", "Managed test prompt. Summarize: {content}"),
            ("human", "{content}"),
        ]


class FakeObservation:
    def __init__(self, client, details):
        self.details = details
        self.updates = []
        self.parent = client.stack[-1] if client.stack else None

    def update(self, **kwargs):
        self.updates.append(kwargs)


class FakeLangfuseClient:
    def __init__(self):
        self.observations = []
        self.stack = []
        self.scores = []
        self.flush_count = 0

    def get_prompt(self, name, *, label, type):
        if (name, label, type) != ("note-summary", "production", "chat"):
            raise AssertionError("Unexpected prompt lookup")
        return FakePrompt()

    @contextmanager
    def start_as_current_observation(self, **kwargs):
        observation = FakeObservation(self, kwargs)
        self.observations.append(observation)
        self.stack.append(observation)
        try:
            yield observation
        finally:
            self.stack.pop()

    def get_current_trace_id(self):
        return "synthetic-trace-id" if self.stack else None

    def create_score(self, **kwargs):
        self.scores.append(kwargs)

    def flush(self):
        self.flush_count += 1


class SummaryEvaluationTests(unittest.TestCase):
    def test_sentence_limit_accepts_seven_and_rejects_eight(self):
        seven_sentences = " ".join(f"Sentence {number}." for number in range(7))
        eight_sentences = " ".join(f"Sentence {number}." for number in range(8))

        self.assertTrue(evaluate_summary.criterion_1_length(seven_sentences)["pass"])
        self.assertFalse(evaluate_summary.criterion_1_length(eight_sentences)["pass"])

    def test_evaluate_returns_both_reference_criteria_separately(self):
        judge_result = {"score": 4, "reasoning": "Synthetic judge feedback."}
        with patch.object(evaluate_summary, "llm_judge", return_value=judge_result) as judge:
            result = evaluate_summary.evaluate("Synthetic note.", "Synthetic summary.")

        self.assertEqual(
            set(result),
            {
                "criterion_1_length",
                "criterion_2_key_points",
                "criterion_3_simplicity",
                "criterion_4_summary_reference",
                "criterion_5_no_self_reference",
            },
        )
        self.assertEqual(judge.call_count, 4)
        self.assertEqual(
            judge.call_args_list[-2].args[2],
            "remove_summary_reference",
        )
        self.assertEqual(
            judge.call_args_list[-1].args[2],
            "avoid_summary_self_reference",
        )

    def test_generated_output_and_scores_are_linked_to_managed_prompt_version(self):
        client = FakeLangfuseClient()
        model = scripted_model(AIMessage(content="A managed synthetic summary."))
        with (
            patch.object(mcp_server, "LANGFUSE_CLIENT", client),
            patch.object(mcp_server, "ChatOpenRouter", return_value=model),
            patch.object(
                evaluate_summary,
                "llm_judge",
                return_value={"score": 5, "reasoning": "Synthetic evaluation feedback."},
            ),
        ):
            summary, result = evaluate_summary.run_evaluation(
                "Synthetic note with a decision and owner.",
                case_id="synthetic-case",
            )

        self.assertEqual(summary, "A managed synthetic summary.")
        self.assertEqual(len(client.observations), 2)
        evaluation_observation, generation_observation = client.observations
        self.assertEqual(evaluation_observation.details["name"], "summary_evaluation")
        self.assertEqual(
            generation_observation.details["metadata"]["prompt_version"],
            12,
        )
        self.assertEqual(
            generation_observation.details["metadata"]["prompt_source"],
            "langfuse",
        )
        self.assertEqual(generation_observation.parent, evaluation_observation)
        self.assertEqual(len(client.scores), 5)
        self.assertTrue(
            all(score["trace_id"] == "synthetic-trace-id" for score in client.scores)
        )
        self.assertEqual(
            client.scores[2]["comment"],
            "Synthetic evaluation feedback.",
        )
        self.assertEqual(
            evaluation_observation.updates[-1]["output"]["evaluation"],
            result,
        )
        self.assertEqual(client.flush_count, 1)


if __name__ == "__main__":
    unittest.main()
