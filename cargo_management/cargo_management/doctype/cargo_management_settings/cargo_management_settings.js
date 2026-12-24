// Copyright (c) 2026, Nikhil Tulankar and contributors
// For license information, please see license.txt

frappe.ui.form.on("Cargo Management Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Load Demo Data"), () =>
			frappe.confirm(
				__("This adds sample trucks, routes, services and example prices. Your own records are not changed. Continue?"),
				() =>
					frm
						.call({ method: "load_demo_data", doc: frm.doc, freeze: true })
						.then((r) => {
							frappe.msgprint(r.message);
							frm.reload_doc();
						})
			)
		);
		frm.set_query("freight_item", () => ({ filters: { is_stock_item: 0 } }));
	},
});
