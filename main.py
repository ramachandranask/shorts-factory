import asyncio
import base64
import json
import math
import os
import random
import re
import shutil
import subprocess
import time
import urllib.parse
import wave
from PIL import Image, ImageDraw, ImageFont
import requests
import edge_tts
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

CONFIG_FILE = "monica_character.json"
STATE_FILE = "used_avatars.json"

MONICA_CAPTIVATING_LOCK = (
    "Ultra-captivating 24-year-old South Indian woman Monica, magnetic screen presence, "
    "striking expressive dark kohl-lined eyes with long curled eyelashes and bright catchlights, "
    "sculpted cheekbones, radiant warm wheatish-dusky South Indian skin, "
    "tiny sparkling gold nose pin on her left nostril, luscious natural lips with a confident teasing half-smile, "
    "glossy dark wavy hair framing her face, cinematic 85mm close-up portrait lighting, "
    "dramatic golden rim light, sharp focus on her face, South Indian cinema lead actress aura"
)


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
        pool_ids = {e["id"] for e in pool}
        used = [uid for uid in used if uid not in pool_ids]
        remaining = pool

    episode = random.choice(remaining)
    used.append(episode["id"])
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(used, f, indent=2)

    return data["character"], episode


def create_fallback_scene_image(title, shot_text, scene_index, output_path):
    width, height = 1080, 1920
    palettes = [
        ((24, 18, 42), (180, 58, 92), (255, 209, 102)),
        ((15, 36, 38), (42, 138, 127), (255, 224, 130)),
        ((42, 20, 24), (196, 82, 48), (255, 214, 102)),
        ((20, 24, 48), (92, 76, 178), (244, 194, 194)),
    ]
    top_c, mid_c, accent = palettes[scene_index % len(palettes)]

    img = Image.new("RGB", (width, height), top_c)
    draw = ImageDraw.Draw(img)

    for y in range(height):
        ratio = y / height
        r = int(top_c[0] * (1 - ratio) + mid_c[0] * ratio)
        g = int(top_c[1] * (1 - ratio) + mid_c[1] * ratio)
        b = int(top_c[2] * (1 - ratio) + mid_c[2] * ratio)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    draw.rectangle([60, 120, width - 60, height - 120], outline=accent, width=4)

    try:
        font_lg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 52)
        font_md = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36)
    except Exception:
        font_lg = ImageFont.load_default()
        font_md = ImageFont.load_default()

    draw.text((110, 220), f"MONICA | SCENE {scene_index + 1}", fill=accent, font=font_lg)
    draw.text((110, 300), title[:42], fill=(255, 255, 255), font=font_md)

    words = shot_text.split()
    lines = []
    cur = []
    for w in words:
        cur.append(w)
        if len(" ".join(cur)) > 34:
            lines.append(" ".join(cur[:-1]))
            cur = [w]
    if cur:
        lines.append(" ".join(cur))

    y_pos = 560
    for line in lines[:10]:
        draw.text((110, y_pos), line, fill=(245, 245, 245), font=font_md)
        y_pos += 54

    img.save(output_path, "JPEG", quality=90)
    print(f"Created fallback frame: {output_path}")


def try_cloudflare_image(prompt, output_path):
    cf_account = os.environ.get("CF_ACCOUNT_ID", "").strip()
    cf_token = os.environ.get("CF_API_TOKEN", "").strip()
    if not (cf_account and cf_token):
        return False

    url = (
        f"https://api.cloudflare.com/client/v4/accounts/{cf_account}"
        "/ai/run/@cf/black-forest-labs/flux-1-schnell"
    )
    headers = {
        "Authorization": f"Bearer {cf_token}",
        "Content-Type": "application/json",
    }
    payload = {
        "prompt": prompt[:2048],
        "steps": 6,
    }
    for attempt in range(1, 3):
        try:
            print(f"Generating {output_path} via Cloudflare Workers AI (attempt {attempt})...")
            resp = requests.post(url, headers=headers, json=payload, timeout=90)
            if resp.status_code == 200:
                data = resp.json()
                img_b64 = data.get("result", {}).get("image")
                if img_b64:
                    raw_bytes = base64.b64decode(img_b64)
                    if len(raw_bytes) > 15000:
                        with open(output_path, "wb") as f:
                            f.write(raw_bytes)
                        print(f"Saved Cloudflare AI image {output_path} ({len(raw_bytes)} bytes)")
                        return True
            if resp.status_code == 429:
                print("Cloudflare daily 10,000 Neurons limit reached (429); switching to free backup...")
                return False
            print(
                f"Cloudflare response skipped: status={resp.status_code}, "
                f"body={resp.text[:180]}"
            )
        except Exception as e:
            print(f"Cloudflare fetch error on attempt {attempt}: {e}")
        time.sleep(2)
    return False


def try_pollinations_backup(prompt, output_path, scene_index=0):
    encoded_prompt = urllib.parse.quote(prompt[:900])
    seed = random.randint(1000, 999999) + scene_index
    endpoints = [
        f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=768&height=1344&model=flux&nologo=true&seed={seed}",
        f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=768&height=1344&model=turbo&nologo=true&seed={seed + 7}",
        f"https://pollinations.ai/p/{encoded_prompt}?width=768&height=1344&nologo=true&seed={seed + 13}",
    ]
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; MonicaShortsBot/1.0)",
        "Accept": "image/jpeg,image/png,image/*,*/*",
    }
    for idx, url in enumerate(endpoints, start=1):
        try:
            print(f"Generating {output_path} via Pollinations free backup (mirror {idx})...")
            resp = requests.get(url, headers=headers, timeout=90)
            content_type = resp.headers.get("Content-Type", "").lower()
            if resp.status_code == 200 and "image" in content_type and len(resp.content) > 20000:
                with open(output_path, "wb") as f:
                    f.write(resp.content)
                print(f"Saved Pollinations backup image {output_path} ({len(resp.content)} bytes)")
                return True
            print(
                f"Pollinations mirror {idx} skipped: status={resp.status_code}, "
                f"type={content_type}, size={len(resp.content)}"
            )
        except Exception as e:
            print(f"Pollinations mirror {idx} error: {e}")
        time.sleep(3)
    return False


def try_huggingface_backup(prompt, output_path):
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token:
        return False

    url = "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell"
    headers = {
        "Authorization": f"Bearer {hf_token}",
        "Content-Type": "application/json",
    }
    try:
        print(f"Generating {output_path} via Hugging Face free backup...")
        resp = requests.post(url, headers=headers, json={"inputs": prompt[:1000]}, timeout=90)
        if resp.status_code == 200 and len(resp.content) > 20000:
            with open(output_path, "wb") as f:
                f.write(resp.content)
            print(f"Saved Hugging Face backup image {output_path} ({len(resp.content)} bytes)")
            return True
        print(f"Hugging Face backup skipped: status={resp.status_code}")
    except Exception as e:
        print(f"Hugging Face backup error: {e}")
    return False


def fetch_scene_image(prompt, output_path, title="", shot_text="", scene_index=0):
    if try_cloudflare_image(prompt, output_path):
        return True
    if try_pollinations_backup(prompt, output_path, scene_index=scene_index):
        return True
    if try_huggingface_backup(prompt, output_path):
        return True

    create_fallback_scene_image(title, shot_text, scene_index, output_path)
    return False


def generate_music_track(duration_sec, style="energetic_percussion", output_path="music.wav"):
    sample_rate = 44100
    num_samples = int(duration_sec * sample_rate)
    bpm = 124 if style == "energetic_percussion" else 88
    beat_samples = int(sample_rate * 60.0 / bpm)

    with wave.open(output_path, "w") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)

        frames = bytearray()
        for i in range(num_samples):
            t = i / sample_rate
            beat_pos = i % beat_samples
            beat_progress = beat_pos / beat_samples

            chord_freq = 110.0 if (int(t // 4) % 2 == 0) else 98.0
            pad = 0.10 * math.sin(2 * math.pi * chord_freq * t) + 0.05 * math.sin(
                2 * math.pi * (chord_freq * 1.5) * t
            )

            env = math.exp(-beat_progress * (10.0 if style == "energetic_percussion" else 5.5))
            kick_freq = 130.0 * math.exp(-beat_progress * 12.0) + 48.0
            kick = 0.28 * env * math.sin(2 * math.pi * kick_freq * t)

            sample_val = max(-0.95, min(0.95, pad + kick))
            frames.extend(int(sample_val * 32767).to_bytes(2, byteorder="little", signed=True))

        wav_file.writeframes(frames)


def soften_speech_script(text):
    cleaned = " ".join(text.split())
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    soft_parts = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        p = re.sub(r",\s*", "... ", p)
        soft_parts.append(p)
    return " .. ".join(soft_parts)


async def generate_dialogue_voice(text, output_path="voice.mp3"):
    has_tamil = bool(re.search(r"[\u0B80-\u0BFF]", text))
    voice_name = "ta-IN-PallaviNeural" if has_tamil else "en-IN-NeerjaNeural"
    sweet_text = soften_speech_script(text)

    communicate = edge_tts.Communicate(
        text=sweet_text,
        voice=voice_name,
        rate="-10%",
        pitch="-4Hz",
        volume="-5%",
    )
    await communicate.save(output_path)


def get_audio_duration(audio_path):
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


def render_scene_clip(image_path, duration, motion, clip_path):
    base_scale = "scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840"
    if motion == "shake_zoom":
        zp = (
            "zoompan=z='min(zoom+0.0025,1.22)':"
            "x='(iw-iw/zoom)/2+sin(on*1.2)*45':"
            "y='(ih-ih/zoom)/2+cos(on*1.5)*35':"
            "d=1:s=1080x1920:fps=30"
        )
    elif motion == "zoom_in_fast":
        zp = (
            "zoompan=z='min(zoom+0.0022,1.22)':"
            "x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
            "d=1:s=1080x1920:fps=30"
        )
    elif motion == "zoom_out":
        zp = (
            "zoompan=z='max(1.20-0.0012*on,1.0)':"
            "x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
            "d=1:s=1080x1920:fps=30"
        )
    elif motion == "pan_right_fast":
        zp = (
            "zoompan=z='1.15':"
            "x='min(on*3.0,iw-iw/zoom)':y='(ih-ih/zoom)/2':"
            "d=1:s=1080x1920:fps=30"
        )
    elif motion == "pan_left_fast":
        zp = (
            "zoompan=z='1.15':"
            "x='max((iw-iw/zoom)-on*3.0,0)':y='(ih-ih/zoom)/2':"
            "d=1:s=1080x1920:fps=30"
        )
    else:
        zp = (
            "zoompan=z='min(zoom+0.0012,1.15)':"
            "x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
            "d=1:s=1080x1920:fps=30"
        )

    vf = f"{base_scale},{zp},format=yuv420p"
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-framerate",
        "30",
        "-i",
        image_path,
        "-vf",
        vf,
        "-t",
        f"{duration:.2f}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
        clip_path,
    ]
    subprocess.run(cmd, check=True)


def split_captions(text, num_chunks=8):
    words = text.split()
    chunk_size = max(1, (len(words) + num_chunks - 1) // num_chunks)
    return [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)]


def build_movie(
    scene_images,
    motions,
    audio_path,
    hook_banner,
    subtitle_text,
    show_subtitles,
    output_path="short.mp4",
):
    audio_dur = get_audio_duration(audio_path)
    total_duration = min(max(audio_dur + 0.5, 55.0), 60.0)
    num_scenes = len(scene_images)
    scene_dur = total_duration / num_scenes

    clip_files = []
    for idx, (img, mot) in enumerate(zip(scene_images, motions)):
        clip_name = f"clip_{idx}.mp4"
        render_scene_clip(img, scene_dur, mot, clip_name)
        clip_files.append(clip_name)

    with open("concat.txt", "w", encoding="utf-8") as f:
        for clip in clip_files:
            f.write(f"file '{clip}'\n")

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            "concat.txt",
            "-c",
            "copy",
            "merged_video.mp4",
        ],
        check=True,
    )

    safe_hook = hook_banner.replace("'", "").replace(":", " -")
    draw_filters = [
        f"drawtext=text='{safe_hook}':fontcolor=yellow:fontsize=48:"
        "box=1:boxcolor=black@0.72:boxborderw=16:"
        "x=(w-text_w)/2:y=180:enable='between(t,0,3.8)'"
    ]

    if show_subtitles and subtitle_text:
        chunks = split_captions(subtitle_text, num_chunks=num_scenes)
        for idx, chunk in enumerate(chunks):
            start_t = idx * scene_dur
            end_t = (idx + 1) * scene_dur
            safe_sub = chunk.replace("'", "").replace(":", " -")
            draw_filters.append(
                f"drawtext=text='{safe_sub}':fontcolor=white:fontsize=42:"
                "box=1:boxcolor=black@0.70:boxborderw=14:"
                f"x=(w-text_w)/2:y=1500:enable='between(t,{start_t:.2f},{end_t:.2f})'"
            )

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        "merged_video.mp4",
        "-i",
        audio_path,
        "-vf",
        ",".join(draw_filters),
        "-t",
        f"{total_duration:.2f}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        output_path,
    ]
    subprocess.run(cmd, check=True)


def upload_youtube(video_path, title, description):
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
    )
    youtube = build("youtube", "v3", credentials=creds)

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": ["Monica", "Shorts", "Cinema", "Tamil", "Trending"],
            "categoryId": "24",
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = request.execute()
    print("Uploaded Video ID:", response["id"])


if __name__ == "__main__":
    has_cf_id = bool(os.environ.get("CF_ACCOUNT_ID", "").strip())
    has_cf_tok = bool(os.environ.get("CF_API_TOKEN", "").strip())
    print(f"Secret Check -> CF_ACCOUNT_ID present: {has_cf_id} | CF_API_TOKEN present: {has_cf_tok}")

    char, ep = pick_episode()
    daily_challenges = [
        ("BLINK TEST", "Who stays calm when everything goes fast?"),
        ("LAST SECOND SAVE", "Can she catch it before it hits the floor?"),
        ("NO PANIC ZONE", "One wrong move and game over!"),
        ("SUDDEN ULTA", "Everything changes in the last 3 seconds!"),
        ("4-SEAT TRAIN GAME", "Four friends, one quick rule, zero time to think!"),
        ("WINDOW SEAT FACE-OFF", "Two people, one split-second reaction!"),
        ("DAILY LOCAL GANG", "Same train gang, new mind game today!"),
        ("GROUP BET", "Who gets caught first in this 4-player round?"),
    ]
    test_name, plain_line = random.choice(daily_challenges)
    dynamic_hook = f"{test_name} - {plain_line}"

    print("Building episode:", ep["title"], "| Mode:", ep["mode"], "| Challenge:", test_name)

    scene_imgs = []
    motions = []
    ai_image_count = 0

    for i, sc in enumerate(ep["scenes"]):
        img_name = f"scene_{i}.jpg"
        group_hint = ""
        if "TRAIN" in test_name or "GROUP" in test_name or "FACE-OFF" in test_name:
            group_hint = ", with fellow train commuters reacting in the background"
        full_prompt = (
            f"{MONICA_CAPTIVATING_LOCK}, {char['identity_lock']}, "
            f"medium close-up cinematic shot of Monica {sc['shot']}{group_hint}, "
            f"vivid cinema color grading, shallow depth of field, unforgettable screen charisma"
        )
        got_ai = fetch_scene_image(
            full_prompt,
            img_name,
            title=ep["title"],
            shot_text=sc["shot"],
            scene_index=i,
        )
        if got_ai:
            ai_image_count += 1
        scene_imgs.append(img_name)
        motions.append(sc["motion"])

    shutil.copy(scene_imgs[min(2, len(scene_imgs) - 1)], "monica.jpg")

    if ai_image_count == 0 and os.environ.get("ALLOW_TEXT_FALLBACK", "").lower() != "true":
        raise RuntimeError(
            "No AI images of Monica were generated across Cloudflare or free backups."
        )

    if ep["mode"] == "music_only":
        target_len = 60.0
        generate_music_track(
            target_len,
            style=ep.get("music_style", "energetic_percussion"),
            output_path="music.wav",
        )
        audio_file = "music.wav"
        subtitle_text = ""
        show_subs = False
    else:
        asyncio.run(generate_dialogue_voice(ep["voice_script"], "voice.mp3"))
        audio_file = "voice.mp3"
        subtitle_text = ep["voice_script"]
        show_subs = True

    build_movie(
        scene_imgs,
        motions,
        audio_file,
        dynamic_hook,
        subtitle_text,
        show_subs,
        "short.mp4",
    )
    upload_youtube(
        "short.mp4",
        f"{dynamic_hook} | {ep['title']} #Monica #Shorts",
        f"{dynamic_hook} - {ep['title']} #Monica #Shorts #Cinema #Trending",
    )
