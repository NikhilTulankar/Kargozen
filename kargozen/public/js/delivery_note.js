frappe.ui.form.on("Delivery Note", {
	refresh(frm) {
		const can_ship = !frm.is_new() && frm.doc.docstatus < 2 && !frm.doc.is_return && !frm.doc.cargo_order;
		if (!can_ship || !frappe.model.can_create("Cargo Order")) return;
		frm.add_custom_button(
			__("Cargo Order"),
			() =>
				frappe.model.open_mapped_doc({
					method: "kargozen.integrations.erpnext_links.make_cargo_order_from_delivery_note",
					frm,
				}),
			__("Create")
		);
	},
});
