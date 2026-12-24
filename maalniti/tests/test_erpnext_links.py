# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

"""Sales Order -> Cargo Order -> Delivery Note -> e-way bill, against real ERPNext documents."""

import json
import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from maalniti.integrations.erpnext_links import (
	make_cargo_order,
	make_cargo_order_from_delivery_note,
	make_delivery_note,
)
from maalniti.setup.demo import load_demo_data

HAS_INDIA_COMPLIANCE = "india_compliance" in frappe.get_installed_apps()
# published sample GSTINs, as used by India Compliance's own tests
COMPANY_GSTIN, CUSTOMER_GSTIN = "24AAQCA8719H1ZC", "24AANFA2641L1ZF"


class TestERPNextLinks(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.company = frappe.db.get_value("Company", {}, order_by="creation")
		cls.warehouse = frappe.db.get_value(
			"Warehouse", {"company": cls.company, "is_group": 0, "warehouse_name": "Stores"}
		)
		frappe.db.delete("Cargo Order")
		frappe.db.delete("Cargo Order Item")
		frappe.db.set_value("Cargo Truck", {"name": ["not like", "DEMO-%"]}, "status", "Inactive")
		load_demo_data()
		suffix = frappe.generate_hash(length=6)
		cls.customer = cls.insert(
			"Customer",
			customer_name=f"MaalNiti Buyer {suffix}",
			gst_category="Registered Regular",
			gstin=CUSTOMER_GSTIN,
		).name
		cls.customer_address = cls.address(
			"Buyer", "Pune", "Customer", cls.customer, CUSTOMER_GSTIN, "380015"
		)
		cls.company_address = cls.address("Depot", "Mumbai", "Company", cls.company, COMPANY_GSTIN, "380001")
		cls.item = cls.insert(
			"Item",
			item_code=f"MaalNiti Mixer {suffix}",
			item_group="Products",
			stock_uom="Nos",
			is_stock_item=1,
			gst_hsn_code="85094010",
			weight_per_unit=2500,
			weight_uom="Gram",
			cargo_units_per_package=8,
			cargo_length_cm=60,
			cargo_width_cm=40,
			cargo_height_cm=40,
			cargo_load_type="General Cargo",
		).name
		receipt = frappe.new_doc("Stock Entry")
		receipt.update(
			{"stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": cls.company}
		)
		receipt.append(
			"items", {"item_code": cls.item, "qty": 1000, "t_warehouse": cls.warehouse, "basic_rate": 500}
		)
		receipt.insert().submit()

	@staticmethod
	def insert(doctype, **values):
		values = {k: v for k, v in values.items() if k == "doctype" or frappe.get_meta(doctype).has_field(k)}
		return frappe.get_doc({"doctype": doctype, **values}).insert()

	@classmethod
	def address(cls, title, city, link_doctype, link_name, gstin, pincode):
		return cls.insert(
			"Address",
			address_title=f"{title} {frappe.generate_hash(length=5)}",
			address_type="Billing",
			address_line1="1 Market Road",
			city=city,
			state="Gujarat",
			country="India",
			pincode=pincode,
			gstin=gstin,
			gst_category="Registered Regular",
			links=[{"link_doctype": link_doctype, "link_name": link_name}],
		).name

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("links")

	def tearDown(self):
		frappe.db.rollback(save_point="links")
		frappe.clear_document_cache("MaalNiti Settings", "MaalNiti Settings")
		super().tearDown()

	def sales_order(self, qty=100):
		order = frappe.new_doc("Sales Order")
		order.update(
			{
				"customer": self.customer,
				"company": self.company,
				"delivery_date": add_days(today(), 5),
				"customer_address": self.customer_address,
				"shipping_address_name": self.customer_address,
				"company_address": self.company_address,
			}
		)
		order.append(
			"items",
			{
				"item_code": self.item,
				"qty": qty,
				"rate": 900,
				"warehouse": self.warehouse,
				"delivery_date": add_days(today(), 5),
			},
		)
		if HAS_INDIA_COMPLIANCE:
			order.taxes_and_charges = frappe.db.get_value(
				"Sales Taxes and Charges Template",
				{"company": self.company, "name": ["like", "Output GST In-state%"]},
			)
			if order.taxes_and_charges:
				order.set_taxes()
		order.insert().submit()
		return order

	def cargo(self, order, submit=True):
		cargo = make_cargo_order(order.name)
		cargo.insert()
		if submit:
			cargo.submit()
		return cargo

	def test_sales_order_fills_cargo_order(self):
		order = self.sales_order(100)
		cargo = self.cargo(order, submit=False)
		row = cargo.packages[0]
		# 8 mixers of 2.5 kg to a carton: 100 mixers need 13 cartons of 20 kg
		self.assertEqual((row.qty, row.unit_weight_kg, row.goods_qty), (13, 20, 100))
		self.assertEqual((cargo.origin, cargo.destination, cargo.route), ("Mumbai", "Pune", "Mumbai - Pune"))
		self.assertEqual(
			(cargo.load_type, cargo.sales_order, cargo.customer), ("General Cargo", order.name, self.customer)
		)
		self.assertTrue(cargo.truck)

	def test_one_order_split_over_two_trips(self):
		order = self.sales_order(100)
		first = make_cargo_order(order.name)
		first.packages[0].update({"qty": 5, "goods_qty": 40})
		first.insert().submit()
		second = make_cargo_order(order.name)
		self.assertEqual(second.packages[0].goods_qty, 60)
		second.packages[0].goods_qty = 61
		self.assertRaises(frappe.ValidationError, second.insert)
		second.packages[0].goods_qty = 60
		second.insert().submit()
		self.assertRaises(frappe.ValidationError, make_cargo_order, order.name)

		for cargo, qty in ((first, 40), (second, 60)):
			note = make_delivery_note(cargo.name)
			self.assertEqual([row.qty for row in note.items], [qty])
			note.insert().submit()
		order.reload()
		self.assertEqual(order.per_delivered, 100)

	def test_delivery_note_gets_transport_details(self):
		cargo = self.cargo(self.sales_order())
		note = make_delivery_note(cargo.name)
		self.assertAlmostEqual(note.net_total, 90000)
		note.insert()
		cargo.reload()
		self.assertEqual(cargo.delivery_note, note.name)
		self.assertEqual(note.vehicle_no, cargo.truck.replace("-", ""))
		self.assertRaises(frappe.ValidationError, make_delivery_note, cargo.name)
		if HAS_INDIA_COMPLIANCE:
			self.assertEqual(
				(note.distance, note.mode_of_transport, note.gst_vehicle_type), (150, "Road", "Regular")
			)
		note.submit()
		note.cancel()
		cargo.reload()
		self.assertFalse(cargo.delivery_note)

	def test_from_submitted_delivery_note(self):
		order = self.sales_order(16)
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note as erpnext_note

		note = erpnext_note(order.name).insert()
		note.submit()
		cargo = make_cargo_order_from_delivery_note(note.name)
		self.assertEqual((cargo.packages[0].qty, cargo.sales_order), (2, order.name))
		cargo.insert().submit()
		note.reload()
		self.assertEqual((note.cargo_order, note.vehicle_no), (cargo.name, cargo.truck.replace("-", "")))
		# a manual correction on the note survives tracking
		note.db_set("vehicle_no", "MH12AB1234")
		cargo.reload()
		cargo.update_tracking("In Transit")
		self.assertEqual(frappe.db.get_value("Delivery Note", note.name, "vehicle_no"), "MH12AB1234")

	def test_hired_vehicle_change_reaches_delivery_note(self):
		frappe.db.set_value("Cargo Truck", {}, "status", "Under Maintenance")
		cargo = self.cargo(self.sales_order())
		self.assertFalse(cargo.truck)
		note = make_delivery_note(cargo.name).insert()
		cargo.reload()
		cargo.hired_vehicle_no = "mh 14 gt 9087"
		cargo.lr_no = "LR-55"
		cargo.save()
		note.reload()
		self.assertEqual((note.vehicle_no, note.lr_no), ("MH14GT9087", "LR-55"))

	def test_status_lists_what_is_missing(self):
		cargo = self.cargo(self.sales_order())
		status = cargo.eway_bill_status()
		self.assertFalse(status["ready"])
		self.assertIn("Create the Delivery Note", status["missing"])

	@unittest.skipUnless(HAS_INDIA_COMPLIANCE, "India Compliance is not installed")
	def test_eway_bill_json(self):
		from india_compliance.gst_india.utils.e_waybill import generate_e_waybill_json

		settings = frappe.get_single("GST Settings")
		settings.db_set(
			{
				"enable_e_waybill": 1,
				"enable_e_waybill_from_dn": 1,
				"e_waybill_threshold": 50000,
				"sandbox_mode": 0,
			}
		)
		frappe.clear_document_cache("GST Settings", "GST Settings")
		cargo = self.cargo(self.sales_order())
		note = make_delivery_note(cargo.name)
		note.insert()
		cargo.reload()
		self.assertEqual(cargo.eway_bill_status()["missing"], [f"Submit Delivery Note {note.name}"])
		note.submit()
		cargo.reload()
		self.assertEqual(cargo.eway_bill_status()["missing"], [])

		values = {k: note.get(k) for k in ("vehicle_no", "distance", "mode_of_transport", "gst_vehicle_type")}
		data = json.loads(
			generate_e_waybill_json(
				"Delivery Note", note.name, json.dumps({**values, "sub_supply_type": "Supply"})
			)
		)
		bill = data["billLists"][0]
		self.assertEqual(bill["vehicleNo"], cargo.truck.replace("-", ""))
		self.assertEqual((int(bill["transDistance"]), int(bill["transMode"])), (150, 1))
		self.assertEqual((bill["userGstin"], bill["toGstin"]), (COMPANY_GSTIN, CUSTOMER_GSTIN))
		self.assertEqual(bill["itemList"][0]["quantity"], 100)

		# leaving without the bill
		frappe.db.set_single_value("MaalNiti Settings", "ewaybill_check", "Stop")
		self.assertRaises(frappe.ValidationError, cargo.update_tracking, "In Transit")
		# India Compliance stores the number with db_set
		note.reload()
		note.db_set("ewaybill", "321012345678")
		cargo.reload()
		self.assertEqual(cargo.ewaybill, "321012345678")
		cargo.update_tracking("In Transit")
		self.assertEqual(cargo.status, "In Transit")
		# the vehicle on an issued bill is not changed silently
		cargo.lr_no = "LATE-1"
		cargo.save()
		self.assertFalse(frappe.db.get_value("Delivery Note", note.name, "lr_no"))

	@unittest.skipUnless(HAS_INDIA_COMPLIANCE, "India Compliance is not installed")
	def test_eway_bill_from_sales_invoice(self):
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice
		from india_compliance.gst_india.utils.e_waybill import generate_e_waybill_json

		frappe.get_single("GST Settings").db_set({"enable_e_waybill": 1, "sandbox_mode": 0})
		frappe.clear_document_cache("GST Settings", "GST Settings")
		cargo = self.cargo(self.sales_order())
		note = make_delivery_note(cargo.name).insert()
		note.submit()
		invoice = make_sales_invoice(note.name).insert()
		self.assertEqual((invoice.vehicle_no, invoice.distance), (cargo.truck.replace("-", ""), 150))
		self.assertFalse(invoice.cargo_order)  # that link is for freight billing
		invoice.submit()
		cargo.reload()
		self.assertEqual(cargo.eway_bill_status()["sales_invoice"], invoice.name)
		bill = json.loads(generate_e_waybill_json("Sales Invoice", invoice.name))["billLists"][0]
		self.assertEqual((bill["docType"], bill["subSupplyType"]), ("INV", 1))
		self.assertEqual((bill["vehicleNo"], int(bill["transDistance"])), (invoice.vehicle_no, 150))
		invoice.reload()
		invoice.db_set("ewaybill", "321012345679")
		note.reload()
		note.db_set("lr_no", "X1")  # an unrelated change on the note must not wipe the number
		cargo.reload()
		self.assertEqual(cargo.ewaybill, "321012345679")
