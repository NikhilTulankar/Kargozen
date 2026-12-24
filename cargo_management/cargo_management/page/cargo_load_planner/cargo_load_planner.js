// Copyright (c) 2026, Nikhil Tulankar and contributors
// For license information, please see license.txt

frappe.pages["cargo-load-planner"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Load Planner"), single_column: true });
	frappe.require(["cargo_ai.bundle.js", "cargo_ai.bundle.css"], () => new LoadPlanner(page));
};

class LoadPlanner {
	constructor(page) {
		this.page = page;
		this.$body = $(`<div class="cm-planner"><div class="cm-form"></div><div class="cm-result"></div></div>`).appendTo(
			page.main
		);
		this.make_form();
		this.show({ empty: __("Describe the load and press Suggest a Truck.") });
		page.set_primary_action(__("Suggest a Truck"), () => this.plan());
		page.set_secondary_action(__("Create Cargo Order"), () => this.create_order());
	}

	make_form() {
		this.form = new frappe.ui.FieldGroup({
			body: this.$body.find(".cm-form"),
			fields: [
				{ fieldname: "load_type", label: __("Load Type"), fieldtype: "Link", options: "Cargo Load Type", reqd: 1,
					onchange: () => this.apply_load_type() },
				{ fieldname: "priority", label: __("Decide For"), fieldtype: "Select", default: "Balanced",
					options: ["Balanced", "Lowest Cost", "Lowest Carbon", "Fastest"] },
				{ fieldtype: "Column Break" },
				{ fieldname: "route", label: __("Saved Route"), fieldtype: "Link", options: "Cargo Route",
					onchange: () => this.apply_route() },
				{ fieldname: "distance_km", label: __("Distance One Way (km)"), fieldtype: "Float", reqd: 1 },
				{ fieldtype: "Column Break" },
				{ fieldname: "terrain", label: __("Terrain"), fieldtype: "Select", options: ["Plain", "Rolling", "Hilly"], default: "Plain" },
				{ fieldname: "traffic", label: __("Road Type"), fieldtype: "Select", options: ["Highway", "Mixed", "City"], default: "Highway" },
				{ fieldtype: "Column Break" },
				{ fieldname: "pickup_time", label: __("Pickup Time"), fieldtype: "Datetime", default: frappe.datetime.now_datetime() },
				{ fieldname: "return_empty", label: __("Truck Returns Empty"), fieldtype: "Check", default: 1 },
				{ fieldtype: "Section Break" },
				{
					fieldname: "packages", label: __("Packages"), fieldtype: "Table", in_place_edit: true, reqd: 1,
					data: [{ idx: 1, name: "row 1", description: __("Cartons"), qty: 1, stackable: 1, rotatable: 1 }],
					fields: [
						{ fieldname: "description", label: __("Description"), fieldtype: "Data", in_list_view: 1, columns: 2 },
						{ fieldname: "qty", label: __("Qty"), fieldtype: "Int", in_list_view: 1, columns: 1, default: 1 },
						{ fieldname: "unit_weight_kg", label: __("Weight Each (kg)"), fieldtype: "Float", in_list_view: 1, columns: 2 },
						{ fieldname: "length_cm", label: __("Length (cm)"), fieldtype: "Float", in_list_view: 1, columns: 1 },
						{ fieldname: "width_cm", label: __("Width (cm)"), fieldtype: "Float", in_list_view: 1, columns: 1 },
						{ fieldname: "height_cm", label: __("Height (cm)"), fieldtype: "Float", in_list_view: 1, columns: 1 },
						{ fieldname: "stackable", label: __("Stackable"), fieldtype: "Check", in_list_view: 1, columns: 1, default: 1 },
						{ fieldname: "rotatable", label: __("Can Turn"), fieldtype: "Check", in_list_view: 1, columns: 1, default: 1 },
					],
				},
			],
		});
		this.form.make();
	}

	async apply_route() {
		const name = this.form.get_value("route");
		if (!name || name === this.route) return;
		this.route = name;
		const { distance_km, terrain, traffic } = await frappe.db.get_doc("Cargo Route", name);
		this.form.set_values({ distance_km, terrain, traffic });
	}

	async apply_load_type() {
		const name = this.form.get_value("load_type");
		if (!name || name === this.load_type) return;
		this.load_type = name;
		const r = await frappe.db.get_value("Cargo Load Type", name, "is_fragile");
		if (cint(r.message.is_fragile)) {
			const table = this.form.fields_dict.packages;
			table.df.data.forEach((row) => (row.stackable = 0));
			table.grid.refresh();
		}
	}

	async plan() {
		const load = this.form.get_values();
		if (!load) return;
		load.company = frappe.defaults.get_user_default("Company");
		const r = await frappe.call({
			method: "cargo_management.api.plan_load",
			args: { load },
			freeze: true,
		});
		const data = r.message;
		const own = data.options.some((o) => !o.is_hire);
		const lines = data.rejected.map((x) => `${x.truck || x.truck_type}: ${x.reason}`);
		if (!own && data.options.length) {
			lines.unshift(__("None of your own trucks can take this load, so these are truck types to hire."));
		}
		this.show({ options: data.options, modes: data.modes, note: lines.join("\n"), currency: data.currency });
	}

	show(data) {
		cargo_management.render_decision(this.$body.find(".cm-result"), data);
	}

	async create_order() {
		const load = this.form.get_values();
		if (!load) return;
		const packages = load.packages;
		delete load.packages;
		await frappe.model.with_doctype("Cargo Order"); // field defaults come from its definition
		const doc = frappe.model.get_new_doc("Cargo Order");
		const route = load.route ? await frappe.db.get_doc("Cargo Route", load.route) : {};
		Object.assign(doc, load, { origin: route.origin, destination: route.destination });
		packages.forEach((row) => {
			const child = frappe.model.add_child(doc, "Cargo Order Item", "packages");
			["description", "qty", "unit_weight_kg", "length_cm", "width_cm", "height_cm", "stackable", "rotatable"].forEach(
				(field) => (child[field] = row[field])
			);
		});
		frappe.set_route("Form", "Cargo Order", doc.name);
	}
}
