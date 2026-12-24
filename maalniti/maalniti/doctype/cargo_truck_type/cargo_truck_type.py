# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class CargoTruckType(Document):
	def validate(self):
		if flt(self.payload_kg) <= 0:
			frappe.throw(_("Payload must be more than zero"))
		if flt(self.average_speed) <= 0:
			frappe.throw(_("Average Speed must be more than zero"))
		if flt(self.empty_consumption) <= 0:
			frappe.throw(_("Empty Consumption must be more than zero"))
		if flt(self.full_consumption) < flt(self.empty_consumption):
			frappe.throw(_("Full Load Consumption cannot be lower than Empty Consumption"))
		sizes = [flt(self.length_cm), flt(self.width_cm), flt(self.height_cm)]
		if all(sizes):
			self.volume_cbm = sizes[0] * sizes[1] * sizes[2] / 1e6
		elif any(sizes):
			frappe.throw(_("Enter length, width and height of the load space, or leave all three empty"))
