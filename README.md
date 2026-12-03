<p align="center"><img src="web/public/logo-mark.svg" width="72" alt="On the Block logo"></p>

<h1 align="center">On the Block</h1>

<p align="center">
  <a href="https://github.com/kilothejewel/OnTheBlock/actions/workflows/ci.yml"><img src="https://github.com/kilothejewel/OnTheBlock/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
</p>

<p align="center"><b>Plan a day or night out in South Africa, in rands.</b><br>
<a href="https://ontheblock.netlify.app">Try it live →</a></p>

<!-- Screenshot: add docs/screenshot.png and uncomment.
<p align="center"><img src="docs/screenshot.png" width="800" alt="On the Block planning a night out in Cape Town"></p>
-->

On the Block is a planner for a day or night out in South Africa. Tell it what you're after ("a hike, then sundowners and a jol, under R1,000") and it builds a Plan: a short run of real Stops near each other, on the city's clock, with costs in rands. Save the places you like as Favorites and find your past Plans in History.

Cape Town comes first, then Johannesburg, Durban, Pretoria and Stellenbosch ([ADR 0005](docs/adr/0005-south-africa-first.md)). Miami, London and Tokyo are available as beta. The chat planner is being built now; the [roadmap](docs/roadmap.md) shows where it stands, and today's site still uses the original form planner.

## Quickstart

No API keys needed: without them the app runs on built-in Demo data.

```bash
git clone https://github.com/kilothejewel/OnTheBlock.git && cd OnTheBlock
pip install -r requirements.txt && cp .env.template .env   # then set OTB_DATABASE_URL to SQLite, see CONTRIBUTING.md
python -m app.migrate && uvicorn app.main:app --reload
cd web && npm install && cp .env.example .env && npm run dev   # in a second terminal
```

Open http://localhost:5273. Full setup, including real data and tests, is in [CONTRIBUTING.md](CONTRIBUTING.md).

## Stack

| Layer | Tools |
| --- | --- |
| API | **FastAPI**, Pydantic 2, SQLAlchemy 2.1, Alembic, httpx, slowapi, Sentry |
| Chat | Server-Sent Events from FastAPI; the web reads the stream with `fetch` |
| Data | **Postgres on Neon** (SQLite locally); pgvector and full-text search for the guide library |
| LLMs | Free tiers only: Gemini, then Groq, then a rules fallback, behind one client and a quota guard |
| Places | Open data (Overture Maps, Foursquare OS Places) built by a GitHub Action; Google Places API (New) only for IDs and a live check of the final Stops ([ADR 0007](docs/adr/0007-data-sources-and-licences.md)) |
| Guides and weather | Wikivoyage, Wikipedia, Open-Meteo |
| Photos | Cloudinary (planned, for profiles and Discover) |
| Web | **Vite + React 19**, React Router, lucide-react, types generated from the API's OpenAPI schema |
| Tests and CI | pytest, Vitest, GitHub Actions on every pull request |
| Hosting | Render (API), Netlify (web), Neon (data), all on free plans |
| Mobile (later) | Expo React Native on the same API |

The original form planner now uses the same free LLM chain until it's retired (#118).

## Where it's going

1. **Quick fixes:** empty search and Plan fields, one city chip in the top bar, Trips → History and Saved → Favorites.
2. **The chat planner (the demo):** guided questions with tap-to-answer chips, a Plan of real, open places in budget, a review step ("Happy with this plan?"), changes by chat, and answers to questions about the places, with an honest fallback when it can't answer.
3. **History and Favorites** on the new chat and catalogue data.
4. **Admin portal** at `/admin`: dashboard, places, trending, cities, moderation.
5. **Profile and experiences:** share photos and a 3-point rating (Loved it · It was okay · Not for me), private or public.
6. **Discover feed:** a photo grid of places per city, with questions and replies.
7. **Cape Town beta**, then the mobile app.

Details in the [roadmap](docs/roadmap.md).

## Docs

- [Contributing](CONTRIBUTING.md): setup, tests, workflow, project rules
- [Architecture](docs/architecture.md): how the pieces fit together
- [Roadmap](docs/roadmap.md): what's next
- [Glossary](GLOSSARY.md): the words we use
- [Decisions](docs/adr/): why some things are the way they are

## License

[MIT](LICENSE)
