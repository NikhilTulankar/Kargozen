# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

"""Learns from delivered orders.

Every delivery with an actual fuel figure gives a ratio: actual fuel over what the truck type's
specification predicted for that distance and load. A truck's correction starts from its type's
correction, which itself starts from 1, and moves towards the truck's own average as trips build up.
"""

import frappe
from frappe.query_builder.functions import Avg, Count, Sum

from cargo_management.engine.scoring import shrunk_factor

# a ratio outside this range is far more likely a typing or odometer mistake than a real trip
PLAUSIBLE_RATIO = (0.5, 2.0)
ON_TIME_PRIOR = 0.8


class Factors:
	def __init__(self, trucks, types, on_time, strength):
		self.trucks, self.types, self._on_time, self.strength = trucks, types, on_time, strength

	def for_type(self, truck_type):
		total, count = self.types.get(truck_type, (0, 0))
		return shrunk_factor(total, count, 1.0, self.strength), count

	def for_truck(self, truck, truck_type):
		"""(correction factor, number of trips behind it)"""
		factor, count = self.for_type(truck_type)
		if truck in self.trucks:
			total, count = self.trucks[truck]
			factor = shrunk_factor(total, count, factor, self.strength)
		return factor, count

	def on_time(self, truck):
		share, count = self._on_time.get(truck, (0, 0))
		return shrunk_factor(share * count, count, ON_TIME_PRIOR, 5)


def get_factors() -> Factors:
	settings = frappe.get_cached_doc("Cargo Management Settings")
	order = frappe.qb.DocType("Cargo Order")
	delivered = (order.docstatus == 1) & (order.status == "Delivered")

	trucks, types = {}, {}
	if settings.learning_enabled:
		rows = (
			frappe.qb.from_(order)
			.select(order.truck, order.truck_type, Sum(order.fuel_ratio), Count(order.name))
			.where(delivered & (order.fuel_ratio > 0))
			.groupby(order.truck, order.truck_type)
		).run()
		for truck, truck_type, total, count in rows:
			if truck:
				old = trucks.get(truck, (0, 0))
				trucks[truck] = (old[0] + total, old[1] + count)
			old = types.get(truck_type, (0, 0))
			types[truck_type] = (old[0] + total, old[1] + count)

	on_time = {
		truck: (float(share or 0), count)
		for truck, share, count in (
			frappe.qb.from_(order)
			.select(order.truck, Avg(order.delivered_on_time), Count(order.name))
			.where(delivered & order.truck.isnotnull() & order.required_by.isnotnull())
			.groupby(order.truck)
		).run()
	}
	return Factors(trucks, types, on_time, max(settings.learning_strength or 0, 1))


def fuel_ratio(actual_fuel, actual_km, planned_fuel, planned_km):
	"""None when the figures cannot teach anything."""
	if not (actual_fuel and planned_fuel and planned_km):
		return None
	expected = planned_fuel * (actual_km or planned_km) / planned_km
	ratio = actual_fuel / expected
	return ratio if PLAUSIBLE_RATIO[0] <= ratio <= PLAUSIBLE_RATIO[1] else None


def update_truck(truck):
	"""Show on the truck what has been learned about it."""
	truck_type = frappe.db.get_value("Cargo Truck", truck, "truck_type")
	factors = get_factors()
	factor, _count = factors.for_truck(truck, truck_type)
	share, count = factors._on_time.get(truck, (0, 0))
	frappe.db.set_value(
		"Cargo Truck",
		truck,
		{
			"learned_fuel_factor": factor,
			"learned_trips": factors.trucks.get(truck, (0, 0))[1],
			"on_time_rate": share * 100 if count else 0,
		},
	)
