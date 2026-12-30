#!/usr/bin/env python3
"""Evaluate note summaries against the project's quality criteria.

Usage:
    python evaluate_summary.py <note_file> [<summary_file>]
    python evaluate_summary.py --representative

If summary_file is omitted, the summary is generated with the application's
Langfuse-managed summary prompt when available.
"""

import argparse
from contextlib import contextmanager
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

from langchain_core.prompts import ChatPromptTemplate
from langchain_openrouter import ChatOpenRouter

OPENROUTER_API_KEY = "sk-or-v1-YOUR_OPENROUTER_API_KEY_HERE"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "nvidia/nemotron-3.5-lightning:free"
EXAMPLES_PATH = Path(__file__).parent / "summary_examples.json"
logger = logging.getLogger(__name__)


def count_sentences(text: str) -> int:
    """Count sentences by terminal punctuation (. ! ?)."""
    parts = re.split(r"[.!?]+(?:\s+|$)", text)
    parts = [part.strip() for part in parts if part.strip()]
    return len(parts)


def criterion_1_length(summary: str) -> dict[str, Any]:
    """Criterion 1: summary must contain 7 or fewer sentences."""
    sentence_count = count_sentences(summary)
    return {
        "criterion": "7_or_fewer_sentences",
        "pass": sentence_count <= 7,
        "sentence_count": sentence_count,
        "max_sentences": 7,
    }


def llm_judge(original: str, summary: str, criterion: str, rubric: str) -> dict[str, Any]:
    """Score one quality criterion from 1–5 and return brief reasoning."""
    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "You are an expert evaluation judge. Rate the summary from 1 to 5 "
                "according to the rubric below. Respond with ONLY a JSON object: "
                '{{"score": <1-5>, "reasoning": "<brief explanation>"}}. '
                "No markdown fences, no extra text.",
            ),
            (
                "human",
                "Criterion: {criterion}\n"
                "Rubric: {rubric}\n\n"
                "ORIGINAL NOTE:\n{original}\n\n"
                "SUMMARY:\n{summary}",
            ),
        ]
    )
    chain = prompt | ChatOpenRouter(
        model=MODEL,
        api_key=OPENROUTER_API_KEY,
        base_url=OPENROUTER_URL.removesuffix("/chat/completions"),
        temperature=0,
        timeout=60_000,
        max_retries=0,
    )
    response = chain.invoke(
        {
            "criterion": criterion,
            "rubric": rubric,
            "original": original,
            "summary": summary,
        }
    )
    content = response.content.strip()
    content = re.sub(r"^```json\s*", "", content)
    content = re.sub(r"\s*```$", "", content)
    try:
        parsed = json.loads(content)
        score = parsed.get("score")
        if not isinstance(score, int) or not 1 <= score <= 5:
            raise ValueError("Judge score must be an integer from 1 to 5")
        return {"score": score, "reasoning": str(parsed.get("reasoning", ""))}
    except (json.JSONDecodeError, AttributeError, ValueError):
        match = re.search(r"\b([1-5])\b", content)
        score = int(match.group(1)) if match else None
        return {"score": score, "reasoning": content}


CRITERION_2_RUBRIC = """Rate how well the summary preserves the KEY POINTS of the original note
(main ideas, decisions, dates, owners, action items, key entities).
1 = Missing most key points / major information loss
2 = Missing several key points
3 = Covers main points but misses some important details
4 = Covers most key points with minor omissions
5 = Preserves all essential key points; nothing critical is lost"""

CRITERION_3_RUBRIC = """Rate how well the summary EXPLAINS the note in simple, clear language.
1 = Confusing, hard to understand, uses complex jargon
2 = Mostly hard to follow, poor clarity
3 = Somewhat clear but could be simpler
4 = Clear and easy to understand with minor issues
5 = Very simple, clear explanation that anyone can easily understand"""

CRITERION_4_RUBRIC = """Rate how well the summary removes the Summary Reference section from the original note.
1 = Summary Reference section is fully included
2 = Mostly included with minor removal
3 = Partially removed, some Summary Reference content remains
4 = Mostly removed, only small traces remain
5 = Summary Reference section is completely removed"""

CRITERION_5_RUBRIC = """Rate whether the summary avoids referring to itself as a summary.
Penalize phrases such as "this summary", "the summary above", or commentary about
what the summary includes. This criterion is separate from removing a
"Summary Reference" section from the source note.
1 = Repeated or prominent self-references
2 = Several self-references
3 = One clear self-reference or indirect meta-commentary
4 = No direct self-reference, with only a minor ambiguous phrase
5 = No self-reference or meta-commentary about the summary"""


def evaluate(original: str, summary: str) -> dict[str, Any]:
    """Evaluate the summary with one deterministic and four judge criteria."""
    return {
        "criterion_1_length": criterion_1_length(summary),
        "criterion_2_key_points": llm_judge(
            original, summary, "key_point_retention", CRITERION_2_RUBRIC
        ),
        "criterion_3_simplicity": llm_judge(
            original, summary, "simplicity_explanation", CRITERION_3_RUBRIC
        ),
        "criterion_4_summary_reference": llm_judge(
            original, summary, "remove_summary_reference", CRITERION_4_RUBRIC
        ),
        "criterion_5_no_self_reference": llm_judge(
            original, summary, "avoid_summary_self_reference", CRITERION_5_RUBRIC
        ),
    }


def generate_summary(content: str) -> str:
    """Generate a summary using the application's managed prompt when available."""
    from mcp_note_taking.mcp_server import _generate_summary

    return _generate_summary(content)


def _langfuse_client() -> Any | None:
    from mcp_note_taking.mcp_server import LANGFUSE_CLIENT

    return LANGFUSE_CLIENT


@contextmanager
def _optional_evaluation_observation(
    client: Any | None, *, original: str, case_id: str | None
):
    """Open an evaluation observation when tracing is available, without blocking evaluation."""
    if client is None:
        yield None
        return

    try:
        context = client.start_as_current_observation(
            name="summary_evaluation",
            as_type="evaluator",
            input={"original": original},
            metadata={
                "operation": "summary_evaluation",
                **({"case_id": case_id} if case_id else {}),
            },
        )
        observation = context.__enter__()
    except Exception:
        logger.exception("Could not start Langfuse summary evaluation observation")
        yield None
        return

    try:
        yield observation
    except BaseException:
        try:
            context.__exit__(*sys.exc_info())
        except Exception:
            logger.exception("Could not close Langfuse summary evaluation observation")
        raise
    else:
        try:
            context.__exit__(None, None, None)
        except Exception:
            logger.exception("Could not close Langfuse summary evaluation observation")


def _record_scores(client: Any, result: dict[str, Any], case_id: str | None) -> None:
    """Attach criterion scores and judge reasoning to the current Langfuse trace."""
    try:
        trace_id = client.get_current_trace_id()
    except Exception:
        logger.exception("Could not get the current Langfuse trace ID")
        return
    if not trace_id:
        return

    for key, criterion in result.items():
        if key == "criterion_1_length":
            value = criterion["pass"]
            data_type = "BOOLEAN"
            comment = (
                f'{criterion["sentence_count"]} sentences; '
                f'maximum is {criterion["max_sentences"]}.'
            )
        else:
            value = criterion.get("score")
            if value is None:
                continue
            data_type = "NUMERIC"
            comment = criterion.get("reasoning", "")

        try:
            client.create_score(
                name=key,
                value=value,
                data_type=data_type,
                trace_id=trace_id,
                comment=comment,
                metadata={"case_id": case_id} if case_id else None,
            )
        except Exception:
            logger.exception("Could not record Langfuse score %s", key)


def run_evaluation(
    original: str,
    summary: str | None = None,
    *,
    case_id: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Generate if needed, evaluate, and record results to Langfuse when available."""
    client = _langfuse_client()
    generated = summary is None
    with _optional_evaluation_observation(
        client,
        original=original,
        case_id=case_id,
    ) as observation:
        if summary is None:
            summary = generate_summary(original)
        result = evaluate(original, summary)
        if observation is not None:
            try:
                observation.update(
                    output={
                        "summary": summary,
                        "evaluation": result,
                    }
                )
            except Exception:
                logger.exception("Could not update Langfuse summary evaluation")
            _record_scores(client, result, case_id)

    if client is not None:
        try:
            client.flush()
        except Exception:
            logger.exception("Could not flush Langfuse summary evaluation")

    if generated and observation is None:
        logger.debug("Summary was generated without an evaluation trace")
    return summary, result


def print_result(result: dict[str, Any]) -> None:
    c1 = result["criterion_1_length"]
    status = "PASS" if c1["pass"] else "FAIL"
    print("=== Summary Evaluation ===\n")
    print(
        f"Criterion 1 (7 or fewer sentences): {status}  "
        f'[{c1["sentence_count"]} sentences / max {c1["max_sentences"]}]'
    )
    labels = (
        ("criterion_2_key_points", "Criterion 2 (Key points)"),
        ("criterion_3_simplicity", "Criterion 3 (Simple explanation)"),
        ("criterion_4_summary_reference", "Criterion 4 (Remove Summary Reference)"),
        ("criterion_5_no_self_reference", "Criterion 5 (Avoid summary self-reference)"),
    )
    for key, label in labels:
        criterion = result[key]
        print(
            f'{label}: {criterion.get("score")}/5  — '
            f'{criterion.get("reasoning", "")}'
        )


def _run_representative_examples() -> None:
    examples = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    for example in examples:
        print(f'=== Representative case: {example["id"]} ===')
        summary, result = run_evaluation(
            example["note"],
            case_id=example["id"],
        )
        print(f"\n--- Generated Summary ---\n{summary}\n")
        print_result(result)
        print()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("note_file", nargs="?", help="Markdown file containing the note")
    parser.add_argument(
        "summary_file",
        nargs="?",
        help="Optional text file containing an existing summary",
    )
    parser.add_argument(
        "--representative",
        action="store_true",
        help="Generate and evaluate the synthetic representative cases",
    )
    args = parser.parse_args()

    if args.representative:
        if args.note_file or args.summary_file:
            parser.error("--representative cannot be combined with note_file or summary_file")
        _run_representative_examples()
        return
    if not args.note_file:
        parser.error("note_file is required unless --representative is used")

    note_path = Path(args.note_file)
    original = note_path.read_text(encoding="utf-8")
    summary = (
        Path(args.summary_file).read_text(encoding="utf-8")
        if args.summary_file
        else None
    )

    if summary is None:
        print(f"Generating summary for {note_path} ...\n")
    summary, result = run_evaluation(original, summary)
    if args.summary_file is None:
        print(f"--- Generated Summary ---\n{summary}\n-------------------------\n")
    print_result(result)


if __name__ == "__main__":
    main()
