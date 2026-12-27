// Copyright (c) 2026, Nikhil Tulankar and contributors
// For license information, please see license.txt

frappe.ui.form.on("Cargo Order", {
	setup(frm) {
		frm.set_query("driver", () => ({ filters: { status: "Active" } }));
		frm.set_query("truck", () => ({ filters: { status: ["!=", "Inactive"] } }));
		frm.set_query("truck_type", () => ({ filters: { disabled: 0 } }));
		frm.set_query("transport_mode", () => ({ filters: { enabled: 1 } }));
		frm.set_query("service", "services", () => ({ filters: { disabled: 0 } }));
	},

	onload(frm) {
		if (frm.is_new() && !frm.doc.amended_from) {
			frappe.db
				.get_single_value("Kargozen Settings", "default_priority")
				.then((value) => value && !frm.doc.customer && frm.set_value("priority", value));
		}
	},

	refresh(frm) {
		frm.trigger("show_decision");
		frm.trigger("set_choice_state");
		show_gps(frm);
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.add_custom_button(__("Find Best Truck"), async () => {
				await frm.set_value("truck_selection", "Automatic");
				frm.dirty();
				await frm.save();
				frm.scroll_to_field("suggestion_html");
			});
		}
		if (frm.doc.docstatus === 1) {
			add_tracking_buttons(frm);
			add_delivery_note_buttons(frm);
			if (frm.doc.billing_status !== "Billed" && flt(frm.doc.total_charge)) {
				frm.add_custom_button(
					__("Sales Invoice"),
					() =>
						frappe.model.open_mapped_doc({
							method: "kargozen.kargozen.doctype.cargo_order.cargo_order.make_sales_invoice",
							frm,
						}),
					__("Create")
				);
			}
			frm.add_custom_button(
				__("View Tracking Page"),
				() => window.open(`/cargo-tracking?no=${encodeURIComponent(frm.doc.tracking_no)}`, "_blank"),
				__("Tracking")
			);
			if (frm.doc.status !== "Delivered") {
				frm.add_custom_button(__("Driver GPS Link"), () => share_driver_link(frm), __("Tracking"));
			}
			frm.add_custom_button(__("Copy Tracking Link"), () =>
				frappe.utils.copy_to_clipboard(
					`${window.location.origin}/cargo-tracking?no=${encodeURIComponent(frm.doc.tracking_no)}`
				)
			);
		}
		if (!frm.is_new() && frm.doc.docstatus < 2 && (frm.doc.suggestions || []).length) {
			frappe.db.get_single_value("Kargozen Settings", "advisor_enabled").then((enabled) => {
				if (!cint(enabled)) return;
				frm.add_custom_button(__("Ask AI Advisor"), () =>
					frm
						.call({ method: "ask_advisor", doc: frm.doc, freeze: true, freeze_message: __("Asking...") })
						.then(() => frm.reload_doc())
				);
			});
		}
	},

	show_decision(frm) {
		const wrapper = frm.fields_dict.suggestion_html.$wrapper;
		frappe.require(["cargo_ai.bundle.js", "cargo_ai.bundle.css"], () => {
			const editable = frm.doc.docstatus === 0 && cint(frm.doc.is_road);
			kargozen.render_decision(wrapper, {
				options: frm.doc.suggestions || [],
				modes: frm.doc.mode_options || [],
				note: frm.doc.decision_note,
				currency: frappe.get_doc(":Company", frm.doc.company)?.default_currency,
				chosen: cint(frm.doc.is_road) ? frm.doc.truck || frm.doc.truck_type : null,
				empty: __("Save the order to see which trucks suit this load."),
				on_pick: editable
					? async (truck, truck_type) => {
							await frm.set_value("truck_selection", "Manual");
							await frm.set_value("truck", truck || "");
							await frm.set_value("truck_type", truck_type);
							frm.save();
						}
					: null,
			});
		});
	},

	set_choice_state(frm) {
		const manual = frm.doc.truck_selection === "Manual";
		frm.set_df_property("truck", "read_only", manual ? 0 : 1);
		frm.set_df_property("truck_type", "read_only", manual && !frm.doc.truck ? 0 : 1);
	},

	truck_selection: (frm) => frm.trigger("set_choice_state"),

	truck(frm) {
		frm.trigger("set_choice_state");
		if (frm.doc.truck) {
			frappe.db
				.get_value("Cargo Truck", frm.doc.truck, "truck_type")
				.then((r) => frm.set_value("truck_type", r.message.truck_type));
		}
	},

	async route(frm) {
		if (!frm.doc.route) return;
		const route = await frappe.db.get_doc("Cargo Route", frm.doc.route);
		const { origin, destination, distance_km, terrain, traffic } = route;
		frm.set_value({ origin, destination, distance_km, terrain, traffic });
	},

	async load_type(frm) {
		if (!frm.doc.load_type) return;
		const r = await frappe.db.get_value("Cargo Load Type", frm.doc.load_type, "is_fragile");
		frm.fragile = cint(r.message.is_fragile);
		if (frm.fragile) {
			(frm.doc.packages || []).forEach((row) =>
				frappe.model.set_value(row.doctype, row.name, "stackable", 0)
			);
		}
	},
});

frappe.ui.form.on("Cargo Order Item", {
	packages_add(frm, cdt, cdn) {
		if (frm.fragile) frappe.model.set_value(cdt, cdn, "stackable", 0);
	},
	qty(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (flt(row.qty_per_package)) {
			frappe.model.set_value(cdt, cdn, "goods_qty", cint(row.qty) * flt(row.qty_per_package));
		}
		update_row(frm, cdt, cdn);
	},
	unit_weight_kg: update_row,
	length_cm: update_row,
	width_cm: update_row,
	height_cm: update_row,
	unit_volume_cbm: update_row,
});

frappe.ui.form.on("Cargo Order Service", {
	async service(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.service) return;
		const r = await frappe.db.get_value("Cargo Service", row.service, "rate");
		frappe.model.set_value(cdt, cdn, "rate", r.message.rate);
	},
});

// totals are worked out again on the server; this is only for instant feedback
function update_row(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (flt(row.length_cm) && flt(row.width_cm) && flt(row.height_cm)) {
		row.unit_volume_cbm = (row.length_cm * row.width_cm * row.height_cm) / 1e6;
	}
	row.total_weight_kg = flt(row.unit_weight_kg) * cint(row.qty);
	row.total_volume_cbm = flt(row.unit_volume_cbm) * cint(row.qty);
	frm.refresh_field("packages");
	const sum = (field) => (frm.doc.packages || []).reduce((total, r) => total + flt(r[field]), 0);
	frm.set_value("total_packages", sum("qty"));
	frm.set_value("total_weight_kg", sum("total_weight_kg"));
	frm.set_value("total_volume_cbm", sum("total_volume_cbm"));
}

function add_delivery_note_buttons(frm) {
	if (frm.doc.sales_order && !frm.doc.delivery_note && frappe.model.can_create("Delivery Note")) {
		frm.add_custom_button(
			__("Delivery Note"),
			() =>
				frappe.model.open_mapped_doc({
					method: "kargozen.integrations.erpnext_links.make_delivery_note",
					frm,
				}),
			__("Create")
		);
	}
	if (!frm.doc.sales_order && !frm.doc.delivery_note) return;
	frm.add_custom_button(__("E-way Bill"), async () => {
		const status = (await frm.call({ method: "eway_bill_status", doc: frm.doc })).message;
		if (status.ewaybill) {
			frappe.msgprint(__("E-way bill {0} is already made.", [frappe.utils.escape_html(status.ewaybill)]));
			return;
		}
		if (status.ready) {
			choose_eway_bill_document(status);
			return;
		}
		const lines = status.missing.map((line) => `<li>${frappe.utils.escape_html(line)}</li>`).join("");
		frappe.msgprint({
			title: __("Before the E-way Bill"),
			indicator: "orange",
			message: `<p>${__("Still needed:")}</p><ul>${lines}</ul>`,
		});
	});
}

// a sale goes on a Tax Invoice; a Delivery Note becomes a Delivery Challan on the e-way bill
function choose_eway_bill_document(status) {
	const dialog = new frappe.ui.Dialog({
		title: __("Make the E-way Bill"),
		fields: [
			{
				fieldtype: "HTML",
				options: `<p>${__("The truck details are filled in. Which document travels with the goods?")}</p>
					<ul><li>${__("<b>Sales Invoice</b>: an ordinary sale. Supply type is Supply.")}</li>
					<li>${__("<b>Delivery Note</b>: job work, own use or other movement without an invoice (delivery challan).")}</li></ul>
					<p>${__("Then use e-Waybill > Generate on that document.")}</p>
					${status.from_delivery_note ? "" : `<p class="text-muted">${__("To use the Delivery Note, turn on e-Waybill from Delivery Note in GST Settings.")}</p>`}`,
			},
		],
		primary_action_label: __("Sales Invoice"),
		primary_action() {
			dialog.hide();
			if (status.sales_invoice) {
				frappe.set_route("Form", "Sales Invoice", status.sales_invoice);
			} else {
				frappe.model.open_mapped_doc({
					method: "erpnext.stock.doctype.delivery_note.delivery_note.make_sales_invoice",
					source_name: status.delivery_note,
				});
			}
		},
		secondary_action_label: status.from_delivery_note ? __("Delivery Note") : null,
		secondary_action: status.from_delivery_note
			? () => {
					dialog.hide();
					frappe.set_route("Form", "Delivery Note", status.delivery_note);
				}
			: null,
	});
	dialog.show();
}

async function show_gps(frm) {
	const $gps = frm.fields_dict.gps_html.$wrapper;
	clearInterval(frm.gps_timer);
	if (frm.doc.docstatus !== 1 || !["In Transit", "On Hold"].includes(frm.doc.status)) {
		const hint =
			frm.doc.docstatus === 1 && frm.doc.status === "Booked"
				? __("GPS starts to count when you press Tracking > Start Trip.")
				: __("GPS positions are recorded from Start Trip until delivery.");
		$gps.html(`<p class="text-muted">${hint}</p>`);
		return;
	}
	const name = frm.doc.name;
	let wait = 15000;
	const update = async () => {
		if (document.hidden || frm.doc.name !== name || !$gps.is(":visible")) return;
		const { last, truck_ready } = (await frappe.call("kargozen.gps.get_order_gps", { order: name })).message;
		if (frm.doc.name !== name) return;
		wait = last ? 60000 : 15000;
		if (!last) {
			$gps.html(
				`<p class="text-muted">${
					truck_ready
						? __("Waiting for the first signal from the truck's GPS.")
						: __("No GPS yet. Send the driver a link from Tracking > Driver GPS Link, or set up GPS on the truck.")
				}</p>`
			);
			return;
		}
		const at = [last.latitude, last.longitude].map((v) => flt(v).toFixed(5));
		const map = `https://www.openstreetmap.org/?mlat=${at[0]}&mlon=${at[1]}#map=13/${at[0]}/${at[1]}`;
		$gps.html(`<p><span class="indicator-pill ${last.active ? "green" : "orange"}">${
			last.active ? __("GPS Active") : __("No Recent Signal")
		}</span></p>
			<p><b>${frappe.utils.escape_html(last.place || at.join(", "))}</b><br>
			${__("Signal {0}", [frappe.datetime.comment_when(last.gps_time)])}, ${format_number(last.speed_kmh, null, 0)} km/h${
				last.progress === null ? "" : `, ${__("{0}% of the way", [last.progress])}`
			}</p>
			<p><a href="${map}" target="_blank" rel="noopener noreferrer">${__("Open on Map")}</a></p>`);
	};
	// the section is hidden until its tab is opened, so look often but ask the server rarely
	let asked = 0;
	const tick = () => {
		if ($gps.is(":visible") && Date.now() - asked > wait) {
			asked = Date.now();
			update();
		}
	};
	frm.gps_timer = setInterval(tick, 1000);
	tick();
}

async function share_driver_link(frm) {
	const key = (await frappe.call("kargozen.gps.get_driver_link", { order: frm.doc.name })).message;
	const link = `${window.location.origin}/cargo-driver?key=${key}`;
	const text = __("Please open this link and share your location for the trip {0} to {1}: {2}", [
		frm.doc.origin,
		frm.doc.destination,
		link,
	]);
	const insecure = window.location.protocol !== "https:";
	const dialog = new frappe.ui.Dialog({
		title: __("Driver GPS Link"),
		fields: [
			{
				fieldtype: "HTML",
				options: `<p>${__("The driver opens this link on a phone and follows the steps. It stops working when the order is delivered.")}</p>
					<p>${insecure ? __("This site uses http, so the link helps the driver use the free Traccar Client app, which works on http.") : __("The driver can use the browser, or the free Traccar Client app that also works with the screen off.")}</p>
					${frm.doc.started_at ? "" : `<p><b>${__("Positions are saved after you press Tracking > Start Trip.")}</b></p>`}
					<p><code style="overflow-wrap:anywhere">${frappe.utils.escape_html(link)}</code></p>`,
			},
		],
		primary_action_label: __("Copy Link"),
		primary_action: () => frappe.utils.copy_to_clipboard(link),
		secondary_action_label: __("Send by WhatsApp"),
		secondary_action: () => window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, "_blank", "noopener"),
	});
	dialog.show();
}

function add_tracking_buttons(frm) {
	const actions = {
		Booked: [["In Transit", __("Start Trip")], ["On Hold", __("Put on Hold")]],
		"In Transit": [
			["In Transit", __("Update Location")],
			["On Hold", __("Put on Hold")],
			["Delivered", __("Mark Delivered")],
		],
		"On Hold": [["In Transit", __("Resume Trip")]],
	};
	(actions[frm.doc.status] || []).forEach(([status, label]) =>
		frm.add_custom_button(label, () => track(frm, status, label), __("Tracking"))
	);
}

function track(frm, status, label) {
	const fields = [
		{
			fieldname: "location",
			fieldtype: "Data",
			label: __("Location"),
			default: status === "Delivered" ? frm.doc.destination : frm.doc.current_location,
		},
		{ fieldname: "remarks", fieldtype: "Small Text", label: __("Remarks (Visible to the Customer)") },
	];
	if (status === "Delivered" && cint(frm.doc.is_road)) {
		fields.push(
			{ fieldtype: "Section Break" },
			{
				fieldname: "actual_km",
				fieldtype: "Float",
				label: __("Actual Distance (km)"),
				description: __("Estimate: {0}, the whole round trip", [format_number(frm.doc.total_km, null, 0)]),
			},
			{ fieldtype: "Column Break" },
			{
				fieldname: "actual_fuel",
				fieldtype: "Float",
				label: __("Actual Fuel ({0})", [frm.doc.fuel_uom]),
				description: __("Estimate: {0}", [format_number(frm.doc.fuel_qty, null, 1)]),
			}
		);
	}
	const dialog = new frappe.ui.Dialog({
		title: label,
		fields,
		primary_action_label: label,
		primary_action(values) {
			frm.call({ method: "update_tracking", doc: frm.doc, args: { status, ...values }, freeze: true }).then(
				() => {
					dialog.hide();
					frm.reload_doc();
				}
			);
		},
	});
	dialog.show();
}
