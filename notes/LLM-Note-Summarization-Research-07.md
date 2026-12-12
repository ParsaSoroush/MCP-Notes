Research Findings: LLM-Based Note Summarization

Objective
Evaluate the quality and consistency of LLM-generated summaries for personal notes of varying length and structure.

Method
Ten sample notes were created spanning meeting minutes, technical specs, code snippets, checklists, essays, interviews, research abstracts, recipes, debug logs, and journal entries. Each note was summarized using the same system prompt instructing the model to produce under five sentences while preserving the original format and clarity.

Results
- Short notes (under 100 words): summaries were accurate but occasionally redundant.
- Long notes (500+ words): summaries captured main points well but dropped minor details.
- Structured notes (checklists, code): summaries preserved structure better than free-form prose.
- All summaries stayed within the five-sentence constraint.

Conclusion
LLM-based summarization is effective for note-taking workloads, particularly when notes have clear structure. Consistency is high across content types, though very short notes may not benefit much from summarization.

## Summary Reference
Research evaluation of LLM-based note summarization across ten note types, finding that structured notes summarize best, long notes lose minor details, short notes gain little, and all outputs consistently meet the five-sentence constraint.