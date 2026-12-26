# Weekly feedback triage (#109)

People rate each Stop and the whole Plan with a thumbs up or down. A thumbs down can carry reasons (`closed`, `too_expensive`, `unsafe`, `not_my_vibe`, `too_far`, `other`) and a note of up to 200 characters. Rows are in `plan_feedback`, one per person per Stop per Plan version (`stop_index` 0 is the whole Plan).

**Unsafe** feedback is posted to `OTB_FEEDBACK_WEBHOOK_URL` (a Slack incoming webhook) within seconds of being given. Without that setting it is only logged as a warning, so set it before launch.

## Every Monday

Places with thumbs down in the last 7 days, worst first (Postgres):

```sql
select f.city,
       coalesce(p.name, f.slot_id) as place,
       count(*) filter (where f.rating = 'down') as down,
       count(*) filter (where f.rating = 'up') as up,
       count(*) filter (where f.reasons::jsonb ? 'closed') as closed,
       count(*) filter (where f.reasons::jsonb ? 'too_expensive') as too_expensive,
       count(*) filter (where f.reasons::jsonb ? 'unsafe') as unsafe,
       string_agg(f.note, ' | ') filter (where f.note is not null) as notes
from plan_feedback f
left join places p on p.id = f.catalogue_place_id
where f.updated_at > now() - interval '7 days' and f.stop_index > 0
group by f.city, coalesce(p.name, f.slot_id)
having count(*) filter (where f.rating = 'down') > 0
order by unsafe desc, down desc
limit 50;
```

Whole-Plan ratings for the week:

```sql
select city, rating, count(*) from plan_feedback
where stop_index = 0 and updated_at > now() - interval '7 days'
group by city, rating order by city, rating;
```

## What to do with it

- **Closed**: check the place. If it's gone, hide it (`places.hidden`). If its hours are wrong, check the Google match.
- **Too expensive**: compare with the cost model (`app/services/costs.py`) and the curated prices (#95).
- **Unsafe**: already alerted. Decide within a day whether to hide the place, add a safety note, or take it out of night-time Slots.
- **Not my vibe** or **too far** in bulk: look at scoring and leg limits, using the `trace_id` on the row to open the planner trace.
