"""Fuel, carbon, cost and time of moving a planned set of loads."""

import math
from dataclasses import dataclass

# share of the free-flow speed that is realistic; fuel surcharges are set in Cargo Management Settings
SPEED_BY_TRAFFIC = {"Highway": 1.0, "Mixed": 0.85, "City": 0.6}
SPEED_BY_TERRAIN = {"Plain": 1.0, "Rolling": 0.95, "Hilly": 0.8}


@dataclass
class TruckSpec:
	payload: float
	empty_rate: float  # fuel units per 100 km, empty
	full_rate: float  # fuel units per 100 km, at full payload
	speed: float = 50  # km/h
	reefer_rate: float = 0  # fuel units per hour of cooling
	cost_per_km: float = 0
	fixed_cost: float = 0  # per load
	learned_factor: float = 1.0


@dataclass
class FuelSpec:
	price: float = 0
	ttw: float = 0  # kg CO2e per unit, from the exhaust
	wtt: float = 0  # kg CO2e per unit, from producing and delivering the fuel


@dataclass
class TripSpec:
	distance: float  # km, one way
	loads: list  # kg in each load
	return_empty: float = 1.0  # share of the last trip home driven empty
	road_factor: float = 1.0
	speed_factor: float = 1.0
	cooling: bool = False
	reserve: float = 0.1
	handling_hours: float = 2.0  # loading plus unloading, each load
	max_driving_hours: float = 10.0  # per day


def fuel_rate(truck: TruckSpec, load: float) -> float:
	"""Consumption rises in a straight line from empty to full payload."""
	share = min(load / truck.payload, 1.0) if truck.payload else 0
	return truck.empty_rate + (truck.full_rate - truck.empty_rate) * share


def elapsed_hours(driving: float, handling: float, max_driving: float) -> float:
	"""Clock time, with the driver resting once the daily driving limit is reached."""
	if not max_driving or max_driving >= 24:
		return driving + handling
	rests = max(math.ceil(driving / max_driving - 1e-9) - 1, 0)
	return driving + handling + rests * (24 - max_driving)


def estimate(truck: TruckSpec, fuel: FuelSpec, trip: TripSpec) -> dict:
	n = len(trip.loads)
	weight = sum(trip.loads)

	# every load goes out full; the truck comes back empty between loads, and afterwards as configured
	empty_km = trip.distance * (n - 1 + trip.return_empty)
	loaded_km = trip.distance * n
	total_km = loaded_km + empty_km

	loaded_fuel = sum(trip.distance * fuel_rate(truck, load) / 100 for load in trip.loads)
	empty_fuel = empty_km * truck.empty_rate / 100

	speed = max(truck.speed * trip.speed_factor, 1)
	loaded_hours = loaded_km / speed
	cooling_fuel = truck.reefer_rate * (loaded_hours + trip.handling_hours * n) if trip.cooling else 0

	base_fuel = (loaded_fuel + empty_fuel) * trip.road_factor + cooling_fuel
	fuel_qty = base_fuel * truck.learned_factor

	fuel_cost = fuel_qty * fuel.price
	running_cost = total_km * truck.cost_per_km + truck.fixed_cost * n

	delivery_km = trip.distance * (2 * n - 1)
	handling = trip.handling_hours * n
	tonne_km = weight / 1000 * trip.distance
	co2_wtw = fuel_qty * (fuel.ttw + fuel.wtt)

	return {
		"trips": n,
		"total_km": total_km,
		"base_fuel": base_fuel,
		"fuel_qty": fuel_qty,
		"fuel_to_fill": fuel_qty * (1 + trip.reserve),
		"fuel_cost": fuel_cost,
		"running_cost": running_cost,
		"total_cost": fuel_cost + running_cost,
		"co2_ttw": fuel_qty * fuel.ttw,
		"co2_wtw": co2_wtw,
		"co2_intensity": co2_wtw * 1000 / tonne_km if tonne_km else 0,  # g per tonne-km
		"transit_hours": elapsed_hours(delivery_km / speed, handling, trip.max_driving_hours),
		"busy_hours": elapsed_hours(total_km / speed, handling, trip.max_driving_hours),
	}
