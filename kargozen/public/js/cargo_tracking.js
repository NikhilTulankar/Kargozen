// Public tracking page. Everything works without this script; it adds copying and live updates.
(function () {
	const REFRESH_MS = 60000;

	document.addEventListener("click", async (event) => {
		const button = event.target.closest("#copy");
		if (!button) return;
		const link = window.location.origin + button.dataset.link;
		const label = button.textContent;
		try {
			await navigator.clipboard.writeText(link);
		} catch (error) {
			// the clipboard API is blocked on plain http
			const box = document.createElement("textarea");
			box.value = link;
			box.style.position = "fixed";
			box.style.opacity = "0";
			document.body.appendChild(box);
			box.select();
			const copied = document.execCommand("copy");
			box.remove();
			if (!copied) {
				window.prompt(label, link);
				return;
			}
		}
		button.textContent = button.dataset.done;
		setTimeout(() => (button.textContent = label), 2500);
	});

	async function refresh() {
		const result = document.getElementById("result");
		if (!result || !result.dataset.live || document.hidden) return;
		try {
			const response = await fetch(window.location.href, { cache: "no-store" });
			if (!response.ok) return;
			const page = new DOMParser().parseFromString(await response.text(), "text/html");
			const fresh = page.getElementById("result");
			if (!fresh || !fresh.children.length) return;
			result.replaceWith(document.importNode(fresh, true));
			document.title = page.title;
		} catch (error) {
			// offline: keep showing the last known state and try again later
		}
	}

	setInterval(refresh, REFRESH_MS);
	document.addEventListener("visibilitychange", refresh);
})();
