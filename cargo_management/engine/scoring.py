"""Ranks options that already passed every hard rule."""

CRITERIA = ("cost", "carbon", "time", "utilisation", "reliability")

PROFILES = {
	"Lowest Cost": {"cost": 65, "carbon": 5, "time": 10, "utilisation": 10, "reliability": 10},
	"Lowest Carbon": {"cost": 10, "carbon": 65, "time": 5, "utilisation": 10, "reliability": 10},
	"Fastest": {"cost": 10, "carbon": 5, "time": 65, "utilisation": 5, "reliability": 15},
	"Balanced": {"cost": 35, "carbon": 25, "time": 10, "utilisation": 20, "reliability": 10},
}


def rank(options: list[dict], weights: dict) -> list[dict]:
	"""Score options 0-100 and sort them, best first.

	Cost, carbon and time are judged against the best option on offer: twice the lowest cost scores 50.
	Utilisation and reliability are already shares of 1. A criterion that no option has data for (say,
	no fuel price is set) is left out instead of flattering everyone equally. Options that miss the
	delivery deadline always rank below those that meet it.
	"""
	if not options:
		return []
	lowest = {c: min(o[c] for o in options) for c in ("cost", "carbon", "time")}
	active = {}
	for criterion in CRITERIA:
		has_data = any(o.get(criterion) for o in options)
		if has_data and weights.get(criterion, 0) > 0:
			active[criterion] = weights[criterion]
	total = sum(active.values()) or 1

	for option in options:
		parts = {}
		for criterion in active:
			value = option.get(criterion) or 0
			if criterion in lowest:
				parts[criterion] = lowest[criterion] / value if value else 1.0
			else:
				parts[criterion] = min(max(value, 0), 1)
		option["score_parts"] = {c: round(v * 100, 1) for c, v in parts.items()}
		option["score"] = round(sum(parts[c] * active[c] for c in active) * 100 / total, 1)
	return sorted(
		options,
		key=lambda o: (bool(o.get("late")), -o["score"], o["cost"], o["carbon"], str(o.get("key", ""))),
	)


def shrunk_factor(ratios_sum: float, count: int, prior: float = 1.0, strength: float = 5.0) -> float:
	"""Average of what was observed, pulled towards `prior` while there is little evidence."""
	if strength + count == 0:
		return prior
	return (prior * strength + ratios_sum) / (strength + count)
