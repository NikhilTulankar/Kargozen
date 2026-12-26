# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

"""Nearest town for a GPS position, looked up offline.

`data/places.csv.gz` holds towns of India, Nepal, Bangladesh, Bhutan and Sri Lanka from GeoNames
(geonames.org, Creative Commons Attribution). No position is ever sent to a map service.
"""

import csv
import gzip
import math
from bisect import bisect_left
from functools import lru_cache
from pathlib import Path

EARTH_RADIUS = 6371.0
NEAREST_LIMIT = 60  # km; further away the town's name would mislead
RENAMED = {
	"bengaluru": "bangalore",
	"gurugram": "gurgaon",
	"kochi": "cochin",
	"lonavala": "lonavla",
	"mysuru": "mysore",
	"mangaluru": "mangalore",
	"prayagraj": "allahabad",
	"vadodara": "baroda",
	"chhatrapati sambhajinagar": "aurangabad",
}
CURRENT = {old: new.title() for new, old in RENAMED.items() if old != "aurangabad"}


@lru_cache(maxsize=1)
def _places():
	with gzip.open(Path(__file__).parent / "data" / "places.csv.gz", "rt", encoding="utf-8") as source:
		return [(float(lat), float(lon), name, state) for lat, lon, name, state in csv.reader(source)]


@lru_cache(maxsize=1)
def _by_name():
	names = {}
	for lat, lon, name, _state in _places():
		names.setdefault(name.lower(), []).append((lat, lon))
	return names


def distance_km(lat1, lon1, lat2, lon2):
	"""Straight line over the ground."""
	p1, p2 = math.radians(lat1), math.radians(lat2)
	a = (
		math.sin((p2 - p1) / 2) ** 2
		+ math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
	)
	return 2 * EARTH_RADIUS * math.asin(min(math.sqrt(a), 1))


def nearest(lat, lon):
	"""(name, state, km away) or None."""
	places = _places()
	band = NEAREST_LIMIT / 111.0
	best = None
	for place in places[bisect_left(places, (lat - band,)) :]:
		if place[0] > lat + band:
			break
		km = distance_km(lat, lon, place[0], place[1])
		if km <= NEAREST_LIMIT and (best is None or km < best[2]):
			best = (CURRENT.get(place[2].lower(), place[2]), place[3], km)
	return best


def describe(lat, lon):
	found = nearest(lat, lon)
	if not found:
		return ""
	name, state, km = found
	place = f"{name}, {state}" if state else name
	return place if km < 5 else f"{km:.0f} km from {place}"


def find_pair(origin, destination, road_km):
	"""Coordinates of both ends of a trip, from their names.

	Several towns can share a name, so the pair must be as far apart as the road distance suggests.
	Returns None when nothing matches well.
	"""
	best = None
	for start in _candidates(origin):
		for end in _candidates(destination):
			ratio = distance_km(*start, *end) / road_km if road_km else 0
			if 0.4 <= ratio <= 1.05 and (best is None or abs(ratio - 0.78) < best[0]):
				best = (abs(ratio - 0.78), start, end)
	return best and best[1:]


def _candidates(name):
	name = (name or "").split(",")[0].strip().lower()
	names = _by_name()
	return (
		names.get(name) or names.get(RENAMED.get(name, "")) or names.get(CURRENT.get(name, "").lower()) or []
	)
