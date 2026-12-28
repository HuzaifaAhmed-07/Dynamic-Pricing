# Start here

## What each file does
| File | Purpose |
|---|---|
| `CLAUDE.md` | Rules Claude Code loads automatically in every session. Keep it short |
| `docs/PLAN.md` | What to build, in what order, and the test for "finished" |
| `docs/DATA_SPEC.md` | How the simulated messy POS data must look |
| `.claude/skills/phase/SKILL.md` | Gives you the `/phase` command |
| `docs/PROGRESS.md` | Created in Phase 0. The project's memory between sessions |

`CLAUDE.md` is guidance, not a guarantee. That is why the most important rules also have tests.

## Before you build (10 minutes)
1. Message your instructor:

   > Sir/Madam, the local shop we approached could not share its sales records for privacy
   > reasons. We plan to build a simulated POS dataset for a gaming accessories shop, based on
   > real current prices and a public dataset of Pakistani orders, and state this clearly
   > in our report. The project scope otherwise stays the same. Is this acceptable?

2. Download "Pakistan's Largest E-Commerce Dataset" from Kaggle (free account):
   https://www.kaggle.com/datasets/zusmani/pakistans-largest-ecommerce-dataset
3. Install Git, `uv`, Docker Desktop and Claude Code.
4. Unzip this folder. `.claude` is hidden on some computers; make sure it came along.
   Put the Kaggle CSV in the `data/reference/` folder inside it.
5. Open a terminal **inside** `dynamic-pricing` and run `claude`.
6. Type `/context all` and check that `CLAUDE.md` is listed under Memory files.

## The loop, once per phase
1. Type `/phase 0` (then 1A, 1B, 2, and so on).
2. Read its short plan. Ask about anything unclear, then type `go`.
3. When it finishes, look at the result yourself: open the file, chart or page.
4. Ask: `Explain this phase as if I am in the viva, then ask me 3 questions.`
5. Push to GitHub, type `/clear`, and start the next phase.

**Every day:** run `uv run python -m pricing.cli scrape` once. Past prices cannot be collected later.

`/clear` is safe because the plan, progress and code are saved in files.

## Staying inside your Pro plan limit
- Claude chat and Claude Code share the same allowance, so avoid long side chats while building.
- One phase per session, then `/clear`.
- The scraper is a normal script and uses none of your allowance when it runs. Do not ask Claude
  to read store pages itself.
- If you hit the limit, use the wait for things that need no Claude: check outputs, practise the
  viva questions, write the report introduction.

## When something goes wrong
| Situation | Do this |
|---|---|
| It is going in the wrong direction | Press `Esc` and correct it |
| You want to undo | `/rewind`, or go back to the last phase's commit |
| It failed twice on the same thing | `/clear`, then one new prompt with the exact error and what was tried |
| It says "done" with no proof | `Run the gate for this phase and show me the output` |
| Results look too good | `Check for leakage and for any use of data/truth outside evaluation` |
| It makes the same mistake again | Add one line to `CLAUDE.md` |
| A store blocks the scraper | Do not get around it. Switch to the next store in `docs/PLAN.md` |
| You want a new feature | Write it in `docs/PROGRESS.md` under "Later" and continue |

## Four moments that need your own eyes
- **Phase 1A:** check 20 matched products. Is it really the same model in both stores?
- **Phase 1B:** open two POS files in Excel. Do they look like a local shop's export?
- **Phase 4:** compare elasticities with common sense. All must be negative.
- **Phase 5:** read ten price recommendations. Would a shopkeeper accept them?
