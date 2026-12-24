app_name = "cargo_management"
app_title = "Cargo Management"
app_publisher = "Nikhil Tulankar"
app_description = "Truck selection, fuel, carbon and order tracking for logistics on ERPNext"
app_email = "tulankarnikhil9@gmail.com"
app_license = "mit"
app_logo_url = "/assets/cargo_management/images/cargo-logo.svg"
app_home = "/desk/cargo-management"

required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": app_logo_url,
		"title": app_title,
		"route": app_home,
		"has_permission": "cargo_management.setup.install.has_app_permission",
	}
]

after_install = "cargo_management.setup.install.after_install"
after_migrate = "cargo_management.setup.install.after_migrate"
before_uninstall = "cargo_management.setup.install.before_uninstall"

doc_events = {
	"Sales Invoice": {
		"on_submit": "cargo_management.cargo_management.doctype.cargo_order.cargo_order.update_billing_status",
		"on_cancel": "cargo_management.cargo_management.doctype.cargo_order.cargo_order.update_billing_status",
	}
}

export_python_type_annotations = True
