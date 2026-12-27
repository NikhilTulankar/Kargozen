# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import time

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from kargozen import gps, places
from kargozen.setup.demo import load_demo_data
from kargozen.www.cargo_tracking import get_public_status

LONAVALA, NASHIK = (18.7528, 73.4058), (19.9973, 73.7910)


class TestGPS(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		frappe.db.delete("Cargo Order")
		load_demo_data()
		frappe.db.set_value("Cargo Truck", {"name": ["like", "DEMO-%"]}, "status", "Available")
		cls.company = frappe.db.get_value("Company", {}, order_by="creation")
		cls.customer = frappe.db.get_value("Customer", {}) or (
			frappe.get_doc({"doctype": "Customer", "customer_name": "GPS Test Customer"}).insert().name
		)

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("gps")
		self.doc = frappe.get_doc(
			{
				"doctype": "Cargo Order",
				"customer": self.customer,
				"company": self.company,
				"load_type": "General Cargo",
				"route": "Mumbai - Pune",
				"pickup_time": now_datetime(),
				"truck_selection": "Manual",
				"truck": "DEMO-04",
				"packages": [{"description": "Cartons", "qty": 10, "unit_weight_kg": 20}],
			}
		).insert()
		self.doc.submit()
		self.device = gps.set_up_truck("DEMO-04")["device_id"]

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="gps")
		super().tearDown()

	def start(self, hours_ago=5):
		self.doc.update_tracking("In Transit", "Mumbai")
		self.doc.db_set("started_at", add_to_date(now_datetime(), hours=-hours_ago))

	def send(self, position, minutes_ago=0, sender=None, **extra):
		message = {"id": sender or self.device, "lat": position[0], "lon": position[1]}
		message["timestamp"] = int(time.time() - minutes_ago * 60)
		return gps.record(*gps.parse({**message, **extra}))

	def test_places(self):
		self.assertEqual(places.describe(*LONAVALA), "Lonavala, Maharashtra")
		self.assertIn("km from", places.describe(18.95, 73.5))
		self.assertEqual(places.describe(0, 0), "")
		self.assertEqual(round(places.distance_km(19.0728, 72.8826, 18.5196, 73.8554), -1), 120)
		# two Indian towns are called Aurangabad: the distance decides
		_start, end = places.find_pair("Pune", "Aurangabad", 235)
		self.assertAlmostEqual(end[0], 19.88, 1)
		self.assertIsNone(places.find_pair("Nowhere", "Pune", 100))

	def test_message_formats(self):
		for message in (
			{"id": "x", "lat": "18.75", "lon": "73.4", "timestamp": "1766740000", "speed": "10"},
			{"deviceid": "x", "location": "18.75,73.4", "timestamp": "2025-12-26T09:06:40Z", "speed": "10"},
			{
				"device_id": "x",
				"location": {
					"timestamp": "2025-12-26T09:06:40.000Z",
					"coords": {"latitude": 18.75, "longitude": 73.4, "speed": 5.14444, "accuracy": 5},
				},
			},
		):
			sender, point = gps.parse(message)
			self.assertEqual((sender, point.lat, point.lon), ("x", 18.75, 73.4))
			self.assertAlmostEqual(point.speed, 18.52, 1)
			self.assertEqual(point.time, gps.parse_time("1766740000"))
		self.assertRaises(ValueError, gps.parse, {"id": "x", "lat": "95", "lon": "1"})
		self.assertRaises(ValueError, gps.parse, {"id": "x", "lat": "nan", "lon": "1"})
		self.assertLessEqual(gps.parse_time(time.time() + 86400), now_datetime())

	def test_truck_updates_order_and_page(self):
		self.assertEqual(self.send(LONAVALA), "waiting_for_trip")
		self.assertFalse(frappe.db.exists("Cargo Location Log", {"cargo_order": self.doc.name}))
		self.start()
		modified = frappe.db.get_value("Cargo Order", self.doc.name, "modified")
		self.assertEqual(self.send(LONAVALA), "ok")
		values = frappe.db.get_value("Cargo Order", self.doc.name, ["current_location", "modified"])
		self.assertEqual(values, ("Lonavala, Maharashtra", modified))
		self.assertEqual(
			frappe.db.get_value("Cargo Truck", "DEMO-04", "current_location"), "Lonavala, Maharashtra"
		)
		page = get_public_status(self.doc.tracking_no)
		self.assertTrue(page["gps"]["active"])
		self.assertTrue(50 < page["progress"] < 65)  # Lonavala is a little past half way
		self.assertNotIn("18.75", str(page))
		frappe.db.set_single_value("Kargozen Settings", "gps_public_map", 1)
		self.assertIn("18.75", get_public_status(self.doc.tracking_no)["gps"]["map"])
		# an open form can still be saved, and delivery ends the recording
		self.doc.update_tracking("Delivered")
		self.assertEqual(self.send(NASHIK), "waiting_for_trip")

	def test_bad_positions_are_ignored(self):
		self.start()
		self.assertEqual(self.send(LONAVALA, 30), "ok")
		self.assertEqual(self.send(LONAVALA, 40), "out_of_order")
		self.assertEqual(self.send(NASHIK, 29), "impossible_jump")
		self.assertEqual(self.send(NASHIK, 0, accuracy=5000), "too_inaccurate")
		self.assertEqual(self.send(NASHIK, 60 * 24), "before_trip")
		self.assertEqual(self.send(NASHIK, sender="z" * 24), "unknown_device")
		self.assertEqual(self.send(NASHIK, sender="short"), "unknown_device")
		self.assertEqual(frappe.db.count("Cargo Location Log", {"cargo_order": self.doc.name}), 1)

	def test_signal_lost_and_standing_still(self):
		self.start()
		self.send(LONAVALA, 40)
		self.assertFalse(get_public_status(self.doc.tracking_no)["gps"]["active"])
		self.send((LONAVALA[0] + 0.001, LONAVALA[1]), 1)
		self.assertTrue(get_public_status(self.doc.tracking_no)["gps"]["active"])
		self.assertEqual(frappe.db.count("Cargo Location Log", {"cargo_order": self.doc.name}), 1)

	def test_driver_link(self):
		key = gps.get_driver_link(self.doc.name)
		self.assertEqual(gps.get_driver_link(self.doc.name), key)
		self.doc.reload()
		self.assertEqual(self.send(LONAVALA, sender=key), "waiting_for_trip")
		self.start()
		self.assertEqual(self.send(LONAVALA, 30, sender=key), "ok")
		self.doc.update_tracking("On Hold")
		self.assertEqual(self.send((18.6, 73.7), sender=key), "ok")
		self.doc.update_tracking("In Transit")
		self.doc.update_tracking("Delivered")
		self.assertEqual(self.send(LONAVALA, sender=key), "trip_ended")
		self.assertRaises(frappe.ValidationError, gps.get_driver_link, self.doc.name)

	def test_driver_status(self):
		key = gps.get_driver_link(self.doc.name)
		self.assertEqual(gps.driver_status(key), {"status": "waiting_for_trip"})
		self.doc.reload()
		self.start()
		self.assertEqual(gps.driver_status(key), {"status": "no_signal"})
		self.send(LONAVALA, 40, sender=key)
		self.assertEqual(gps.driver_status(key)["status"], "signal_lost")
		self.send(LONAVALA, sender=key)
		status = gps.driver_status(key)
		self.assertEqual((status["status"], set(status)), ("ok", {"status", "time"}))
		self.assertEqual(gps.driver_status("nothing"), {"status": "unknown_device"})

	def test_new_device_id_retires_the_old(self):
		self.start()
		new = gps.set_up_truck("DEMO-04", renew=1)["device_id"]
		self.assertEqual(self.send(LONAVALA), "unknown_device")
		self.assertEqual(self.send(LONAVALA, sender=new), "ok")
		frappe.set_user("Guest")
		self.assertRaises(frappe.PermissionError, gps.set_up_truck, "DEMO-04")
		self.assertRaises(frappe.PermissionError, gps.get_driver_link, self.doc.name)
