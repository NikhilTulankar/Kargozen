frappe.listview_settings["Cargo Order"] = {
	add_fields: ["status", "destination"],
	has_indicator_for_draft: true,
	get_indicator(doc) {
		const colors = {
			Draft: "red",
			Booked: "blue",
			"In Transit": "orange",
			"On Hold": "yellow",
			Delivered: "green",
			Cancelled: "gray",
		};
		return [__(doc.status), colors[doc.status], `status,=,${doc.status}`];
	},
};
