import asyncio
import json
import math
import os
import random
import shutil
import subprocess
import time
import urllib.parse
import wave
import requests
import edge_tts
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

CONFIG_FILE = "monica_character.json"
STATE_FILE = "used_avatars.json"


def pick_episode():
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        raw_text = f.read()

    sanitized_text = "".join(ch if ord(ch) >= 32 else " " for ch in raw_text)
    data = json.loads(sanitized_text)

    used = []
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            used = json.load(f)

    remaining = [e for e in data["episodes"] if e["id"] not in used]
    if not remaining:
        used = []
        remaining = data["episodes"]

    episode = random.choice(remaining)
    used.append(episode["id"])
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(used, f, indent=2)

    return data["character"], episode


def fetch_scene_image(prompt, output_path):
    encoded = urllib.parse.quote(prompt)
    models = ["flux", "turbo"]

    for attempt in range(3):
        model = models[min(attempt, len(models) - 1)]
        seed = random.randint(1, 999999)
        url = (
            f"https://image.pollinations.ai/prompt/{encoded}"
            f"?width=1080&height=1920&model={model}&nologo=true&seed={seed}"
        )
        try:
            print(f"Generating {output_path} (attempt {attempt + 1}, model={model})...")
            resp = requests.get(url, timeout=120)
            if (
                resp.status_code == 200
                and "image" in resp.headers.get("Content-Type", "")
                and len(resp.content) > 15000
            ):
                with open(output_path, "wb") as f:
                    f.write(resp.content)
                return
        except Exception as e:
            print(f"Fetch error for {output_path}: {e}")
        time.sleep(2)

    raise RuntimeError(f"Failed to generate {output_path}")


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


async def generate_dialogue_voice(text, output_path="voice.mp3"):
    communicate = edge_tts.Communicate(
        text=text,
        voice="ta-IN-PallaviNeural",
        rate="+0%",
        pitch="-2Hz",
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
    frames = max(int(duration * 30), 30)
    if motion == "shake_zoom":
        zp = (
            f"zoompan=z='min(zoom+0.003,1.25)':d={frames}:"
            "x='iw/2-(iw/zoom/2)+sin(on*1.4)*18':"
            "y='ih/2-(ih/zoom/2)+cos(on*1.7)*14':s=1080x1920:fps=30"
        )
    elif motion == "zoom_in_fast":
        zp = (
            f"zoompan=z='min(zoom+0.0028,1.24)':d={frames}:"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
        )
    elif motion == "zoom_out":
        zp = (
            f"zoompan=z='max(1.20-0.0022*on,1.0)':d={frames}:"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
        )
    elif motion == "pan_right_fast":
        zp = (
            f"zoompan=z='1.15':d={frames}:"
            "x='min(on*3.5,iw-iw/zoom)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
        )
    elif motion == "pan_left_fast":
        zp = (
            f"zoompan=z='1.15':d={frames}:"
            "x='max((iw-iw/zoom)-on*3.5,0)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
        )
    else:
        zp = (
            f"zoompan=z='min(zoom+0.0014,1.15)':d={frames}:"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
        )

    vf = f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,{zp}"
    cmd = [
        "ffmpeg",
        "-y",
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
        f"drawtext=text='{safe_hook}':fontcolor=yellow:fontsize=52:"
        "box=1:boxcolor=black@0.72:boxborderw=16:"
        "x=(w-text_w)/2:y=180:enable='between(t,0,3.5)'"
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
    char, ep = pick_episode()
    print("Building episode:", ep["title"], "| Mode:", ep["mode"])

    scene_imgs = []
    motions = []
    for i, sc in enumerate(ep["scenes"]):
        img_name = f"scene_{i}.jpg"
        full_prompt = (
            f"{char['identity_lock']}, {sc['shot']}, "
            f"prominent focus on {char['trademarks']}, "
            f"natural physical motion and reflexes, zero beauty filter"
        )
        fetch_scene_image(full_prompt, img_name)
        scene_imgs.append(img_name)
        motions.append(sc["motion"])

    shutil.copy(scene_imgs[min(2, len(scene_imgs) - 1)], "monica.jpg")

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
        ep["hook_banner"],
        subtitle_text,
        show_subs,
        "short.mp4",
    )
    upload_youtube(
        "short.mp4",
        f"{ep['hook_banner']} | {ep['title']} #Monica #Shorts",
        f"{ep['title']} - Monica #Monica #Shorts #Cinema #Trending",
    )
