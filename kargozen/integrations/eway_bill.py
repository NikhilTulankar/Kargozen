# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

"""Prepares the Delivery Note and Sales Invoice for the e-way bill.

The bill itself is made by India Compliance, through the GST API or as a JSON file for the government portal:
from the Sales Invoice for a sale (Tax Invoice), or from the Delivery Note for goods sent without one
(Delivery Challan). This module fills the transport fields it reads, says what is still missing, and keeps
a truck from leaving unnoticed without a bill.
"""

import math
import re

import frappe
from frappe import _
from frappe.utils import flt, get_link_to_form

from kargozen.integrations.erpnext_links import link_back

EDITABLE_AFTER_SUBMIT = ("driver", "hired_vehicle_no", "transporter", "is_odc", "lr_no", "lr_date")
MAX_DISTANCE = 4000  # the portal accepts no more


def clean_vehicle_no(value):
	return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def get_transport_values(cargo, note_meta) -> dict:
	mode = frappe.db.get_value("Cargo Transport Mode", cargo.transport_mode, "gst_mode") or (
		"Road" if cargo.is_road else None
	)
	values = {
		"vehicle_no": clean_vehicle_no(cargo.truck or cargo.hired_vehicle_no) if cargo.is_road else None,
		"driver": cargo.driver,
		"driver_name": cargo.driver_name,
		"transporter": cargo.transporter,
		"transporter_name": cargo.transporter_name,
		"lr_no": cargo.lr_no,
		"lr_date": cargo.lr_date,
		# the remaining fields exist only with India Compliance
		"distance": min(math.ceil(flt(cargo.distance_km)), MAX_DISTANCE),
		"mode_of_transport": mode,
		"gst_vehicle_type": "Over Dimensional Cargo (ODC)" if cargo.is_odc else "Regular",
		"gst_transporter_id": (
			frappe.db.get_value("Supplier", cargo.transporter, "gst_transporter_id")
			if cargo.transporter and frappe.get_meta("Supplier").has_field("gst_transporter_id")
			else None
		),
	}
	return {field: value for field, value in values.items() if note_meta.has_field(field)}


def fill_delivery_note(cargo):
	"""Copy the truck to the linked Delivery Note, and to an invoice already made from it."""
	if not cargo.delivery_note:
		return
	note = frappe.get_doc("Delivery Note", cargo.delivery_note)
	if note.docstatus == 2:
		return
	if note.get("cargo_order") != cargo.name:
		link_back(cargo)
		note.reload()
	_fill(note, cargo)
	if invoice := get_goods_invoice(note.name):
		_fill(frappe.get_doc("Sales Invoice", invoice), cargo)


def _fill(doc, cargo):
	values = get_transport_values(cargo, doc.meta)
	changed = {k: v for k, v in values.items() if str(doc.get(k) or "") != str(v or "")}
	if not changed:
		return
	if doc.get("ewaybill"):
		frappe.msgprint(
			_(
				"{0} already has e-way bill {1}, so its transport details were not changed. Use e-Waybill > Update Vehicle Info there."
			).format(get_link_to_form(doc.doctype, doc.name), doc.ewaybill),
			indicator="orange",
		)
		return
	doc.check_permission("write")
	doc.db_set(changed)


def get_goods_invoice(delivery_note):
	"""The invoice that sells the goods of this Delivery Note, and of no other one."""
	rows = frappe.get_all(
		"Sales Invoice Item",
		filters={"delivery_note": delivery_note, "docstatus": ["<", 2]},
		pluck="parent",
		distinct=True,
	)
	for invoice in rows:
		notes = frappe.get_all(
			"Sales Invoice Item",
			filters={"parent": invoice, "delivery_note": ["is", "set"]},
			pluck="delivery_note",
		)
		if set(notes) == {delivery_note}:
			return invoice
	return None


def fill_new_invoice(doc, method=None):
	"""Sales Invoice before_insert: take the truck over from the Delivery Note it bills."""
	cargo = _cargo_of_invoice(doc)
	if not cargo:
		return
	for field, value in get_transport_values(cargo, doc.meta).items():
		# mode and vehicle type arrive with defaults, so an empty check alone would skip them
		if value and (not doc.get(field) or field in ("mode_of_transport", "gst_vehicle_type")):
			doc.set(field, value)


def on_invoice_change(doc, method=None):
	"""Bring the e-way bill number from the invoice to the cargo order."""
	if doc.docstatus == 2 or not doc.meta.has_field("ewaybill"):
		return
	cargo = _cargo_of_invoice(doc)
	if not cargo:
		return
	number = doc.ewaybill or frappe.db.get_value("Delivery Note", cargo.delivery_note, "ewaybill")
	if (cargo.ewaybill or None) != (number or None):
		frappe.db.set_value("Cargo Order", cargo.name, "ewaybill", number)


def _cargo_of_invoice(doc):
	notes = {row.get("delivery_note") for row in doc.get("items") if row.get("delivery_note")}
	if len(notes) != 1:
		return None
	name = frappe.db.get_value("Cargo Order", {"delivery_note": notes.pop(), "docstatus": 1})
	return frappe.get_doc("Cargo Order", name) if name else None


def is_available():
	return "india_compliance" in frappe.get_installed_apps()


def get_status(cargo) -> dict:
	"""What still stands between this order and an e-way bill."""
	missing = []
	note = frappe.get_doc("Delivery Note", cargo.delivery_note) if cargo.delivery_note else None
	invoice = get_goods_invoice(note.name) if note else None
	result = {
		"ready": True,
		"ewaybill": cargo.ewaybill,
		"delivery_note": note.name if note else None,
		"sales_invoice": invoice,
		"from_delivery_note": False,
		"missing": missing,
	}
	if cargo.ewaybill:
		return result

	if not is_available():
		missing.append(_("Install the India Compliance app, which makes the e-way bill"))
	else:
		settings = frappe.get_cached_doc("GST Settings")
		if not settings.enable_e_waybill:
			missing.append(_("Turn on e-Waybill in GST Settings"))
		result["from_delivery_note"] = bool(settings.enable_e_waybill_from_dn)

	if not note:
		missing.append(_("Create the Delivery Note"))
	else:
		if note.docstatus == 0:
			missing.append(_("Submit Delivery Note {0}").format(note.name))
		if not note.company_address:
			missing.append(_("Company Address on the Delivery Note"))
		if not note.customer_address:
			missing.append(_("Customer Address on the Delivery Note"))
		if note.meta.has_field("company_gstin") and not note.company_gstin:
			missing.append(_("Company GSTIN on the company address"))
		if note.meta.has_field("billing_address_gstin"):
			without_hsn = [row.item_code for row in note.items if not row.get("gst_hsn_code")]
			if without_hsn:
				missing.append(_("HSN code for {0}").format(", ".join(sorted(set(without_hsn)))))
		missing += _missing_transport(note)
	result["ready"] = not missing
	return result


def _missing_transport(note):
	if note.get("gst_transporter_id"):
		return []  # the transporter may add the vehicle
	mode = note.get("mode_of_transport") or "Road"
	missing = []
	if mode in ("Road", "Ship") and not note.vehicle_no:
		missing.append(_("Vehicle number (truck or hired vehicle)"))
	if mode in ("Rail", "Air", "Ship") and not note.lr_no:
		missing.append(_("Transport receipt number for {0}").format(_(mode)))
	return missing


def is_required(note) -> bool:
	"""By value only. State rules and exempt goods are for the user to judge, so this drives a reminder."""
	if not is_available():
		return False
	settings = frappe.get_cached_doc("GST Settings")
	if not settings.enable_e_waybill:
		return False
	return flt(note.base_rounded_total or note.base_grand_total) >= flt(settings.e_waybill_threshold)


def check_before_start(cargo):
	action = frappe.db.get_single_value("Kargozen Settings", "ewaybill_check") or "Warn"
	if action == "Ignore" or not cargo.delivery_note or cargo.ewaybill:
		return
	note = frappe.get_doc("Delivery Note", cargo.delivery_note)
	if not is_required(note):
		return
	message = _("{0} has no e-way bill yet.").format(get_link_to_form("Delivery Note", note.name))
	if action == "Stop":
		frappe.throw(message, title=_("E-way Bill Missing"))
	frappe.msgprint(message, title=_("E-way Bill Missing"), indicator="orange")
