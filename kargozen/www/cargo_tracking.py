# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import re

import frappe
from frappe.utils import cint, flt, get_datetime, now_datetime

from kargozen import gps

no_cache = 1

TRACKING_NO = r"CM[0-9A-Z]{12}"
TIME_FORMAT = "d MMM yyyy, h:mm a"


def get_context(context):
	context.no_cache = 1
	number = clean_number(frappe.form_dict.get("no"))
	context.number = number
	context.order = None
	context.problem = None
	if number:
		context.order = get_public_status(resolve(number))
		if not context.order:
			is_tracking_no = re.fullmatch(TRACKING_NO, number)
			context.problem = "not_found" if is_tracking_no else "wrong_format"
	context.company = context.order["company"] if context.order else get_site_company()
	context.checked_at = frappe.utils.format_datetime(now_datetime(), "h:mm a")
	return context


def clean_number(value):
	"""Accept what people paste: lower case, spaces, a trailing full stop."""
	return re.sub(r"[^0-9A-Z-]", "", str(value or "").upper())[:40]


def resolve(number):
	"""The tracking number to show.

	Order numbers run in sequence, so anyone could guess the next one. They work only for signed-in
	staff who may read that order.
	"""
	if frappe.session.user != "Guest" and not re.fullmatch(TRACKING_NO, number):
		if frappe.db.exists("Cargo Order", number) and frappe.has_permission("Cargo Order", "read", number):
			return frappe.db.get_value("Cargo Order", number, "tracking_no")
	return number


def get_site_company():
	return frappe.db.get_single_value("Global Defaults", "default_company") or ""


def get_public_status(number):
	"""Only what a consignee needs. Prices, customer, driver and staff names stay private."""
	if not re.fullmatch(TRACKING_NO, number or ""):
		return None
	name = frappe.db.get_value("Cargo Order", {"tracking_no": number, "docstatus": 1})
	if not name:
		return None
	doc = frappe.get_doc("Cargo Order", name)
	delivered = doc.status == "Delivered"
	moving = doc.status in ("In Transit", "On Hold")
	live = gps.get_status(name, doc.origin, doc.destination, doc.distance_km) if moving else None
	return {
		"tracking_no": doc.tracking_no,
		"company": doc.company,
		"status": doc.status,
		"origin": doc.origin,
		"destination": doc.destination,
		"distance_km": cint(flt(doc.distance_km)),
		"mode": doc.transport_mode,
		"is_road": cint(doc.is_road),
		"packages": doc.total_packages,
		"eta": format_time(doc.eta) if not delivered else None,
		"late": bool(not delivered and doc.eta and get_datetime(doc.eta) < now_datetime()),
		"delivered_at": format_time(doc.delivered_at),
		"last_seen": doc.current_location if moving else None,
		"progress": live.progress if live and live.progress is not None else get_progress(doc),
		"gps": get_public_gps(live),
		"co2e": round(doc.actual_co2e_kg or doc.co2e_kg or 0, 1),
		"events": get_events(doc),
	}


def get_public_gps(live):
	if not live:
		return None
	return {
		"active": live.active,
		"place": live.place,
		"time": format_time(live.gps_time),
		"on_route": live.progress is not None,
		"map": map_link(live.latitude, live.longitude)
		if cint(frappe.db.get_single_value("Kargozen Settings", "gps_public_map"))
		else None,
	}


def map_link(lat, lon):
	return f"https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lon:.5f}#map=13/{lat:.5f}/{lon:.5f}"


def get_events(doc):
	"""Dispatcher updates and towns passed according to GPS, newest first."""
	events = [
		{"at": row.event_time, "status": row.status, "location": row.location, "remarks": row.remarks}
		for row in doc.tracking_events
	]
	events += [
		{"at": row.gps_time, "status": "GPS", "location": row.place, "remarks": None}
		for row in gps.get_passed_places(doc.name)
	]
	events.sort(key=lambda event: get_datetime(event["at"]))
	events.reverse()  # also puts the later of two equal times first
	for event in events:
		event["time"] = format_time(event.pop("at"))
	return events


def get_progress(doc):
	"""Percent of the way along the road. Between the two ends it is a guess from the schedule."""
	if doc.status == "Delivered":
		return 100
	if not doc.started_at or not doc.eta:
		return 0
	start, end = get_datetime(doc.started_at), get_datetime(doc.eta)
	total = (end - start).total_seconds()
	done = (now_datetime() - start).total_seconds() / total if total > 0 else 1
	return round(min(max(done, 0.1), 0.88) * 100)


def format_time(value):
	return frappe.utils.format_datetime(value, TIME_FORMAT) if value else None
