"""Decision engine of Cargo Management.

`packing`, `energy` and `scoring` are plain Python with no Frappe imports, so the arithmetic can be
read and tested on its own. `planner` feeds them from the database, `learning` calibrates them from
delivered orders, and `advisor` is the optional language-model commentary.
"""
