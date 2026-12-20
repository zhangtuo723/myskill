"""List effect metadata from the actually installed pyJianYingDraft version."""
import argparse
import json
import sys

import pyJianYingDraft as draft

CATEGORIES = {
    "transitions": "TransitionType",
    "scene-effects": "VideoSceneEffectType",
    "character-effects": "VideoCharacterEffectType",
    "filters": "FilterType",
    "intro": "IntroType",
    "outro": "OutroType",
    "group-animations": "GroupAnimationType",
    "fonts": "FontType",
    "audio-effects": "AudioSceneEffectType",
    "masks": "MaskType",
}

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("category", nargs="?", choices=CATEGORIES)
parser.add_argument("--all", action="store_true", help="List available categories and enum counts")
parser.add_argument("--search", default="", help="Search member names")
args = parser.parse_args()
if args.all:
    result = {key: len(list(getattr(draft, value))) for key, value in CATEGORIES.items() if hasattr(draft, value)}
elif args.category:
    enum = getattr(draft, CATEGORIES[args.category], None)
    if enum is None:
        parser.error("This category is not exposed by the installed library")
    result = []
    for member in enum:
        if args.search.casefold() not in member.name.casefold():
            continue
        item = {"name": member.name}
        params = getattr(member.value, "params", None)
        if params is not None:
            item["params"] = [
                {
                    "name": param.name,
                    "default_value": param.default_value,
                    "min_value": param.min_value,
                    "max_value": param.max_value,
                }
                for param in params
            ]
        result.append(item)
else:
    parser.error("Specify a category or --all")
sys.stdout.reconfigure(encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
