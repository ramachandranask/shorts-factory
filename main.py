def pick_episode():
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        raw_text = f.read()

    sanitized_text = "".join(ch if ord(ch) >= 32 else " " for ch in raw_text)
    data = json.loads(sanitized_text)

    mode_filter = os.environ.get("EPISODE_MODE", "any").strip().lower()
    all_episodes = data["episodes"]
    if mode_filter in ("music_only", "dialogue"):
        pool = [e for e in all_episodes if e.get("mode") == mode_filter] or all_episodes
    else:
        pool = all_episodes

    used = []
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            used = json.load(f)

    remaining = [e for e in pool if e["id"] not in used]
    if not remaining:
        # Clear only IDs belonging to this pool so the other workflow's rotation stays intact
        pool_ids = {e["id"] for e in pool}
        used = [uid for uid in used if uid not in pool_ids]
        remaining = pool

    episode = random.choice(remaining)
    used.append(episode["id"])
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(used, f, indent=2)

    return data["character"], episode
