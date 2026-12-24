# Copyright (c) 2026, Nikhil Tulankar and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class CargoManagementSettings(Document):
	def validate(self):
		if self.advisor_enabled and not (self.advisor_url or "").startswith(("http://", "https://")):
			frappe.throw(_("Chat Completions URL must start with http:// or https://"))
		for field in ("payload_limit", "packing_efficiency"):
			if not 0 < flt(self.get(field)) <= 100:
				frappe.throw(_("{0} must be between 1 and 100").format(_(self.meta.get_label(field))))

	@frappe.whitelist()
	def load_demo_data(self):
		self.check_permission("write")
		from cargo_management.setup.demo import load_demo_data

		return load_demo_data()
