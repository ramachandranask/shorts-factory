import json
import random
from datetime import datetime
from pathlib import Path

TEMPLATES_FILE = Path(__file__).parent / "game_templates.json"
HISTORY_FILE = Path(__file__).parent / "used_templates.json"


def load_json(path: Path, default):
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError:
            return default
    return default


def save_json(path: Path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def pick_daily_template():
    data = load_json(TEMPLATES_FILE, {"templates": []})
    templates = data.get("templates", [])
    if not templates:
        raise ValueError("No templates found in game_templates.json")

    history = load_json(HISTORY_FILE, {"used_ids": [], "last_id": None, "log": []})
    used_ids = history.get("used_ids", [])
    last_id = history.get("last_id")

    available = [t for t in templates if t["id"] not in used_ids]
    if not available:
        used_ids = []
        available = [t for t in templates if t["id"] != last_id] or templates

    chosen = random.choice(available)

    today = datetime.utcnow().strftime("%Y-%m-%d")
    used_ids.append(chosen["id"])
    history["used_ids"] = used_ids
    history["last_id"] = chosen["id"]
    history.setdefault("log", []).append({
        "date": today,
        "template_id": chosen["id"],
        "title": chosen["title"],
        "category": chosen["category"]
    })
    history["log"] = history["log"][-60:]
    save_json(HISTORY_FILE, history)

    return chosen


def build_image_prompt(template: dict, scene_details: str = "") -> str:
    theme = template["theme"]
    bg_a, bg_b = theme["bg_gradient"]
    return (
        f"Vertical 9:16 mobile game challenge card for '{template['title']}' ({template['category']}). "
        f"Visual layout: {template['visual_layout'].replace('_', ' ')}. "
        f"Color palette: deep gradient background from {bg_a} to {bg_b}, bold highlights in {theme['accent']} and {theme['secondary']}. "
        f"Clean high-contrast UI, sharp vector-like geometry, thrilling suspense mood, instant 1-second readability. "
        f"Hook text at top: '{template['hook_text']}'. "
        f"{scene_details} "
        f"STRICT NEGATIVE CONSTRAINTS: no dotted grids, no dot matrices, no scattered circles, no point-to-point dots, "
        f"no blurry text, no watermark, no repetitive templates."
    )


if __name__ == "__main__":
    selected = pick_daily_template()
    print("=== TODAY'S SURPRISE GAME TEMPLATE ===")
    print(f"Title:    {selected['title']}")
    print(f"Category: {selected['category']}")
    print(f"Hook:     {selected['hook_text']}")
    print(f"Twist:    {selected['twist_prompt']}")
    print(f"CTA:      {selected['cta']}")
    print("\n=== IMAGE PROMPT ===")
    print(build_image_prompt(selected))
