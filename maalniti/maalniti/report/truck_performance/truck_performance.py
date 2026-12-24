# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	conditions = {"docstatus": 1, "status": "Delivered", "truck": ["is", "set"]}
	if filters.company:
		conditions["company"] = filters.company
	if filters.from_date and filters.to_date:
		conditions["order_date"] = ["between", [filters.from_date, filters.to_date]]
	orders = frappe.get_list(
		"Cargo Order",
		filters=conditions,
		fields=[
			"truck",
			"total_km",
			"actual_km",
			"weight_utilisation",
			"volume_utilisation",
			"fuel_qty",
			"actual_fuel",
			"required_by",
			"delivered_on_time",
			"total_cost",
			"total_charge",
		],
		limit=0,
	)
	trucks = {
		t.name: t for t in frappe.get_all("Cargo Truck", fields=["name", "truck_type", "learned_fuel_factor"])
	}
	groups = {}
	for order in orders:
		groups.setdefault(order.truck, []).append(order)
	rows = [summarise(trucks[name], trips) for name, trips in sorted(groups.items()) if name in trucks]
	return get_columns(), rows


def summarise(truck, trips):
	measured = [t for t in trips if t.actual_fuel]
	planned = sum(flt(t.fuel_qty) for t in measured)
	timed = [t for t in trips if t.required_by]
	return {
		"truck": truck.name,
		"truck_type": truck.truck_type,
		"trips": len(trips),
		"km": sum(flt(t.actual_km) or flt(t.total_km) for t in trips),
		"weight_utilisation": sum(flt(t.weight_utilisation) for t in trips) / len(trips),
		"volume_utilisation": sum(flt(t.volume_utilisation) for t in trips) / len(trips),
		"fuel_variance": (sum(t.actual_fuel for t in measured) / planned - 1) * 100 if planned else None,
		"learned_fuel_factor": truck.learned_fuel_factor,
		"on_time": sum(t.delivered_on_time for t in timed) / len(timed) * 100 if timed else None,
		"margin": sum(flt(t.total_charge) - flt(t.total_cost) for t in trips),
	}


def get_columns():
	def column(fieldname, label, fieldtype, width=130, **extra):
		return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype, "width": width, **extra}

	return [
		column("truck", _("Truck"), "Link", 150, options="Cargo Truck"),
		column("truck_type", _("Truck Type"), "Link", 170, options="Cargo Truck Type"),
		column("trips", _("Orders Delivered"), "Int"),
		column("km", _("Distance (km)"), "Float", precision=0),
		column("weight_utilisation", _("Average Payload Used"), "Percent", 160),
		column("volume_utilisation", _("Average Volume Used"), "Percent", 160),
		column("fuel_variance", _("Fuel Against Estimate"), "Percent", 160),
		column("learned_fuel_factor", _("Learned Fuel Correction"), "Float", 170, precision=3),
		column("on_time", _("On Time"), "Percent"),
		column("margin", _("Charged Less Estimated Cost"), "Currency", 200),
	]
