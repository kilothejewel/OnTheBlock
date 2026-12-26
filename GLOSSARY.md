# On the Block

On the Block helps people discover places in a city and plan a day or night out on a budget.

## Planning

**Plan**:
One generated outing in one city: an ordered set of Stops for a single Day out or Night out.
_Avoid_: Itinerary, trip (for a single outing)

**Brief**:
Everything someone wants from a Plan, gathered over a chat: city, Date, Mode, Area, party size, Budget amount, Interests, things to include or avoid, transport, dietary needs, access and pace (`app/schemas/brief.py`). Each chat message changes it with a patch.
_Avoid_: Request, query, preferences

**Mode**:
Whether a Plan is a Day out, a Night out or a Full day.
_Avoid_: Vibe, nightlife flag

**Look**:
How the app is coloured: Day (red and blush) or Night (dark, with a glow). On automatic it follows the Plan's Mode, so a Night out turns the app dark.
_Avoid_: Theme, skin, dark mode

**Day out**:
A Plan that runs through the daytime, from morning into the evening.

**Night out**:
A Plan that runs through the evening and into the night.

**Full day**:
A Plan that runs from the morning through the evening and into the night: a Day out and a Night out in one.

**Area**:
A neighbourhood within a city that a Plan stays inside, such as Shoreditch, Shibuya or Maboneng.
_Avoid_: District, zone, region

**Vibes**:
Superseded by Interests in the chat planner. Optional free-text taste the old form planner took, such as "art, vegan, rooftop"; still shown on older Plans.
_Avoid_: Preferences, tags

**Interest**:
One of a fixed set of things people plan around, such as nature, clubbing or wine, matched from what they say ("a jol", "wine farms") and listed in `app/data/interests.yaml`. Each maps to Google types and catalogue categories.
_Avoid_: Category, tag, activity type

**Date**:
The calendar day a Plan is for. Opening hours are checked against it.

**Budget amount**:
How much a user wants to spend, in the city's currency (rands in South Africa), per person or in total for the party. Part of the Brief.
_Avoid_: Budget tier, price range

**Budget tier**:
Superseded by the Budget amount in the chat planner. How much a user wanted to spend on the old form planner, as $ (cheap), $$ (moderate) or $$$ (luxury); still shown on older Plans.
_Avoid_: Price range

**Stop**:
One Place at one time within a Plan, with a per-person cost estimate.
_Avoid_: Item, activity, entry

**Slot**:
The role a Stop fills in a Plan, such as breakfast, activity, lunch, dinner or nightlife.
_Avoid_: Category (for this meaning)

**History**:
Where a user's past chats and saved Plans live (called Trips until Dec 2026). A collection, not a separate kind of outing.
_Avoid_: Trips, Itinerary

## Places

**Place**:
A real venue or landmark in a city, as known to Google Places.
_Avoid_: Spot, venue, location

**Favorite**:
A Place a user has chosen to keep, with an optional private note and a Been here mark (called a Saved place until Dec 2026). In code: `favourite` (table `favourites`, `/me/favourites`); `/hotspots` is a deprecated alias.
_Avoid_: Saved place, Hotspot

**Discover feed**:
A city's Places as a grid of picture tiles on Discover, best first and mixed across categories, narrowed by a category chip. A **featured** Place gets a tall tile near the top; a **hidden** Place never appears. In code: `GET /cities/{slug}/feed`, `places.featured`, `places.hidden`.
_Avoid_: Explore page, timeline

## Access

**Guest**:
Someone using the app without an Account: a session with no email, name or password that can chat and plan (one Plan a day) but can't keep Favorites or Plans past 30 days. Signing up or logging in keeps their chats.
_Avoid_: Guest account, demo account, anonymous user

**Account**:
A user with a username, email and password, who can keep Favorites and Plans in History.
_Avoid_: Registered user, member

**Demo data**:
Built-in sample Places and Plans shown when the app has no API keys, always labelled as such.
_Avoid_: Fallback data, mock data

**Report**:
Someone with an Account telling us an item is wrong or abusive: a Place now, and experiences, photos and questions later. One per person per item. Three open Reports from different people **hide** user content until a moderator looks; a Place only goes into the queue. In code: `reports` table, `POST /reports`.
_Avoid_: Flag, complaint

**Moderation queue**:
Reported items in the admin portal, most reported first. A moderator hides, shows again, deletes or dismisses an item, which closes all its open Reports, and can warn or **ban** an Account. A banned Account can sign in and delete itself but can't post or report. Every action is in the audit log. In code: `/admin/reports`, `users.banned_at`.
_Avoid_: Mod tools, review queue

**Team note**:
A short fact our team has checked about a place, often written in the admin portal as the answer to a question chat couldn't answer. Chat uses it as evidence the next time someone asks about that place, labelled "Our team's notes". In code: `place_notes`, `/admin/questions/{id}/note`.
_Avoid_: Admin comment, annotation
