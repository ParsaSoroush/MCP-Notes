from types import SimpleNamespace
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

import run_summary_prompt_experiment as experiment
from mcp_note_taking import mcp_server
from tests.support.fake_chat_model import scripted_model


def _evaluation(score: int = 4) -> dict:
    return {
        "criterion_1_length": {
            "pass": True,
            "sentence_count": 2,
            "max_sentences": 7,
        },
        "criterion_2_key_points": {"score": score, "reasoning": "Synthetic reason."},
        "criterion_3_simplicity": {"score": score, "reasoning": "Synthetic reason."},
        "criterion_4_summary_reference": {
            "score": score,
            "reasoning": "Synthetic reason.",
        },
        "criterion_5_no_self_reference": {
            "score": score,
            "reasoning": "Synthetic reason.",
        },
    }


class FakePrompt:
    def __init__(self, messages, version: int) -> None:
        self.messages = messages
        self.version = version
        self.name = experiment.PROMPT_NAME

    def get_langchain_prompt(self):
        adapted = []
        for message in self.messages:
            if isinstance(message, dict):
                adapted.append(
                    (
                        message["role"],
                        message["content"].replace("{{content}}", "{content}"),
                    )
                )
            else:
                adapted.append(message)
        return adapted


class FakeLangfuseClient:
    def __init__(self) -> None:
        local_messages = []
        for message in mcp_server.SUMMARY_PROMPT.format_messages(
            content=experiment.NOTE_PLACEHOLDER
        ):
            content = str(message.content).replace(
                experiment.NOTE_PLACEHOLDER, "{content}"
            )
            role = "human" if message.type == "human" else message.type
            local_messages.append((role, content))

        self.prompts = {
            experiment.PRODUCTION_LABEL: FakePrompt(local_messages, version=12),
        }
        self.items = []
        self.created_prompts = []
        self.created_datasets = []
        self.next_prompt_version = 13

    def get_prompt(self, name, *, label, type, cache_ttl_seconds=0):
        if name != experiment.PROMPT_NAME or type != "chat":
            raise AssertionError("Unexpected prompt lookup")
        if label not in self.prompts:
            error = RuntimeError("Prompt not found")
            error.status_code = 404
            raise error
        return self.prompts[label]

    def create_prompt(self, *, name, prompt, labels, type, commit_message):
        self.created_prompts.append((name, labels, type, commit_message))
        created = FakePrompt(prompt, version=self.next_prompt_version)
        self.next_prompt_version += 1
        for label in labels:
            self.prompts[label] = created
        return created

    def get_dataset(self, name):
        if name != experiment.DATASET_NAME:
            raise AssertionError("Unexpected dataset lookup")
        return SimpleNamespace(items=list(self.items))

    def create_dataset(self, **kwargs):
        self.created_datasets.append(kwargs)

    def create_dataset_item(self, **kwargs):
        self.items = [
            item
            for item in self.items
            if item.id != kwargs["id"]
        ]
        self.items.append(
            SimpleNamespace(
                id=kwargs["id"],
                input=kwargs["input"],
                metadata=kwargs["metadata"],
            )
        )


class SummaryPromptExperimentTests(unittest.TestCase):
    def test_examples_are_fixed_unique_and_cover_at_least_five_cases(self):
        examples = experiment.load_examples()

        self.assertGreaterEqual(len(examples), 5)
        self.assertEqual(len({case["id"] for case in examples}), len(examples))
        self.assertTrue(all(case["note"].startswith("# Synthetic") for case in examples))

    def test_prepare_prompts_keeps_production_and_publishes_previous_label(self):
        client = FakeLangfuseClient()

        prompts = experiment.prepare_prompts(client)

        self.assertEqual(prompts["current"].version, 12)
        self.assertEqual(prompts["previous"].version, 13)
        self.assertIn(experiment.PRODUCTION_LABEL, client.prompts)
        self.assertEqual(
            client.created_prompts[0][1],
            [experiment.COMPARISON_LABEL],
        )
        self.assertEqual(client.prompts[experiment.PRODUCTION_LABEL].version, 12)

    def test_prepare_prompts_syncs_current_content_to_production_when_needed(self):
        client = FakeLangfuseClient()
        client.prompts[experiment.PRODUCTION_LABEL] = FakePrompt(
            [("system", "Outdated prompt."), ("human", "{content}")],
            version=11,
        )

        prompts = experiment.prepare_prompts(client)

        self.assertEqual(prompts["current"].version, 13)
        self.assertEqual(prompts["previous"].version, 14)
        self.assertEqual(
            [labels for _, labels, _, _ in client.created_prompts],
            [[experiment.PRODUCTION_LABEL], [experiment.COMPARISON_LABEL]],
        )
        self.assertEqual(client.prompts[experiment.PRODUCTION_LABEL].version, 13)

    def test_sync_dataset_upserts_cases_and_returns_only_expected_items(self):
        client = FakeLangfuseClient()
        examples = experiment.load_examples()

        first_sync = experiment.sync_dataset(client, examples)
        second_sync = experiment.sync_dataset(client, examples)

        self.assertEqual(len(first_sync), len(examples))
        self.assertEqual(len(second_sync), len(examples))
        self.assertEqual(len(client.items), len(examples))
        self.assertEqual(
            [item.metadata["case_id"] for item in second_sync],
            [case["id"] for case in examples],
        )

    def test_experiment_evaluator_returns_both_prompt_scores_for_all_criteria(self):
        output = {
            "variants": {
                "current": {"evaluation": _evaluation(5)},
                "previous": {"evaluation": _evaluation(3)},
            }
        }

        scores = experiment._experiment_evaluator(output=output)

        self.assertEqual(len(scores), 10)
        by_name = {score.name: score for score in scores}
        self.assertEqual(
            by_name["current_criterion_1_length"].value,
            True,
        )
        self.assertEqual(
            by_name["previous_criterion_2_key_points"].value,
            3,
        )
        self.assertEqual(
            by_name["current_criterion_1_length"].data_type,
            "BOOLEAN",
        )

    def test_task_runs_both_variants_and_reuses_existing_evaluator(self):
        current = FakePrompt(
            [("system", "Current prompt."), ("human", "{content}")],
            version=12,
        )
        previous = FakePrompt(
            [("system", "Previous prompt."), ("human", "{content}")],
            version=13,
        )
        model = scripted_model(
            AIMessage(content="Current synthetic summary."),
            AIMessage(content="Previous synthetic summary."),
        )

        def traced_action(**kwargs):
            return kwargs["action"]()

        def evaluate_supplied_summary(note, summary):
            return _evaluation()

        with (
            patch.object(experiment, "ChatOpenRouter", return_value=model),
            patch.object(
                mcp_server,
                "_run_traced_operation",
                side_effect=traced_action,
            ),
            patch.object(
                experiment.evaluate_summary,
                "evaluate",
                side_effect=evaluate_supplied_summary,
            ) as evaluate,
        ):
            output = experiment._make_task(
                {"current": current, "previous": previous}
            )(
                item=SimpleNamespace(
                    input={
                        "case_id": "synthetic-case",
                        "note": "# Synthetic note\n\nSynthetic detail.",
                    },
                    metadata={"case_id": "synthetic-case"},
                )
            )

        self.assertEqual(output["case_id"], "synthetic-case")
        self.assertEqual(
            output["variants"]["current"]["summary"],
            "Current synthetic summary.",
        )
        self.assertEqual(
            output["variants"]["previous"]["summary"],
            "Previous synthetic summary.",
        )
        self.assertEqual(evaluate.call_count, 2)

    def test_report_lists_both_versions_and_requires_human_review(self):
        report = experiment._build_report(
            [
                {
                    "case_id": "synthetic-case",
                    "challenge": "synthetic challenge",
                    "variants": {
                        "current": {
                            "prompt_version": 12,
                            "summary": "Current output.",
                            "evaluation": _evaluation(5),
                        },
                        "previous": {
                            "prompt_version": 13,
                            "summary": "Previous output.",
                            "evaluation": _evaluation(3),
                        },
                    },
                }
            ],
            experiment_url="http://localhost:3000/project/test/datasets",
        )

        self.assertIn("Current (`production`)", report)
        self.assertIn("Previous (`comparison`)", report)
        self.assertIn("Current output.", report)
        self.assertIn("Previous output.", report)
        self.assertIn("+2 (current better)", report)
        self.assertIn("Pending reviewer decision", report)
        self.assertIn("Pending review", report)


if __name__ == "__main__":
    unittest.main()
