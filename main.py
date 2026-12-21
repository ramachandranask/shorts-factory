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

from daily_game_picker import pick_daily_template, build_image_prompt


def create_fallback_scene_image(title, shot_text, scene_index, output_path):
    width, height = 1080, 1920
    palettes = [
        ((11, 15, 25), (26, 31, 53), (255, 59, 48)),
        ((10, 25, 47), (17, 34, 64), (0, 245, 212)),
        ((27, 27, 30), (45, 42, 50), (247, 37, 133)),
        ((18, 13, 49), (36, 23, 68), (255, 230, 0)),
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

    draw.rectangle([60, 120, width - 60, height - 120], outline=accent, width=6)

    try:
        font_lg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 56)
        font_md = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 38)
    except Exception:
        font_lg = ImageFont.load_default()
        font_md = ImageFont.load_default()

    draw.text((110, 220), f"{title[:28]}", fill=accent, font=font_lg)
    draw.text((110, 310), f"ROUND {scene_index + 1}", fill=(255, 255, 255), font=font_md)

    words = shot_text.split()
    lines = []
    cur = []
    for w in words:
        cur.append(w)
        if len(" ".join(cur)) > 30:
            lines.append(" ".join(cur[:-1]))
            cur = [w]
    if cur:
        lines.append(" ".join(cur))

    y_pos = 580
    for line in lines[:10]:
        draw.text((110, y_pos), line, fill=(245, 245, 245), font=font_md)
        y_pos += 58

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
        "User-Agent": "Mozilla/5.0 (compatible; ShortsGameFactory/2.0)",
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
    bpm = 132 if style == "energetic_percussion" else 110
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
            pad = 0.08 * math.sin(2 * math.pi * chord_freq * t) + 0.05 * math.sin(
                2 * math.pi * (chord_freq * 1.5) * t
            )

            env = math.exp(-beat_progress * 9.0)
            kick_freq = 140.0 * math.exp(-beat_progress * 12.0) + 50.0
            kick = 0.30 * env * math.sin(2 * math.pi * kick_freq * t)

            sample_val = max(-0.95, min(0.95, pad + kick))
            frames.extend(int(sample_val * 32767).to_bytes(2, byteorder="little", signed=True))

        wav_file.writeframes(frames)


async def generate_dialogue_voice(text, output_path="voice.mp3"):
    communicate = edge_tts.Communicate(
        text=text,
        voice="en-IN-NeerjaNeural",
        rate="+5%",
        pitch="+2Hz",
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
            "zoompan=z='min(zoom+0.0028,1.22)':"
            "x='(iw-iw/zoom)/2+sin(on*1.2)*40':"
            "y='(ih-ih/zoom)/2+cos(on*1.5)*30':"
            "d=1:s=1080x1920:fps=30"
        )
    elif motion == "zoom_in_fast":
        zp = (
            "zoompan=z='min(zoom+0.0025,1.22)':"
            "x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
            "d=1:s=1080x1920:fps=30"
        )
    elif motion == "zoom_out":
        zp = (
            "zoompan=z='max(1.20-0.0014*on,1.0)':"
            "x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
            "d=1:s=1080x1920:fps=30"
        )
    else:
        zp = (
            "zoompan=z='min(zoom+0.0015,1.15)':"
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


def build_movie(
    scene_images,
    motions,
    audio_path,
    captions,
    top_banner,
    output_path="short.mp4",
):
    audio_dur = get_audio_duration(audio_path)
    total_duration = max(audio_dur + 0.8, 18.0)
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

    safe_top = top_banner.replace("'", "").replace(":", " -")
    draw_filters = [
        f"drawtext=text='{safe_top}':fontcolor=yellow:fontsize=52:"
        "box=1:boxcolor=black@0.80:boxborderw=18:"
        "x=(w-text_w)/2:y=160"
    ]

    for idx, text in enumerate(captions):
        start_t = idx * scene_dur
        end_t = (idx + 1) * scene_dur
        safe_sub = text.replace("'", "").replace(":", " -")
        draw_filters.append(
            f"drawtext=text='{safe_sub}':fontcolor=white:fontsize=42:"
            "box=1:boxcolor=black@0.75:boxborderw=14:"
            f"x=(w-text_w)/2:y=1480:enable='between(t,{start_t:.2f},{end_t:.2f})'"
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
            "tags": ["Game", "Challenge", "Puzzle", "Shorts", "BrainTest"],
            "categoryId": "20",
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
    print(f"Secret Check -> CF_ACCOUNT_ID: {has_cf_id} | CF_API_TOKEN: {has_cf_tok}")

    # Pick today's unguessable game template (no repeats, zero dotted grids)
    today_game = pick_daily_template()
    print(f"=== TODAY'S GAME: {today_game['title']} ({today_game['category']}) ===")

    scenes = [
        {
            "detail": f"Opening dramatic reveal: {today_game['hook_text']}",
            "caption": today_game["hook_text"],
            "motion": "zoom_in_fast",
        },
        {
            "detail": f"Active puzzle board in focus: {today_game['mechanic']}",
            "caption": f"RULE: {today_game['mechanic'][:48]}",
            "motion": "zoom_out",
        },
        {
            "detail": f"Warning alarm twist moment: {today_game['twist_prompt']}",
            "caption": f"TWIST: {today_game['twist_prompt']}",
            "motion": "shake_zoom",
        },
        {
            "detail": f"Final countdown screen calling for viewer answer: {today_game['cta']}",
            "caption": today_game["cta"],
            "motion": "zoom_in_fast",
        },
    ]

    scene_imgs = []
    motions = []
    captions = []
    ai_image_count = 0

    for i, sc in enumerate(scenes):
        img_name = f"scene_{i}.jpg"
        prompt = build_image_prompt(today_game, scene_details=sc["detail"])
        got_ai = fetch_scene_image(
            prompt,
            img_name,
            title=today_game["title"],
            shot_text=sc["caption"],
            scene_index=i,
        )
        if got_ai:
            ai_image_count += 1
        scene_imgs.append(img_name)
        motions.append(sc["motion"])
        captions.append(sc["caption"])

    # Keep a preview thumbnail copy
    shutil.copy(scene_imgs[0], "today_game.jpg")

    voice_script = (
        f"{today_game['title']}! {today_game['hook_text']} "
        f"Watch closely... {today_game['twist_prompt']} "
        f"{today_game['cta']}"
    )

    try:
        asyncio.run(generate_dialogue_voice(voice_script, "voice.mp3"))
        audio_file = "voice.mp3"
    except Exception as e:
        print(f"Voice TTS failed ({e}), falling back to beat music...")
        generate_music_track(22.0, style="energetic_percussion", output_path="music.wav")
        audio_file = "music.wav"

    build_movie(
        scene_imgs,
        motions,
        audio_file,
        captions,
        today_game["title"],
        "short.mp4",
    )

    yt_title = f"{today_game['title']} | {today_game['hook_text']} #Shorts"
    yt_desc = (
        f"{today_game['title']} ({today_game['category']})\n"
        f"{today_game['hook_text']}\n"
        f"Twist: {today_game['twist_prompt']}\n"
        f"{today_game['cta']}\n"
        f"#Shorts #Game #Challenge #Puzzle"
    )
    upload_youtube("short.mp4", yt_title, yt_desc)
