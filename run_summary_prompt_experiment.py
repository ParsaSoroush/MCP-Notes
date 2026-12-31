#!/usr/bin/env python3
"""Compare the production and previous note-summary prompts on fixed cases.

Usage:
    uv run python run_summary_prompt_experiment.py --prepare-only
    uv run python run_summary_prompt_experiment.py
"""

import argparse
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from langchain_core.prompts import ChatPromptTemplate
from langchain_openrouter import ChatOpenRouter
from langfuse.experiment import Evaluation

import evaluate_summary
from mcp_note_taking import mcp_server

logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).parent
EXAMPLES_PATH = PROJECT_ROOT / "summary_examples.json"
DATASET_NAME = "note-summary-prompt-eval-v1"
PROMPT_NAME = mcp_server.SUMMARY_PROMPT_NAME
PRODUCTION_LABEL = mcp_server.SUMMARY_PROMPT_LABEL
COMPARISON_LABEL = "comparison"
EXPERIMENT_NAME = "note-summary-prompt-comparison"
EXPERIMENT_MAX_CONCURRENCY = 2
REPORT_PATH = PROJECT_ROOT / "summary-prompt-experiment-results.md"
NOTE_PLACEHOLDER = "__SYNTHETIC_NOTE_PLACEHOLDER__"

# Reproduced from the immediately preceding prompt implementation in commit
# 85d773d. Its original adjacent string literals join without spaces at two
# boundaries; keep that exact text so the experiment tests the historical prompt.
PREVIOUS_SYSTEM_PROMPT = (
    "You are a note summarization assistant. "
    "Summarize the given note into a shorter version following these rules: "
    "1. The summary must be under 7 sentences. "
    "2. Keep all key points of the original note (main ideas, decisions, dates, owners, action items, key entities). "
    "3. Explain the note in simple, clear language — a straightforward explanation in under 7 sentences that anyone can understand, without copying the original format."
    "4. Make sure to remove the Summary Reference from the Summarized text"
    "Keep it concise and easy to read."
)

CRITERIA = (
    "criterion_1_length",
    "criterion_2_key_points",
    "criterion_3_simplicity",
    "criterion_4_summary_reference",
    "criterion_5_no_self_reference",
)


def load_examples(path: Path = EXAMPLES_PATH) -> list[dict[str, str]]:
    """Load and validate the fixed synthetic note cases."""
    examples = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(examples, list) or len(examples) < 5:
        raise ValueError("The summary experiment requires at least five cases")

    case_ids: set[str] = set()
    for example in examples:
        if not isinstance(example, dict):
            raise ValueError("Each summary example must be an object")
        for field in ("id", "note", "challenge"):
            if not isinstance(example.get(field), str) or not example[field].strip():
                raise ValueError(f"Each summary example needs a non-empty {field!r}")
        if example["id"] in case_ids:
            raise ValueError(f"Duplicate summary example id: {example['id']}")
        case_ids.add(example["id"])
    return examples


def _prompt_template(prompt: Any) -> ChatPromptTemplate:
    """Convert a Langfuse prompt or local template to a LangChain template."""
    if isinstance(prompt, ChatPromptTemplate):
        return prompt
    if hasattr(prompt, "get_langchain_prompt"):
        prompt = prompt.get_langchain_prompt()
    return ChatPromptTemplate.from_messages(prompt)


def _prompt_signature(prompt: Any) -> list[tuple[str, str]]:
    """Return normalized messages for an exact local/managed prompt comparison."""
    template = _prompt_template(prompt)
    messages = template.format_messages(content=NOTE_PLACEHOLDER)
    signature: list[tuple[str, str]] = []
    for message in messages:
        role = "human" if message.type == "human" else message.type
        signature.append((role, str(message.content)))
    return signature


def _status_code(error: Exception) -> int | None:
    status = getattr(error, "status_code", None)
    if status is None:
        response = getattr(error, "response", None)
        status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def _previous_prompt_messages() -> list[dict[str, str]]:
    return [
        {"role": "system", "content": PREVIOUS_SYSTEM_PROMPT},
        {"role": "user", "content": "{{content}}"},
    ]


def _current_prompt_messages() -> list[dict[str, str]]:
    messages = mcp_server.SUMMARY_PROMPT.format_messages(
        content="{{content}}"
    )
    return [
        {
            "role": "user" if message.type == "human" else message.type,
            "content": str(message.content),
        }
        for message in messages
    ]


def prepare_prompts(client: Any) -> dict[str, Any]:
    """Pin current production and publish history only as comparison."""
    try:
        production_prompt = client.get_prompt(
            PROMPT_NAME,
            label=PRODUCTION_LABEL,
            type="chat",
            cache_ttl_seconds=0,
        )
    except Exception as error:
        if _status_code(error) != 404:
            raise
        production_prompt = None

    if production_prompt is None or _prompt_signature(
        production_prompt
    ) != _prompt_signature(mcp_server.SUMMARY_PROMPT):
        client.create_prompt(
            name=PROMPT_NAME,
            prompt=_current_prompt_messages(),
            labels=[PRODUCTION_LABEL],
            type="chat",
            commit_message="Set current application summary prompt as production",
        )
        production_prompt = client.get_prompt(
            PROMPT_NAME,
            label=PRODUCTION_LABEL,
            type="chat",
            cache_ttl_seconds=0,
        )
    if _prompt_signature(production_prompt) != _prompt_signature(
        mcp_server.SUMMARY_PROMPT
    ):
        raise RuntimeError("Could not pin the current prompt as Langfuse production")

    try:
        comparison_prompt = client.get_prompt(
            PROMPT_NAME,
            label=COMPARISON_LABEL,
            type="chat",
            cache_ttl_seconds=0,
        )
    except Exception as error:
        if _status_code(error) != 404:
            raise
        comparison_prompt = None

    if (
        comparison_prompt is None
        or _prompt_signature(comparison_prompt)
        != _prompt_signature(_previous_prompt_messages())
    ):
        comparison_prompt = client.create_prompt(
            name=PROMPT_NAME,
            prompt=_previous_prompt_messages(),
            labels=[COMPARISON_LABEL],
            type="chat",
            commit_message="Add previous summary prompt for offline comparison",
        )

    # Creating a comparison version must never change the production assignment.
    production_after = client.get_prompt(
        PROMPT_NAME,
        label=PRODUCTION_LABEL,
        type="chat",
        cache_ttl_seconds=0,
    )
    if production_after.version != production_prompt.version:
        raise RuntimeError("Preparing the comparison prompt changed production")

    return {"current": production_prompt, "previous": comparison_prompt}


def _ensure_dataset(client: Any) -> Any:
    try:
        return client.get_dataset(DATASET_NAME)
    except Exception as error:
        if _status_code(error) != 404:
            raise

    client.create_dataset(
        name=DATASET_NAME,
        description="Fixed synthetic cases for note-summary prompt comparison.",
        metadata={"purpose": "summary_prompt_comparison"},
    )
    return client.get_dataset(DATASET_NAME)


def sync_dataset(client: Any, examples: list[dict[str, str]]) -> list[Any]:
    """Upsert fixed cases and return only those cases for this experiment."""
    _ensure_dataset(client)
    for example in examples:
        item_id = str(uuid5(NAMESPACE_URL, f"{DATASET_NAME}:{example['id']}"))
        client.create_dataset_item(
            dataset_name=DATASET_NAME,
            id=item_id,
            input={"case_id": example["id"], "note": example["note"]},
            metadata={"case_id": example["id"], "challenge": example["challenge"]},
        )

    dataset = client.get_dataset(DATASET_NAME)
    expected_ids = {example["id"] for example in examples}
    selected: dict[str, Any] = {}
    for item in dataset.items:
        metadata = item.metadata or {}
        case_id = metadata.get("case_id")
        if case_id not in expected_ids:
            continue
        if case_id in selected:
            raise RuntimeError(f"Langfuse dataset contains duplicate case {case_id!r}")
        selected[case_id] = item

    missing = expected_ids - selected.keys()
    if missing:
        raise RuntimeError(
            "Langfuse dataset is missing cases after synchronization: "
            + ", ".join(sorted(missing))
        )
    return [selected[example["id"]] for example in examples]


def _get_item_value(item: Any, key: str) -> Any:
    if isinstance(item, dict):
        return item.get(key)
    return getattr(item, key, None)


def _make_task(prompts: dict[str, Any]):
    def task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
        item_input = _get_item_value(item, "input") or {}
        metadata = _get_item_value(item, "metadata") or {}
        case_id = item_input.get("case_id") or metadata.get("case_id") or "unknown"
        note = item_input.get("note")
        if not isinstance(note, str) or not note.strip():
            raise ValueError(f"Dataset item {case_id!r} has no note input")

        variants: dict[str, Any] = {}
        for key, label in (
            ("current", PRODUCTION_LABEL),
            ("previous", COMPARISON_LABEL),
        ):
            prompt = prompts[key]
            try:
                template = _prompt_template(prompt)
                chain = template | ChatOpenRouter(
                    model=mcp_server.MODEL,
                    api_key=mcp_server.OPENROUTER_API_KEY,
                    base_url=mcp_server.OPENROUTER_URL.removesuffix(
                        "/chat/completions"
                    ),
                    timeout=120_000,
                    max_retries=0,
                )

                def invoke_model() -> str:
                    response = chain.invoke({"content": note})
                    return str(response.content)

                summary = mcp_server._run_traced_operation(
                    name="summary_prompt_experiment_generation",
                    action=invoke_model,
                    input={"case_id": case_id, "note": note},
                    metadata={
                        "operation": "summary_prompt_experiment",
                        "case_id": case_id,
                        "prompt_name": PROMPT_NAME,
                        "prompt_version": prompt.version,
                        "prompt_label": label,
                    },
                    as_type="generation",
                    model=mcp_server.MODEL,
                    prompt=prompt,
                    flush=False,
                )
                evaluation = evaluate_summary.evaluate(note, summary)
                variants[key] = {
                    "label": label,
                    "prompt_version": prompt.version,
                    "summary": summary,
                    "evaluation": evaluation,
                }
            except Exception as error:
                logger.error(
                    "Summary experiment failed for case %s, prompt %s (%s)",
                    case_id,
                    key,
                    type(error).__name__,
                )
                variants[key] = {
                    "label": label,
                    "prompt_version": prompt.version,
                    "error": f"{type(error).__name__}: generation or evaluation failed",
                }

        return {"case_id": case_id, "variants": variants}

    return task


def _experiment_evaluator(*, output: Any, **kwargs: Any) -> list[Evaluation]:
    """Expose the existing per-case criteria as Langfuse experiment scores."""
    if not isinstance(output, dict):
        return []

    evaluations: list[Evaluation] = []
    variants = output.get("variants", {})
    for variant_key in ("current", "previous"):
        variant = variants.get(variant_key, {})
        if variant.get("error"):
            evaluations.extend(
                Evaluation(
                    name=f"{variant_key}_{criterion_name}",
                    value="unavailable",
                    data_type="CATEGORICAL",
                    comment=variant["error"],
                )
                for criterion_name in CRITERIA
            )
            continue
        result = variant.get("evaluation", {})
        for criterion_name in CRITERIA:
            criterion = result.get(criterion_name)
            if not isinstance(criterion, dict):
                continue
            score_name = f"{variant_key}_{criterion_name}"
            if criterion_name == "criterion_1_length":
                evaluations.append(
                    Evaluation(
                        name=score_name,
                        value=bool(criterion["pass"]),
                        data_type="BOOLEAN",
                        comment=(
                            f'{criterion["sentence_count"]} sentences; maximum is '
                            f'{criterion["max_sentences"]}.'
                        ),
                    )
                )
                continue

            score = criterion.get("score")
            reasoning = str(criterion.get("reasoning", ""))
            if isinstance(score, int):
                evaluations.append(
                    Evaluation(
                        name=score_name,
                        value=score,
                        data_type="NUMERIC",
                        comment=reasoning,
                    )
                )
            else:
                evaluations.append(
                    Evaluation(
                        name=score_name,
                        value="unscored",
                        data_type="CATEGORICAL",
                        comment=reasoning or "The judge returned no valid score.",
                    )
                )
    return evaluations


def _format_criterion(criterion: dict[str, Any], name: str) -> str:
    if name == "criterion_1_length":
        status = "PASS" if criterion["pass"] else "FAIL"
        return f"{status} ({criterion['sentence_count']})"
    score = criterion.get("score")
    return f"{score}/5" if score is not None else "unscored"


def _format_delta(
    current: dict[str, Any] | None,
    previous: dict[str, Any] | None,
    name: str,
) -> str:
    if not isinstance(current, dict) or not isinstance(previous, dict):
        return "unavailable"
    if name == "criterion_1_length":
        current_pass = current.get("pass")
        previous_pass = previous.get("pass")
        if current_pass == previous_pass:
            return "tie"
        return "current better" if current_pass else "previous better"

    current_score = current.get("score")
    previous_score = previous.get("score")
    if not isinstance(current_score, int) or not isinstance(previous_score, int):
        return "unavailable"
    delta = current_score - previous_score
    if delta == 0:
        return "tie"
    return f"{delta:+d} ({'current' if delta > 0 else 'previous'} better)"


def _build_report(
    records: list[dict[str, Any]],
    *,
    experiment_url: str | None,
    dataset_name: str = DATASET_NAME,
) -> str:
    lines = [
        "# Note-summary prompt experiment",
        "",
        f"- Dataset: `{dataset_name}`",
        f"- Current prompt label: `{PRODUCTION_LABEL}`",
        f"- Previous prompt label: `{COMPARISON_LABEL}`",
        f"- Historical prompt source: Git commit `85d773d`",
        f"- Model: `{mcp_server.MODEL}`",
        f"- Experiment URL: {experiment_url or 'Not returned by Langfuse'}",
        "",
        "> This is a per-case comparison. Judge scores are subjective; interpret "
        "them alongside their reasoning and the generated summaries.",
        "",
        "## Per-case results",
        "",
    ]
    for record in records:
        lines.extend(
            [
                f"### {record['case_id']}",
                "",
                f"Challenge: {record.get('challenge', 'Not recorded')}",
                "",
            ]
        )
        current = record.get("variants", {}).get("current", {})
        previous = record.get("variants", {}).get("previous", {})
        lines.extend(
            [
                "| Criterion | Current (`production`) | Previous (`comparison`) | Difference |",
                "|---|---:|---:|---|",
            ]
        )
        for criterion_name in CRITERIA:
            current_result = current.get("evaluation", {}).get(criterion_name)
            previous_result = previous.get("evaluation", {}).get(criterion_name)
            current_text = (
                _format_criterion(current_result, criterion_name)
                if isinstance(current_result, dict)
                else "generation/evaluation failed"
            )
            previous_text = (
                _format_criterion(previous_result, criterion_name)
                if isinstance(previous_result, dict)
                else "generation/evaluation failed"
            )
            delta_text = _format_delta(
                current_result,
                previous_result,
                criterion_name,
            )
            lines.append(
                f"| `{criterion_name}` | {current_text} | {previous_text} "
                f"| {delta_text} |"
            )
        lines.extend(
            [
                "",
                f"**Current summary (v{current.get('prompt_version', '?')}):**",
                "",
                str(current.get("summary", current.get("error", "Unavailable"))),
                "",
                f"**Previous summary (v{previous.get('prompt_version', '?')}):**",
                "",
                str(previous.get("summary", previous.get("error", "Unavailable"))),
                "",
            ]
        )

    lines.extend(
        [
            "## Review and decision",
            "",
            "- Chosen prompt version: **Pending reviewer decision**",
            "- Reason: **Record the case-level improvements and regressions that "
            "support the choice.**",
            "- Existing workflow expectations: **Pending review.** The project "
            "defines the criteria but does not define a numeric passing threshold "
            "for the four 1–5 judge scores.",
            "- Production label: **The current prompt remains `production`; this "
            "experiment does not promote or deploy a prompt.**",
            "",
        ]
    )
    return "\n".join(lines)


def run_experiment(output_path: Path = REPORT_PATH) -> Path:
    """Prepare prompts and dataset, then run one paired experiment."""
    client = mcp_server.LANGFUSE_CLIENT
    if client is None:
        raise RuntimeError(
            "Langfuse is not configured. Configure the local project credentials "
            "before running the live experiment."
        )

    examples = load_examples()
    prompts = prepare_prompts(client)
    dataset_items = sync_dataset(client, examples)
    if hasattr(client, "flush"):
        client.flush()

    run_name = f"{EXPERIMENT_NAME}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    result = client.run_experiment(
        name=EXPERIMENT_NAME,
        run_name=run_name,
        description=(
            "Paired comparison of the current production and previous summary "
            "prompts on the same fixed synthetic note dataset."
        ),
        data=dataset_items,
        task=_make_task(prompts),
        evaluators=[_experiment_evaluator],
        max_concurrency=EXPERIMENT_MAX_CONCURRENCY,
        metadata={
            "dataset": DATASET_NAME,
            "model": mcp_server.MODEL,
            "current_prompt_version": str(prompts["current"].version),
            "previous_prompt_version": str(prompts["previous"].version),
        },
    )

    records: list[dict[str, Any]] = []
    challenges = {example["id"]: example["challenge"] for example in examples}
    for item_result in result.item_results:
        output = getattr(item_result, "output", None)
        if not isinstance(output, dict):
            continue
        output["challenge"] = challenges.get(output.get("case_id"), "Not recorded")
        records.append(output)
    records.sort(key=lambda record: record.get("case_id", ""))

    output_path.write_text(
        _build_report(records, experiment_url=result.experiment_url),
        encoding="utf-8",
    )
    if hasattr(client, "flush"):
        client.flush()
    print(f"Experiment: {result.experiment_url or run_name}")
    print(f"Per-case report: {output_path}")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare current and previous summary prompts on fixed notes."
    )
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help=(
            "Synchronize current/comparison prompt labels and the dataset "
            "without calling models."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPORT_PATH,
        help=f"Markdown report destination (default: {REPORT_PATH.name})",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    client = mcp_server.LANGFUSE_CLIENT
    if client is None:
        parser.error(
            "Langfuse is not configured. Configure the local project credentials first."
        )
    if args.prepare_only:
        prompts = prepare_prompts(client)
        examples = load_examples()
        sync_dataset(client, examples)
        client.flush()
        print(
            f"Prepared {len(examples)} cases in Langfuse dataset {DATASET_NAME!r}; "
            f"current prompt v{prompts['current'].version} remains production and "
            f"previous prompt v{prompts['previous'].version} is comparison."
        )
        return

    run_experiment(args.output)


if __name__ == "__main__":
    main()
