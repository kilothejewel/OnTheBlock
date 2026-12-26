from typing import Dict, List, Literal, Optional

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_DEV_ORIGIN_REGEX = r"^http://(localhost|127\.0\.0\.1|\[::1\]):\d+$"


def with_postgres_driver(url: str) -> str:
    """
    Name psycopg2 in a Postgres URL that doesn't name a driver.

    Hosting providers hand out "postgres://" URLs, which SQLAlchemy 2 rejects.
    A bare "postgresql://" means whichever driver SQLAlchemy defaults to
    (psycopg 3 from SQLAlchemy 2.1), not the one in requirements.txt. A URL
    that names its driver, and any other database, is left alone.
    """
    for scheme in ("postgres://", "postgresql://"):
        if url.startswith(scheme):
            return "postgresql+psycopg2://" + url[len(scheme):]
    return url


class Settings(BaseSettings):
    #Core Settings
    PROJECT_NAME: str ="OnTheBlock"
    VERSION: str ="1.0.0"
    API_V1_STR: str ="/api/v1"

    #Database Settings
    # Full SQLAlchemy URL (OTB_DATABASE_URL), e.g. a hosted Postgres URL from
    # Neon or Supabase. When unset, it is built from the POSTGRES_* parts, and
    # without those the app uses a local SQLite file.
    DATABASE_URL: Optional[str] = None
    POSTGRES_SERVER: Optional[str] = None
    POSTGRES_USER: Optional[str] = None
    POSTGRES_PASSWORD: Optional[str] = None
    POSTGRES_DB: Optional[str] = None

    #Google Places Settings (optional: without a key, places use demo data)
    GOOGLE_PLACES_API_KEY: Optional[str] = None
    # One key per Google Cloud project (#44), so each project's console quota
    # is a real backstop: Places quotas are per method, not per SKU. Unset
    # (local dev), both fall back to GOOGLE_PLACES_API_KEY. The matching job's
    # key (#120) is a GitHub Actions secret and never on the API host.
    GOOGLE_LIVE_KEY: Optional[str] = None  # otb-live: Place Details 30/day, live checks (#93)
    GOOGLE_DISPLAY_KEY: Optional[str] = None  # otb-display: details (#29), photos, Discover search

    #LLM providers (app/services/llm.py, ADR 0006): free tiers only.
    # Tried in order; "rules" needs no model and never fails, so it's always last.
    LLM_CHAIN: str = "gemini,groq,rules"
    LLM_TIMEOUT_SECONDS: float = 20
    GEMINI_API_KEY: Optional[str] = None  # AI Studio key on a project without billing (#44)
    GEMINI_API_REVISION: str = "2026-05-20"  # Interactions API revision
    GEMINI_INTAKE_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_COMPOSE_MODEL: str = "gemini-3.6-flash"
    # The unpaid Gemini API may not serve users in the EEA, the UK or Switzerland.
    GEMINI_BLOCKED_COUNTRIES: str = (
        "AT,BE,BG,HR,CY,CZ,DK,EE,FI,FR,DE,GR,HU,IE,IT,LV,LT,LU,MT,NL,PL,PT,RO,SK,SI,ES,SE,IS,LI,NO,GB,CH"
    )
    GROQ_API_KEY: Optional[str] = None  # Groq free plan (#44)
    GROQ_INTAKE_MODEL: str = "openai/gpt-oss-20b"  # supports strict JSON schema output
    GROQ_COMPOSE_MODEL: str = "openai/gpt-oss-120b"

    #Free-quota guard (app/services/quota.py)
    # Per resource: "day" is a limit for all pools together, "month" for all
    # pools together split between them (see QUOTA_POOL_CAPS). A missing limit
    # means count only. Each sits just under the provider's free allowance, so
    # the provider-side caps (#44) are only a backstop. Free allowances change:
    # set OTB_QUOTA_LIMITS (JSON) rather than editing code. A resource ending
    # in ".*" covers every resource with that prefix, e.g. each LLM model.
    QUOTA_LIMITS: Dict[str, Dict[str, int]] = {
        "google.details_enterprise": {"day": 30, "month": 950},  # free cap 1,000 a month
        "google.details_pro": {"day": 160, "month": 4750},  # free cap 5,000 a month
        "google.photos": {"day": 30, "month": 950},  # Place Details Photos; free cap 1,000
        "google.text_ids": {"day": 1000},  # free and uncapped; stops runaway loops
        "llm.gemini.*": {"day": 200},  # requests a day per model
        "llm.groq.*": {"day": 500},  # requests a day per model
    }
    # Monthly caps for the pools other than "users", per resource. "users" gets
    # the rest of the monthly limit, so these pools can never eat into it. A
    # pool with no cap for a resource that has a monthly limit can't use it.
    QUOTA_POOL_CAPS: Dict[str, Dict[str, int]] = {
        "eval": {"google.details_enterprise": 200, "google.details_pro": 200},  # #108
        "guests": {"google.details_enterprise": 150, "google.details_pro": 300, "google.photos": 150},  # #125
    }

    #Briefs (app/schemas/brief.py): the most a Brief may budget, per currency.
    BUDGET_MAX: Dict[str, int] = {"ZAR": 50_000, "USD": 3_000, "GBP": 2_500, "JPY": 450_000}

    #Places catalogue ingest (scripts/catalogue/ingest.py, #119)
    CATALOGUE_MIN_CONFIDENCE: float = 0.5  # drop Overture rows less likely to exist than this

    #Per-user limits (app/core/rate_limit.py, app/services/plan_quota.py)
    PLANS_PER_USER_PER_DAY: int = 5  # new Plans a signed-in user can start per UTC day

    #Guests (app/services/guests.py, #125): using the app without an account
    LIVE_CHECKS_PER_PLAN: int = 8  # Place Details calls per Plan, compose's picks + repair swaps (#93)
    CANDIDATES_PER_QUERY: int = 40  # catalogue rows per (Area, Interest) group (#93)
    # Candidate scoring (#94); tuned later by the eval harness (#106).
    SCORE_W_INTEREST: float = 1.0
    SCORE_W_CONFIDENCE: float = 0.5
    SCORE_W_GUIDES: float = 0.3
    SCORE_W_LOCAL: float = 0.4
    SCORE_W_PRICE: float = 0.6
    SCORE_W_DISTANCE_PER_KM: float = 0.15
    SCORE_MUST_INCLUDE_BOOST: float = 3.0
    BAYES_PRIOR_RATING: float = 4.2  # m
    BAYES_PRIOR_REVIEWS: int = 50  # C
    MIN_BAYES: float = 3.9
    # Legs between Stops (#97). Rates come from app/data/costs, never from here.
    LEG_ROAD_FACTOR: float = 1.3  # road km per straight-line km
    LEG_SPEED_DAY_KMH: float = 25.0  # average door-to-door city driving by day
    LEG_SPEED_NIGHT_KMH: float = 35.0
    LEG_WALK_KMH: float = 4.5
    LEG_WALK_MAX_KM: float = 1.2
    LEG_PICKUP_MINUTES: int = 5  # waiting for an e-hailing car
    # Validate and repair (#99)
    MAX_REPAIR_SWAPS: int = 10
    TINY_BUDGET_PER_PERSON: int = 200  # at or under this, repair prefers free places, then the cheapest
    # Answers about places (#169): live Google checks per chat, through the quota guard as well
    ANSWER_LIVE_CHECKS_PER_CHAT_GUEST: int = 3
    ANSWER_LIVE_CHECKS_PER_CHAT_USER: int = 10
    CHANGES_PER_CHAT: int = 10  # Plan changes in one chat (#168, #116)
    # Capacity (#115): new Plans a UTC day for everyone together, below the LLM free daily limits
    DAILY_PLAN_CAP: int = 200
    # Circuit breakers (#115): this many failures within the window open a provider's breaker for the cooldown
    BREAKER_FAILURES: int = 5
    BREAKER_WINDOW_SECONDS: float = 60
    BREAKER_COOLDOWN_SECONDS: float = 60
    ADMIN_EMAILS: List[str] = []  # accounts that may read /admin/status (#115)
    # Where "unsafe" Stop feedback is sent (#109): a Slack incoming webhook URL. Empty: logged only.
    FEEDBACK_WEBHOOK_URL: str = ""
    # Chat abuse limits (#116), per user (a guest counts as one)
    MESSAGES_PER_CHAT: int = 30
    MESSAGES_PER_USER_PER_DAY: int = 40  # over all of a user's chats, per UTC day
    OFF_TOPIC_STRIKES: int = 2  # off-topic messages in a row before the rules alone read the next ones
    GUEST_PLANS_PER_DAY: int = 1  # new Plans per guest per UTC day
    GUEST_PLANS_PER_IP_DAY: int = 3  # guest Plans per IP per day
    GUEST_PLANS_DAY_CAP: int = 30  # guest Plans per day for all guests together
    GUEST_SESSIONS_PER_IP_DAY: int = 3  # new guest sessions per IP per day
    GUEST_IDLE_DAYS: int = 30  # guests not seen for this long are removed
    TURNSTILE_SECRET: Optional[str] = None  # Cloudflare Turnstile on POST /auth/guest; off when unset

    #Logging and error tracking (app/core/observability.py)
    LOG_FORMAT: Literal["text", "json"] = "text"  # json on Render: one JSON object per line
    LOG_LEVEL: str = "INFO"
    SENTRY_DSN: Optional[str] = None  # error tracking is off while unset
    SENTRY_ENVIRONMENT: str = "production"

    #Auth / JWT Settings
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15  # an account's access token; refresh tokens keep the session (#50)
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30  # sliding: each rotation starts a fresh 30 days
    REFRESH_REUSE_GRACE_SECONDS: int = 30  # a just-rotated token still works this long (lost responses, two tabs)

    #CORS Settings
    # Comma-separated list of origins allowed to call the API from a browser,
    # e.g. the live site's address in production.
    FRONTEND_ORIGINS: str = "http://localhost:5273,http://127.0.0.1:5273"
    # Optional regex for extra allowed origins. Off by default so production
    # only accepts FRONTEND_ORIGINS; local .env files set LOCAL_DEV_ORIGIN_REGEX
    # so the dev site works on any local port.
    FRONTEND_ORIGIN_REGEX: Optional[str] = None

    @property
    def frontend_origins(self) -> List[str]:
        """FRONTEND_ORIGINS parsed into a list of individual origins."""
        return [o.strip().rstrip("/") for o in self.FRONTEND_ORIGINS.split(",") if o.strip()]

    @model_validator(mode="after")
    def _assemble_database_url(self) -> "Settings":
        """Use the explicit URL, else build one from the POSTGRES_* parts, else local SQLite."""
        if not self.DATABASE_URL:
            parts = (self.POSTGRES_USER, self.POSTGRES_PASSWORD, self.POSTGRES_SERVER, self.POSTGRES_DB)
            if all(parts):
                self.DATABASE_URL = (
                    f"postgresql+psycopg2://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
                    f"@{self.POSTGRES_SERVER}/{self.POSTGRES_DB}"
                )
            else:
                self.DATABASE_URL = "sqlite:///./ontheblock.db"
        self.DATABASE_URL = with_postgres_driver(self.DATABASE_URL)
        return self

    model_config = SettingsConfigDict(
        env_prefix="OTB_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True
    )

settings = Settings()
