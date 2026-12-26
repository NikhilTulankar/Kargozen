app_name = "kargozen"
app_title = "Kargozen"
app_publisher = "Nikhil Tulankar"
app_description = "Truck selection, fuel, carbon and order tracking for logistics on ERPNext"
app_email = "tulankarnikhil9@gmail.com"
app_license = "mit"
app_logo_url = "/assets/kargozen/images/kargozen-logo.svg"
app_home = "/desk/kargozen"

required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": app_logo_url,
		"title": app_title,
		"route": app_home,
		"has_permission": "kargozen.setup.install.has_app_permission",
	}
]

after_install = "kargozen.setup.install.after_install"
after_migrate = "kargozen.setup.install.after_migrate"
before_uninstall = "kargozen.setup.install.before_uninstall"

doctype_js = {
	"Sales Order": "public/js/sales_order.js",
	"Delivery Note": "public/js/delivery_note.js",
}

override_doctype_dashboards = {
	"Sales Order": "kargozen.integrations.erpnext_links.add_to_dashboard",
	"Delivery Note": "kargozen.integrations.erpnext_links.add_to_dashboard",
}

doc_events = {
	"Delivery Note": {
		"validate": "kargozen.integrations.erpnext_links.on_delivery_note_validate",
		"on_change": "kargozen.integrations.erpnext_links.on_delivery_note_change",
		"on_cancel": "kargozen.integrations.erpnext_links.unlink_delivery_note",
		"on_trash": "kargozen.integrations.erpnext_links.unlink_delivery_note",
	},
	"Sales Invoice": {
		"before_insert": "kargozen.integrations.eway_bill.fill_new_invoice",
		"on_change": "kargozen.integrations.eway_bill.on_invoice_change",
		"on_submit": "kargozen.kargozen.doctype.cargo_order.cargo_order.update_billing_status",
		"on_cancel": "kargozen.kargozen.doctype.cargo_order.cargo_order.update_billing_status",
	},
}

ignore_links_on_delete = ["Cargo Location Log"]

# days to keep; can be changed in Log Settings
default_log_clearing_doctypes = {"Cargo Location Log": 90}

export_python_type_annotations = True
