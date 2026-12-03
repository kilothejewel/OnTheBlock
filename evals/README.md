# Planner evals (#106)

Golden Briefs run through the real planner (skeleton → retrieve → score → compose → validate), and each resulting Plan gets hard checks.

```bash
python -m evals.run                    # replay: fixtures only, no network, about 2 s; what CI runs
python -m evals.run --update-baseline  # after a deliberate change that moves the pass rate
python -m evals.run --mode record      # real Google live checks + real LLMs; saves LLM responses only
```

- `briefs/<city>.yaml`: the Briefs and optional expectations (`must_have_interest`, `max_total_zar`, `free_only`, `forbid_area`, `must_include`, `min_stops`). The Briefs are written as if today were 2026-12-03, so their dates never go stale.
- `fixtures/<city>/catalogue.yaml`: a small catalogue with hand-written opening hours, ratings and per-person costs, plus e-hailing and parking rates. These are **stand-ins**: Google's terms don't let us store Places content (ADR 0002), so record mode never writes Google's answers to disk.
- `fixtures/llm/`: recorded compose responses, matched to the prompt. Without one, replay uses the rules client and the report says so.
- `baseline.json`: the committed pass rate and the passing Briefs. CI fails when a change makes the pass rate drop, and names the Briefs that newly fail. Only update it on purpose, in the same PR as the change that justifies it.
- `report.md`: written on every run and uploaded by CI as the `eval-report` artifact.

Every Plan is checked for:
- **Stops:** has Stops; every Stop is from the catalogue; no duplicates.
- **Repair:** no blocking validator issue left after repair.
- **Places:** nothing closed; Stops after dark are in night-safe Areas.
- **Budget:** within budget (Σ max of Stops and legs ≤ budget per person).
- **The Brief's own expectations.**

To add a city, add `fixtures/<city>/catalogue.yaml` and `briefs/<city>.yaml`. Johannesburg, Durban and Pretoria follow once their Areas and cost data are reviewed.
