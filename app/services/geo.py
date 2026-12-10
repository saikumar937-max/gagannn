"""Geospatial distance utilities for campus locations."""

import math

from app.config import CAMPUS_LOCATIONS, CampusPlace
from app.models.enums import CampusLocation

EARTH_RADIUS_METERS = 6_371_000.0


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in meters between two WGS84 coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_METERS * c


def location_distance_meters(loc_a: CampusLocation, loc_b: CampusLocation) -> float:
    """Return distance in meters between two configured campus locations."""
    place_a = CAMPUS_LOCATIONS[loc_a]
    place_b = CAMPUS_LOCATIONS[loc_b]
    return haversine_meters(
        place_a.latitude,
        place_a.longitude,
        place_b.latitude,
        place_b.longitude,
    )


def nearest_staffed_location(origin: CampusLocation) -> CampusPlace:
    """Find the nearest staffed campus desk to the given origin location."""
    origin_place = CAMPUS_LOCATIONS[origin]
    if origin_place.is_staffed_pickup:
        return origin_place

    staffed = [place for place in CAMPUS_LOCATIONS.values() if place.is_staffed_pickup]
    return min(
        staffed,
        key=lambda place: haversine_meters(
            origin_place.latitude,
            origin_place.longitude,
            place.latitude,
            place.longitude,
        ),
    )
