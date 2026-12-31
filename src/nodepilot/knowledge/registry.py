from copy import deepcopy
from pathlib import Path, PureWindowsPath

import yaml

_CARDS = yaml.safe_load(Path(__file__).with_name("checkpoints.yaml").read_text("utf8"))


def lookup(checkpoint):
    if not isinstance(checkpoint, str):
        return None
    name = PureWindowsPath(checkpoint).name.casefold()
    if name not in _CARDS:
        return None
    return dict(checkpoint=name, match="filename", **deepcopy(_CARDS[name]))


def describe(checkpoint, config):
    card = lookup(checkpoint)
    if not card:
        return None
    sampling = config["sampling"]
    profile = sampling.get("profiles", {}).get(card["checkpoint"], {})
    card["configured_defaults"] = {
        key: deepcopy(sampling["presets"][profile[key]])
        for key in ("first", "native_refine") if profile.get(key) in sampling["presets"]
    }
    return card
