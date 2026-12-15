# Contributing to On the Block

Thanks for helping out. This guide gets you from a fresh clone to an open pull request. You don't need any API keys: without them the app runs on built-in **Demo data** for every city in `app/data/cities.yaml` (Cape Town, Johannesburg, Durban, Pretoria, Stellenbosch, Miami, London, Tokyo).

Before you start, skim:

- [GLOSSARY.md](GLOSSARY.md): the words we use (Plan, Stop, Mode, Saved place…). Please use them in code, issues and PRs.
- [docs/architecture.md](docs/architecture.md): how the pieces fit together.
- [docs/roadmap.md](docs/roadmap.md): what's being built next.
- [docs/adr/](docs/adr/): decisions that are deliberate and shouldn't be "fixed".

## Run it locally

You need Python 3.13 (see `.python-version`; 3.11+ works), Node.js 22 (18+ works) and npm. Postgres is optional.

### API (FastAPI)

```bash
python -m venv .venv
source .venv/Scripts/activate        # Windows Git Bash; use .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
cp .env.template .env
```

Then edit `.env`:

1. **Use SQLite:** uncomment `OTB_DATABASE_URL=sqlite:///./ontheblock.db`. Otherwise the app tries to reach Postgres with the placeholder `OTB_POSTGRES_*` values.
2. **Set a secret:** replace `OTB_SECRET_KEY` with the output of `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
3. **Leave the API key placeholders as they are** to run on Demo data.

Create the database tables, then start the API:

```bash
python -m app.migrate                # applies the migrations in migrations/; also adopts a database built before them
uvicorn app.main:app --reload
```

The API runs on http://localhost:8000, with interactive docs at http://localhost:8000/docs.

### Web app (Vite + React)

```bash
cd web
npm install
cp .env.example .env    # VITE_API_BASE points at the local API by default
npm run dev
```

The site runs on http://localhost:5273.

### Using real data (optional)

Only needed if you're working on the live Google Places or LLM paths. Use **your own** keys; the project never shares its keys.

- `OTB_GOOGLE_PLACES_API_KEY`: a Google Maps Platform key with **Places API (New)** enabled.
- `OTB_GEMINI_API_KEY`: a Gemini API key from Google AI Studio, on a project **without billing**, so it stays on the free tier.
- `OTB_GROQ_API_KEY`: a Groq key on the free plan.

Without the Gemini and Groq keys the chat planner uses its rules client, which needs no model (`app/services/llm.py`). Free-tier providers may read prompts, so never put real personal details in test chats. Before adding a Google key, set a daily quota on the Places API and a budget alert in Google Cloud.

## Free-tier limits

v2 runs on free tiers only. The code stops first (the quota guard, `app/services/quota.py`); these provider-side limits are the backstop so nothing can bill. Places API quotas are **per method, not per SKU**, so the Google calls are split across three Cloud projects on one billing account, each with one key restricted to Places API (New).

| Provider | Project / key | Limit set at the provider | Why |
| --- | --- | --- | --- |
| Google Places | `otb-live` · `OTB_GOOGLE_LIVE_KEY` | Place Details **30/day**, nothing else | Live check of final Stops (#93): about 930 Enterprise calls a month, under the 1,000 free |
| Google Places | `otb-display` · `OTB_GOOGLE_DISPLAY_KEY` | Place Details **160/day**, Place Photos **30/day** | Display details (#29) and photos. Discover searches our own catalogue (#128), so this key makes no Text Search call |
| Google Places | `otb-matching` · GitHub Actions secret only | Text Search **1,000/day** | The IDs-only matching job (#120), field mask `places.id` |
| Google Cloud billing | the billing account | Budget alert at **USD 1**; budget → Pub/Sub → function that disables billing | Places stops ("not confirmed") instead of charging |
| Gemini | AI Studio key on a project with **no billing account** | Free tier only | Intake and compose (#90) |
| Groq | Free plan, **no card** | Free plan only | Second LLM provider (#90) |

Without the split keys (local dev), the API uses `OTB_GOOGLE_PLACES_API_KEY` for everything.

> TODO(cameron): confirm once set. Each row is the target; tick it off in #44 once the console matches.

### Who can call what

Every route that can reach Google or an LLM needs a token; `tests/test_user_limits.py` checks this for each route.

| Access | Dependency | Routes |
| --- | --- | --- |
| Public | none | `/health`, `/cities`, `/cities/{slug}/areas`, `/auth/register`, `/auth/login`, `/auth/guest` |
| Guest or Account | `get_actor` | `/auth/me`, `/places`, `/places/{id}/photo`, `/city-requests` (5 a day), the chat (#100) |
| Account only | `require_account` | Trips (`/itineraries`), Favorites (`/me/favourites`, and the deprecated `/hotspots` alias), `DELETE /auth/me` (deletes the account and everything that is theirs, #61; asks for the password, 5 a minute); a Guest gets 401 `account_required` |
| Moderators and admins | `require_role("moderator")` / `require_role("admin")` | Every route under `/admin/*`. Moderators read `/admin/status` (today's Plans, quota use, breaker states) and `/admin/city-requests`; admins also manage roles (`/admin/users`) and read `/admin/audit`. Roles are `users.role`; grant one with `python -m app.admin grant <email> <role>`. An email in `OTB_ADMIN_EMAILS` (JSON list) is an admin too, so the first admin can sign in. Users and guests get 403. Every admin write calls `app.services.audit.record` in the same transaction |

Capacity (#115): at most `OTB_DAILY_PLAN_CAP` (200) new Plans a UTC day for everyone together; past it a new Plan gets "We're at capacity today" (`at_capacity`, not retryable) and saved Plans still read. Google and each LLM provider have a circuit breaker: `OTB_BREAKER_FAILURES` (5) failures within `OTB_BREAKER_WINDOW_SECONDS` (60) open it for `OTB_BREAKER_COOLDOWN_SECONDS` (60), then one trial call decides. While Google's is open, Stops are unconfirmed; while an LLM's is open, the chain moves to the next provider. Never Demo data.

Chat limits (#116), per user (a Guest counts as one): a typed message is at most 500 characters, a chat takes `OTB_MESSAGES_PER_CHAT` (30) messages, and a user sends `OTB_MESSAGES_PER_USER_PER_DAY` (40) a UTC day over all their chats. Past a limit the message is a 429 `{code, message, retryable: false}` that says when to try again. After `OTB_OFF_TOPIC_STRIKES` (2) off-topic messages in a row, the rules alone read the next ones (no LLM) until one moves the chat on.

Guests (#125): `POST /auth/guest` gives a 30-day token. Limits: `OTB_GUEST_SESSIONS_PER_IP_DAY` (3) new sessions per IP, `OTB_GUEST_PLANS_PER_DAY` (1) Plans per Guest, `OTB_GUEST_PLANS_PER_IP_DAY` (3) and `OTB_GUEST_PLANS_DAY_CAP` (30) for all Guests, and Google calls in the `guests` quota pool. IPs are counted under a keyed hash, never stored. Guests idle for `OTB_GUEST_IDLE_DAYS` (30) are deleted when new Guests arrive. Set `OTB_TURNSTILE_SECRET` to require a Cloudflare Turnstile check.

## Tests and checks

CI runs all of these on every pull request, and a PR can't merge until they pass.

```bash
pytest                      # API tests on in-memory SQLite, with Google and the LLMs mocked
cd web && npm run lint && npm test && npm run build   # npm test: Vitest, for web/src/lib
```

To run the API tests against Postgres too, point `OTB_TEST_DATABASE_URL` at a test database, e.g. `postgresql://user:pass@localhost:5432/otb_test`. A Postgres URL without a driver (`postgres://` or `postgresql://`) always uses psycopg2, the driver in `requirements.txt`.

Tests should exercise behaviour through the API (see `tests/test_itineraries.py` and `tests/test_places.py`), never call real external services, and pass without any API keys.

## Changing the API's shape

The web app's types come from the API's OpenAPI schema. After changing a schema in `app/schemas/` or a route's `response_model`, regenerate them with the virtualenv active:

```bash
cd web && npm run gen:api   # writes web/openapi.json and web/src/lib/api-types.ts
```

Commit both files. CI regenerates them and fails if they differ, then type-checks `web/src/lib/api.js` against them (`npm run check:api`).

## Adding a migration

The schema belongs to the migrations in `migrations/versions/`; the app never creates or alters tables itself. To change it:

1. **Change the model** in `app/models/`.
2. **Autogenerate a migration** against a database that's at the latest migration (run `python -m app.migrate` first). Revision IDs are numbered, so pass the next one:

   ```bash
   alembic revision --autogenerate --rev-id 0002 -m "add plan mode"
   ```

3. **Review the file.** Autogenerate is a draft: check it does only what you meant, that `downgrade()` undoes `upgrade()`, and that a new column on a table with rows is nullable or has a `server_default`. It can't see renames (they come out as a drop and an add) or changes to data, so write those by hand. The previous version keeps serving while a deploy migrates, so the old code must still work on the new schema: add before you remove, and drop a column only in a later release once nothing reads it.
4. **Run the tests** with `pytest`. `tests/test_migrations.py` checks the migrations build exactly the models' schema and can be downgraded and reapplied. If you can, run them against Postgres too (see above), since that's what production runs.

Render runs `python -m app.migrate` every time it starts the API (each deploy, restart and cold start), so a merged migration is applied automatically.

## Workflow

1. Find or open an issue. Good starting points are labelled `good first issue` or `help wanted`. Comment so others know you're on it.
2. Branch off `main`, e.g. `feat/night-out-mode` or `fix/login-redirect`. `main` is protected, so all changes go through pull requests.
3. Commit using [Conventional Commits](https://www.conventionalcommits.org/), as the history already does: `feat: …`, `fix(web): …`, `docs: …`, `chore(deps): …`.
4. Open a PR and fill in the template. Netlify builds a preview site for it.
5. Once CI passes and it's reviewed, it's merged. Render deploys the API and Netlify deploys the site from `main` automatically.

## Project rules

- **Use the glossary.** If you need a word that isn't in [GLOSSARY.md](GLOSSARY.md), raise it in your PR rather than inventing a synonym.
- **Never commit keys or `.env` files.** `.env` is git-ignored; keep it that way.
- **Store only Google place IDs.** Don't persist Google's names, ratings, addresses, photos or coordinates; fetch them when shown ([ADR 0002](docs/adr/0002-store-only-google-place-ids.md)).
- **Credit Google.** Wherever Google Places data or photos appear, show the "Google Maps" attribution and the photo author's credit.
- **No silent Demo data.** Demo data is only for running without keys and is always labelled. If a live call fails, show an error ([ADR 0003](docs/adr/0003-no-silent-demo-fallback.md)).
- **Mind the cost.** Endpoints that call Google or an LLM need a strict rate limit (`@limiter.limit(...)`) and should never run for visitors who aren't signed in.

## License

By contributing you agree that your contributions are licensed under the [MIT License](LICENSE).
