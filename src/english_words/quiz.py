"""Quiz question generation and terminal quiz runner."""

from __future__ import annotations

import random
import re
from typing import Callable, Sequence

from .models import QuizQuestion, VocabEntry


def generate_quiz_questions(
    entries: Sequence[VocabEntry],
    count: int = 10,
    mode: str = "mc",
    direction: str = "en-vi",
    seed: int | None = None,
) -> list[QuizQuestion]:
    """Generate quiz questions without side effects (unit-testable)."""
    valid = [e for e in entries if e.word.strip() and e.meaning.strip()]
    if not valid:
        return []

    rng = random.Random(seed)
    sample_size = min(max(1, count), len(valid))
    selected = rng.sample(valid, sample_size)

    def _prompt_and_answer(entry: VocabEntry) -> tuple[str, str, str]:
        if direction == "vi-en":
            return entry.meaning, entry.phonetics, entry.word
        hint = " | ".join(p for p in (entry.phonetics, entry.extra) if p)
        return entry.word, hint, entry.meaning

    all_answers = list(
        dict.fromkeys(_prompt_and_answer(e)[2] for e in valid if _prompt_and_answer(e)[2])
    )
    questions: list[QuizQuestion] = []

    for entry in selected:
        prompt, hint, answer = _prompt_and_answer(entry)
        choices: list[str] = []
        if mode == "mc":
            distractor_pool = [a for a in all_answers if a != answer]
            k = min(3, len(distractor_pool))
            choices = [answer, *rng.sample(distractor_pool, k)]
            rng.shuffle(choices)
        questions.append(
            QuizQuestion(
                entry=entry,
                prompt=prompt,
                hint=hint,
                answer=answer,
                choices=choices,
            )
        )
    return questions


def run_quiz(
    entries: Sequence[VocabEntry],
    count: int = 10,
    mode: str = "mc",
    direction: str = "en-vi",
    seed: int | None = None,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> tuple[int, int]:
    """Run an interactive vocabulary quiz in the terminal."""
    questions = generate_quiz_questions(
        entries, count=count, mode=mode, direction=direction, seed=seed
    )
    if not questions:
        output_fn("No valid entries available for quiz.")
        return 0, 0

    score = 0
    missed: list[QuizQuestion] = []

    for idx, q in enumerate(questions, 1):
        output_fn(f"\n[{idx}/{len(questions)}] {q.prompt}" + (f" ({q.hint})" if q.hint else ""))
        if mode == "mc":
            for opt_idx, choice in enumerate(q.choices, 1):
                output_fn(f"  {opt_idx}. {choice}")
            raw = input_fn("Your choice (1-4): ").strip()
            correct = False
            if raw.isdigit():
                pos = int(raw) - 1
                if 0 <= pos < len(q.choices) and q.choices[pos] == q.answer:
                    correct = True
            if correct:
                score += 1
                output_fn("Correct!")
            else:
                missed.append(q)
                output_fn(f"Incorrect. Answer: {q.answer}")
        elif mode == "flashcard":
            input_fn("Press Enter to reveal answer...")
            output_fn(f"Answer: {q.answer}")
            resp = input_fn("Did you know it? [y/N]: ").strip().lower()
            if resp in ("y", "yes"):
                score += 1
            else:
                missed.append(q)
        elif mode == "typing":
            typed = input_fn("Type answer: ").strip().casefold()
            acceptable = {part.strip().casefold() for part in re.split(r"[;,]", q.answer) if part.strip()}
            acceptable.add(q.answer.strip().casefold())
            if typed in acceptable:
                score += 1
                output_fn("Correct!")
            else:
                missed.append(q)
                output_fn(f"Incorrect. Answer: {q.answer}")
        else:
            raise ValueError(f"Unsupported quiz mode: {mode}")

    total = len(questions)
    pct = round(score / total * 100.0, 1)
    output_fn(f"\nScore: {score}/{total} ({pct}%)")
    if missed:
        output_fn("Missed words:")
        for q in missed:
            output_fn(f"  - {q.entry.word} {q.entry.phonetics}: {q.entry.meaning}")
    return score, total
