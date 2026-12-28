"""Portable team plans shared by the companion, queue and console.

A profile captures tower priorities and six optional display labels. Names are
keys in a JSON document. They are never passed to the filesystem as file names.
"""

from aa_cli.storage.files import read_json, write_json

from .plan import Plan

PROFILE_FILE = "team-profiles.json"


def checked_name(name, kind="profile"):
    """Keep user labels printable and short enough for the companion selectors."""
    name = name.strip() if isinstance(name, str) else ""
    if not 1 <= len(name) <= 32 or not name.isprintable():
        raise ValueError(f"Enter a {kind} name of 1 to 32 characters.")
    return name


def saved_name(saved, name):
    """Return the original spelling so a different capitalization cannot create a duplicate."""
    return next((n for n in saved if n.casefold() == name.casefold()), None)


def load_priorities(path):
    """Use the default plan and six blank labels until priorities have been saved."""
    if not path.exists():
        return Plan(), [""] * 6
    return parse_priorities(read_json(path))


def parse_priorities(data):
    """Check the GUI labels and let the shared plan reader validate priorities."""
    if not isinstance(data, dict):
        raise ValueError("Invalid priority settings.")
    labels = data.get("labels")
    if not (
        isinstance(labels, list)
        and len(labels) == 6
        and all(isinstance(v, str) and len(v) <= 40 for v in labels)
    ):
        raise ValueError("Invalid priority settings.")
    return Plan.from_commands(data.get("plan")), labels


def save_priorities(path, plan, labels):
    """Save the active priorities independently of the named team library."""
    write_json(path, {"plan": plan.commands(), "labels": labels})


def profiles(path):
    """Load and validate the whole named team library before allowing edits."""
    if not path.exists():
        return {}
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError("Unreadable team profiles.")
    return {name: parse_priorities(value) for name, value in data.items()}


def save_profile(path, name, plan, labels, *, overwrite=False):
    """Merge one profile by case-insensitive name, protecting existing teams from accidental
    replacement.
    """
    name = checked_name(name)
    saved = profiles(path)
    match = saved_name(saved, name)
    if match and not overwrite:
        raise FileExistsError(match)
    saved[match or name] = parse_priorities({"plan": plan.commands(), "labels": labels})
    write_json(path, {k: {"plan": v.commands(), "labels": names} for k, (v, names) in saved.items()})
    return match or name
