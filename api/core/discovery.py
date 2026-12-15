import asyncio
import math
import os
import random
import re
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, EmailStr, Field, TypeAdapter
from starlette.concurrency import run_in_threadpool

from .configs import DiscoveredLead, LeadDetails, Vertical
from .database import reserve_nominatim_request


OVERPASS_URLS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
)
USER_AGENT = "LeadDesk/1.0 (+https://lead-desk-alpha.vercel.app)"
REQUEST_HEADERS = {"User-Agent": USER_AGENT}
OVERPASS_TIMEOUT = 5
GEOCODING_TIMEOUT = 2
NOMINATIM_TIMEOUT = 2
LABELS = {
    "Real estate": Vertical.REAL_ESTATE,
    "Healthcare": Vertical.HEALTHCARE,
    "Homecare": Vertical.HOMECARE,
    "Web design": Vertical.WEB_DESIGN,
    "Software sales": Vertical.SOFTWARE_SALES,
}
HUBS = {
    "Mumbai": (19.067, 72.870),       # Bandra Kurla Complex
    "Delhi": (28.632, 77.219),        # Connaught Place
    "Bengaluru": (12.974, 77.608),    # MG Road
    "Hyderabad": (17.448, 78.381),    # HITEC City
    "Chennai": (13.043, 80.234),      # T. Nagar
    "Kolkata": (22.553, 88.353),      # Park Street
    "Pune": (18.533, 73.850),         # Shivajinagar
    "Ahmedabad": (23.031, 72.560),    # Navrangpura
    "Jaipur": (26.915, 75.801),       # MI Road
    "Lucknow": (26.849, 80.947),      # Hazratganj
    "Surat": (21.183, 72.806),        # Adajan and Ring Road
    "Kochi": (9.980, 76.284),         # Ernakulam
    "Chandigarh": (30.741, 76.786),   # Sector 17
    "Indore": (22.753, 75.894),       # Vijay Nagar
    "Bhubaneswar": (20.273, 85.839),  # Janpath
}
LOCATION_ALIASES = {
    "bangalore": "Bengaluru", "new delhi": "Delhi", "cochin": "Kochi", "calcutta": "Kolkata",
    "bombay": "Mumbai", "andhra pradesh": "Vijayawada", "arunachal pradesh": "Itanagar",
    "assam": "Guwahati", "bihar": "Patna", "chhattisgarh": "Raipur", "goa": "Panaji",
    "gujarat": "Ahmedabad", "haryana": "Gurugram", "himachal pradesh": "Shimla",
    "jharkhand": "Ranchi", "karnataka": "Bengaluru", "kerala": "Kochi",
    "madhya pradesh": "Indore", "maharashtra": "Mumbai", "manipur": "Imphal",
    "meghalaya": "Shillong", "mizoram": "Aizawl", "nagaland": "Dimapur", "odisha": "Bhubaneswar",
    "punjab": "Ludhiana", "rajasthan": "Jaipur", "sikkim": "Gangtok", "tamil nadu": "Chennai",
    "telangana": "Hyderabad", "tripura": "Agartala", "uttar pradesh": "Lucknow",
    "uttarakhand": "Dehradun", "west bengal": "Kolkata", "jammu and kashmir": "Srinagar",
    "ladakh": "Leh", "lakshadweep": "Kavaratti", "puducherry": "Puducherry",
    "andaman and nicobar islands": "Sri Vijaya Puram", "dadra and nagar haveli and daman and diu": "Daman",
}
GENERAL_BUSINESSES = {
    "shop": ".+",
    "office": "^(advertising_agency|agency|company|consulting|construction_company|estate_agent|financial|it|lawyer|logistics|travel_agent|wholesale)$",
    "craft": "^(builder|carpenter|electrician|plumber|tailor|printer)$",
}
SELECTORS = {
    Vertical.REAL_ESTATE: {
        "office": "^(estate_agent|property_developer|property_management|real_estate|real_estate_investment|construction_company|architect)$",
        "craft": "^(builder|construction)$",
        "building": "^apartments$",
    },
    Vertical.HEALTHCARE: {
        "amenity": "^(clinic|hospital|doctors|dentist|pharmacy)$",
        "healthcare": "^(clinic|hospital|doctor|dentist|laboratory|diagnostics|sample_collection|radiology|physiotherapist|rehabilitation)$",
    },
    Vertical.HOMECARE: {
        "amenity": "^(nursing_home|clinic)$",
        "social_facility": "^(nursing_home|assisted_living|group_home)$",
        "social_facility:for": "(^|;)(senior|elderly|disabled)(;|$)",
        "healthcare": "^(nursing_home|home_care|physiotherapist|rehabilitation|occupational_therapist|clinic)$",
    },
    Vertical.WEB_DESIGN: GENERAL_BUSINESSES,
    Vertical.SOFTWARE_SALES: GENERAL_BUSINESSES,
}
SEARCH_KEYWORDS = {
    Vertical.REAL_ESTATE: ("real estate", "estate agent", "builders", "developers", "property", "apartments",
                           "construction company", "architect"),
    Vertical.HEALTHCARE: ("clinic", "hospital", "dentist", "diagnostic centre", "medical laboratory",
                          "pharmacy", "radiology centre", "pathology lab"),
    Vertical.HOMECARE: ("nursing home", "senior care", "physiotherapy", "home health", "clinic",
                        "assisted living", "rehabilitation centre", "occupational therapy"),
    Vertical.WEB_DESIGN: ("shop", "consultancy", "agency", "traders", "enterprise", "store",
                          "print shop", "salon"),
    Vertical.SOFTWARE_SALES: ("shop", "consultancy", "agency", "traders", "enterprise", "store",
                              "wholesaler", "logistics company"),
}
NAME_PATTERNS = {
    Vertical.REAL_ESTATE: "real estate|builders?|developers?|propert(y|ies)|apartments?|construction|architect",
    Vertical.HEALTHCARE: "clinic|hospital|dent(al|ist)|diagnostic|medical lab|pharmacy|radiology|pathology",
    Vertical.HOMECARE: "nursing|senior care|elder care|physiotherap|home health|clinic|assisted living|rehabilitation|occupational therap",
    Vertical.WEB_DESIGN: "consultancy|agenc(y|ies)|traders?|enterprise|store|print shop|salon",
    Vertical.SOFTWARE_SALES: "consultancy|agenc(y|ies)|traders?|enterprise|store|wholesal|logistics",
}
SITE_TAGS = ("website", "contact:website", "url", "contact:url")
EMAIL = TypeAdapter(EmailStr)


class DiscoveryInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    vertical: Literal["Real estate", "Healthcare", "Homecare", "Web design", "Software sales"]
    location: str = Field(min_length=2, max_length=80)
    limit: int = Field(default=15, ge=5, le=25, strict=True)


class LocationNotFound(ValueError):
    pass


async def location_center(location):
    name = LOCATION_ALIASES.get(location.casefold(), location)
    for hub, center in HUBS.items():
        if hub.casefold() == name.casefold():
            return hub, center

    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=GEOCODING_TIMEOUT) as client:
        async with asyncio.timeout(GEOCODING_TIMEOUT):
            response = await client.get("https://photon.komoot.io/api/", params={
                "q": name, "countrycode": "IN", "limit": 5, "layer": ["city", "locality", "district"],
            })
            response.raise_for_status()
            result = response.json()
    if not isinstance(result, dict) or not isinstance(result.get("features"), list):
        raise ValueError("Photon did not return a valid feature collection.")
    for feature in result["features"]:
        properties = feature.get("properties", {})
        geometry = feature.get("geometry", {})
        coordinates = geometry.get("coordinates", [])
        if properties.get("countrycode") != "IN" or geometry.get("type") != "Point" or len(coordinates) != 2:
            continue
        longitude, latitude = coordinates
        if 6 <= latitude <= 38 and 68 <= longitude <= 98:
            return properties.get("name") or name, (latitude, longitude)
    raise LocationNotFound("Choose a listed hub or enter a more specific Indian city.")


def bounding_box(center):
    latitude, longitude = center
    latitude_delta = 2 / 111.2
    longitude_delta = latitude_delta / math.cos(math.radians(latitude))
    return ",".join(f"{value:.5f}" for value in (
        latitude - latitude_delta, longitude - longitude_delta,
        latitude + latitude_delta, longitude + longitude_delta,
    ))


def overpass_query(centers, vertical, limit):
    filters = [f'["name"]["{key}"~"{pattern}"]' for key, pattern in SELECTORS[vertical].items()]
    filters.append(f'["name"~"{NAME_PATTERNS[vertical]}",i][~"^(office|shop|craft|amenity|healthcare|building)$"~"."]')
    businesses = "\n".join(f"  nwr({bounding_box(center)}){filterspec};"
                           for center in centers for filterspec in filters)
    return (
        f'[out:json][timeout:4];\n(\n{businesses}\n)->.matches;\n'
        'nwr.matches[~"^(email|contact:email|phone|contact:phone)$"~"."];\n'
        f'out center {limit * 2};\n.matches out center {limit * 2};'
    )


def public_contact(tags, keys, normalize):
    for key in keys:
        for value in tags.get(key, "").split(";"):
            if not value.strip():
                continue
            try:
                return normalize(value.strip())
            except ValueError:
                continue
    return None


async def fetch_elements(query):
    async with httpx.AsyncClient(timeout=OVERPASS_TIMEOUT) as client:
        for url in OVERPASS_URLS:
            try:
                async with asyncio.timeout(OVERPASS_TIMEOUT):
                    response = await client.get(url, params={"data": query}, headers=REQUEST_HEADERS)
                    response.raise_for_status()
                    result = response.json()
                if (isinstance(result, dict) and not result.get("remark")
                        and isinstance(result.get("elements"), list) and result["elements"]):
                    return result["elements"]
            except (httpx.HTTPError, TimeoutError, ValueError):
                continue
    return []


async def nominatim_elements(factory, vertical, city, limit):
    url = os.getenv("NOMINATIM_SEARCH_URL") or "https://nominatim.openstreetmap.org/search"
    # Leave a full second after the request budget, including across serverless instances.
    if not await run_in_threadpool(reserve_nominatim_request, factory, NOMINATIM_TIMEOUT + 1):
        raise ValueError("Nominatim fallback is busy.")
    async with httpx.AsyncClient(timeout=NOMINATIM_TIMEOUT) as client:
        async with asyncio.timeout(NOMINATIM_TIMEOUT):
            response = await client.get(url, headers=REQUEST_HEADERS, params={
                "q": f"{random.choice(SEARCH_KEYWORDS[vertical])} in {city}, India",
                "format": "jsonv2", "extratags": 1, "addressdetails": 1, "limit": limit,
                "countrycodes": "in",
            })
            response.raise_for_status()
            hits = response.json()
    if not isinstance(hits, list):
        raise ValueError("Nominatim did not return a result list.")

    elements = []
    for hit in hits:
        address = hit.get("address") or {}
        category = hit.get("category")
        tags = dict(hit.get("extratags") or {})
        if category and hit.get("type"):
            tags.setdefault(category, hit["type"])
        name = hit.get("name") or tags.get("name") or ""
        tagged_business = any(re.search(pattern, tags.get(key, "")) for key, pattern in SELECTORS[vertical].items())
        named_business = category in {"office", "shop", "craft", "amenity", "healthcare", "building"} and re.search(
            NAME_PATTERNS[vertical], name, re.IGNORECASE,
        )
        if address.get("country_code") != "in" or not (tagged_business or named_business):
            continue
        tags["name"] = name
        tags["addr:full"] = hit.get("display_name") or tags.get("addr:full") or ""
        tags["addr:city"] = address.get("city") or address.get("town") or address.get("village") or city
        elements.append({"type": hit.get("osm_type"), "id": hit.get("osm_id"), "tags": tags})
    return elements


async def discover(payload, factory):
    vertical = LABELS[payload.vertical]
    nationwide = payload.location.casefold() == "all india"
    if nationwide:
        city = ""
        hubs = random.sample(tuple(HUBS), 3)
        centers = [HUBS[hub] for hub in hubs]
        fallback_city = hubs[0]
    else:
        city, center = await location_center(payload.location)
        centers = [center]
        fallback_city = city
    elements = await fetch_elements(overpass_query(centers, vertical, payload.limit))
    candidates = candidates_from(elements, vertical, city, hubs if nationwide else ())
    if not any(lead.phone or lead.email for lead, _ in candidates):
        try:
            elements = await nominatim_elements(factory, vertical, fallback_city, payload.limit)
        except (httpx.HTTPError, TimeoutError, ValueError):
            if not candidates:
                raise
        else:
            candidates.extend(candidates_from(elements, vertical, fallback_city))
    return sorted(candidates, key=lambda candidate: not (candidate[0].phone or candidate[0].email))


def candidates_from(elements, vertical, city, hubs=()):
    candidates = []
    for element in elements:
        tags = element.get("tags", {})
        name = tags.get("name", "").strip()[:120]
        if not name or element.get("type") not in {"node", "way", "relation"} or type(element.get("id")) is not int:
            continue
        phone = public_contact(tags, ("contact:phone", "phone"), LeadDetails.normalize_phone)
        email = public_contact(tags, ("contact:email", "email"), EMAIL.validate_python)
        listing_city = tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village") or city
        coordinates = element.get("center", element)
        if not listing_city and hubs and "lat" in coordinates and "lon" in coordinates:
            listing_city = min(hubs, key=lambda hub: (HUBS[hub][0] - coordinates["lat"]) ** 2
                               + (HUBS[hub][1] - coordinates["lon"]) ** 2)
        street = " ".join(filter(None, (tags.get("addr:housenumber"), tags.get("addr:street") or tags.get("addr:place"))))
        address_fields = (street, tags.get("addr:suburb"), listing_city,
                          tags.get("addr:state"), tags.get("addr:postcode"))
        address = tags.get("addr:full") or ", ".join(dict.fromkeys(filter(None, address_fields)))
        website = next((tags[key] for key in SITE_TAGS if tags.get(key)), "")
        lead = DiscoveredLead(vertical=vertical, name=name, company=name, city=listing_city[:80],
                              address=address[:500], phone=phone, email=email, website=website[:300],
                              notes="Public business listing on OpenStreetMap. Interest and needs are unconfirmed.")
        candidates.append((lead, f"https://www.openstreetmap.org/{element['type']}/{element['id']}"))
    return candidates
