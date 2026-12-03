# Planner traces (#105)

Every Plan generation or change writes **one** record to `plan_traces` (kept 30 days) and one `plan trace` log line. Each Plan version has a `trace_id`, and the `plan.done` event carries it, so an admin can open the trace for the Plan they're looking at.

## What a trace holds

| Field | What it is |
|---|---|
| `trace_id`, `chat_id`, `city`, `kind` | `kind` is `plan` or `change` (with `change.kind`) |
| `brief` | Planning fields only: city, date, mode, area, interests, budget, party size, times, transport, pace. No user id, name or email. |
| `slots` | The Skeleton: kind, Interest, start, end, required |
| `catalogue_rows_considered`, `candidates_per_slot` | How much the catalogue offered |
| `chosen_ids`, `score_parts_of_chosen` | Catalogue place ids and their score parts (#94) |
| `validator_issues`, `repairs` | What was still wrong after repair; swaps and dropped Slots (#99) |
| `latency_ms` | `intake`, `retrieve`, `compose`, `validate` (which includes `live_check`), `total` |
| `llm` | Per step: provider, model, tokens in and out, latency, fallbacks tried |
| `google_calls` | `details_enterprise` (live checks made), `refused_by_quota`, `over_plan_cap` |
| `stops`, `confirmed_stops`, `demo` | |
| `outcome` | `ok`, `no_places`, `cant_change`, `brief_invalid`, `error`, `cancelled` |

There are no money figures: everything runs on free tiers, so the trace counts quota (#121). The trace never holds API keys, and never holds live Google fields (ratings, hours): only place ids.

## Daily summary

Run on Neon (Postgres) for the last day, or change the interval:

```sql
-- Plans, latency and outcomes
SELECT count(*)                                                   AS generations,
       count(*) FILTER (WHERE outcome = 'ok')                     AS ok,
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY total_ms)     AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY total_ms)     AS p95_ms,
       avg((data->>'confirmed_stops')::float / nullif((data->>'stops')::float, 0)) AS confirmed_share
FROM plan_traces
WHERE created_at > now() - interval '1 day';

-- Share of the month's free Place Details allowance used (950 a month, OTB_QUOTA_LIMITS)
SELECT sum((data->'google_calls'->>'details_enterprise')::int)              AS live_checks_this_month,
       round(100.0 * sum((data->'google_calls'->>'details_enterprise')::int) / 950, 1) AS pct_of_free_allowance,
       sum((data->'google_calls'->>'refused_by_quota')::int)                AS refused_by_quota
FROM plan_traces
WHERE created_at >= date_trunc('month', now());

-- LLM fallback rate: compose steps that didn't come from the first provider
SELECT count(*) FILTER (WHERE jsonb_array_length((data->'llm'->'compose'->'fallbacks')::jsonb) > 0)::float
       / nullif(count(*) FILTER (WHERE (data->'llm')::jsonb ? 'compose'), 0)        AS compose_fallback_rate,
       count(*) FILTER (WHERE data->'llm'->'compose'->>'provider' = 'rules') AS compose_by_rules
FROM plan_traces
WHERE created_at > now() - interval '1 day';

-- Top validator issues
SELECT issue->>'code' AS code, count(*)
FROM plan_traces, jsonb_array_elements((data->'validator_issues')::jsonb) AS issue
WHERE created_at > now() - interval '1 day'
GROUP BY 1 ORDER BY 2 DESC;
```

`quota_usage` stays the source of truth for quota. A trace's `google_calls.details_enterprise` matches what that generation added there (tested in `tests/test_trace.py`).
