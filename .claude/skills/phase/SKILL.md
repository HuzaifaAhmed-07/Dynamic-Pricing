---
name: phase
description: Run one phase of the project plan, from short plan to verified gate and commit.
disable-model-invocation: true
---

Run phase $ARGUMENTS of `docs/PLAN.md`.

1. Read that phase, `docs/PROGRESS.md`, and `docs/DATA_SPEC.md` if the phase touches data.
   The order is 0, 1A, 1B, 2, 3, 4, 5, 6, 7, 8, 9. Check that the previous phase's gate is recorded as passed. If not, say so and stop.
2. Reply with a short plan: files to create, main functions, tests, and any decision I need
   to make. Wait for me to say "go".
3. Build it, writing the tests alongside the code.
4. Run lint, the full test suite and the phase's gate. Show the actual output.
5. Use a subagent to review the diff against that phase and the rules in `CLAUDE.md`. Ask it
   for missing requirements and correctness problems only, and to skip style. Fix real issues.
6. Update `docs/PROGRESS.md`: what was built, measured numbers, known limits.
7. Commit with the message `phase $ARGUMENTS: <summary>`.
8. Finish with "What you should understand": 3 to 5 simple points an examiner could ask about.
