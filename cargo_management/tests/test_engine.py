# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

"""The arithmetic, checked against figures worked out by hand. No database needed."""

import unittest

from cargo_management.engine.energy import FuelSpec, TripSpec, TruckSpec, elapsed_hours, estimate, fuel_rate
from cargo_management.engine.packing import Hold, Package, plan_loads
from cargo_management.engine.scoring import PROFILES, rank, shrunk_factor

TRUCK = TruckSpec(payload=10000, empty_rate=20, full_rate=30, speed=50, cost_per_km=10, fixed_cost=500)
DIESEL = FuelSpec(price=90, ttw=2.66155, wtt=0.62409)


class TestPacking(unittest.TestCase):
	def test_floor_plan_of_unstackable_crates(self):
		# 975 x 244 floor, 120 x 100 crates: 2 across the width x 9 along the length = 18
		hold = Hold(20000, 975, 244, 244)
		crate = {"weight": 100, "length": 120, "width": 100, "height": 150, "stackable": False}
		self.assertEqual(plan_loads([Package(18, **crate)], hold).trips, 1)
		self.assertEqual(plan_loads([Package(19, **crate)], hold).trips, 2)

	def test_stacking(self):
		hold = Hold(20000, 100, 100, 100)
		self.assertEqual(plan_loads([Package(8, 1, 50, 50, 50)], hold).trips, 1)
		self.assertEqual(plan_loads([Package(8, 1, 50, 50, 50, stackable=False)], hold).trips, 2)

	def test_light_but_long_package_is_rejected(self):
		plan = plan_loads([Package(1, 20, 600, 20, 20)], Hold(5000, 426, 182, 182))
		self.assertFalse(plan.fits)
		self.assertIn("does not fit", plan.reason)

	def test_rotation(self):
		hold = Hold(1000, 200, 100, 100)
		self.assertTrue(plan_loads([Package(1, 10, 90, 180, 50)], hold).fits)
		self.assertFalse(plan_loads([Package(1, 10, 90, 180, 50, rotatable=False)], hold).fits)

	def test_weight_splits_loads(self):
		plan = plan_loads([Package(100, 20, 10, 10, 10)], Hold(1000, 500, 200, 200))
		self.assertEqual(plan.loads, [1000, 1000])

	def test_nothing_is_lost_in_mixed_loads(self):
		packages = [
			Package(301, 2, 40, 30, 30),
			Package(37, 9, 55, 45, 60),
			Package(5, 100, 120, 80, 100, stackable=False),
		]
		plan = plan_loads(packages, Hold(9000, 600, 235, 235), max_loads=10)
		self.assertTrue(plan.fits)
		self.assertAlmostEqual(sum(plan.loads), 301 * 2 + 37 * 9 + 5 * 100)

	def test_without_measurements_volume_and_weight_are_used(self):
		plan = plan_loads([Package(10, 100, volume=1)], Hold(5000, volume=10), packing_efficiency=0.8)
		self.assertEqual((plan.method, plan.trips), ("Volume", 2))
		self.assertEqual(plan_loads([Package(10, 100)], Hold(5000, 300, 200, 200)).method, "Weight")

	def test_load_limit(self):
		self.assertFalse(
			plan_loads([Package(100, 100, 10, 10, 10)], Hold(1000, 500, 200, 200), max_loads=5).fits
		)


class TestEnergy(unittest.TestCase):
	def test_consumption_follows_load(self):
		self.assertEqual([fuel_rate(TRUCK, kg) for kg in (0, 5000, 10000)], [20, 25, 30])

	def test_round_trip(self):
		# out: 200 km at 25 = 50 L; home: 200 km at 20 = 40 L
		result = estimate(TRUCK, DIESEL, TripSpec(distance=200, loads=[5000]))
		self.assertAlmostEqual(result["fuel_qty"], 90)
		self.assertAlmostEqual(result["fuel_to_fill"], 99)
		self.assertAlmostEqual(result["total_cost"], 90 * 90 + 400 * 10 + 500)
		self.assertAlmostEqual(result["co2_wtw"], 90 * 3.28564)
		self.assertAlmostEqual(result["co2_ttw"], 90 * 2.66155)
		self.assertAlmostEqual(result["co2_intensity"], 90 * 3.28564 * 1000 / (5 * 200))

	def test_one_way_and_repeat_loads(self):
		one_way = estimate(TRUCK, DIESEL, TripSpec(distance=200, loads=[5000], return_empty=0))
		self.assertAlmostEqual(one_way["fuel_qty"], 50)
		# two loads with no final return: out, home, out
		two = estimate(TRUCK, DIESEL, TripSpec(distance=200, loads=[5000, 5000], return_empty=0))
		self.assertAlmostEqual(two["fuel_qty"], 50 + 40 + 50)
		self.assertAlmostEqual(two["total_km"], 600)

	def test_surcharge_cooling_and_learning(self):
		truck = TruckSpec(
			payload=10000, empty_rate=20, full_rate=30, speed=50, reefer_rate=2, learned_factor=1.1
		)
		trip = TripSpec(distance=200, loads=[5000], road_factor=1.2, cooling=True, handling_hours=2)
		# driving 90 x 1.2 = 108, cooling 2 x (4 h driving loaded + 2 h handling) = 12
		self.assertAlmostEqual(estimate(truck, DIESEL, trip)["fuel_qty"], (108 + 12) * 1.1)

	def test_driver_rest(self):
		self.assertEqual(elapsed_hours(10, 2, 10), 12)
		self.assertEqual(elapsed_hours(11, 2, 10), 13 + 14)


class TestScoring(unittest.TestCase):
	def options(self):
		return [
			{"key": "cheap", "cost": 100, "carbon": 200, "time": 10, "utilisation": 0.5, "reliability": 0.8},
			{"key": "green", "cost": 160, "carbon": 50, "time": 12, "utilisation": 0.5, "reliability": 0.8},
		]

	def test_priority_changes_the_winner(self):
		self.assertEqual(rank(self.options(), PROFILES["Lowest Cost"])[0]["key"], "cheap")
		self.assertEqual(rank(self.options(), PROFILES["Lowest Carbon"])[0]["key"], "green")

	def test_late_ranks_last(self):
		options = self.options()
		options[0]["late"] = True
		self.assertEqual(rank(options, PROFILES["Lowest Cost"])[0]["key"], "green")

	def test_learning_is_gradual(self):
		self.assertEqual(shrunk_factor(0, 0), 1)
		self.assertAlmostEqual(shrunk_factor(1.2, 1), 6.2 / 6)
		self.assertAlmostEqual(shrunk_factor(1.2 * 95, 95), 1.19)
