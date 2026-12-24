app_name = "maalniti"
app_title = "MaalNiti"
app_publisher = "Nikhil Tulankar"
app_description = "Truck selection, fuel, carbon and order tracking for logistics on ERPNext"
app_email = "tulankarnikhil9@gmail.com"
app_license = "mit"
app_logo_url = "/assets/maalniti/images/maalniti-logo.svg"
app_home = "/desk/maalniti"

required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": app_logo_url,
		"title": app_title,
		"route": app_home,
		"has_permission": "maalniti.setup.install.has_app_permission",
	}
]

after_install = "maalniti.setup.install.after_install"
after_migrate = "maalniti.setup.install.after_migrate"
before_uninstall = "maalniti.setup.install.before_uninstall"

doctype_js = {
	"Sales Order": "public/js/sales_order.js",
	"Delivery Note": "public/js/delivery_note.js",
}

override_doctype_dashboards = {
	"Sales Order": "maalniti.integrations.erpnext_links.add_to_dashboard",
	"Delivery Note": "maalniti.integrations.erpnext_links.add_to_dashboard",
}

doc_events = {
	"Delivery Note": {
		"validate": "maalniti.integrations.erpnext_links.on_delivery_note_validate",
		"on_change": "maalniti.integrations.erpnext_links.on_delivery_note_change",
		"on_cancel": "maalniti.integrations.erpnext_links.unlink_delivery_note",
		"on_trash": "maalniti.integrations.erpnext_links.unlink_delivery_note",
	},
	"Sales Invoice": {
		"before_insert": "maalniti.integrations.eway_bill.fill_new_invoice",
		"on_change": "maalniti.integrations.eway_bill.on_invoice_change",
		"on_submit": "maalniti.maalniti.doctype.cargo_order.cargo_order.update_billing_status",
		"on_cancel": "maalniti.maalniti.doctype.cargo_order.cargo_order.update_billing_status",
	},
}

export_python_type_annotations = True
