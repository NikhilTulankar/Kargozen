frappe.provide("cargo_management");

const esc = (value) => frappe.utils.escape_html(String(value ?? ""));
const num = (value, digits = 0) => format_number(flt(value), null, digits);

function hours(value) {
	value = flt(value);
	return value < 48 ? __("{0} h", [num(value, 1)]) : __("{0} days", [num(value / 24, 1)]);
}

function meter(label, percent) {
	const width = Math.min(flt(percent), 100);
	return `<div class="cm-meter"><span>${label}</span><i><b style="width:${width}%"></b></i><em>${num(percent)}%</em></div>`;
}

function truck_card(o, currency, on_pick, chosen) {
	const is_chosen = chosen && chosen === (o.truck || o.truck_type);
	const title = o.truck ? esc(o.truck) : __("Hire: {0}", [esc(o.truck_type)]);
	return `<div class="cm-card ${is_chosen ? "cm-chosen" : ""}">
		<div class="cm-head">
			<div><strong>${title}</strong><small>${o.truck ? esc(o.truck_type) : __("Not in your fleet")}</small></div>
			<div class="cm-score" title="${__("Score out of 100 for the chosen priority")}">${num(o.score)}</div>
		</div>
		<dl>
			<div><dt>${__("Cost")}</dt><dd>${format_currency(o.total_cost, currency, 0)}</dd></div>
			<div><dt>${__("Fuel")}</dt><dd>${num(o.fuel_qty, 1)} ${esc(o.fuel_uom)}</dd></div>
			<div><dt>${__("CO2e")}</dt><dd>${num(o.co2e_kg, 1)} kg</dd></div>
			<div><dt>${__("Transit")}</dt><dd>${hours(o.transit_hours)}</dd></div>
			<div><dt>${__("Loads")}</dt><dd>${cint(o.trips)}</dd></div>
		</dl>
		${meter(__("Payload"), o.weight_utilisation)}${meter(__("Volume"), o.volume_utilisation)}
		<p>${esc(o.reason)}</p>
		${
			is_chosen
				? `<span class="cm-picked">${__("Selected")}</span>`
				: on_pick
					? `<button type="button" class="btn btn-default btn-xs" data-truck="${esc(o.truck)}" data-type="${esc(o.truck_type)}">${__("Use This Truck")}</button>`
					: ""
		}
	</div>`;
}

function mode_table(modes, currency) {
	if (!modes || modes.length < 2) return "";
	const priced = modes.every((m) => flt(m.total_cost));
	const rows = modes
		.map(
			(m) => `<tr><td>${esc(m.transport_mode)}</td><td>${num(m.score)}</td>
			<td>${flt(m.total_cost) ? format_currency(m.total_cost, currency, 0) : __("Not set")}</td>
			<td>${num(m.co2e_kg, 1)}</td><td>${hours(m.transit_hours)}</td></tr>`
		)
		.join("");
	return `<h5>${__("Transport modes compared")}</h5>
		<div class="cm-scroll"><table class="cm-table"><thead><tr><th>${__("Mode")}</th><th>${__("Score")}</th>
		<th>${__("Cost")}</th><th>${__("CO2e (kg)")}</th><th>${__("Transit")}</th></tr></thead><tbody>${rows}</tbody></table></div>
		<p class="cm-note">${__("Road uses the selected truck, or the first suggestion. Other modes use averages and exclude the drive to and from the terminal.")}
		${priced ? "" : " " + __("Cost is left out of the scores until every mode has one.")}</p>`;
}

cargo_management.render_decision = function (wrapper, data) {
	const { options, modes, note, currency, chosen, on_pick } = data;
	const $wrapper = $(wrapper);
	if (!options || (!options.length && !note)) {
		$wrapper.html(`<div class="cm-empty">${esc(data.empty)}</div>`);
		return;
	}
	const notes = note
		? `<details class="cm-rejected" ${options.length && !options[0].is_hire ? "" : "open"}><summary>${__("Trucks ruled out, and why")}</summary>
			<ul>${note.split("\n").map((line) => `<li>${esc(line)}</li>`).join("")}</ul></details>`
		: "";
	$wrapper.html(`<div class="cm-decision">
		${options.length ? `<h5>${__("Suggested trucks, best first")}</h5>` : `<h5>${__("No suitable truck")}</h5>`}
		<div class="cm-cards">${options.map((o) => truck_card(o, currency, on_pick, chosen)).join("")}</div>
		${notes}${mode_table(modes, currency)}</div>`);
	if (on_pick) {
		$wrapper.find("button[data-type]").on("click", function () {
			on_pick(this.dataset.truck, this.dataset.type);
		});
	}
};
