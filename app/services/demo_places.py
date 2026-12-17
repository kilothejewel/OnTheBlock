"""
Demo data used when no Google Places API key is configured.

Real, well-known places in each supported city, so a demo looks right for the
city it is showing. Addresses are neighbourhood-level and ratings are left out
on purpose: we don't publish made-up scores for real businesses. Every id
starts with "mock_" so the app can label the data as a demo.
"""

from typing import Any, Dict, List

from app.core.cities import City

# (name, neighbourhood, category, price level 0-4 or None, Google-style types)
DEMO_PLACES: Dict[str, List[tuple]] = {
    "miami": [
        ("Panther Coffee", "Wynwood", "cafe", 1, "cafe, coffee_shop"),
        ("Zak the Baker", "Wynwood", "cafe", 1, "bakery, cafe"),
        ("Coyo Taco", "Wynwood", "food", 1, "mexican_restaurant, restaurant"),
        ("Versailles Restaurant", "Little Havana", "food", 2, "cuban_restaurant, restaurant"),
        ("Joe's Stone Crab", "South Beach", "food", 3, "seafood_restaurant, restaurant"),
        ("Pérez Art Museum Miami", "Downtown", "art", None, "art_museum, museum"),
        ("Wynwood Walls", "Wynwood", "art", None, "art_gallery, tourist_attraction"),
        ("South Pointe Park", "South Beach", "outdoor", None, "park"),
        ("Ball & Chain", "Little Havana", "nightlife", 2, "bar, live_music_venue"),
        ("Club Space", "Downtown", "nightlife", 3, "night_club"),
    ],
    "london": [
        ("Monmouth Coffee Company", "Borough", "cafe", 1, "cafe, coffee_shop"),
        ("E5 Bakehouse", "Hackney", "cafe", 1, "bakery, cafe"),
        ("Borough Market", "Southwark", "food", 1, "market, food"),
        ("Dishoom Shoreditch", "Shoreditch", "food", 2, "indian_restaurant, restaurant"),
        ("The Ledbury", "Notting Hill", "food", 4, "fine_dining_restaurant, restaurant"),
        ("Tate Modern", "Bankside", "art", None, "art_museum, museum"),
        ("Victoria and Albert Museum", "South Kensington", "art", None, "museum"),
        ("Primrose Hill", "Camden", "outdoor", None, "park"),
        ("Ronnie Scott's", "Soho", "nightlife", 3, "bar, live_music_venue"),
        ("Fabric", "Farringdon", "nightlife", 2, "night_club"),
    ],
    "cape-town": [
        ("Truth Coffee Roasting", "City Bowl", "cafe", 2, "cafe, coffee_shop"),
        ("Jason Bakery", "Bree Street", "cafe", 1, "bakery, cafe"),
        ("Mzoli's Place", "Gugulethu", "food", 1, "barbecue_restaurant, restaurant"),
        ("Kloof Street House", "Gardens", "food", 2, "restaurant"),
        # Mid-range, so a R1,000 day doesn't land on a fine-dining tasting menu.
        ("Jonkershuis at Groot Constantia", "Constantia", "food", 2, "restaurant, winery"),
        ("Zeitz MOCAA", "V&A Waterfront", "art", None, "art_museum, museum"),
        # Area "Kirstenbosch" so the curated entry fee (app/data/costs/cape-town.yaml) matches.
        ("Kirstenbosch National Botanical Garden", "Kirstenbosch", "outdoor", None, "botanical_garden, park"),
        # A heritage walk, not nature: it serves art and history.
        ("Bo-Kaap", "Bo-Kaap", "art", None, "neighbourhood, tourist_attraction"),
        ("The Gin Bar", "City Bowl", "nightlife", 2, "bar, cocktail_bar"),
        ("Tjing Tjing Rooftop Bar", "City Bowl", "nightlife", 2, "bar, rooftop"),
        # Added after the list above, so existing mock_cape-town_N ids don't move.
        ("Lion's Head", "Kirstenbosch", "outdoor", None, "hiking_area, park"),
        ("Sea Point Promenade", "Sea Point", "outdoor", None, "park, tourist_attraction"),
        ("Camps Bay Beach", "Camps Bay", "outdoor", None, "beach, tourist_attraction"),
        # Night out in Areas marked night_safe (app/data/areas/cape-town.yaml).
        ("Shimmy Beach Club", "V&A Waterfront", "nightlife", 3, "night_club, bar"),
        ("Café Caprice", "Camps Bay", "nightlife", 2, "bar, night_club"),
        ("Grand Africa Café & Beach", "V&A Waterfront", "food", 3, "restaurant, bar"),
        ("The Hussar Grill Camps Bay", "Camps Bay", "food", 2, "steak_house, restaurant"),
    ],
    "durban": [
        ("Vida e Caffè", "Umhlanga", "cafe", 1, "cafe, coffee_shop"),
        ("Victoria Street Market", "Durban Central", "food", 1, "market, food"),
        ("Gounden's", "Umbilo", "food", 1, "indian_restaurant, restaurant"),
        ("Cafe 1999", "Berea", "food", 3, "restaurant"),
        ("Durban Art Gallery", "Durban Central", "art", None, "art_gallery, museum"),
        ("Durban Botanic Gardens", "Berea", "outdoor", None, "botanical_garden, park"),
        ("Golden Mile", "Beachfront", "outdoor", None, "beach, tourist_attraction"),
        ("Florida Road", "Morningside", "nightlife", 2, "bar, neighbourhood"),
    ],
    "pretoria": [
        ("Café Riche", "Church Square", "cafe", 1, "cafe"),
        ("Hazel Food Market", "Menlo Park", "food", 1, "market, food"),
        ("Pretoria Boeremark", "Silverton", "food", 1, "market, food"),
        ("Pretoria Art Museum", "Arcadia", "art", None, "art_museum, museum"),
        ("Union Buildings", "Arcadia", "outdoor", None, "tourist_attraction, park"),
        ("Voortrekker Monument", "Groenkloof", "outdoor", None, "tourist_attraction, museum"),
        ("Menlyn Maine", "Menlyn", "nightlife", 2, "bar, shopping_mall"),
    ],
    "stellenbosch": [
        ("Schoon", "Church Street", "cafe", 2, "bakery, cafe"),
        ("Spier Wine Farm", "Lynedoch", "food", 2, "winery, restaurant"),
        ("Delaire Graff Estate", "Helshoogte Pass", "food", 4, "winery, fine_dining_restaurant"),
        ("Rupert Museum", "Stellenbosch Central", "art", None, "art_museum, museum"),
        ("Jonkershoek Nature Reserve", "Jonkershoek", "outdoor", None, "nature_reserve, park"),
        ("Stellenbosch University Botanical Garden", "Stellenbosch Central", "outdoor", None, "botanical_garden, park"),
        ("Die Mystic Boer", "Victoria Street", "nightlife", 1, "bar"),
    ],
    "johannesburg": [
        ("Father Coffee", "Braamfontein", "cafe", 1, "cafe, coffee_shop"),
        ("Bean There Coffee Company", "Milpark", "cafe", 1, "cafe, coffee_shop"),
        ("Neighbourgoods Market", "Braamfontein", "food", 1, "market, food"),
        ("Sakhumzi Restaurant", "Soweto", "food", 2, "south_african_restaurant, restaurant"),
        ("Marble", "Rosebank", "food", 3, "steak_house, restaurant"),
        ("Apartheid Museum", "Ormonde", "art", None, "history_museum, museum"),
        ("Arts on Main", "Maboneng", "art", None, "art_gallery, tourist_attraction"),
        ("Zoo Lake", "Parkview", "outdoor", None, "park"),
        ("Kitchener's Carvery Bar", "Braamfontein", "nightlife", 1, "bar, live_music_venue"),
        ("The Great Dane", "Melville", "nightlife", 1, "bar, night_club"),
    ],
    "tokyo": [
        ("Blue Bottle Coffee Kiyosumi-Shirakawa", "Kiyosumi", "cafe", 2, "cafe, coffee_shop"),
        ("Fuglen Tokyo", "Tomigaya", "cafe", 2, "cafe, cocktail_bar"),
        ("Ichiran Shibuya", "Shibuya", "food", 1, "ramen_restaurant, restaurant"),
        ("Tsukiji Outer Market", "Tsukiji", "food", 1, "market, food"),
        ("Gonpachi Nishi-Azabu", "Nishi-Azabu", "food", 2, "japanese_restaurant, restaurant"),
        ("teamLab Planets", "Toyosu", "art", None, "art_museum, tourist_attraction"),
        ("Mori Art Museum", "Roppongi", "art", None, "art_museum, museum"),
        ("Yoyogi Park", "Shibuya", "outdoor", None, "park"),
        ("Golden Gai", "Shinjuku", "nightlife", 1, "bar"),
        ("Womb", "Shibuya", "nightlife", 3, "night_club"),
    ],
}

# Itinerary slot -> demo categories that can fill it
SLOT_CATEGORIES = {
    "breakfast": ["cafe"],
    "lunch": ["food"],
    "dinner": ["food"],
    "activity": ["art", "outdoor"],
    "nightlife": ["nightlife"],
}


def demo_places(city: City) -> List[Dict[str, Any]]:
    """The city's demo places, shaped like Places API results."""
    places = []
    for i, (name, area, category, price_level, types) in enumerate(DEMO_PLACES[city.slug], start=1):
        places.append(
            {
                "google_place_id": f"mock_{city.slug}_{i}",
                "name": name,
                "rating": None,
                "user_rating_count": None,
                "address": f"{area}, {city.name}",
                "latitude": None,
                "longitude": None,
                "price_level": price_level,
                "types": types,
                "category": category,
            }
        )
    return places


def demo_search(city: City, query: str) -> List[Dict[str, Any]]:
    """Demo places ordered so those matching the query's words come first."""
    words = {w for w in query.lower().replace(",", " ").split() if len(w) > 2}

    def score(place: Dict[str, Any]) -> int:
        hay = f"{place['name']} {place['types']} {place['category']}".lower()
        return sum(1 for w in words if w.rstrip("s") in hay)

    return sorted(demo_places(city), key=score, reverse=True)


def demo_slot(city: City, slot: str) -> List[Dict[str, Any]]:
    """Demo places that fit an itinerary slot such as 'breakfast' or 'nightlife'."""
    categories = SLOT_CATEGORIES.get(slot, ["food"])
    return [p for p in demo_places(city) if p["category"] in categories]
