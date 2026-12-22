#!/usr/bin/env python3
"""Evaluate a note summary against the 4 quality criteria.

Usage:
    python evaluate_summary.py <note_file> [<summary_file>]

If summary_file is omitted, a summary is generated via OpenRouter and then
evaluated.

Criteria:
  1. Under 7 sentences        -> programmatic check (PASS/FAIL)
  2. Key-point retention      -> LLM-as-Judge, scored 1-5
  3. Simple explanation       -> LLM-as-Judge, scored 1-5
  4. Remove Summary Reference -> LLM-as-Judge, scored 1-5
"""

import json
import re
import sys
from pathlib import Path

from langchain_core.prompts import ChatPromptTemplate
from langchain_openrouter import ChatOpenRouter

OPENROUTER_API_KEY = "sk-or-v1-YOUR_OPENROUTER_API_KEY_HERE"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "nvidia/nemotron-3.5-lightning:free"


def count_sentences(text: str) -> int:
    """Count sentences by terminal punctuation (. ! ?)."""
    parts = re.split(r"[.!?]+(?:\s+|$)", text)
    parts = [p.strip() for p in parts if p.strip()]
    return len(parts)


def criterion_1_length(summary: str) -> dict:
    """Criterion 1: summary must be under 7 sentences (programmatic)."""
    n = count_sentences(summary)
    return {
        "criterion": "under_7_sentences",
        "pass": n <= 7,
        "sentence_count": n,
        "max_sentences": 7,
    }


def llm_judge(original: str, summary: str, criterion: str, rubric: str) -> dict:
    """Criteria 2, 3 & 4: LLM-as-Judge, scored 1-5 with reasoning."""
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
        return json.loads(content)
    except json.JSONDecodeError:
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


def evaluate(original: str, summary: str) -> dict:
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
    }


def generate_summary(content: str) -> str:
    """Generate a summary via OpenRouter using the 3 criteria in the prompt."""
    system = (
        "You are a note summarization assistant. Summarize the given note into a shorter version "
        "following these rules:\n"
        "1. The summary must be under 7 sentences.\n"
        "2. Keep all key points of the original note (main ideas, decisions, dates, owners, action items, key entities).\n"
        "3. Explain the note in simple, clear language — a straightforward explanation in under 7 sentences that anyone can understand.\n"
        "4. Make sure to remove the Summary Reference from the Summarized text.\n"
    )
    prompt = ChatPromptTemplate.from_messages(
        [("system", system), ("human", "{content}")]
    )
    chain = prompt | ChatOpenRouter(
        model=MODEL,
        api_key=OPENROUTER_API_KEY,
        base_url=OPENROUTER_URL.removesuffix("/chat/completions"),
        timeout=60_000,
        max_retries=0,
    )
    response = chain.invoke({"content": content})
    return response.content


def print_result(result: dict) -> None:
    c1 = result["criterion_1_length"]
    status = "PASS" if c1["pass"] else "FAIL"
    print("=== Summary Evaluation ===\n")
    print(
        f"Criterion 1 (Under 7 sentences): {status}  "
        f"[{c1['sentence_count']} sentences / max {c1['max_sentences']}]"
    )
    c2 = result["criterion_2_key_points"]
    print(
        f"Criterion 2 (Key points): {c2['score']}/5  — {c2.get('reasoning', '')}"
    )
    c3 = result["criterion_3_simplicity"]
    print(
        f"Criterion 3 (Simple explanation): {c3['score']}/5  — {c3.get('reasoning', '')}"
    )
    c4 = result["criterion_4_summary_reference"]
    print(
        f"Criterion 4 (Remove Summary Reference): {c4['score']}/5  — {c4.get('reasoning', '')}"
    )


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python evaluate_summary.py <note_file> [<summary_file>]")
        sys.exit(1)

    note_path = Path(sys.argv[1])
    original = note_path.read_text(encoding="utf-8")

    if len(sys.argv) >= 3:
        summary_path = Path(sys.argv[2])
        summary = summary_path.read_text(encoding="utf-8")
    else:
        print(f"Generating summary for {note_path} ...\n")
        summary = generate_summary(original)
        print(f"--- Generated Summary ---\n{summary}\n-------------------------\n")

    result = evaluate(original, summary)
    print_result(result)


if __name__ == "__main__":
    main()
