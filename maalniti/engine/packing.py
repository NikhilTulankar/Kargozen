"""Does the cargo physically fit, and in how many truck loads?

Block packing with guillotine cuts. Each step puts a solid block of identical packages into a free
space, then cuts what is left into three smaller free spaces (in front, beside, on top). Every plan
it returns is one that can really be loaded. It is a heuristic, so for awkward mixes a skilled loader
may do slightly better; it never claims a fit that does not exist.
"""

import math
from dataclasses import dataclass, field

EPS = 1e-6


@dataclass
class Package:
	qty: int
	weight: float  # kg, one package
	length: float = 0  # cm
	width: float = 0
	height: float = 0
	volume: float = 0  # m3, one package
	stackable: bool = True
	rotatable: bool = True  # may be turned on the floor; it always stays upright

	@property
	def has_dimensions(self) -> bool:
		return self.length > 0 and self.width > 0 and self.height > 0

	@property
	def unit_volume(self) -> float:
		if self.has_dimensions:
			return self.length * self.width * self.height / 1e6
		return self.volume


@dataclass
class Hold:
	"""The usable loading space of one truck."""

	payload: float  # kg
	length: float = 0  # cm
	width: float = 0
	height: float = 0
	volume: float = 0  # m3

	@property
	def has_dimensions(self) -> bool:
		return self.length > 0 and self.width > 0 and self.height > 0

	@property
	def capacity(self) -> float:
		if self.volume:
			return self.volume
		return self.length * self.width * self.height / 1e6


@dataclass
class LoadPlan:
	fits: bool
	loads: list = field(default_factory=list)  # kg carried by each truck load
	method: str = ""  # "3D", "Volume" or "Weight"
	reason: str = ""

	@property
	def trips(self) -> int:
		return len(self.loads)


def plan_loads(packages, hold, max_loads=5, packing_efficiency=0.85) -> LoadPlan:
	packages = [p for p in packages if p.qty > 0]
	if not packages:
		return LoadPlan(False, reason="No packages to load")
	if hold.payload <= 0:
		return LoadPlan(False, reason="Truck has no payload capacity")

	heaviest = max(p.weight for p in packages)
	if heaviest > hold.payload + EPS:
		return LoadPlan(
			False, reason=f"One package weighs {heaviest:,.0f} kg, over the {hold.payload:,.0f} kg payload"
		)
	if hold.has_dimensions:
		for package in packages:
			if package.has_dimensions and not _orientations(package, hold.length, hold.width, hold.height):
				return LoadPlan(
					False,
					reason=(
						f"A {package.length:g} x {package.width:g} x {package.height:g} cm package does not "
						f"fit the {hold.length:g} x {hold.width:g} x {hold.height:g} cm load space"
					),
				)
		if all(p.has_dimensions for p in packages):
			return _plan_3d(packages, hold, max_loads)

	return _plan_bulk(packages, hold, max_loads, packing_efficiency)


def _plan_bulk(packages, hold, max_loads, efficiency):
	"""Without full dimensions only total weight and total volume can be compared."""
	weight = sum(p.qty * p.weight for p in packages)
	volume = sum(p.qty * p.unit_volume for p in packages)
	loads = math.ceil(weight / hold.payload - EPS)
	method = "Weight"
	if volume and hold.capacity:
		loads = max(loads, math.ceil(volume / (hold.capacity * efficiency) - EPS))
		method = "Volume"
	loads = max(loads, 1)
	if loads > max_loads:
		return LoadPlan(False, method=method, reason=f"Needs {loads} loads, over the limit of {max_loads}")
	return LoadPlan(True, [weight / loads] * loads, method)


def _plan_3d(packages, hold, max_loads):
	remaining = [p.qty for p in packages]
	# large packages first; ones that nothing may sit on go last so they end up on top
	order = sorted(range(len(packages)), key=lambda i: (not packages[i].stackable, -packages[i].unit_volume))
	loads = []
	while any(remaining):
		if len(loads) == max_loads:
			return LoadPlan(False, method="3D", reason=f"Needs more than {max_loads} loads")
		weight = _fill_one(packages, remaining, order, hold)
		if weight is None:
			return LoadPlan(False, method="3D", reason="Packages cannot be arranged in the load space")
		loads.append(weight)
	return LoadPlan(True, loads, "3D")


def _fill_one(packages, remaining, order, hold):
	"""Fill one truck, reducing `remaining` in place. Returns the weight loaded."""
	spaces = [(hold.length, hold.width, hold.height)]
	weight = 0.0
	placed = False
	for i in order:
		package = packages[i]
		while remaining[i]:
			allowed = remaining[i]
			if package.weight > 0:
				allowed = min(allowed, int((hold.payload - weight) / package.weight + EPS))
			best = _best_block(package, allowed, spaces) if allowed > 0 else None
			if not best:
				break
			_, index, (nx, ny, nz), (length, width) = best
			sl, sw, sh = spaces.pop(index)
			bl, bw, bh = nx * length, ny * width, nz * package.height
			spaces += [(sl - bl, sw, sh), (bl, sw - bw, sh)]
			if package.stackable:
				spaces.append((bl, bw, sh - bh))
			spaces = [s for s in spaces if min(s) > EPS]
			count = nx * ny * nz
			remaining[i] -= count
			weight += count * package.weight
			placed = True
	return weight if placed else None


def _best_block(package, allowed, spaces):
	"""The block holding most packages, in the smallest space that offers it."""
	best = None
	for index, (sl, sw, sh) in enumerate(spaces):
		for length, width in _orientations(package, sl, sw, sh):
			nx, ny = int(sl / length + EPS), int(sw / width + EPS)
			nz = int(sh / package.height + EPS) if package.stackable else 1
			# only complete layers and rows; the next round places the remainder
			nz = min(nz, allowed)
			ny = min(ny, allowed // nz)
			nx = min(nx, allowed // (nz * ny))
			key = (-(nx * ny * nz), sl * sw * sh)
			if best is None or key < best[0]:
				best = (key, index, (nx, ny, nz), (length, width))
	return best


def _orientations(package, sl, sw, sh):
	if package.height > sh + EPS:
		return []
	options = [(package.length, package.width)]
	if package.rotatable and package.length != package.width:
		options.append((package.width, package.length))
	return [(a, b) for a, b in options if a <= sl + EPS and b <= sw + EPS]
