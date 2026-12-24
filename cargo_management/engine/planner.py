# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

"""Builds truck and transport mode suggestions from the masters.

A truck must first pass every hard rule: body, hazardous approval, fit, availability, documents. Only
then is it scored. Rejected trucks are returned with the reason, so a decision can always be explained.
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, getdate, now_datetime

from cargo_management.engine import learning
from cargo_management.engine.energy import (
	SPEED_BY_TERRAIN,
	SPEED_BY_TRAFFIC,
	FuelSpec,
	TripSpec,
	TruckSpec,
	estimate,
)
from cargo_management.engine.packing import Hold, Package, plan_loads
from cargo_management.engine.scoring import PROFILES, rank

OPEN_STATUSES = ("Booked", "In Transit", "On Hold")


def get_settings():
	return frappe.get_cached_doc("Cargo Management Settings")


def get_weights(priority: str) -> dict:
	if priority != "Balanced":
		return PROFILES[priority]
	settings = get_settings()
	weights = {c: cint(settings.get(f"weight_{c}")) for c in PROFILES["Balanced"]}
	return weights if any(weights.values()) else PROFILES["Balanced"]


class Planner:
	"""Suggestions for one load.

	`load` needs: load_type, packages, distance_km. Optional: terrain, traffic, priority, pickup_time,
	required_by, return_empty, company, route, name (the order itself, so it does not block its own truck).
	"""

	def __init__(self, load):
		self.load = frappe._dict(load)
		self.settings = get_settings()
		self.packages = [self._package(p) for p in self.load.packages or []]
		self.weight = sum(p.qty * p.weight for p in self.packages)
		self.volume = sum(p.qty * p.unit_volume for p in self.packages)
		self.distance = flt(self.load.distance_km)
		self.priority = self.load.priority if self.load.priority in PROFILES else "Balanced"
		self.pickup = get_datetime(self.load.pickup_time) if self.load.pickup_time else now_datetime()
		self.load_type = frappe.get_cached_doc("Cargo Load Type", self.load.load_type)
		self.allowed_bodies = {row.body_type for row in self.load_type.body_types}
		self.fuels = {f.name: f for f in frappe.get_all("Cargo Fuel Type", fields=["*"])}
		self.bodies = {
			b.name: b for b in frappe.get_all("Cargo Body Type", fields=["name", "is_refrigerated"])
		}
		self.learned = learning.get_factors()
		self._plans = {}

	@staticmethod
	def _package(row):
		row = frappe._dict(row if isinstance(row, dict) else row.as_dict())
		return Package(
			qty=cint(row.qty),
			weight=flt(row.unit_weight_kg),
			length=flt(row.length_cm),
			width=flt(row.width_cm),
			height=flt(row.height_cm),
			volume=flt(row.unit_volume_cbm),
			stackable=bool(cint(row.stackable)),
			rotatable=bool(cint(row.rotatable)),
		)

	# trucks

	def truck_types(self):
		return {t.name: t for t in frappe.get_all("Cargo Truck Type", fields=["*"], filters={"disabled": 0})}

	def suggest_trucks(self) -> dict:
		types = self.truck_types()
		filters = {"status": ["!=", "Inactive"]}
		trucks = frappe.get_all("Cargo Truck", fields=["*"], filters=filters, order_by="name")
		if self.load.company:
			trucks = [t for t in trucks if not t.company or t.company == self.load.company]
		bookings = self._bookings()

		options, rejected = [], []
		for truck in trucks:
			option, reason = self._assess(types.get(truck.truck_type), truck, bookings.get(truck.name, []))
			if option:
				options.append(option)
			else:
				rejected.append({"truck": truck.name, "truck_type": truck.truck_type, "reason": reason})

		if not options:
			# nothing in the fleet can do it: say what to hire instead
			for truck_type in types.values():
				option, reason = self._assess(truck_type)
				if option:
					options.append(option)
				elif not any(r["truck_type"] == truck_type.name for r in rejected):
					rejected.append({"truck": None, "truck_type": truck_type.name, "reason": reason})

		options = self._drop_long_shuttles(options, rejected)
		ranked = rank(options, get_weights(self.priority))
		for position, option in enumerate(ranked, 1):
			option["rank_no"] = position
			option["reason"] = self._explain(option, ranked)
		return {"options": ranked[: cint(self.settings.suggestion_count) or 5], "rejected": rejected}

	def _drop_long_shuttles(self, options, rejected):
		"""Going back and forth makes sense across town, not across the country."""
		if self.distance <= flt(self.settings.repeat_limit_km) or all(o["trips"] > 1 for o in options):
			return options
		for option in options:
			if option["trips"] > 1:
				reason = _("Would need {0} round trips on a long route").format(option["trips"])
				rejected.append(
					{"truck": option["truck"], "truck_type": option["truck_type"], "reason": reason}
				)
		return [o for o in options if o["trips"] == 1]

	def assess_choice(self, truck=None, truck_type=None):
		"""Figures for one chosen truck. Returns (option or None, reason it is not suitable)."""
		if truck:
			doc = frappe.get_doc("Cargo Truck", truck).as_dict()
			truck_type = doc.truck_type
			if doc.status == "Inactive":
				return None, _("Truck is inactive")
			if self.load.company and doc.company and doc.company != self.load.company:
				return None, _("Truck belongs to {0}").format(doc.company)
			bookings = self._bookings(truck).get(truck, [])
		else:
			doc, bookings = None, []
		type_doc = frappe.get_cached_doc("Cargo Truck Type", truck_type).as_dict()
		option, reason = self._assess(type_doc, doc, bookings)
		if option:
			ranked = rank([option], get_weights(self.priority))
			return ranked[0], None
		return None, reason

	def _assess(self, truck_type, truck=None, bookings=()):
		if not truck_type or truck_type.disabled:
			return None, _("Truck type is disabled")
		if truck and truck.status == "Under Maintenance":
			return None, _("Under maintenance")
		if self.allowed_bodies and truck_type.body_type not in self.allowed_bodies:
			return None, _("{0} body is not suitable for {1}").format(
				truck_type.body_type, self.load_type.name
			)
		if self.load_type.needs_cooling and not self.bodies[truck_type.body_type].is_refrigerated:
			return None, _("No temperature control")
		if truck and self.load_type.is_hazardous and not truck.hazmat_approved:
			return None, _("Not approved for hazardous goods")

		if flt(truck_type.max_distance_km) and self.distance > flt(truck_type.max_distance_km):
			return None, _("Trip is longer than its {0} km limit").format(f"{truck_type.max_distance_km:g}")

		plan = self._plan(truck_type)
		if not plan.fits:
			return None, _(plan.reason)

		option = self._figures(truck_type, truck, plan)
		if truck:
			busy = self._clash(option["busy_until"], bookings)
			if busy:
				return None, _("Already booked on {0}").format(busy)
			for field, label in (
				("insurance_expiry", _("Insurance")),
				("fitness_expiry", _("Fitness certificate")),
				("permit_expiry", _("Permit")),
			):
				if truck.get(field) and getdate(truck.get(field)) < getdate(option["busy_until"]):
					return None, _("{0} expires on {1}").format(
						label, frappe.format(truck.get(field), "Date")
					)
			if truck.next_service_date and getdate(truck.next_service_date) <= getdate(option["busy_until"]):
				option["service_due"] = str(truck.next_service_date)
		return option, None

	def _plan(self, truck_type):
		if truck_type.name not in self._plans:
			hold = Hold(
				payload=flt(truck_type.payload_kg) * (flt(self.settings.payload_limit) or 100) / 100,
				length=flt(truck_type.length_cm),
				width=flt(truck_type.width_cm),
				height=flt(truck_type.height_cm),
				volume=flt(truck_type.volume_cbm),
			)
			self._plans[truck_type.name] = plan_loads(
				self.packages,
				hold,
				max_loads=cint(self.settings.max_loads) or 1,
				packing_efficiency=(flt(self.settings.packing_efficiency) or 85) / 100,
			)
		return self._plans[truck_type.name]

	def _figures(self, truck_type, truck, plan):
		settings = self.settings
		fuel = self.fuels[truck_type.fuel_type]
		factor, sample = self.learned.for_truck(truck.name if truck else None, truck_type.name)
		terrain, traffic = self.load.terrain or "Plain", self.load.traffic or "Highway"
		terrain_extra = {"Rolling": settings.rolling_extra, "Hilly": settings.hilly_extra}.get(terrain, 0)
		traffic_extra = {"Mixed": settings.mixed_extra, "City": settings.city_extra}.get(traffic, 0)

		result = estimate(
			TruckSpec(
				payload=flt(truck_type.payload_kg),
				empty_rate=flt(truck_type.empty_consumption),
				full_rate=flt(truck_type.full_consumption),
				speed=flt(truck_type.average_speed),
				reefer_rate=flt(truck_type.cooling_consumption),
				cost_per_km=flt(truck_type.cost_per_km),
				fixed_cost=flt(truck_type.fixed_cost),
				learned_factor=factor,
			),
			FuelSpec(flt(fuel.price), flt(fuel.ttw_factor), flt(fuel.wtt_factor)),
			TripSpec(
				distance=self.distance,
				loads=plan.loads,
				return_empty=1.0 if cint(self.load.get("return_empty", 1)) else 0.0,
				road_factor=(1 + flt(terrain_extra) / 100) * (1 + flt(traffic_extra) / 100),
				speed_factor=SPEED_BY_TERRAIN[terrain] * SPEED_BY_TRAFFIC[traffic],
				cooling=bool(self.load_type.needs_cooling),
				reserve=flt(settings.fuel_reserve) / 100,
				handling_hours=flt(settings.handling_hours),
				max_driving_hours=flt(settings.max_driving_hours),
			),
		)
		n = plan.trips
		weight_used = self.weight / (flt(truck_type.payload_kg) * n)
		volume_used = self.volume / (flt(truck_type.volume_cbm) * n) if truck_type.volume_cbm else 0
		on_time = self.learned.on_time(truck.name if truck else None)
		eta = add_to_date(self.pickup, seconds=int(result["transit_hours"] * 3600))
		result.update(
			key=truck.name if truck else truck_type.name,
			truck=truck.name if truck else None,
			truck_type=truck_type.name,
			is_hire=0 if truck else 1,
			fuel_type=fuel.name,
			fuel_uom=fuel.uom,
			fuel_price_missing=not flt(fuel.price),
			learned_factor=factor,
			learned_trips=sample,
			packing=plan.method,
			weight_utilisation=weight_used * 100,
			volume_utilisation=volume_used * 100,
			co2e_kg=result["co2_wtw"],
			eta=eta,
			busy_until=add_to_date(self.pickup, seconds=int(result["busy_hours"] * 3600)),
			late=bool(self.load.required_by and eta > get_datetime(self.load.required_by)),
			# scoring inputs
			cost=result["total_cost"],
			carbon=result["co2_wtw"],
			time=result["transit_hours"],
			utilisation=max(weight_used, volume_used),
			reliability=on_time,
		)
		return result

	def _bookings(self, truck=None):
		"""Open orders by truck. An overdue trip keeps its truck busy until it is delivered."""
		filters = {
			"docstatus": 1,
			"status": ["in", OPEN_STATUSES],
			"truck": truck or ["is", "set"],
			"name": ["!=", self.load.name or ""],
		}
		bookings = {}
		for row in frappe.get_all(
			"Cargo Order", filters=filters, fields=["name", "truck", "pickup_time", "busy_until", "status"]
		):
			bookings.setdefault(row.truck, []).append(row)
		return bookings

	def _clash(self, busy_until, bookings):
		now = now_datetime()
		for row in bookings:
			end = max(get_datetime(row.busy_until or row.pickup_time), now)
			start = (
				min(get_datetime(row.pickup_time), now)
				if row.status != "Booked"
				else get_datetime(row.pickup_time)
			)
			if self.pickup < end and busy_until > start:
				return row.name
		return None

	def _explain(self, option, ranked):
		"""The facts that separate this truck from the others, in words."""
		facts = []
		others = [o for o in ranked if o is not option]
		if others:
			best = [
				label
				for field, label in (
					("cost", _("lowest cost")),
					("carbon", _("lowest CO2e")),
					("time", _("fastest")),
				)
				if option[field] and all(option[field] < o[field] for o in others)
			]
			if best:
				facts.append(_("{0} of the suitable trucks").format(" + ".join(best)))
			top = ranked[0]
			if option is not top:
				if top["cost"] and option["cost"] != top["cost"]:
					gap = (option["cost"] / top["cost"] - 1) * 100
					facts.append(
						_("costs {0}% {1} than the first choice").format(
							f"{abs(gap):.0f}", _("more") if gap > 0 else _("less")
						)
					)
				if top["carbon"] and option["carbon"] != top["carbon"]:
					gap = (option["carbon"] / top["carbon"] - 1) * 100
					facts.append(
						_("emits {0}% {1} CO2e").format(
							f"{abs(gap):.0f}", _("more") if gap > 0 else _("less")
						)
					)
		else:
			facts.append(_("only suitable option"))
		if option["trips"] > 1:
			facts.append(_("needs {0} loads").format(option["trips"]))
		facts.append(
			_("uses {0}% of payload and {1}% of volume").format(
				f"{option['weight_utilisation']:.0f}", f"{option['volume_utilisation']:.0f}"
			)
		)
		if option["learned_trips"]:
			trips = option["learned_trips"]
			facts.append(
				_("fuel corrected from 1 past trip")
				if trips == 1
				else _("fuel corrected from {0} past trips").format(trips)
			)
		if option["late"]:
			facts.append(_("ARRIVES AFTER the deliver-before time"))
		if option.get("service_due"):
			facts.append(_("service due {0}").format(frappe.format(option["service_due"], "Date")))
		if option["packing"] != "3D":
			facts.append(_("fit checked by weight and volume only, as measurements are missing"))
		if option["fuel_price_missing"]:
			facts.append(_("{0} has no price, so fuel is missing from the cost").format(option["fuel_type"]))
		text = "; ".join(facts) + "."
		return text[0].upper() + text[1:]

	# transport modes

	def compare_modes(self, best_truck=None) -> list[dict]:
		"""Road (from the best truck) against averages for the other modes."""
		tonnes = self.weight / 1000
		options, notes = [], {}
		route_modes = set(
			frappe.get_all("Cargo Route Mode", filters={"parent": self.load.route}, pluck="transport_mode")
			if self.load.route
			else []
		)
		for mode in frappe.get_all(
			"Cargo Transport Mode", fields=["*"], filters={"enabled": 1}, order_by="name"
		):
			if self.load_type.is_hazardous and not mode.accepts_hazardous:
				continue
			if self.distance < flt(mode.min_distance_km):
				continue
			if mode.route_only and not mode.is_road and mode.name not in route_modes:
				continue
			if mode.is_road:
				if not best_truck:
					continue
				figures = {k: best_truck[k] for k in ("cost", "carbon", "time")}
			else:
				figures = self.mode_figures(mode, tonnes)
				if not flt(mode.cost_per_tonne_km):
					notes[mode.name] = _("No cost set")
			options.append({"key": mode.name, "transport_mode": mode.name, **figures})

		weights = dict(get_weights(self.priority), utilisation=0, reliability=0)
		if any(not o["cost"] for o in options) or notes:
			weights["cost"] = 0  # comparing a priced mode with an unpriced one would mislead
		ranked = rank(options, weights)
		for position, option in enumerate(ranked, 1):
			option.update(
				rank_no=position,
				total_cost=option["cost"],
				co2e_kg=option["carbon"],
				transit_hours=option["time"],
				note=notes.get(option["key"], ""),
			)
		return ranked

	def mode_figures(self, mode, tonnes=None):
		tonnes = self.weight / 1000 if tonnes is None else tonnes
		km = self.distance * (flt(mode.distance_multiplier) or 1)
		tonne_km = tonnes * km
		rate = flt(mode.cost_per_tonne_km)
		return {
			"distance": km,
			"cost": tonne_km * rate + flt(mode.handling_cost) if rate else 0,
			"carbon": tonne_km * flt(mode.co2e_per_tonne_km),
			"time": km / (flt(mode.speed_kmh) or 1) + flt(mode.handling_hours),
		}
