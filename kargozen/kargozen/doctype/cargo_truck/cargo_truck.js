// Copyright (c) 2026, Nikhil Tulankar and contributors
// For license information, please see license.txt

frappe.ui.form.on("Cargo Truck", {
	refresh(frm) {
		if (frm.is_new() || !frm.perm[0]?.write) return;
		frm.add_custom_button(__("Set Up GPS"), () => set_up_gps(frm));
		if (frm.doc.gps_id) {
			frm.add_custom_button(__("Change GPS ID"), () =>
				frappe.confirm(__("The phone or device in this truck stops reporting until you set it up again. Continue?"), () =>
					set_up_gps(frm, 1)
				)
			);
		}
	},
});

async function set_up_gps(frm, renew = 0) {
	const setup = (
		await frappe.call("kargozen.gps.set_up_truck", {
			truck: frm.doc.name,
			renew,
			base_url: window.location.origin,
		})
	).message;
	const dialog = new frappe.ui.Dialog({
		title: __("Set Up GPS for {0}", [frm.doc.name]),
		fields: [
			{
				fieldtype: "HTML",
				options: `<ol>
					<li>${__("On the driver's phone, install <b>Traccar Client</b>. It is free, for Android and iPhone.")}</li>
					<li>${__("In the app, open Settings and scan this code.")}</li>
					<li>${__("Turn on tracking and allow location <b>all the time</b>.")}</li></ol>
					<p style="text-align:center"><img src="${setup.qr}" width="260" height="260" alt="${__("Setup code")}"></p>
					<p>${__("Or type these into the app or a GPS device that supports the OsmAnd protocol:")}</p>
					<p>${__("Server URL")}:<br><code style="overflow-wrap:anywhere">${frappe.utils.escape_html(setup.server)}</code></p>
					<p>${__("Device identifier")}:<br><code>${frappe.utils.escape_html(setup.device_id)}</code></p>
					<p class="text-muted">${__("Positions are saved only during a trip: from Start Trip until delivery.")}</p>`,
			},
		],
	});
	dialog.show();
	frm.reload_doc();
}
