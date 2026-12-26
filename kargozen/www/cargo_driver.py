# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import re

import frappe

from kargozen.gps import ID_PATTERN

no_cache = 1


def get_context(context):
	context.no_cache = 1
	key = str(frappe.form_dict.get("key") or "")
	context.order = None
	if re.fullmatch(ID_PATTERN, key):
		context.order = frappe.db.get_value(
			"Cargo Order",
			{"gps_key": key, "docstatus": 1, "status": ["!=", "Delivered"]},
			["origin", "destination", "company"],
			as_dict=True,
		)
	context.key = key if context.order else ""
	return context
