# Maintainer checklist: demo and Cape Town beta

These steps need a person: accounts, keys, local knowledge or a decision.
Work through them in order. Each one says where to do it and how to check it
worked. Tick them off here, or in the linked issue.

Last updated: 16 Dec 2026.

## A. Before the demo (do these first)

### 1. Back up the database, then merge PR #219

Migration `0012` moves Saved places into the new `favourites` table and
**drops the old `hotspots` tables**. It has been tested on SQLite and
Postgres, but take a backup first.

1. In Neon (or Supabase), create a branch or a backup of the production
   database.
2. On GitHub, open PR #219 and mark it **Ready for review**.
3. Read the description, then merge it.
4. Render redeploys by itself. Its start command runs `python -m app.migrate`
   first, which applies migrations `0012`, `0013` and `0014`.
5. **Check:** open the Render logs and look for `Running upgrade 0013 -> 0014`.
   Then open the site and sign in. Your Favorites should still be there.

### 2. Make yourself an admin

Choose one of these two:

- **Render** (easiest): Dashboard → the API service → Environment → add
  `OTB_ADMIN_EMAILS` = `["you@yourdomain"]` (a JSON list). Save. Render
  restarts the service.
- **Command line:** in the Render service's Shell tab, run
  `python -m app.admin grant you@yourdomain admin`.

**Check:** go to `/admin` on the live site while signed in. You should see
the Dashboard. A normal account sees "Page not found".

### 3. Raise the guest limits for demo day

Guests get 1 Plan a day by default, and 3 guest sessions per IP address. One
demo laptop hits those limits quickly. On Render → Environment, set these for
the day:

| Variable | Default | Demo day |
|---|---|---|
| `OTB_GUEST_PLANS_PER_DAY` | 1 | 20 |
| `OTB_GUEST_PLANS_PER_IP_DAY` | 3 | 50 |
| `OTB_GUEST_SESSIONS_PER_IP_DAY` | 3 | 50 |

Put them back afterwards. You can also avoid the limits entirely by demoing
while signed in.

**Check:** in a private window, make two Plans in a row as a guest.

### 4. Warm the server before you present

Render's free plan sleeps after 15 idle minutes, and waking takes 30–60
seconds. About five minutes before the demo, open the site and make one Plan.

### 5. Rehearse the demo script

1. Open the site → Plan → Cape Town.
2. Type: *"Saturday day out in the City Bowl, R600 each, two of us, coffee
   and a museum, no car"*.
3. Show the Plan: the times, opening hours, the budget breakdown and the
   running total.
4. Ask for a change: *"swap the museum for something outdoors"*.
5. Save it, then show History and Favorites (save a place, add a note, press
   "Add to a plan").
6. Optional: show `/admin` (the dashboard and audit log).

## B. Data only a local can do (makes Plans better)

### 6. Cape Town prices (#95)

File: `app/data/costs/cape-town.yaml`. It has 17 rows with sources now.
Until there are more, some Stops say "Price not confirmed".

1. Add entry fees for the places the planner picks most: Kirstenbosch,
   Table Mountain Cableway, Two Oceans Aquarium, Zeitz MOCAA, the Castle,
   Cape Point, and wine tastings at 3–4 common farms.
2. Add price-level bands for each Slot kind (breakfast, coffee, lunch, dinner,
   drinks, nightlife) and each Google price level from 0 to 4, as R min–max
   per person.
3. Add e-hailing fares: base fare, per km, minimum fare and late-night factor.
   Take a few sample trips from the Uber or Bolt apps and write down the date.
4. Each row needs a `source_url` and a `checked_on` date from the last three
   months.
5. Commit it, or send it to me and I'll add it with tests.

### 7. Review the Cape Town Areas (#35)

File: `app/data/areas/cape-town.yaml`. All 14 Areas say `reviewed: false`.

For each Area, check `night_safe`, `walk_friendly` and the centre and radius.
Fix anything wrong, then set `reviewed: true`.

### 8. Local reviewers (#110)

Recruit 3–5 people who live in Cape Town, of mixed ages, areas and budgets.
Each rates 10 Plans: "Would you do this?" (yes / maybe / no), plus anything
wrong, closed or unsafe. The target is at least 80% "yes" before the beta.
Send me their notes and I'll turn them into fixes and test cases.

## C. So nothing can ever bill you (#44)

### 9. Google Cloud

1. Create three projects: `otb-live`, `otb-display` and `otb-matching`. In
   each, enable Places API (New), make one API key and restrict it to that
   API.
2. Set these per-method quotas (APIs & Services → Places API (New) → Quotas):
   - `otb-live`: Place Details 30/day.
   - `otb-display`: Place Details 160/day, Place Photos 30/day, Text Search
     30/day.
   - `otb-matching`: Text Search 1,000/day.
3. Billing → Budgets: add a USD 1 alert.
4. Recommended: a budget → Pub/Sub → Cloud Function that turns billing off
   when the budget is reached.
5. On Render, set `OTB_GOOGLE_LIVE_KEY` and `OTB_GOOGLE_DISPLAY_KEY`. Store
   the matching key only as a GitHub Actions secret.

### 10. LLM providers

- **Gemini:** make the key in Google AI Studio, on a project with **no
  billing account**. Set it as `OTB_GEMINI_API_KEY` on Render.
- **Groq:** free plan, no card on file. Set it as `OTB_GROQ_API_KEY`.
- **OpenAI:** if a key still exists, delete it and remove it from Render and
  GitHub.

**Check:** `/admin` → Providers shows `closed` (healthy) once a few Plans have
been made, and Free quota stays under the limits.

## D. Before inviting beta users (#117)

### 11. Hosting decision (#27)

Write the choice in `docs/architecture.md`. Render free costs USD 0 and wakes
in 30–60 seconds. Cloud Run wakes faster but needs a billing account and the
#44 kill switch. The web app already shows "Waking up the server…".

### 12. Domain (#75)

1. Register the domain and note its yearly cost.
2. Netlify → Domain management: add it, choose one canonical host (apex or
   `www`) and redirect the other.
3. Render → Custom domains: add `api.<domain>`.
4. Update `OTB_FRONTEND_ORIGINS` on Render and `VITE_API_BASE` on Netlify.
5. Tell me the hosts and I'll update the docs and the privacy pages.

### 13. Privacy policy and terms (#62)

Decide who the "responsible party" is under POPIA (you, or a company), and
give me a contact email for privacy requests. I'll draft both pages for you
to read and approve. They must cover:
- chats and feedback
- guest data, deleted after 30 days idle
- what is sent to Google, Gemini and Groq
- that free-tier LLM prompts may be used by those providers

### 14. Error alerts (#26)

1. Create a free Sentry project.
2. Set `OTB_SENTRY_DSN` on Render.
3. Set an alert rule that emails you.

**Check:** Render's logs show no Sentry warning at start-up; the first real error shows up in Sentry and you get an email.

### 15. Password reset (#60)

This needs an email provider, for example Resend, Postmark or Brevo; all have
free plans. Choose one and add its API key on Render; I'll build the rest.

### 16. Invite the beta

Invite 20–50 people, and put a weekly feedback triage on your calendar.
