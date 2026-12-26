# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, get_datetime, now_datetime

from kargozen.engine import advisor, learning
from kargozen.engine.planner import Planner
from kargozen.integrations import erpnext_links, eway_bill

ESTIMATE_FIELDS = (
	"trips",
	"total_km",
	"weight_utilisation",
	"volume_utilisation",
	"fuel_type",
	"fuel_uom",
	"fuel_qty",
	"fuel_to_fill",
	"fuel_cost",
	"running_cost",
	"total_cost",
	"co2e_kg",
	"eta",
	"busy_until",
)
NEXT_STATUSES = {
	"Booked": ("In Transit", "On Hold"),
	"In Transit": ("In Transit", "On Hold", "Delivered"),
	"On Hold": ("On Hold", "In Transit"),
	"Delivered": (),
}
BASIS_FIELD = {
	"Kilogram": "total_weight_kg",
	"Cubic Metre": "total_volume_cbm",
	"Kilometre": "distance_km",
	"Package": "total_packages",
}


class CargoOrder(Document):
	def before_insert(self):
		self.status = "Draft"
		self.tracking_no = "CM" + frappe.generate_hash(length=12).upper()

	def validate(self):
		if self.route and not self.distance_km:
			self.update(
				frappe.db.get_value(
					"Cargo Route",
					self.route,
					["origin", "destination", "distance_km", "terrain", "traffic"],
					as_dict=True,
				)
			)
		self.calculate_packages()
		self.validate_trip()
		erpnext_links.validate_references(self)
		self.decide()
		self.calculate_charges()
		# store what is shown, so later changes to a submitted order compare equal
		for doc in (self, *self.get_all_children()):
			self.round_floats_in(doc)

	def calculate_packages(self):
		for row in self.packages:
			if cint(row.qty) <= 0:
				frappe.throw(_("Row {0}: quantity must be more than zero").format(row.idx))
			if flt(row.unit_weight_kg) <= 0:
				frappe.throw(_("Row {0}: enter the weight of one package").format(row.idx))
			sizes = [flt(row.length_cm), flt(row.width_cm), flt(row.height_cm)]
			if all(sizes):
				row.unit_volume_cbm = sizes[0] * sizes[1] * sizes[2] / 1e6
			elif any(sizes):
				frappe.throw(
					_("Row {0}: enter length, width and height, or leave all three empty").format(row.idx)
				)
			row.total_weight_kg = flt(row.unit_weight_kg) * row.qty
			row.total_volume_cbm = flt(row.unit_volume_cbm) * row.qty
		self.total_packages = sum(row.qty for row in self.packages)
		self.total_weight_kg = sum(row.total_weight_kg for row in self.packages)
		self.total_volume_cbm = sum(row.total_volume_cbm for row in self.packages)

	def validate_trip(self):
		if flt(self.distance_km) <= 0:
			frappe.throw(_("Distance must be more than zero"))
		if self.required_by and get_datetime(self.required_by) <= get_datetime(self.pickup_time):
			frappe.throw(_("Deliver Before must be later than Pickup Time"))

	# decision

	def decide(self):
		"""Refresh suggestions and every estimate. Nothing here trusts figures sent by the browser."""
		planner = Planner(self.as_dict())
		result = planner.suggest_trucks()
		options = result["options"]
		self.is_road = frappe.get_cached_value("Cargo Transport Mode", self.transport_mode, "is_road")

		self.set("suggestions", [])
		for option in options:
			self.append("suggestions", {f.fieldname: option.get(f.fieldname) for f in _suggestion_fields()})
		self.decision_note = _summarise(options, result["rejected"])

		choice = None
		if self.is_road:
			choice = self.choose_truck(planner, options)
		else:
			self.truck = self.truck_type = self.driver = self.driver_name = self.hired_vehicle_no = None

		self.set("mode_options", [])
		for option in planner.compare_modes(choice or (options[0] if options else None)):
			self.append(
				"mode_options",
				{
					k: option[k]
					for k in (
						"rank_no",
						"transport_mode",
						"score",
						"total_cost",
						"co2e_kg",
						"transit_hours",
						"note",
					)
				},
			)

		self.clear_estimate()
		if choice:
			self.apply_truck_estimate(choice)
		elif not self.is_road:
			self.apply_mode_estimate(planner)

	def choose_truck(self, planner, options):
		if self.truck_selection == "Automatic":
			best = options[0] if options else {}
			if best.get("truck") != self.truck:
				self.driver = None
			self.truck, self.truck_type = best.get("truck"), best.get("truck_type")
			choice = best or None
		else:
			if self.truck:
				self.truck_type = frappe.db.get_value("Cargo Truck", self.truck, "truck_type")
			if not self.truck_type:
				return None
			choice, reason = planner.assess_choice(self.truck, self.truck_type)
			if not choice:
				message = _("{0} cannot take this load: {1}").format(self.truck or self.truck_type, reason)
				if self._action == "submit":
					frappe.throw(message, title=_("Truck Not Suitable"))
				frappe.msgprint(message, title=_("Truck Not Suitable"), indicator="orange")
		if self.truck:
			self.hired_vehicle_no = None
			if not self.driver:
				self.driver = frappe.db.get_value("Cargo Truck", self.truck, "default_driver")
		self.driver_name = frappe.db.get_value("Driver", self.driver, "full_name") if self.driver else None
		return choice

	def clear_estimate(self):
		for field in (*ESTIMATE_FIELDS, "fuel_qty_spec", "co2e_ttw_kg", "co2e_intensity"):
			self.set(field, None)

	def apply_truck_estimate(self, choice):
		for field in ESTIMATE_FIELDS:
			self.set(field, choice[field])
		self.fuel_qty_spec = choice["base_fuel"]
		self.co2e_ttw_kg = choice["co2_ttw"]
		self.co2e_intensity = choice["co2_intensity"]

	def apply_mode_estimate(self, planner):
		mode = frappe.get_cached_doc("Cargo Transport Mode", self.transport_mode)
		if planner.load_type.is_hazardous and not mode.accepts_hazardous:
			frappe.throw(_("{0} does not accept hazardous goods").format(mode.name))
		figures = planner.mode_figures(mode)
		self.trips = 1
		self.total_km = figures["distance"]
		self.total_cost = self.running_cost = figures["cost"]
		self.co2e_kg = figures["carbon"]
		self.co2e_intensity = figures["carbon"] * 1e6 / (self.total_weight_kg * figures["distance"])
		self.eta = self.busy_until = frappe.utils.add_to_date(
			self.pickup_time, seconds=int(figures["time"] * 3600)
		)

	def calculate_charges(self):
		margin = flt(frappe.db.get_single_value("Kargozen Settings", "target_margin"))
		self.suggested_freight = flt(self.total_cost) * (1 + margin / 100)
		for row in self.services:
			row.charge_basis = frappe.get_cached_value("Cargo Service", row.service, "charge_basis")
			if row.charge_basis == "Tonne-km":
				row.qty = flt(self.total_weight_kg) / 1000 * flt(self.distance_km)
			else:
				row.qty = (
					flt(self.get(BASIS_FIELD[row.charge_basis])) if row.charge_basis in BASIS_FIELD else 1
				)
			row.amount = flt(flt(row.qty) * flt(row.rate), row.precision("amount"))
		self.services_total = sum(flt(row.amount) for row in self.services)
		self.total_charge = flt(self.freight_charge) + self.services_total

	# life cycle

	def before_submit(self):
		if self.is_road:
			if not self.truck_type:
				frappe.throw(_("No suitable truck was found. {0}").format(self.decision_note or ""))
			if self.truck:
				self.lock_and_recheck_truck()
		self.status = "Booked"
		self.billing_status = "Not Billed"
		self.add_event("Booked", self.origin, _("Order booked"))

	def lock_and_recheck_truck(self):
		"""Two dispatchers may book the same truck at the same moment: the second one must wait and look again."""
		frappe.db.get_value("Cargo Truck", self.truck, "name", for_update=True)
		option, reason = Planner(self.as_dict()).assess_choice(self.truck)
		if not option:
			frappe.throw(_("{0} cannot take this load: {1}").format(self.truck, reason))

	def on_submit(self):
		eway_bill.fill_delivery_note(self)

	def on_update_after_submit(self):
		# only when transport details were edited here, so tracking never undoes edits on the Delivery Note
		if any(self.has_value_changed(field) for field in eway_bill.EDITABLE_AFTER_SUBMIT):
			eway_bill.fill_delivery_note(self)

	def on_cancel(self):
		self.db_set("status", "Cancelled")
		self.refresh_truck()

	def on_trash(self):
		frappe.db.delete("Cargo Location Log", {"cargo_order": self.name})
		self.refresh_truck()

	def add_event(self, status, location=None, remarks=None):
		self.append(
			"tracking_events",
			{
				"event_time": now_datetime(),
				"status": status,
				"location": location,
				"remarks": remarks,
				"updated_by": frappe.session.user,
			},
		)
		if location:
			self.current_location = location

	def refresh_truck(self):
		if not self.truck or not frappe.db.exists("Cargo Truck", self.truck):
			return
		status = frappe.db.get_value("Cargo Truck", self.truck, "status")
		on_trip = frappe.db.exists(
			"Cargo Order", {"truck": self.truck, "docstatus": 1, "status": "In Transit"}
		)
		if status in ("Available", "On Trip"):
			frappe.db.set_value("Cargo Truck", self.truck, "status", "On Trip" if on_trip else "Available")
		if self.current_location and self.docstatus == 1:
			frappe.db.set_value("Cargo Truck", self.truck, "current_location", self.current_location)
		learning.update_truck(self.truck)

	@frappe.whitelist()
	def update_tracking(self, status, location=None, remarks=None, actual_km=None, actual_fuel=None):
		self.check_permission("write")
		if self.docstatus != 1:
			frappe.throw(_("Submit the order before tracking it"))
		if status not in NEXT_STATUSES.get(self.status, ()):
			frappe.throw(_("An order that is {0} cannot become {1}").format(_(self.status), _(status)))

		if status == "In Transit" and not self.started_at:
			eway_bill.check_before_start(self)
		self.add_event(status, location or (self.destination if status == "Delivered" else None), remarks)
		self.status = status
		if status == "In Transit" and not self.started_at:
			self.started_at = now_datetime()
		if status == "Delivered":
			self.record_delivery(flt(actual_km), flt(actual_fuel))
		self.save()
		self.refresh_truck()

	def record_delivery(self, actual_km, actual_fuel):
		if actual_km < 0 or actual_fuel < 0:
			frappe.throw(_("Actual distance and fuel cannot be negative"))
		self.delivered_at = now_datetime()
		self.delivered_on_time = cint(
			not self.required_by or self.delivered_at <= get_datetime(self.required_by)
		)
		self.actual_km = actual_km
		if not (self.is_road and actual_fuel):
			return
		self.actual_fuel = actual_fuel
		factors = frappe.db.get_value("Cargo Fuel Type", self.fuel_type, ["ttw_factor", "wtt_factor"])
		self.actual_co2e_kg = actual_fuel * sum(flt(f) for f in factors)
		self.fuel_variance = (actual_fuel / self.fuel_qty - 1) * 100 if self.fuel_qty else 0
		self.fuel_ratio = learning.fuel_ratio(actual_fuel, actual_km, self.fuel_qty_spec, self.total_km)
		if self.fuel_ratio is None:
			frappe.msgprint(
				_(
					"Actual fuel is far from what is possible for this trip, so it was saved but not learned from. Please check the figure."
				),
				indicator="orange",
			)

	@frappe.whitelist()
	def eway_bill_status(self):
		self.check_permission("read")
		return eway_bill.get_status(self)

	@frappe.whitelist()
	def ask_advisor(self):
		self.check_permission("write")
		if self.is_new():
			frappe.throw(_("Save the order first"))
		advice = advisor.ask(self)
		self.db_set("ai_advice", advice)
		return advice


def _suggestion_fields():
	return [
		f
		for f in frappe.get_meta("Cargo Truck Suggestion").fields
		if f.fieldtype not in ("Column Break", "Section Break")
	]


def _summarise(options, rejected):
	lines = []
	if options and options[0]["is_hire"]:
		lines.append(_("None of your own trucks can take this load, so these are truck types to hire."))
	elif not options:
		lines.append(_("No truck or truck type can take this load."))
	lines += [f"{r['truck'] or r['truck_type']}: {r['reason']}" for r in rejected[:20]]
	return "\n".join(lines)


@frappe.whitelist()
def make_sales_invoice(source_name):
	order = frappe.get_doc("Cargo Order", source_name)
	order.check_permission("read")
	frappe.has_permission("Sales Invoice", "create", throw=True)
	if order.docstatus != 1:
		frappe.throw(_("Submit the order before billing it"))
	existing = frappe.db.get_value("Sales Invoice", {"cargo_order": order.name, "docstatus": ["<", 2]})
	if existing:
		frappe.throw(_("Sales Invoice {0} already exists for this order").format(existing))
	if not flt(order.total_charge):
		frappe.throw(_("This order has no charges to bill"))

	invoice = frappe.new_doc("Sales Invoice")
	invoice.customer = order.customer
	invoice.company = order.company
	invoice.currency = frappe.get_cached_value("Company", order.company, "default_currency")
	invoice.cargo_order = order.name
	trip = f"{order.origin} - {order.destination}"
	if flt(order.freight_charge):
		item = frappe.db.get_single_value("Kargozen Settings", "freight_item")
		if not item:
			frappe.throw(_("Set the Freight Item in Kargozen Settings"))
		_add_item(invoice, item, 1, order.freight_charge, _("Freight for {0}, {1}").format(order.name, trip))
	for row in order.services:
		if not row.item:
			frappe.throw(_("Service {0} has no Billing Item").format(row.service))
		_add_item(invoice, row.item, row.qty, row.rate, f"{row.service}, {order.name}")
	invoice.run_method("set_missing_values")
	invoice.run_method("calculate_taxes_and_totals")
	return invoice


def _add_item(invoice, item, qty, rate, description):
	invoice.append(
		"items",
		{"item_code": item, "qty": qty, "rate": rate, "price_list_rate": rate, "description": description},
	)


def update_billing_status(doc, method=None):
	"""Sales Invoice on_submit and on_cancel."""
	if doc.get("cargo_order"):
		status = "Billed" if doc.docstatus == 1 and not doc.is_return else "Not Billed"
		frappe.db.set_value("Cargo Order", doc.cargo_order, "billing_status", status)
