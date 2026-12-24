frappe.ui.form.on("Sales Order", {
	refresh(frm) {
		const open = frm.doc.docstatus === 1 && !["Closed", "On Hold"].includes(frm.doc.status);
		if (!open || flt(frm.doc.per_delivered) >= 100 || !frappe.model.can_create("Cargo Order")) return;
		frm.add_custom_button(
			__("Cargo Order"),
			() =>
				frappe.model.open_mapped_doc({
					method: "maalniti.integrations.erpnext_links.make_cargo_order",
					frm,
				}),
			__("Create")
		);
	},
});
