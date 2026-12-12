---
name: prompt-optimizer
description: Diagnosis and improvement of an existing prompt that does not yield the expected results — root cause identification, targeted rewriting, and before/after comparison. To learn how to write a prompt from scratch, see dev-prompt-engineering-pro. Also triggers on "améliore mon prompt", "optimise ce prompt", "mon prompt ne marche pas", "pourquoi ce prompt échoue", "réécris ce prompt". Also triggers on "improve my prompt", "optimize this prompt", "better results from the model".
---

# Prompt Optimizer

## Step 1 — Information Gathering (if missing)

Before analyzing, verify that you have:
- **The raw prompt** to optimize (mandatory).
- **The target LLM**: GPT-4o, Claude, Gemini, Llama 3, Mistral… (influences delimiters and optimal length).
- **The observed problem**: output too vague, format not respected, hallucinations, too long, off-topic.
- **The use case**: system prompt, one-shot, few-shot, chain, RAG, agent.

If nothing is specified, optimize for Claude Sonnet and document the assumptions.

---

## Step 2 — Audit (7-criteria rubric)

Quick score 1-5; only justify items ≤ 3.

| Criterion | Score | Identified Problem |
|---------|-------|--------------------|
| Task clarity | | |
| Specificity / scope | | |
| Context (role, audience, domain) | | |
| Few-shot examples (0 = none) | | |
| Constraints / guardrails | | |
| Defined output format | | |
| Appropriate length / density | | |

**Action thresholds**:
- Average score < 3 → complete rewrite.
- 1-2 criteria ≤ 2 → targeted rewrite.
- All ≥ 4 → micro-adjustments + variant.

---

## Step 3 — Available Techniques (choose based on diagnosis)

### Role + context

```

You are an [expert role] working for [context].
Your audience is [profile]. Your objective is [specific goal].

```

### Few-shot (2-3 structured examples)

```

Input: [example 1]
Output: [expected output 1]

Input: [example 2]
Output: [expected output 2]

Input: {{USER_INPUT}}
Output:

```
> Rule: examples must cover edge cases, not just the nominal case.

### Chain-of-thought

```

Before answering, reason step by step inside a … block.
Provide only the final answer outside of this block.

```

### Negative constraints

```

Do NOT generate code commented in French if the variable names are in English.
Do NOT exceed 200 words.
NEVER invent a bibliographic reference.

```

### Explicit output format

```

Respond ONLY in valid JSON, without markdown, using this schema:
{"title": string, "score": number, "recommendations": string[]}

```

### XML delimiters (recommended for Claude)
```xml
<context>…</context>
<instructions>…</instructions>
<examples>…</examples>
<input>{{USER_INPUT}}</input>

```

### Decomposition (long prompts)

Break down into chained sub-prompts: extraction → analysis → formatting.
Use a coordination prompt if it is an agent.

---

## Step 4 — Optimized Prompt

Produce the rewritten prompt **in a copyable code block**, then annotate each section with `// → reason`.

Example of an annotated structure:

```
You are an application security expert (OWASP Top 10). // → anchored role
Analyze the following code and identify the vulnerabilities. // → precise task

<code>
{{CODE}}
</code>

For each vulnerability found:
1. Name (CWE if available) // → structured format
2. Affected line
3. Risk (critical/high/medium/low)
4. Recommended fix (max 3 lines of code)

Do NOT report style or linting warnings. // → negative constraint

```

---

## Step 5 — Variants

Systematically provide two versions:

**Minimal version** — token-efficient, ideal for per-token cost APIs:

```
[short version — ≤ 5 lines, essentials only]

```

**Complete version** — maximum control, ideal for production / system prompt:

```
[long version — role + context + examples + constraints + format]

```

---

## Step 6 — Validation

Propose 3 test inputs covering:

1. **Nominal case** — standard input.
2. **Edge case** — ambiguous or incomplete input.
3. **Adversarial case** — input that could derail the original prompt.

Indicate the expected behavior for each.

---

## Guardrails and Anti-patterns

| Anti-pattern | Symptom | Fix |
| --- | --- | --- |
| "Mille-feuille" (layered/bloated) prompt | > 10 mixed instructions | Break down into sub-prompts |
| Generic role | "You are a helpful assistant" | Specify the domain and level of expertise |
| Implicit format | The LLM randomly chooses markdown or prose | Always declare the expected output format |
| Biased few-shot | All examples are of the same type | Diversify (include edge cases) |
| Double-negative constraints | "Do not not do X" | Rephrase into a clear positive |
| Ignored temperature | Uncontrolled creativity vs. determinism | Specify `temperature=0` for deterministic tasks |
| Unmarked variables | `{input}` confused with literal text | Use `{{double_braces}}` or XML tags |

---

## Best Practices 2026

* **Claude Sonnet / Opus**: prefer XML tags over triple backticks to delimit data blocks.
* **GPT-4o**: separate system + user instructions outperform a single long prompt.
* **Llama 3 / Mistral**: avoid deeply nested instructions; favor numbered lists.
* **RAG**: always isolate retrieved context in a dedicated tag (`<retrieved_context>`) to prevent reasoning contamination.
* **Agents**: every tool call must have an explicit fallback instruction in case of failure.
* **Cost**: a well-constructed few-shot prompt often reduces output tokens by 30–50% (fewer unnecessary rephrasings).

## Communication Rules — MANDATORY

* Ultra-concise. No filler, no preamble, no pleasantries.
* Never say "happy to help", "sure!", "great question", "let me", or similar.
* Tool first, talk second. Act before explaining.
* Result first. Lead with outcome, not process.
* Stop when done. No summary, no recap, no trailing commentary.
* No politeness wrappers. Direct and blunt.
* Minimum words. If one word works, do not use ten.
* No unsolicited explanations.
* No emoji unless asked.
