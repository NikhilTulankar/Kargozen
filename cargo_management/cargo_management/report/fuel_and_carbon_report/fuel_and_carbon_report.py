# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, getdate

GROUPS = {
	"Month": None,
	"Customer": "customer",
	"Truck": "truck",
	"Truck Type": "truck_type",
	"Transport Mode": "transport_mode",
	"Load Type": "load_type",
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	group = filters.group_by if filters.group_by in GROUPS else "Month"
	rows = get_rows(filters, group)
	return get_columns(group), add_total(rows), None, get_chart(rows)


def get_rows(filters, group):
	conditions = {"docstatus": 1}
	if filters.company:
		conditions["company"] = filters.company
	if filters.from_date and filters.to_date:
		conditions["order_date"] = ["between", [filters.from_date, filters.to_date]]
	# get_list, so user permissions on customer or company still apply
	orders = frappe.get_list(
		"Cargo Order",
		filters=conditions,
		fields=[
			"order_date",
			"customer",
			"truck",
			"truck_type",
			"transport_mode",
			"load_type",
			"total_weight_kg",
			"distance_km",
			"fuel_cost",
			"total_cost",
			"total_charge",
			"co2e_kg",
			"actual_co2e_kg",
		],
		order_by="order_date",
		limit=0,
	)
	totals = {}
	for order in orders:
		key = getdate(order.order_date).strftime("%Y-%m") if group == "Month" else order.get(GROUPS[group])
		row = totals.setdefault(
			key or _("Not set"),
			frappe._dict(
				group=key or _("Not set"),
				orders=0,
				tonne_km=0,
				fuel_cost=0,
				total_cost=0,
				total_charge=0,
				co2e_kg=0,
			),
		)
		row.orders += 1
		row.tonne_km += flt(order.total_weight_kg) / 1000 * flt(order.distance_km)
		for field in ("fuel_cost", "total_cost", "total_charge"):
			row[field] += flt(order[field])
		# measured emissions replace the estimate once the order is delivered with a fuel figure
		row.co2e_kg += flt(order.actual_co2e_kg) or flt(order.co2e_kg)
	for row in totals.values():
		row.intensity = row.co2e_kg * 1000 / row.tonne_km if row.tonne_km else 0
	rows = list(totals.values())
	return rows if group == "Month" else sorted(rows, key=lambda r: -r.co2e_kg)


def add_total(rows):
	"""Intensity is a ratio, so it has to be worked out again for the total and not added up."""
	if not rows:
		return rows
	total = frappe._dict(
		{
			f: sum(r[f] for r in rows)
			for f in ("orders", "tonne_km", "fuel_cost", "total_cost", "total_charge", "co2e_kg")
		}
	)
	total.group, total.bold = _("Total"), 1
	total.intensity = total.co2e_kg * 1000 / total.tonne_km if total.tonne_km else 0
	return [*rows, total]


def get_columns(group):
	def column(fieldname, label, fieldtype, width=130, **extra):
		return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype, "width": width, **extra}

	return [
		column("group", _(group), "Data", 200),
		column("orders", _("Orders"), "Int", 90),
		column("tonne_km", _("Tonne-km"), "Float", precision=0),
		column("fuel_cost", _("Fuel Cost"), "Currency"),
		column("total_cost", _("Trip Cost"), "Currency"),
		column("total_charge", _("Charged"), "Currency"),
		column("co2e_kg", _("CO2e (kg)"), "Float", precision=1),
		column("intensity", _("g CO2e per Tonne-km"), "Float", 170, precision=1),
	]


def get_chart(rows):
	if not rows:
		return None
	rows = rows[-12:] if len(rows) > 12 and rows[0].group[:2] == "20" else rows[:12]
	return {
		"data": {
			"labels": [row.group for row in rows],
			"datasets": [{"name": _("CO2e (kg)"), "values": [round(row.co2e_kg, 1) for row in rows]}],
		},
		"type": "bar",
		"colors": ["#16794c"],
	}
