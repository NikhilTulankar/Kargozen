# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

ROLES = ("Cargo Manager", "Cargo User")

CUSTOM_FIELDS = {
	"Delivery Note": [
		{
			"fieldname": "cargo_order",
			"label": "Cargo Order",
			"fieldtype": "Link",
			"insert_after": "customer_name",
			"options": "Cargo Order",
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"depends_on": "cargo_order",
			"module": "MaalNiti",
		}
	],
	"Item": [
		{
			"fieldname": "cargo_package_section",
			"label": "Cargo Package",
			"fieldtype": "Section Break",
			"insert_after": "weight_uom",
			"collapsible": 1,
			"depends_on": "is_stock_item",
			"description": "Used by MaalNiti to work out packages when a cargo order is "
			"made from a sales order or delivery note",
			"module": "MaalNiti",
		},
		{
			"fieldname": "cargo_units_per_package",
			"label": "Stock Units per Package",
			"fieldtype": "Float",
			"insert_after": "cargo_package_section",
			"default": "1",
			"non_negative": 1,
			"module": "MaalNiti",
		},
		{
			"fieldname": "cargo_not_stackable",
			"label": "Package Cannot Be Stacked",
			"fieldtype": "Check",
			"insert_after": "cargo_units_per_package",
			"module": "MaalNiti",
		},
		{
			"fieldname": "cargo_load_type",
			"label": "Load Type",
			"fieldtype": "Link",
			"insert_after": "cargo_not_stackable",
			"options": "Cargo Load Type",
			"module": "MaalNiti",
		},
		{
			"fieldname": "cargo_package_column",
			"fieldtype": "Column Break",
			"insert_after": "cargo_load_type",
			"module": "MaalNiti",
		},
		{
			"fieldname": "cargo_length_cm",
			"label": "Package Length (cm)",
			"fieldtype": "Float",
			"insert_after": "cargo_package_column",
			"non_negative": 1,
			"module": "MaalNiti",
		},
		{
			"fieldname": "cargo_width_cm",
			"label": "Package Width (cm)",
			"fieldtype": "Float",
			"insert_after": "cargo_length_cm",
			"non_negative": 1,
			"module": "MaalNiti",
		},
		{
			"fieldname": "cargo_height_cm",
			"label": "Package Height (cm)",
			"fieldtype": "Float",
			"insert_after": "cargo_width_cm",
			"non_negative": 1,
			"module": "MaalNiti",
		},
	],
	"Sales Invoice": [
		{
			"fieldname": "cargo_order",
			"label": "Cargo Order",
			"fieldtype": "Link",
			"options": "Cargo Order",
			"insert_after": "customer_name",
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"depends_on": "cargo_order",
			"module": "MaalNiti",
		}
	],
}

UK_2026 = "UK Government GHG Conversion Factors 2026"
CEA_V22 = "India grid average FY 2025-26, CEA CO2 Baseline Database v22.0. Replace it with your own grid's factor outside India."

# fuel, unit, exhaust and upstream kg CO2e per unit, source
FUELS = [
	("Diesel", "Litre", 2.66155, 0.62409, f"{UK_2026}, 100% mineral diesel"),
	("Petrol", "Litre", 2.35372, 0.60664, f"{UK_2026}, 100% mineral petrol"),
	("CNG", "Kg", 2.50772, 0.53078, f"{UK_2026}, CNG by weight"),
	("LNG", "Kg", 2.53685, 0.91223, f"{UK_2026}, LNG by weight"),
	("Electricity", "Kilowatt-Hour", 0, 0.675, CEA_V22),
]

# body, enclosed, temperature controlled
BODIES = [
	("Open", 0, 0),
	("Closed Container", 1, 0),
	("Refrigerated", 1, 1),
	("Flatbed", 0, 0),
	("Tipper", 0, 0),
	("Tanker", 1, 0),
]

# load type, hazardous, cooling, fragile, suitable bodies, handling
LOADS = [
	("General Cargo", 0, 0, 0, ["Open", "Closed Container", "Flatbed"], ""),
	("Fragile Goods", 0, 0, 1, ["Closed Container"], "Do not stack. Secure with dunnage and straps."),
	(
		"Perishable Goods",
		0,
		1,
		0,
		["Refrigerated"],
		"Pre-cool the body. Record temperature at pickup and delivery.",
	),
	(
		"Hazardous Goods",
		1,
		0,
		0,
		["Closed Container", "Tanker"],
		"Carry the safety data sheet and emergency card.",
	),
	("Machinery", 0, 0, 0, ["Open", "Flatbed"], "Use chains and binders on the lifting points."),
	("Bulk Material", 0, 0, 0, ["Tipper", "Open"], "Cover the load."),
	("Bulk Liquid", 0, 0, 0, ["Tanker"], "Check the tank was cleaned after its last load."),
	("Electronics", 0, 0, 1, ["Closed Container"], "Keep dry and upright. Do not stack."),
	("Textiles", 0, 0, 0, ["Closed Container", "Open"], "Keep dry."),
]

# mode, road, hazardous, minimum km, kg CO2e per tonne-km (exhaust + upstream), distance factor, km/h, hours
MODES = [
	("Road", 1, 1, 0, 0, 1, 0, 0),
	("Rail", 0, 1, 300, 0.02583 + 0.00691, 1.1, 40, 36),
	("Sea", 0, 1, 500, 0.01612 + 0.00365, 1.5, 28, 72),
	("Air", 0, 0, 500, 0.5313 + 0.13516, 0.85, 700, 16),
]


def after_install():
	create_roles()
	create_custom_fields(CUSTOM_FIELDS)
	create_masters()
	save_default_settings()


def after_migrate():
	create_roles()
	create_custom_fields(CUSTOM_FIELDS)


def before_uninstall():
	for doctype, fields in CUSTOM_FIELDS.items():
		frappe.db.delete(
			"Custom Field", {"dt": doctype, "fieldname": ["in", [f["fieldname"] for f in fields]]}
		)
		frappe.clear_cache(doctype=doctype)


def has_app_permission():
	return frappe.session.user == "Administrator" or bool(
		{"System Manager", *ROLES}.intersection(frappe.get_roles())
	)


def create_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)


def insert(doctype, name, **values):
	"""Add a master only when it is missing, so nobody's own figures are overwritten."""
	if frappe.db.exists(doctype, name):
		return False
	frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)
	return True


def create_masters():
	for uom in {fuel[1] for fuel in FUELS}:
		insert("UOM", uom, uom_name=uom)
	for fuel, uom, ttw, wtt, source in FUELS:
		insert(
			"Cargo Fuel Type",
			fuel,
			fuel_type=fuel,
			uom=uom,
			ttw_factor=ttw,
			wtt_factor=wtt,
			factor_source=source,
		)
	for body, enclosed, cooled in BODIES:
		insert("Cargo Body Type", body, body_type=body, is_enclosed=enclosed, is_refrigerated=cooled)
	for load, hazardous, cooling, fragile, bodies, handling in LOADS:
		insert(
			"Cargo Load Type",
			load,
			load_type=load,
			is_hazardous=hazardous,
			needs_cooling=cooling,
			is_fragile=fragile,
			body_types=[{"body_type": body} for body in bodies],
			handling_instructions=handling,
		)
	for mode, road, hazardous, minimum, factor, multiplier, speed, hours in MODES:
		insert(
			"Cargo Transport Mode",
			mode,
			mode=mode,
			is_road=road,
			accepts_hazardous=hazardous,
			min_distance_km=minimum,
			co2e_per_tonne_km=factor,
			distance_multiplier=multiplier,
			speed_kmh=speed,
			handling_hours=hours,
			route_only=mode == "Sea",
			gst_mode="Ship" if mode == "Sea" else mode,
			factor_source=""
			if road
			else f"{UK_2026}, freight averages. Speed, distance and hours are planning assumptions.",
		)


def save_default_settings():
	settings = frappe.get_single("MaalNiti Settings")
	for field in settings.meta.fields:
		if field.default and settings.get(field.fieldname) in (None, "", 0):
			settings.set(field.fieldname, field.default)
	settings.save(ignore_permissions=True)
