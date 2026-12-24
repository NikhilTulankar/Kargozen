# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

"""Sample fleet for trying the app. Specifications and prices are illustrative, not quotations."""

import frappe
from frappe import _

from kargozen.setup.install import insert

# type, body, payload kg, inside L x W x H cm, fuel, empty and full consumption per 100 km, cooling per hour,
# speed km/h, cost per km, fixed cost per load, longest one-way trip km (0 = no limit)
TRUCK_TYPES = [
	("Mini Truck 0.75T", "Open", 750, (215, 145, 150), "Diesel", 5, 6.5, 0, 45, 6, 200, 150),
	(
		"Electric Mini 0.6T",
		"Closed Container",
		600,
		(215, 145, 150),
		"Electricity",
		14,
		18,
		0,
		40,
		5,
		200,
		50,
	),
	("Pickup 1.5T", "Open", 1500, (275, 170, 170), "Diesel", 7.5, 10, 0, 50, 8, 300, 400),
	("14 ft 4T Container", "Closed Container", 4000, (426, 182, 182), "Diesel", 12.5, 17, 0, 50, 11, 600, 0),
	("14 ft 4T CNG", "Open", 4000, (426, 182, 182), "CNG", 11, 15, 0, 48, 11, 600, 0),
	("17 ft 5T Refrigerated", "Refrigerated", 5000, (510, 200, 200), "Diesel", 15, 20, 2, 48, 15, 1200, 0),
	("20 ft 9T Container", "Closed Container", 9000, (600, 235, 235), "Diesel", 18, 25, 0, 48, 15, 1000, 0),
	("32 ft 15T Container", "Closed Container", 15000, (975, 244, 244), "Diesel", 24, 33, 0, 48, 20, 1500, 0),
	("40 ft 25T Flatbed", "Flatbed", 25000, (1200, 244, 260), "Diesel", 28, 42, 0, 45, 25, 2500, 0),
]
# registration, type, hazardous approval
TRUCKS = [
	("DEMO-01", "Mini Truck 0.75T", 0),
	("DEMO-02", "Electric Mini 0.6T", 0),
	("DEMO-03", "Pickup 1.5T", 0),
	("DEMO-04", "14 ft 4T Container", 1),
	("DEMO-05", "14 ft 4T CNG", 0),
	("DEMO-06", "17 ft 5T Refrigerated", 0),
	("DEMO-07", "20 ft 9T Container", 0),
	("DEMO-08", "32 ft 15T Container", 1),
	("DEMO-09", "40 ft 25T Flatbed", 0),
]
FUEL_PRICES = {"Diesel": 90, "Petrol": 100, "CNG": 80, "LNG": 85, "Electricity": 10}
MODE_COSTS = {"Rail": (1.6, 4000), "Sea": (0.9, 9000), "Air": (45, 3000)}  # per tonne-km, terminal handling
ROUTES = [
	("Mumbai", "Pune", 150, "Hilly", "Highway"),
	("Mumbai", "Nagpur", 820, "Rolling", "Highway"),
	("Mumbai", "Delhi", 1400, "Plain", "Highway"),
	("Mumbai", "Kochi", 1350, "Rolling", "Highway"),
	("Pune", "Nashik", 210, "Rolling", "Mixed"),
]
SERVICES = [
	("Loading and Unloading", "Kilogram", 0.5),
	("Packing", "Package", 40),
	("Transit Insurance", "Order", 500),
	("Doorstep Delivery", "Order", 750),
]


# service accounting codes from the GST master; confirm them with your tax adviser
SAC = {
	"Freight Charge": "996511",
	"Loading and Unloading": "996719",
	"Packing": "998540",
	"Transit Insurance": "997136",
	"Doorstep Delivery": "996813",
}


def load_demo_data():
	added = 0
	for name, body, payload, size, fuel, empty, full, cooling, speed, per_km, fixed, limit in TRUCK_TYPES:
		added += insert(
			"Cargo Truck Type",
			name,
			truck_type=name,
			body_type=body,
			payload_kg=payload,
			length_cm=size[0],
			width_cm=size[1],
			height_cm=size[2],
			fuel_type=fuel,
			empty_consumption=empty,
			full_consumption=full,
			cooling_consumption=cooling,
			average_speed=speed,
			cost_per_km=per_km,
			fixed_cost=fixed,
			max_distance_km=limit,
		)
	for registration, truck_type, hazmat in TRUCKS:
		added += insert(
			"Cargo Truck",
			registration,
			registration_no=registration,
			truck_type=truck_type,
			hazmat_approved=hazmat,
		)
	for origin, destination, km, terrain, traffic in ROUTES:
		added += insert(
			"Cargo Route",
			f"{origin} - {destination}",
			origin=origin,
			destination=destination,
			distance_km=km,
			terrain=terrain,
			traffic=traffic,
			modes=[{"transport_mode": "Sea"}] if destination == "Kochi" else [],
		)
	for fuel, price in FUEL_PRICES.items():
		if not frappe.db.get_value("Cargo Fuel Type", fuel, "price"):
			frappe.db.set_value("Cargo Fuel Type", fuel, "price", price)
	for mode, (rate, handling) in MODE_COSTS.items():
		if not frappe.db.get_value("Cargo Transport Mode", mode, "cost_per_tonne_km"):
			frappe.db.set_value(
				"Cargo Transport Mode", mode, {"cost_per_tonne_km": rate, "handling_cost": handling}
			)
	for service, basis, rate in SERVICES:
		added += insert(
			"Cargo Service",
			service,
			service_name=service,
			charge_basis=basis,
			rate=rate,
			item=_service_item(service),
		)
	settings = frappe.get_single("Kargozen Settings")
	if not settings.freight_item:
		settings.db_set("freight_item", _service_item("Freight Charge"))
	frappe.clear_document_cache("Kargozen Settings", "Kargozen Settings")
	return _(
		"{0} demo records added. Prices and truck specifications are examples: replace them with yours."
	).format(added)


def _service_item(name):
	"""A non-stock item to bill with. Needs the ERPNext setup wizard to have been completed."""
	if frappe.db.exists("Item", name):
		return name
	group = frappe.db.get_value("Item Group", {"name": "Services"}) or frappe.db.get_value(
		"Item Group", {"is_group": 0}
	)
	if not group or not frappe.db.exists("UOM", "Nos"):
		return None
	item = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": name,
			"item_name": name,
			"item_group": group,
			"stock_uom": "Nos",
			"is_stock_item": 0,
		}
	)
	if item.meta.has_field("gst_hsn_code") and frappe.db.exists("GST HSN Code", SAC[name]):
		item.gst_hsn_code = SAC[name]
	item.insert(ignore_permissions=True)
	return name
