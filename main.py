import os
import json
import random
import hashlib
import subprocess
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import quote

import requests

# ---------------------------------------------------------------------------
# Configuration & Host Identity
# ---------------------------------------------------------------------------
OUTPUT_VIDEO = os.getenv("OUTPUT_VIDEO", "short.mp4")
CHARACTER_FILE = Path(os.getenv("CHARACTER_FILE", "maya_character.json"))
USED_AVATARS_FILE = Path(os.getenv("USED_AVATARS_FILE", "used_avatars.json"))
AVATAR_DIR = Path(os.getenv("AVATAR_DIR", "assets/maya"))

WIDTH = 1080
HEIGHT = 1920
FPS = 30

DEFAULT_CHARACTER = {
    "name": "Maya",
    "role": "sharp, charismatic late-night game host",
    "visual_anchor": (
        "photorealistic editorial portrait of an Indian woman in her late 20s, "
        "confident warm gaze, sleek dark hair, emerald evening attire, "
        "dramatic rim lighting, shallow depth of field, 35mm film grain, "
        "no text, no watermark"
    ),
    "voice_style": "calm, teasing, high-contrast pacing, plain Indian English",
}

GAME_MODES = [
    "vault_code",
    "glass_bridge",
    "spot_anomaly",
    "auction_bluff",
    "countdown_swap",
]


def load_or_init_character() -> dict:
    if CHARACTER_FILE.exists():
        try:
            data = json.loads(CHARACTER_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("name"):
                return {**DEFAULT_CHARACTER, **data}
        except Exception:
            pass
    CHARACTER_FILE.write_text(json.dumps(DEFAULT_CHARACTER, indent=2), encoding="utf-8")
    return dict(DEFAULT_CHARACTER)


def load_used_avatars() -> list:
    if USED_AVATARS_FILE.exists():
        try:
            data = json.loads(USED_AVATARS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def save_used_avatars(items: list) -> None:
    USED_AVATARS_FILE.write_text(json.dumps(items[-200:], indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Dynamic Game Generators (5 distinct mechanics)
# ---------------------------------------------------------------------------
def build_dynamic_game(rng: random.Random, host: dict) -> dict:
    mode = os.getenv("FORCE_GAME_MODE", "").strip()
    if mode not in GAME_MODES:
        mode = rng.choice(GAME_MODES)

    name = host["name"]

    if mode == "vault_code":
        digits = [rng.randint(1, 9) for _ in range(3)]
        wrong_guess = [d if i == 0 else (d % 9) + 1 for i, d in enumerate(digits)]
        answer = "".join(str(d) for d in digits)
        scenes = [
            (
                "01_hook",
                f"{name} leans over a glowing steel vault in a dark studio.",
                f"One 3-digit code. Most people fail on lock two.",
                f"First clue: sum is {sum(digits)}. Lock 1 is {digits[0]}.",
            ),
            (
                "02_twist",
                f"{name} taps a cracked glass keypad, red laser grid pulsing.",
                f"Someone guessed {''.join(map(str, wrong_guess))} — wrong digit order.",
                f"Middle digit is {digits[1]}. Last digit is {'even' if digits[2] % 2 == 0 else 'odd'}.",
            ),
            (
                "03_climax",
                f"{name} holds up a brass key under spotlight smoke, 3 seconds left.",
                f"Lock it in before the siren drops.",
                f"Final code: {answer}. Did you beat {name}?",
            ),
        ]
        title = f"Maya's 3-Lock Vault Challenge ({answer})"

    elif mode == "glass_bridge":
        rounds = [rng.choice(["LEFT", "RIGHT"]) for _ in range(3)]
        scenes = [
            (
                "01_hook",
                f"{name} stands above a neon glass walkway in moody rain.",
                f"Three steps. One crack ends your run.",
                f"Step 1: {rounds[0]} holds. Wait—check the reflection.",
            ),
            (
                "02_twist",
                f"{name} smirks beside two flickering floor panels, sparks rising.",
                f"Rule flip: Step 2 is {rounds[1]} ONLY if you didn't blink.",
                f"Camera zooms on the stress lines under {rounds[1]}.",
            ),
            (
                "03_climax",
                f"{name} steps onto the final glowing slab as spotlights flare.",
                f"Path that survived: {' -> '.join(rounds)}.",
                f"Comment if you made it across alive.",
            ),
        ]
        title = f"Glass Bridge With Maya: {'-'.join(rounds)}"

    elif mode == "spot_anomaly":
        fake_rule = rng.choice(["CLOCKWISE", "BLUE DOOR", "3 CARDS"])
        real_rule = rng.choice(["REVERSE", "RED DOOR", "4 CARDS"])
        scenes = [
            (
                "01_hook",
                f"{name} sits at a velvet table with three surveillance monitors.",
                f"Spot the lie before {name} finishes this sentence.",
                f"Monitor A says '{fake_rule}'. Look at the timestamp.",
            ),
            (
                "02_twist",
                f"{name} flips a monitor around, revealing a hidden camera angle.",
                f"The audio was looped. Real tell: {real_rule}.",
                f"90% missed the second frame.",
            ),
            (
                "03_climax",
                f"{name} leans toward the lens in crisp crimson backlight.",
                f"Anomaly caught: {real_rule}.",
                f"Drop your score in the comments.",
            ),
        ]
        title = f"Spot The Lie With Maya: {real_rule}"

    elif mode == "auction_bluff":
        boxes = [
            ("Velvet Case", rng.choice(["₹50K", "Empty", "₹2L"])),
            ("Brass Tube", rng.choice(["₹10K", "₹5L", "Trap"])),
            ("Mirror Box", rng.choice(["₹1L", "Double", "Zero"])),
        ]
        pick = rng.choice(boxes)
        scenes = [
            (
                "01_hook",
                f"{name} rests one gloved hand on three sealed auction boxes.",
                f"Two are bluffs. One pays out big.",
                f"Boxes: Velvet Case, Brass Tube, Mirror Box.",
            ),
            (
                "02_twist",
                f"{name} raises an eyebrow, sliding the {pick[0]} toward center.",
                f"Dealer's whisper: 'Don't trust the heaviest one.'",
                f"Final swap window closing.",
            ),
            (
                "03_climax",
                f"{name} pops the latch under warm golden studio beams.",
                f"{pick[0]} revealed: {pick[1]}.",
                f"Would you have held or folded?",
            ),
        ]
        title = f"Maya's Bluff Auction: {pick[0]} = {pick[1]}"

    else:  # countdown_swap
        target = rng.choice(["RED", "GOLD", "SILVER"])
        decoy = "BLUE" if target != "BLUE" else "GREEN"
        scenes = [
            (
                "01_hook",
                f"{name} holds three glowing chips in a dark penthouse lounge.",
                f"Mid-round swap: ignore {decoy}, track {target}.",
                f"Shuffle one: fast and clean.",
            ),
            (
                "02_twist",
                f"{name} crosses her wrists, swapping two chips out of frame.",
                f"Slow-mo check: {target} just changed hands.",
                f"Don't lose the edge.",
            ),
            (
                "03_climax",
                f"{name} opens her palm to reveal the surviving chip.",
                f"Winner: {target} chip.",
                f"Did you track it or get played?",
            ),
        ]
        title = f"Countdown Swap With Maya: {target}"

    return {
        "mode": mode,
        "title": title[:95],
        "scenes": scenes,
    }


# ---------------------------------------------------------------------------
# Multi-Provider Image Generation (with automatic fallback)
# ---------------------------------------------------------------------------
def generate_scene_image(prompt: str, out_path: Path, seed: int) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Pollinations (free, no neuron quota)
    try:
        url = (
            f"https://image.pollinations.ai/prompt/{quote(prompt)}"
            f"?width={WIDTH}&height={HEIGHT}&seed={seed}&nologo=true"
        )
        r = requests.get(url, timeout=45)
        if r.status_code == 200 and len(r.content) > 10_000:
            out_path.write_bytes(r.content)
            return
    except Exception:
        pass

    # 2. Hugging Face Inference API (optional)
    hf_token = os.getenv("HF_TOKEN", "").strip()
    if hf_token:
        try:
            model = os.getenv("HF_IMAGE_MODEL", "black-forest-labs/FLUX.1-schnell")
            r = requests.post(
                f"https://api-inference.huggingface.co/models/{model}",
                headers={"Authorization": f"Bearer {hf_token}"},
                json={"inputs": prompt},
                timeout=60,
            )
            if r.status_code == 200 and len(r.content) > 10_000:
                out_path.write_bytes(r.content)
                return
        except Exception:
            pass

    # 3. Cloudflare Workers AI (optional fallback)
    cf_account = os.getenv("CF_ACCOUNT_ID", "").strip()
    cf_token = os.getenv("CF_API_TOKEN", "").strip()
    if cf_account and cf_token:
        try:
            r = requests.post(
                f"https://api.cloudflare.com/client/v4/accounts/{cf_account}/ai/run/@cf/black-forest-labs/flux-1-schnell",
                headers={"Authorization": f"Bearer {cf_token}"},
                json={"prompt": prompt, "steps": 4},
                timeout=60,
            )
            if r.status_code == 200:
                ctype = r.headers.get("Content-Type", "")
                if "image" in ctype and len(r.content) > 5_000:
                    out_path.write_bytes(r.content)
                    return
                payload = r.json()
                b64 = payload.get("result", {}).get("image")
                if b64:
                    import base64
                    out_path.write_bytes(base64.b64decode(b64))
                    return
        except Exception:
            pass

    # 4. Guaranteed FFmpeg dark editorial fallback card
    safe_text = prompt.replace("'", "").replace(":", " -")[:80]
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i", f"color=c=#120914:s={WIDTH}x{HEIGHT}:d=1",
            "-vf", (
                f"drawbox=x=60:y=260:w={WIDTH-120}:h={HEIGHT-520}:color=#ff2e63@0.25:t=4,"
                f"drawtext=text='{safe_text}':fontcolor=white:fontsize=36:x=(w-text_w)/2:y=(h-text_h)/2"
            ),
            "-frames:v", "1",
            str(out_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# ---------------------------------------------------------------------------
# Voiceover (edge-tts with silent audio fallback)
# ---------------------------------------------------------------------------
def synthesize_narration(text: str, out_mp3: Path) -> None:
    voice = os.getenv("TTS_VOICE", "en-IN-NeerjaNeural")
    try:
        subprocess.run(
            ["edge-tts", "--voice", voice, "--text", text, "--write-media", str(out_mp3)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
        if out_mp3.exists() and out_mp3.stat().st_size > 1000:
            return
    except Exception:
        pass

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-t", "5",
            "-q:a", "9",
            str(out_mp3),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def get_audio_duration(path: Path) -> float:
    try:
        res = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        val = float(res.stdout.strip())
        return max(3.5, min(14.0, val + 0.6))
    except Exception:
        return 5.5


def escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "")
        .replace("%", "")
        .replace("\n", " ")
    )


# ---------------------------------------------------------------------------
# Video Rendering
# ---------------------------------------------------------------------------
def render_short(game: dict, host: dict, workdir: Path) -> Path:
    clip_paths = []
    used_avatars = load_used_avatars()

    for idx, (tag, visual_beat, line_main, line_sub) in enumerate(game["scenes"]):
        seed = int(hashlib.sha256(f"{game['title']}-{idx}".encode()).hexdigest()[:8], 16)
        img_path = workdir / f"{tag}.jpg"
        aud_path = workdir / f"{tag}.mp3"
        clip_path = workdir / f"{tag}.mp4"

        prompt = f"{host['visual_anchor']}, {visual_beat}"
        generate_scene_image(prompt, img_path, seed)
        synthesize_narration(f"{line_main} {line_sub}", aud_path)
        dur = get_audio_duration(aud_path)

        main_txt = escape_drawtext(line_main)
        sub_txt = escape_drawtext(line_sub)
        mode_txt = escape_drawtext(game["mode"].replace("_", " ").upper())

        vf = (
            f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={WIDTH}:{HEIGHT},"
            f"zoompan=z='min(zoom+0.0008,1.12)':d={int(dur*FPS)}:s={WIDTH}x{HEIGHT}:fps={FPS},"
            f"drawbox=x=0:y=0:w={WIDTH}:h=170:color=black@0.55:t=fill,"
            f"drawtext=text='{mode_txt}':fontcolor=#ff4d79:fontsize=38:x=60:y=65,"
            f"drawbox=x=50:y={HEIGHT-430}:w={WIDTH-100}:h=290:color=black@0.68:t=fill,"
            f"drawtext=text='{main_txt}':fontcolor=white:fontsize=46:x=(w-text_w)/2:y={HEIGHT-380},"
            f"drawtext=text='{sub_txt}':fontcolor=#ffd166:fontsize=36:x=(w-text_w)/2:y={HEIGHT-265}"
        )

        subprocess.run(
            [
                "ffmpeg", "-y",
                "-loop", "1", "-i", str(img_path),
                "-i", str(aud_path),
                "-vf", vf,
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS),
                "-c:a", "aac", "-b:a", "128k",
                "-shortest",
                str(clip_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        clip_paths.append(clip_path)
        used_avatars.append({"ts": datetime.now(timezone.utc).isoformat(), "tag": tag, "mode": game["mode"]})

    concat_list = workdir / "concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in clip_paths) + "\n",
        encoding="utf-8",
    )

    out_path = Path(OUTPUT_VIDEO)
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(concat_list),
            "-c", "copy",
            str(out_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    save_used_avatars(used_avatars)
    return out_path


# ---------------------------------------------------------------------------
# Optional YouTube Upload Hook
# ---------------------------------------------------------------------------
def maybe_upload_youtube(video_path: Path, title: str, mode: str) -> None:
    if os.getenv("UPLOAD_YOUTUBE", "false").lower() != "true":
        print(f"Skipping YouTube upload (UPLOAD_YOUTUBE!=true). Rendered: {video_path}")
        return

    client_id = os.getenv("YT_CLIENT_ID", "")
    client_secret = os.getenv("YT_CLIENT_SECRET", "")
    refresh_token = os.getenv("YT_REFRESH_TOKEN", "")
    if not (client_id and client_secret and refresh_token):
        print("YouTube credentials missing; keeping local render.")
        return

    token_resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30,
    ).json()
    access_token = token_resp.get("access_token")
    if not access_token:
        print("Failed to refresh YouTube token:", token_resp)
        return

    metadata = {
        "snippet": {
            "title": title[:100],
            "description": f"Dynamic Shorts challenge ({mode}) hosted by Maya. #Shorts #MindGames #Challenge",
            "categoryId": "24",
        },
        "status": {"privacyStatus": os.getenv("YT_PRIVACY", "public")},
    }

    init_resp = requests.post(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4",
            "X-Upload-Content-Length": str(video_path.stat().st_size),
        },
        data=json.dumps(metadata),
        timeout=30,
    )
    upload_url = init_resp.headers.get("Location")
    if not upload_url:
        print("YouTube init failed:", init_resp.status_code, init_resp.text)
        return

    up_resp = requests.put(
        upload_url,
        headers={"Content-Type": "video/mp4"},
        data=video_path.read_bytes(),
        timeout=180,
    )
    print("YouTube upload status:", up_resp.status_code)


def main() -> None:
    run_key = os.getenv("RUN_SEED") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    seed = int(hashlib.sha256(run_key.encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)

    host = load_or_init_character()
    game = build_dynamic_game(rng, host)

    with tempfile.TemporaryDirectory() as tmp:
        video_path = render_short(game, host, Path(tmp))

    print(f"Generated mode={game['mode']} title={game['title']} -> {video_path}")
    maybe_upload_youtube(video_path, game["title"], game["mode"])


if __name__ == "__main__":
    main()

