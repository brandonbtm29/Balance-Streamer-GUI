"""Saving config.json when other computers share it (Syncthing).

Every copy of the app keeps config.json in memory and used to write all of it back, so a copy that
saved (when recording starts, a tab closes, the window closes) put back its own old view of every
tab: a change made on another computer (the smoothing, say) quietly went back. Now a save is a
three-way merge: what this copy changed since it last read or wrote the file wins, and everything
else comes from the file as it is now. Dicts merge key by key, all the way down to single settings;
``saved_tabs`` merges entry by entry, by name, so a configuration saved elsewhere is never dropped.
"""

MISSING = object()  # "not there": a key that is absent, or was deleted


def merge(base, ours, theirs):
    """``base``: the file as this copy last read or wrote it; ``ours``: this copy's config now;
    ``theirs``: the file now. Returns the merged value (MISSING if it should be left out)."""
    if isinstance(ours, dict) and isinstance(theirs, dict):
        return _merge_dicts(base if isinstance(base, dict) else {}, ours, theirs)
    if _same(ours, base):  # not changed here: the file's value (which may be "deleted")
        return theirs
    if _same(theirs, base):  # changed only here
        return ours
    if ours is MISSING:  # deleted here but changed elsewhere: keep the other computer's change
        return theirs
    return ours  # changed in both places: this copy is saving now


def _same(a, b):
    if a is MISSING or b is MISSING:
        return a is b
    return a == b


def _merge_dicts(base, ours, theirs, order="theirs"):
    keys = list(theirs) + [k for k in ours if k not in theirs]
    if order == "ours":
        keys = list(ours) + [k for k in theirs if k not in ours]
    out = {}
    for key in keys:
        if key == "saved_tabs":
            value = merge_named_list(base.get(key, MISSING), ours.get(key, MISSING), theirs.get(key, MISSING))
        elif (
            key == "known_balances" and isinstance(ours.get(key), dict) and isinstance(theirs.get(key), dict)
        ):
            b = base.get(key) if isinstance(base.get(key), dict) else {}
            value = _merge_dicts(b, ours[key], theirs[key], order="ours")  # this copy's tab order
        else:
            value = merge(base.get(key, MISSING), ours.get(key, MISSING), theirs.get(key, MISSING))
        if value is not MISSING:
            out[key] = value
    return out


def _by_name(items):
    if not isinstance(items, list):
        return {}
    return {str(item.get("name")): item for item in items if isinstance(item, dict) and item.get("name")}


def merge_named_list(base, ours, theirs):
    """A list of dicts with a "name" each (saved tab configurations), merged entry by entry."""
    if not isinstance(ours, list) and not isinstance(theirs, list):
        return merge(base, ours, theirs)
    merged = _merge_dicts(_by_name(base), _by_name(ours), _by_name(theirs))
    order = list(_by_name(theirs)) + [n for n in _by_name(ours) if n not in _by_name(theirs)]
    return [merged[name] for name in order if name in merged]
