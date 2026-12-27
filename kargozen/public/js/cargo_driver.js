// Driver page. Browsers give a position only to https pages, so on http the page hands over to the
// Traccar Client app, which has no such limit. On https the driver can choose either.
(function () {
	const SEND_EVERY_MS = 30000;
	const MAX_WAITING = 500;
	const box = document.getElementById("share");
	const text = box.dataset;
	const title = box.querySelector("h2");
	const note = box.querySelector("p");
	const button = box.querySelector("button");
	const remember = `kargozen-share-${text.key}`;
	let sharing = false;
	let queue = [];
	let sending = false;
	let lock = null;

	function show(state, time) {
		title.textContent = text[state];
		note.textContent = text[`${state}Text`].replace("{time}", time || "");
		button.hidden = state === "ended";
		button.textContent = !sharing ? text.start : text.stop;
		button.className = !sharing ? "" : "stop";
	}

	function store(value) {
		try {
			value ? localStorage.setItem(remember, "1") : localStorage.removeItem(remember);
		} catch (error) {
			// private browsing: the driver presses the button again after a reload
		}
	}

	function stored() {
		try {
			return localStorage.getItem(remember) === "1";
		} catch (error) {
			return false;
		}
	}

	async function keep_awake() {
		try {
			if (sharing && !document.hidden) lock = await navigator.wakeLock.request("screen");
		} catch (error) {
			// not supported or battery saver is on
		}
	}

	function start() {
		if (sharing) return;
		sharing = true;
		store(true);
		show("find");
		keep_awake();
		locate();
	}

	function stop() {
		sharing = false;
		queue = [];
		if (lock) lock.release().catch(() => {});
		lock = null;
	}

	// asks for a new fix each time, so the time sent is always the time the position was measured
	function locate() {
		if (!sharing) return;
		navigator.geolocation.getCurrentPosition(
			send,
			(error) => {
				if (!sharing) return;
				if (error.code === error.PERMISSION_DENIED) {
					stop();
					store(false);
					show("denied");
				} else {
					show("find");
				}
			},
			{ enableHighAccuracy: true, maximumAge: 5000, timeout: 25000 }
		);
	}

	async function post(point) {
		const response = await fetch("/api/method/kargozen.gps.push", {
			method: "POST",
			credentials: "omit",
			headers: { "Content-Type": "application/x-www-form-urlencoded" },
			body: new URLSearchParams(point),
		});
		if (!response.ok) throw new Error(response.status);
		return (await response.json()).message.status;
	}

	async function send({ coords, timestamp }) {
		if (!sharing) return;
		queue.push({
			id: text.key,
			lat: coords.latitude,
			lon: coords.longitude,
			accuracy: Math.round(coords.accuracy || 0),
			speed: (coords.speed || 0) * 1.943844, // m/s to knots
			timestamp: Math.round(timestamp),
		});
		if (queue.length > MAX_WAITING) queue.shift();
		if (sending) return;
		sending = true;
		try {
			while (queue.length && sharing) {
				const status = await post(queue[0]);
				queue.shift();
				if (!sharing) return;
				if (["trip_ended", "unknown_device"].includes(status)) {
					stop();
					store(false);
					show("ended");
					return;
				}
				if (status === "waiting_for_trip") {
					queue = [];
					show("wait");
				} else if (!["ok", "out_of_order"].includes(status)) {
					// out_of_order: the phone repeated a position that is already saved
					show("find");
				} else {
					show("on", new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
				}
			}
		} catch (error) {
			if (sharing) show("offline");
		} finally {
			sending = false;
		}
	}

	button.addEventListener("click", () => {
		if (!sharing) {
			start();
		} else {
			stop();
			store(false);
			show("off");
		}
	});
	document.addEventListener("visibilitychange", () => {
		if (document.hidden) return;
		keep_awake();
		locate();
	});
	window.addEventListener("online", locate);
	setInterval(locate, SEND_EVERY_MS);

	const app = document.getElementById("app");
	const browser_gps = window.isSecureContext && navigator.geolocation;
	set_up_app_steps(app);
	if (!browser_gps) {
		box.hidden = true;
		app.open = true;
		app.classList.add("only");
	} else {
		show("off");
		// carry on by itself after a reload when the driver had already agreed
		if (stored()) start();
	}

	function set_up_app_steps(app) {
		const url = `${window.location.origin}/api/method/kargozen.gps.push`;
		const settings = new URLSearchParams({
			url,
			id: app.dataset.key,
			interval: 60,
			distance: 200,
			angle: 0,
			heartbeat: 300,
			accuracy: "high",
			buffer: true,
		});
		document.getElementById("app-setup").href = `org.traccar.client://config?${settings}`;
		document.getElementById("app-url").textContent = url;
		const phone = /android/i.test(navigator.userAgent)
			? "android"
			: /iphone|ipad/i.test(navigator.userAgent)
				? "ios"
				: null;
		app.querySelectorAll("[data-store]").forEach((link) => {
			link.hidden = Boolean(phone) && link.dataset.store !== phone;
		});

		const state = app.querySelector(".app-state");
		const check = async () => {
			if (!app.open || document.hidden) return;
			let result;
			try {
				const query = new URLSearchParams({ key: app.dataset.key });
				const response = await fetch(`/api/method/kargozen.gps.driver_status?${query}`, {
					credentials: "omit",
					cache: "no-store",
				});
				if (!response.ok) return;
				result = (await response.json()).message;
			} catch (error) {
				result = { status: "offline" };
			}
			const message = (app.dataset[result.status] || "").replace("{time}", result.time || "");
			if (state.textContent !== message) state.textContent = message;
			state.classList.toggle("good", result.status === "ok");
		};
		app.addEventListener("toggle", check);
		document.addEventListener("visibilitychange", check);
		setInterval(check, 10000);
	}
})();
