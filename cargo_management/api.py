# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, flt

from cargo_management.engine.planner import Planner


@frappe.whitelist()
def plan_load(load: str | dict):
	"""What-if planning: suggestions for a load without saving anything."""
	frappe.has_permission("Cargo Order", "create", throw=True)
	load = frappe._dict(frappe.parse_json(load))
	if not load.load_type or not frappe.db.exists("Cargo Load Type", load.load_type):
		frappe.throw(_("Choose a load type"))
	if flt(load.distance_km) <= 0:
		frappe.throw(_("Enter the distance"))
	packages = [p for p in load.packages or [] if cint(p.get("qty")) > 0 and flt(p.get("unit_weight_kg")) > 0]
	if not packages:
		frappe.throw(_("Add at least one package with a quantity and weight"))
	load.packages = packages
	load.name = None

	planner = Planner(load)
	result = planner.suggest_trucks()
	best = result["options"][0] if result["options"] else None
	result["modes"] = planner.compare_modes(best)
	result["weight_kg"] = planner.weight
	result["volume_cbm"] = planner.volume
	company = load.company or frappe.defaults.get_user_default("Company")
	result["currency"] = (
		frappe.get_cached_value("Company", company, "default_currency") if company else None
	) or frappe.db.get_default("currency")
	return result
