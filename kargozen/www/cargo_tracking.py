# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import re

import frappe

no_cache = 1


def get_context(context):
	context.no_cache = 1
	context.show_sidebar = False
	number = (frappe.form_dict.get("no") or "").strip().upper()
	context.number = number
	context.order = get_public_status(number) if re.fullmatch(r"CM[0-9A-Z]{12}", number) else None
	return context


def get_public_status(number):
	"""Only what a consignee needs. Prices, customer, driver and staff names stay private."""
	name = frappe.db.get_value("Cargo Order", {"tracking_no": number, "docstatus": 1})
	if not name:
		return None
	doc = frappe.get_doc("Cargo Order", name)
	return {
		"status": doc.status,
		"origin": doc.origin,
		"destination": doc.destination,
		"mode": doc.transport_mode,
		"packages": doc.total_packages,
		"eta": frappe.utils.format_datetime(doc.eta) if doc.eta and doc.status != "Delivered" else None,
		"delivered_at": frappe.utils.format_datetime(doc.delivered_at) if doc.delivered_at else None,
		"co2e": round(doc.actual_co2e_kg or doc.co2e_kg or 0, 1),
		"events": [
			{
				"time": frappe.utils.format_datetime(row.event_time),
				"status": row.status,
				"location": row.location,
				"remarks": row.remarks,
			}
			for row in reversed(doc.tracking_events)
		],
	}
