# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime, today

from kargozen.api import plan_load
from kargozen.kargozen.doctype.cargo_order.cargo_order import make_sales_invoice
from kargozen.setup.demo import SAC, load_demo_data
from kargozen.www.cargo_tracking import clean_number, get_public_status, resolve

IGNORE_TEST_RECORD_DEPENDENCIES = [
	"Sales Order", "Delivery Note", "Supplier", "Customer", "Company", "Item", "Driver", "Employee", "Vehicle", "UOM", "User",
	"Cargo Route", "Cargo Load Type", "Cargo Transport Mode", "Cargo Truck", "Cargo Truck Type",
	"Cargo Fuel Type", "Cargo Route Mode", "Cargo Service", "Cargo Body Type", "Cargo Order",
]  # fmt: skip


class TestCargoOrder(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = frappe.db.get_value("Company", {}, order_by="creation")
		if not cls.company:
			raise RuntimeError("Finish the ERPNext setup wizard on the test site first")
		frappe.db.delete("Cargo Order")
		# only the demo fleet takes part, so the expected winners are known
		frappe.db.set_value("Cargo Truck", {"name": ["not like", "DEMO-%"]}, "status", "Inactive")
		load_demo_data()
		if frappe.get_meta("Item").has_field("gst_hsn_code"):
			for item, code in SAC.items():
				frappe.db.set_value("Item", item, "gst_hsn_code", code)
		cls.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": "Cargo Test Customer " + frappe.generate_hash(length=6)}
		).insert()

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("cargo")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="cargo")
		super().tearDown()

	def order(self, submit=False, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Cargo Order",
				"customer": self.customer.name,
				"company": self.company,
				"load_type": "General Cargo",
				"route": "Mumbai - Pune",
				"pickup_time": now_datetime(),
				"packages": [
					{
						"description": "Cartons",
						"qty": 100,
						"unit_weight_kg": 20,
						"length_cm": 60,
						"width_cm": 40,
						"height_cm": 40,
						"stackable": 1,
						"rotatable": 1,
					}
				],
				**values,
			}
		)
		doc.insert()
		if submit:
			doc.submit()
		return doc

	def test_estimate_matches_hand_calculation(self):
		doc = self.order(truck_selection="Manual", truck="DEMO-04")
		self.assertEqual((doc.origin, doc.distance_km, doc.total_weight_kg), ("Mumbai", 150, 2000))
		self.assertAlmostEqual(doc.total_volume_cbm, 9.6)
		# 4 t truck half full on hilly highway: (150 x 14.75% + 150 x 12.5%) x 1.2
		fuel = (150 * 14.75 + 150 * 12.5) / 100 * 1.2
		self.assertEqual(doc.trips, 1)
		self.assertAlmostEqual(doc.fuel_qty, fuel, 2)
		self.assertAlmostEqual(doc.co2e_kg, fuel * (2.66155 + 0.62409), 2)
		self.assertAlmostEqual(doc.total_cost, fuel * 90 + 300 * 11 + 600, 1)
		self.assertAlmostEqual(doc.suggested_freight, doc.total_cost * 1.2, 1)

	def test_browser_cannot_set_figures(self):
		doc = self.order()
		fuel = doc.fuel_qty
		doc.update({"fuel_qty": 1, "co2e_kg": 1, "total_cost": 1})
		doc.save()
		self.assertAlmostEqual(doc.fuel_qty, fuel, 4)

	def test_best_truck_is_suitable(self):
		doc = self.order()
		self.assertEqual(doc.truck, doc.suggestions[0].truck)
		self.assertEqual(doc.trips, 1)
		self.assertEqual(
			[r.score for r in doc.suggestions], sorted((r.score for r in doc.suggestions), reverse=True)
		)

	def test_load_type_rules(self):
		cold = self.order(load_type="Perishable Goods")
		self.assertEqual({r.truck for r in cold.suggestions}, {"DEMO-06"})
		hazardous = self.order(load_type="Hazardous Goods")
		self.assertLessEqual({r.truck for r in hazardous.suggestions}, {"DEMO-04", "DEMO-08"})
		self.assertIn("DEMO-07: Not approved for hazardous goods", hazardous.decision_note)

	def test_long_item_needs_long_truck(self):
		pipe = [
			{
				"description": "Pipe",
				"qty": 2,
				"unit_weight_kg": 50,
				"length_cm": 1100,
				"width_cm": 30,
				"height_cm": 30,
			}
		]
		self.assertEqual({r.truck for r in self.order(packages=pipe).suggestions}, {"DEMO-09"})

	def test_no_shuttling_on_long_routes(self):
		doc = self.order(route="Mumbai - Nagpur")
		self.assertEqual({r.trips for r in doc.suggestions}, {1})
		self.assertIn("DEMO-02: Trip is longer than its 50 km limit", doc.decision_note)
		# 40 t is beyond every truck, so repeat trips are the only way and stay on offer
		heavy = [
			{
				"description": "Bags",
				"qty": 800,
				"unit_weight_kg": 50,
				"length_cm": 60,
				"width_cm": 40,
				"height_cm": 15,
				"stackable": 1,
				"rotatable": 1,
			}
		]
		self.assertGreater(self.order(route="Mumbai - Nagpur", packages=heavy).trips, 1)

	def test_hire_suggested_when_fleet_cannot_help(self):
		frappe.db.set_value("Cargo Truck", "DEMO-06", "status", "Under Maintenance")
		doc = self.order(load_type="Perishable Goods")
		self.assertTrue(doc.suggestions[0].is_hire)
		self.assertFalse(doc.truck)
		self.assertEqual(doc.truck_type, "17 ft 5T Refrigerated")
		doc.submit()
		self.assertEqual(doc.status, "Booked")

	def test_truck_is_not_double_booked(self):
		first = self.order(submit=True, truck_selection="Manual", truck="DEMO-04")
		other = self.order()
		self.assertNotIn("DEMO-04", [r.truck for r in other.suggestions])
		self.assertIn(first.name, other.decision_note)
		clash = self.order(truck_selection="Manual", truck="DEMO-04")
		self.assertRaises(frappe.ValidationError, clash.submit)
		later = self.order(
			truck_selection="Manual", truck="DEMO-04", pickup_time=add_to_date(first.busy_until, hours=1)
		)
		later.submit()
		self.assertEqual(later.status, "Booked")

	def test_unsuitable_manual_truck_cannot_be_submitted(self):
		doc = self.order(load_type="Perishable Goods", truck_selection="Manual", truck="DEMO-04")
		self.assertRaises(frappe.ValidationError, doc.submit)

	def test_expired_papers(self):
		frappe.db.set_value("Cargo Truck", "DEMO-04", "insurance_expiry", add_to_date(today(), days=-1))
		self.assertNotIn("DEMO-04", [r.truck for r in self.order().suggestions])

	def test_tracking_and_learning(self):
		for _ in range(3):
			doc = self.order(
				submit=True,
				truck_selection="Manual",
				truck="DEMO-04",
				required_by=add_to_date(now_datetime(), days=3),
			)
			self.assertRaises(frappe.ValidationError, doc.update_tracking, "Delivered")
			doc.reload()
			doc.update_tracking("In Transit", "Lonavala", "Crossed the ghat")
			self.assertEqual(frappe.db.get_value("Cargo Truck", "DEMO-04", "status"), "On Trip")
			doc.update_tracking("Delivered", actual_km=300, actual_fuel=doc.fuel_qty_spec * 1.2)
			doc.reload()
			self.assertEqual(
				(doc.status, doc.delivered_on_time, len(doc.tracking_events)), ("Delivered", 1, 3)
			)
			self.assertAlmostEqual(doc.actual_co2e_kg, doc.actual_fuel * 3.28564, 2)
			self.assertAlmostEqual(doc.fuel_ratio, 1.2, 3)
		truck = frappe.get_doc("Cargo Truck", "DEMO-04")
		self.assertEqual(
			(truck.status, truck.current_location, truck.learned_trips), ("Available", "Pune", 3)
		)
		type_factor = (5 + 3.6) / 8
		self.assertAlmostEqual(truck.learned_fuel_factor, (5 * type_factor + 3.6) / 8, 2)
		after = self.order(truck_selection="Manual", truck="DEMO-04")
		self.assertAlmostEqual(after.fuel_qty / after.fuel_qty_spec, truck.learned_fuel_factor, 2)

	def test_implausible_fuel_is_not_learned(self):
		doc = self.order(submit=True)
		doc.update_tracking("In Transit")
		doc.update_tracking("Delivered", actual_fuel=doc.fuel_qty * 10)
		self.assertFalse(doc.fuel_ratio)
		self.assertEqual(frappe.db.get_value("Cargo Truck", doc.truck, "learned_trips"), 0)

	def test_modes(self):
		doc = self.order(route="Mumbai - Delhi", priority="Lowest Carbon", transport_mode="Rail")
		self.assertFalse(doc.truck)
		self.assertAlmostEqual(doc.co2e_kg, 2 * 1400 * 1.1 * 0.03274, 2)
		self.assertEqual({r.transport_mode for r in doc.mode_options}, {"Road", "Rail", "Air"})
		coastal = self.order(route="Mumbai - Kochi")
		self.assertIn("Sea", {r.transport_mode for r in coastal.mode_options})
		doc.submit()
		short = self.order()
		self.assertEqual([r.transport_mode for r in short.mode_options], ["Road"])

	def test_invoice(self):
		services = [{"service": "Loading and Unloading", "rate": 0.5}, {"service": "Packing", "rate": 40}]
		doc = self.order(submit=True, freight_charge=10000, services=services)
		self.assertEqual(doc.total_charge, 10000 + 1000 + 4000)
		invoice = make_sales_invoice(doc.name)
		self.assertAlmostEqual(invoice.net_total, 15000)
		invoice.insert()
		self.assertEqual(invoice.net_total, 15000)
		self.assertRaises(frappe.ValidationError, make_sales_invoice, doc.name)
		invoice.submit()
		self.assertEqual(frappe.db.get_value("Cargo Order", doc.name, "billing_status"), "Billed")
		invoice.reload()
		invoice.cancel()
		self.assertEqual(frappe.db.get_value("Cargo Order", doc.name, "billing_status"), "Not Billed")

	def test_public_page_hides_private_data(self):
		doc = self.order(submit=True, freight_charge=98765)
		public = get_public_status(doc.tracking_no)
		self.assertEqual(public["status"], "Booked")
		self.assertNotIn("98765", str(public))
		self.assertNotIn(self.customer.customer_name, str(public))
		self.assertIsNone(get_public_status("CM000000000000"))

	def test_order_number_works_only_for_staff(self):
		doc = self.order(submit=True)
		self.assertEqual(clean_number(f" {doc.tracking_no.lower()}. "), doc.tracking_no)
		self.assertEqual(resolve(doc.name), doc.tracking_no)
		frappe.set_user("Guest")
		self.assertEqual(resolve(doc.name), doc.name)
		self.assertIsNone(get_public_status(doc.name))

	def test_tracking_progress(self):
		doc = self.order(submit=True)
		self.assertEqual(get_public_status(doc.tracking_no)["progress"], 0)
		doc.update_tracking("In Transit", "Lonavala")
		moving = get_public_status(doc.tracking_no)
		self.assertEqual((moving["last_seen"], moving["late"]), ("Lonavala", False))
		self.assertTrue(0 < moving["progress"] < 100)
		doc.db_set("eta", add_to_date(now_datetime(), hours=-1))
		self.assertTrue(get_public_status(doc.tracking_no)["late"])
		doc.reload()
		doc.update_tracking("Delivered")
		self.assertEqual(get_public_status(doc.tracking_no)["progress"], 100)

	def test_cancel_frees_truck(self):
		doc = self.order(submit=True)
		doc.update_tracking("In Transit")
		doc.reload()
		doc.cancel()
		self.assertEqual(doc.status, "Cancelled")
		self.assertEqual(frappe.db.get_value("Cargo Truck", doc.truck, "status"), "Available")

	def test_planner_api(self):
		load = {
			"load_type": "General Cargo",
			"distance_km": 100,
			"packages": [{"qty": 5, "unit_weight_kg": 30}],
		}
		result = plan_load(load)
		self.assertTrue(result["options"])
		self.assertIn("measurements are missing", result["options"][0]["reason"])

	def test_cargo_user_permissions(self):
		email = "cargo.user@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "Cargo", "send_welcome_email": 0}
			).insert()
		frappe.get_doc("User", email).add_roles("Cargo User", "Sales User")
		frappe.set_user(email)
		doc = self.order(submit=True)
		doc.update_tracking("In Transit")
		self.assertFalse(frappe.has_permission("Cargo Truck", "write"))
		self.assertFalse(frappe.has_permission("Kargozen Settings", "write"))

	def test_advisor_gets_no_customer_and_changes_nothing(self):
		settings = frappe.get_single("Kargozen Settings")
		settings.update(
			{
				"advisor_enabled": 1,
				"advisor_url": "https://llm.example/v1/chat/completions",
				"advisor_model": "m",
			}
		)
		settings.save()
		doc = self.order()
		before = (doc.truck, doc.total_cost)
		with patch("kargozen.engine.advisor.requests.post") as post:
			post.return_value.json.return_value = {
				"choices": [{"message": {"content": "Take the first truck."}}]
			}
			self.assertEqual(doc.ask_advisor(), "Take the first truck.")
			self.assertNotIn(self.customer.customer_name, str(post.call_args))
		doc.reload()
		self.assertEqual((doc.truck, doc.total_cost), before)
		self.assertEqual(doc.ai_advice, "Take the first truck.")

	def test_reports(self):
		from kargozen.kargozen.report.fuel_and_carbon_report import fuel_and_carbon_report
		from kargozen.kargozen.report.truck_performance import truck_performance

		doc = self.order(submit=True)
		doc.update_tracking("In Transit")
		doc.update_tracking("Delivered", actual_fuel=doc.fuel_qty)
		for group in fuel_and_carbon_report.GROUPS:
			rows = fuel_and_carbon_report.execute({"group_by": group})[1]
			self.assertAlmostEqual(sum(r.co2e_kg for r in rows[:-1]), doc.actual_co2e_kg, 2)
			self.assertAlmostEqual(rows[-1].intensity, doc.actual_co2e_kg * 1e6 / (2000 * 150), 1)
		row = truck_performance.execute({})[1][0]
		self.assertEqual((row["truck"], row["trips"]), (doc.truck, 1))
		self.assertAlmostEqual(row["fuel_variance"], 0, 3)
