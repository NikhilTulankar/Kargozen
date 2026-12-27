# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

"""Live positions from a phone or tracking device.

Two senders are supported:
* the free Traccar Client phone app, or any device that speaks the same "OsmAnd" protocol, with the
  truck's GPS Device ID
* the driver page at /cargo-driver, with a key that belongs to one cargo order

Positions are kept only from Start Trip until delivery. Outside a trip they are thrown away.
"""

import math
import re

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import (
	add_to_date,
	cint,
	convert_utc_to_system_timezone,
	flt,
	get_datetime,
	get_url,
	now_datetime,
	time_diff_in_seconds,
)

from kargozen import places

ID_PATTERN = r"[0-9A-Za-z_-]{16,64}"
MIN_STEP_KM = 1.0  # a new log row for each km; in between only the time of the last row moves
MAX_ACCURACY = 1000  # metres
MAX_SPEED = 200  # km/h between two positions
KNOTS_TO_KMH = 1.852
MPS_TO_KMH = 3.6


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=600, seconds=60)
def push(**kwargs):
	"""One position. Always answers 200 for a well-formed request, or the phone app would resend forever."""
	try:
		sender, point = parse(kwargs)
	except TypeError, ValueError, AttributeError, OverflowError, OSError:
		frappe.local.response.http_status_code = 400
		return {"status": "invalid"}
	status = record(sender, point)
	# many devices use GET, which Frappe would otherwise roll back
	frappe.db.commit()  # nosemgrep: frappe-manual-commit
	return {"status": status}


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=600, seconds=60)
def driver_status(key: str):
	"""Lets the driver page confirm that positions from the phone app arrive. Holds no position."""
	order, source = find_order(key)
	if not order:
		return {"status": source}
	last = get_last(order.name)
	if not last or last.source != "Driver Link":
		return {"status": "no_signal"}
	timeout = add_to_date(now_datetime(), minutes=-get_timeout())
	return {
		"status": "ok" if get_datetime(last.gps_time) > timeout else "signal_lost",
		"time": frappe.utils.format_datetime(last.gps_time, "h:mm a"),
	}


def get_timeout():
	return cint(frappe.db.get_single_value("Kargozen Settings", "gps_timeout")) or 15


def parse(data):
	"""Returns (sender id, point). Understands query, form and JSON messages."""
	data = frappe._dict(data)
	location = data.get("location")
	if isinstance(location, str) and location.lstrip().startswith("{"):
		location = frappe.parse_json(location)
	if isinstance(location, dict):
		coords = location.get("coords")
		if not coords:
			return str(data.device_id or ""), None  # a heartbeat without a position
		values = (coords["latitude"], coords["longitude"], location.get("timestamp"), coords.get("accuracy"))
		speed = flt(coords.get("speed")) * MPS_TO_KMH
	else:
		if isinstance(location, str) and "," in location:
			data.lat, data.lon = location.split(",")[:2]
		if data.get("lat") in (None, "") or data.get("lon") in (None, ""):
			return str(data.id or data.deviceid or ""), None
		values = (data.lat, data.lon, data.timestamp, data.accuracy)
		speed = flt(data.speed) * KNOTS_TO_KMH
	lat, lon = float(values[0]), float(values[1])
	if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
		raise ValueError("Position is out of range")
	return str(data.id or data.deviceid or data.device_id or ""), frappe._dict(
		lat=lat,
		lon=lon,
		time=parse_time(values[2]),
		accuracy=flt(values[3]),
		speed=min(max(speed, 0), MAX_SPEED),
	)


def parse_time(value):
	"""Device time as site time. A clock that runs ahead must not block later positions."""
	now = now_datetime()
	if value in (None, ""):
		return now
	from datetime import UTC, datetime

	text = str(value).strip()
	if re.fullmatch(r"\d+(\.\d+)?", text):
		seconds = float(text)
		moment = datetime.fromtimestamp(seconds / 1000 if seconds > 1e11 else seconds, UTC)
	else:
		moment = get_datetime(text)
		if moment.tzinfo:
			moment = moment.astimezone(UTC)
	if moment.tzinfo:
		moment = convert_utc_to_system_timezone(moment.replace(tzinfo=None)).replace(tzinfo=None)
	return min(moment, now)


def find_order(sender):
	"""(order, source) for a truck device or a driver link, or (None, reason)."""
	if not re.fullmatch(ID_PATTERN, sender or ""):
		return None, "unknown_device"
	fields = ["name", "truck", "status", "docstatus", "started_at", "is_road"]
	order = frappe.db.get_value("Cargo Order", {"gps_key": sender}, fields, as_dict=True)
	if order:
		if order.docstatus != 1 or order.status == "Delivered":
			return None, "trip_ended"
		return (order, "Driver Link") if order.started_at else (None, "waiting_for_trip")
	truck = frappe.db.get_value("Cargo Truck", {"gps_id": sender})
	if not truck:
		return None, "unknown_device"
	order = frappe.db.get_value(
		"Cargo Order",
		{
			"truck": truck,
			"docstatus": 1,
			"status": ["in", ["In Transit", "On Hold"]],
			"started_at": ["is", "set"],
		},
		fields,
		as_dict=True,
		order_by="started_at desc",
	)
	return (order, "Truck Device") if order else (None, "waiting_for_trip")


def record(sender, point):
	order, source = find_order(sender)
	if not order:
		return source
	if not point:
		return "ok"
	if point.accuracy > MAX_ACCURACY:
		return "too_inaccurate"
	# phones may hand over a fix that is a few seconds old when the trip starts
	if order.started_at and point.time < add_to_date(get_datetime(order.started_at), minutes=-2):
		return "before_trip"

	last = get_last(order.name)
	moved = None
	if last:
		seconds = time_diff_in_seconds(point.time, last.gps_time)
		if seconds <= 0:
			return "out_of_order"
		moved = places.distance_km(last.latitude, last.longitude, point.lat, point.lon)
		if order.is_road and moved > 5 and moved / (seconds / 3600) > MAX_SPEED:
			return "impossible_jump"
	if last and moved < MIN_STEP_KM:
		frappe.db.set_value(
			"Cargo Location Log", last.name, {"gps_time": point.time, "speed_kmh": point.speed}
		)
		place = last.place
	else:
		place = places.describe(point.lat, point.lon)
		frappe.get_doc(
			{
				"doctype": "Cargo Location Log",
				"cargo_order": order.name,
				"truck": order.truck,
				"gps_time": point.time,
				"latitude": point.lat,
				"longitude": point.lon,
				"speed_kmh": point.speed,
				"accuracy_m": point.accuracy,
				"place": place,
				"source": source,
			}
		).insert(ignore_permissions=True)
		# leaves `modified` alone, so a dispatcher with the order open can still save it
		if place:
			frappe.db.set_value("Cargo Order", order.name, "current_location", place, update_modified=False)
	if order.truck:
		frappe.db.set_value(
			"Cargo Truck",
			order.truck,
			{"last_gps_time": point.time, **({"current_location": place} if place else {})},
			update_modified=False,
		)
	return "ok"


def get_last(order):
	rows = frappe.get_all(
		"Cargo Location Log",
		filters={"cargo_order": order},
		fields=["name", "latitude", "longitude", "gps_time", "place", "speed_kmh", "source"],
		order_by="gps_time desc",
		limit=1,
	)
	return rows[0] if rows else None


def get_status(order, origin, destination, road_km):
	"""The latest position and how far along the trip it is, or None when GPS was never on."""
	last = get_last(order)
	if not last:
		return None
	last.active = get_datetime(last.gps_time) > add_to_date(now_datetime(), minutes=-get_timeout())
	last.progress = None
	if ends := places.find_pair(origin, destination, flt(road_km)):
		done = places.distance_km(*ends[0], last.latitude, last.longitude)
		left = places.distance_km(last.latitude, last.longitude, *ends[1])
		last.progress = round(min(max(done / (done + left) if done + left else 0, 0.02), 0.97) * 100)
	return last


def get_passed_places(order, step_km=50, limit=12):
	"""Towns along the way, far enough apart to read as a journey. Newest first."""
	passed = []
	for row in frappe.get_all(
		"Cargo Location Log",
		filters={"cargo_order": order},
		fields=["latitude", "longitude", "gps_time", "place"],
		order_by="gps_time asc",
	):
		row.place = (row.place or "").split(" km from ")[-1]
		if not row.place:
			continue
		if not passed or (
			row.place != passed[-1].place
			and places.distance_km(passed[-1].latitude, passed[-1].longitude, row.latitude, row.longitude)
			>= step_km
		):
			passed.append(row)
	return passed[::-1][:limit]


# desk


@frappe.whitelist()
def get_order_gps(order: str):
	doc = frappe.get_doc("Cargo Order", order)
	doc.check_permission("read")
	last = get_status(doc.name, doc.origin, doc.destination, doc.distance_km)
	truck_ready = bool(doc.truck and frappe.db.get_value("Cargo Truck", doc.truck, "gps_id"))
	return {"last": last, "truck_ready": truck_ready}


@frappe.whitelist(methods=["POST"])
def get_driver_link(order: str):
	doc = frappe.get_doc("Cargo Order", order)
	doc.check_permission("write")
	if doc.docstatus != 1 or doc.status == "Delivered":
		frappe.throw(_("A driver link works only for a booked order that is not delivered yet"))
	key = doc.gps_key
	if not key:
		key = frappe.generate_hash(length=32)
		doc.db_set("gps_key", key, update_modified=False)
	return key


@frappe.whitelist(methods=["POST"])
def set_up_truck(truck: str, renew: int = 0, base_url: str | None = None):
	"""The truck's device ID, and a QR code that configures the Traccar Client app."""
	doc = frappe.get_doc("Cargo Truck", truck)
	doc.check_permission("write")
	device_id = doc.gps_id
	if not device_id or cint(renew):
		device_id = frappe.generate_hash(length=24)
		doc.db_set("gps_id", device_id)
	# the address the dispatcher uses is known to work; the configured site name may not resolve
	base = base_url if re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+", base_url or "") else get_url()
	server = f"{base}/api/method/kargozen.gps.push"
	settings = (
		f"{server}?id={device_id}&interval=60&distance=200&angle=0&heartbeat=300&accuracy=high&buffer=true"
	)
	return {"device_id": device_id, "server": server, "qr": make_qr(settings)}


def make_qr(text):
	from base64 import b64encode
	from io import BytesIO

	from pyqrcode import create

	stream = BytesIO()
	create(text, error="M").svg(stream, scale=5, background="#fff", quiet_zone=3)
	return "data:image/svg+xml;base64," + b64encode(stream.getvalue()).decode()
