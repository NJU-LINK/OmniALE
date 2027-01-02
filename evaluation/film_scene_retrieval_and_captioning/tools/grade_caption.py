"""Caption normalization helper."""
def normalize(data):
    if isinstance(data, list):
        items = data
    elif data == {}:
        items = []
    elif isinstance(data, dict):
        items = data.get("items", data.get("captions", data.get("results", data.get("targets"))))
        if items is None:
            direct = {k: v for k, v in data.items() if str(k).startswith("CAP") and isinstance(v, dict)}
            if not direct:
                raise ValueError("Unrecognized nonempty caption schema; inspect rather than scoring zero")
            items = direct
    else:
        raise ValueError("Caption JSON must be an object or list")
    if isinstance(items, dict):
        items = [dict(v, target_id=k) for k, v in items.items()]
    found = {}
    for item in items:
        ident = item.get("target_id", item.get("id"))
        if ident in found:
            raise ValueError("Duplicate caption target " + str(ident))
        if not ident:
            raise ValueError("Caption item has no recognizable target ID")
        found[ident] = item
    return found
