# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, now_datetime


class CargoLocationLog(Document):
	@staticmethod
	def clear_old_logs(days=90):
		"""Called daily by Frappe's Log Settings."""
		frappe.db.delete("Cargo Location Log", {"creation": ["<", add_days(now_datetime(), -days)]})
