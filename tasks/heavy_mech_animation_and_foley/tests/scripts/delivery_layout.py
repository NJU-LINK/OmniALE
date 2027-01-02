"""Normalize delivery.json layouts produced from prose specifications."""


def _string_list(value):
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list) and all(isinstance(item, str) and item for item in value):
        return list(value)
    return None


def _region_names(value):
    names = _string_list(value)
    if names is not None:
        return names
    if isinstance(value, dict):
        for key in ("vertex_group", "vertex_groups", "mesh", "meshes"):
            if key in value:
                names = _string_list(value[key])
                if names:
                    return names
    return None


def _lookup(raw, key, containers):
    if key in raw:
        return raw[key]
    for container in containers:
        section = raw.get(container)
        if isinstance(section, dict) and key in section:
            return section[key]
    return None


def normalize_capture_layout(raw):
    """Resolve canonical top-level keys, falling back to nested meshes/rig objects."""
    if not isinstance(raw, dict):
        raise ValueError("delivery.json must be a JSON object")
    out = dict(raw)
    for key in ("robot", "crate", "handle"):
        value = _lookup(raw, key, ("meshes", "objects"))
        names = _string_list(value)
        if names is not None:
            out[key] = names
    for key in ("armature", "pelvis_bone"):
        value = _lookup(raw, key, ("rig",))
        if isinstance(value, str) and value:
            out[key] = value
    for key in ("left_foot", "right_foot", "right_hand"):
        value = _lookup(raw, key, ("rig", "contacts", "regions", "meshes"))
        names = _region_names(value)
        if names is not None:
            out[key] = names
    return out


def normalize_stem_paths(raw):
    """Accept stems as file paths or {"path": ...} records."""
    stems = raw.get("stems", []) if isinstance(raw, dict) else []
    if not isinstance(stems, list):
        raise ValueError("Invalid stem list")
    paths = []
    for item in stems:
        if isinstance(item, str) and item:
            paths.append(item)
        elif isinstance(item, dict) and isinstance(item.get("path"), str) and item["path"]:
            paths.append(item["path"])
        else:
            raise ValueError("Invalid stem list")
    if len(set(paths)) != len(paths):
        raise ValueError("Invalid stem list")
    return paths
