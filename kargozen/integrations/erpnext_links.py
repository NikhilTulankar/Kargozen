# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

"""Sales Order -> Cargo Order -> Delivery Note, or Delivery Note -> Cargo Order."""

import math
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt

EPS = 1e-6


# from ERPNext to a cargo order


@frappe.whitelist()
def make_cargo_order(source_name: str, target_doc: str | dict | None = None):
	"""From a submitted Sales Order: everything not yet delivered or planned on another cargo order."""
	order = frappe.get_doc("Sales Order", source_name)
	order.check_permission("read")
	if order.docstatus != 1 or order.status in ("Closed", "On Hold"):
		frappe.throw(_("The Sales Order must be submitted and open"))
	planned = get_planned_qty([row.name for row in order.items])
	rows = []
	for row in order.items:
		pending = flt(row.qty) - flt(row.delivered_qty) - planned.get(row.name, 0)
		if pending > EPS and not row.delivered_by_supplier:
			rows.append((row, pending, {"so_detail": row.name}))
	if not rows:
		frappe.throw(
			_("Everything on this Sales Order is already delivered, or planned on another cargo order")
		)
	cargo = _new_cargo_order(order, rows)
	cargo.sales_order = order.name
	if order.delivery_date and frappe.utils.getdate(order.delivery_date) >= frappe.utils.getdate():
		cargo.required_by = f"{order.delivery_date} 23:59:00"
	return cargo


@frappe.whitelist()
def make_cargo_order_from_delivery_note(source_name: str, target_doc: str | dict | None = None):
	note = frappe.get_doc("Delivery Note", source_name)
	note.check_permission("read")
	if note.docstatus == 2 or note.is_return:
		frappe.throw(_("A cancelled or return Delivery Note cannot be shipped"))
	existing = frappe.db.get_value("Cargo Order", {"delivery_note": note.name, "docstatus": ["<", 2]})
	if existing:
		frappe.throw(_("Cargo Order {0} already exists for this Delivery Note").format(existing))
	rows = [(row, flt(row.qty), {"dn_detail": row.name}) for row in note.items if flt(row.qty) > 0]
	cargo = _new_cargo_order(note, rows)
	cargo.delivery_note = note.name
	orders = {row.against_sales_order for row in note.items if row.against_sales_order}
	cargo.sales_order = orders.pop() if len(orders) == 1 else None
	return cargo


def _new_cargo_order(source, rows):
	cargo = frappe.new_doc("Cargo Order")
	cargo.update(
		{
			"customer": source.customer,
			"customer_name": source.customer_name,
			"company": source.company,
			"customer_reference": source.get("po_no"),
			"origin": _place(source.get("dispatch_address_name") or source.get("company_address")),
			"destination": _place(source.get("shipping_address_name") or source.get("customer_address")),
		}
	)
	route = frappe.db.get_value(
		"Cargo Route",
		{"origin": cargo.origin, "destination": cargo.destination},
		["name", "distance_km", "terrain", "traffic"],
		as_dict=True,
	)
	if cargo.origin and cargo.destination and route:
		cargo.update({"route": route.name, **{k: route[k] for k in ("distance_km", "terrain", "traffic")}})
	elif source.get("distance"):
		cargo.distance_km = source.distance

	load_types = set()
	for row, qty, reference in rows:
		item = frappe.get_cached_doc("Item", row.item_code)
		if not item.is_stock_item and not frappe.db.exists("Product Bundle", {"new_item_code": item.name}):
			continue
		load_types.add(item.get("cargo_load_type"))
		cargo.append("packages", {**_package(item, row, qty), **reference})
	if not cargo.packages:
		frappe.throw(_("There are no goods to ship: every item is a service"))
	if len(load_types) == 1:
		cargo.load_type = load_types.pop()
	return cargo


def _package(item, row, qty):
	"""How many packages the goods fill, from the package details on the Item."""
	conversion = flt(row.conversion_factor) or 1
	units = flt(item.get("cargo_units_per_package")) or 1
	return {
		"description": row.item_name or item.item_name,
		"item_code": item.name,
		"goods_qty": qty,
		"goods_uom": row.uom,
		"qty_per_package": units / conversion,
		"qty": max(math.ceil(qty * conversion / units - EPS), 1),
		"unit_weight_kg": _weight_in_kg(item) * units,
		"length_cm": flt(item.get("cargo_length_cm")),
		"width_cm": flt(item.get("cargo_width_cm")),
		"height_cm": flt(item.get("cargo_height_cm")),
		"stackable": 0 if cint(item.get("cargo_not_stackable")) else 1,
		"rotatable": 1,
	}


def _weight_in_kg(item):
	if not flt(item.weight_per_unit):
		return 0
	if (item.weight_uom or "Kg") == "Kg":
		return flt(item.weight_per_unit)
	from erpnext.stock.doctype.item.item import get_uom_conv_factor

	return flt(item.weight_per_unit) * flt(get_uom_conv_factor(item.weight_uom, "Kg"))


def _place(address):
	return frappe.db.get_value("Address", address, "city") if address else None


def get_planned_qty(so_details, exclude=None):
	"""Quantity on open cargo orders that no submitted Delivery Note has taken over yet."""
	if not so_details:
		return {}
	row, order, note = (frappe.qb.DocType(d) for d in ("Cargo Order Item", "Cargo Order", "Delivery Note"))
	query = (
		frappe.qb.from_(row)
		.join(order)
		.on(order.name == row.parent)
		.left_join(note)
		.on(note.name == order.delivery_note)
		.select(row.so_detail, row.goods_qty)
		.where(row.so_detail.isin(so_details) & (order.docstatus < 2))
		.where(note.name.isnull() | (note.docstatus == 0))
	)
	if exclude:
		query = query.where(order.name != exclude)
	planned = defaultdict(float)
	for so_detail, qty in query.run():
		planned[so_detail] += flt(qty)
	return planned


def validate_references(cargo):
	"""The goods on a cargo order cannot exceed what its Sales Order or Delivery Note still has to ship."""
	if cargo.sales_order:
		customer, company, docstatus = frappe.db.get_value(
			"Sales Order", cargo.sales_order, ["customer", "company", "docstatus"]
		)
		if (customer, company) != (cargo.customer, cargo.company):
			frappe.throw(_("Customer and company must match {0}").format(cargo.sales_order))
		if docstatus != 1:
			frappe.throw(_("{0} is not submitted").format(cargo.sales_order))
	if cargo.is_new() and cargo.delivery_note and not cargo.amended_from:
		other = frappe.db.get_value(
			"Cargo Order",
			{"delivery_note": cargo.delivery_note, "docstatus": ["<", 2], "name": ["!=", cargo.name]},
		)
		if other:
			frappe.throw(_("Cargo Order {0} already exists for this Delivery Note").format(other))

	goods = defaultdict(float)
	for row in cargo.packages:
		if row.so_detail:
			goods[row.so_detail] += flt(row.goods_qty)
	if not goods or cargo.delivery_note:
		return
	planned = get_planned_qty(list(goods), exclude=cargo.name)
	for row in frappe.get_all(
		"Sales Order Item",
		filters={"name": ["in", list(goods)]},
		fields=["name", "parent", "item_code", "qty", "delivered_qty"],
	):
		if row.parent != cargo.sales_order:
			frappe.throw(_("Item {0} does not belong to {1}").format(row.item_code, cargo.sales_order))
		pending = flt(row.qty) - flt(row.delivered_qty) - planned.get(row.name, 0)
		if goods[row.name] > pending + EPS:
			frappe.throw(
				_("Item {0}: {1} planned here, but only {2} left to ship on {3}").format(
					row.item_code, flt(goods[row.name], 3), flt(pending, 3), cargo.sales_order
				)
			)


# from a cargo order to a Delivery Note


@frappe.whitelist()
def make_delivery_note(source_name: str, target_doc: str | dict | None = None):
	"""ERPNext's own Sales Order mapping, limited to the goods on this cargo order, plus transport details."""
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note as from_sales_order

	from kargozen.integrations.eway_bill import get_transport_values

	cargo = frappe.get_doc("Cargo Order", source_name)
	cargo.check_permission("read")
	frappe.has_permission("Delivery Note", "create", throw=True)
	if cargo.docstatus != 1:
		frappe.throw(_("Submit the cargo order first"))
	existing = cargo.delivery_note or frappe.db.get_value(
		"Delivery Note", {"cargo_order": cargo.name, "docstatus": ["<", 2]}
	)
	if existing:
		frappe.throw(_("Delivery Note {0} already exists for this cargo order").format(existing))
	if not cargo.sales_order:
		frappe.throw(_("Only a cargo order made from a Sales Order can create a Delivery Note"))

	goods = defaultdict(float)
	for row in cargo.packages:
		if row.so_detail and flt(row.goods_qty) > 0:
			goods[row.so_detail] += flt(row.goods_qty)
	if not goods:
		frappe.throw(_("The packages are not linked to items of the Sales Order"))

	note = from_sales_order(cargo.sales_order, kwargs={"filtered_children": list(goods)})
	note.items = [row for row in note.items if row.so_detail in goods]
	if not note.items:
		frappe.throw(_("These goods are already delivered"))
	for index, row in enumerate(note.items, 1):
		row.idx = index
		row.qty = min(flt(row.qty), goods[row.so_detail])
		row.stock_qty = row.qty * (flt(row.conversion_factor) or 1)
	note.cargo_order = cargo.name
	note.run_method("calculate_taxes_and_totals")
	note.update(get_transport_values(cargo, note.meta))
	return note


def on_delivery_note_validate(doc, method=None):
	if not doc.get("cargo_order") or doc.docstatus == 2:
		return
	order = frappe.db.get_value(
		"Cargo Order", doc.cargo_order, ["customer", "docstatus", "delivery_note"], as_dict=True
	)
	if not order or order.docstatus != 1 or order.customer != doc.customer:
		frappe.throw(_("Cargo Order {0} is not open for this customer").format(doc.cargo_order))
	if order.delivery_note and order.delivery_note != doc.name:
		frappe.throw(
			_("Cargo Order {0} already has Delivery Note {1}").format(doc.cargo_order, order.delivery_note)
		)


def on_delivery_note_change(doc, method=None):
	"""Runs on save and on db_set, which is how India Compliance stores the e-way bill number."""
	if not doc.get("cargo_order") or doc.docstatus == 2:
		return
	values = {"delivery_note": doc.name}
	if doc.has_value_changed("ewaybill") or doc.get("ewaybill"):
		values["ewaybill"] = doc.get("ewaybill")
	current = frappe.db.get_value("Cargo Order", doc.cargo_order, list(values), as_dict=True)
	if current and any((current[k] or None) != (values[k] or None) for k in values):
		frappe.db.set_value("Cargo Order", doc.cargo_order, values)


def unlink_delivery_note(doc, method=None):
	if doc.get("cargo_order"):
		frappe.db.set_value(
			"Cargo Order",
			{"name": doc.cargo_order, "delivery_note": doc.name},
			{"delivery_note": None, "ewaybill": None},
		)


def link_back(cargo):
	"""Cargo order made from an existing Delivery Note."""
	frappe.db.set_value("Delivery Note", cargo.delivery_note, "cargo_order", cargo.name)


def add_to_dashboard(data):
	data.setdefault("transactions", []).append({"label": _("Cargo"), "items": ["Cargo Order"]})
	return data
