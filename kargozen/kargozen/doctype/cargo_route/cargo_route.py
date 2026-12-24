# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class CargoRoute(Document):
	def validate(self):
		if flt(self.distance_km) <= 0:
			frappe.throw(_("Distance must be more than zero"))
