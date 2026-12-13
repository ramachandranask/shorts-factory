import asyncio
import json
import os
import random
import subprocess
import time
import urllib.parse
import requests
import edge_tts
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

CONFIG_FILE = "monica_character.json"
STATE_FILE = "used_avatars.json"


def pick_episode():
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    used = []
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            used = json.load(f)

    remaining = [a for a in data["avatars"] if a["id"] not in used]
    if not remaining:
        used = []
        remaining = data["avatars"]

    avatar = random.choice(remaining)
    used.append(avatar["id"])
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(used, f, indent=2)

    hook = random.choice(data["hook_formulas"])
    char = data["character"]

    image_prompt = (
        f"{char['identity_lock']}, {avatar['outfit_and_scene']}, "
        f"prominent focus on {char['trademarks']}, medium close-up candid frame, "
        f"authentic human skin pores, zero beauty filter"
    )
    script = hook["script_template"].format(avatar_label=avatar["label"])

    return {
        "avatar_label": avatar["label"],
        "hook_text": hook["hook_text"],
        "image_prompt": image_prompt,
        "script": script,
        "title": f"{hook['hook_text']} | {avatar['label']} #Monica #Shorts",
        "description": f"{script}\n\n#Monica #Shorts #Relatable #Trending",
    }


def generate_image(prompt, output_path="monica.jpg"):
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
            print(f"Fetching Monica image (attempt {attempt + 1}, model={model})...")
            resp = requests.get(url, timeout=120)
            if (
                resp.status_code == 200
                and "image" in resp.headers.get("Content-Type", "")
                and len(resp.content) > 15000
            ):
                with open(output_path, "wb") as f:
                    f.write(resp.content)
                print(f"Saved valid image ({len(resp.content)} bytes)")
                return
            print(f"Invalid image response: status={resp.status_code}, size={len(resp.content)}")
        except Exception as e:
            print(f"Image fetch error: {e}")
        time.sleep(3)

    raise RuntimeError("Failed to generate a valid Monica image after 3 attempts.")


async def generate_voice(text, output_path="voice.mp3"):
    communicate = edge_tts.Communicate(
        text=text,
        voice="en-IN-NeerjaNeural",
        rate="+5%",
        pitch="-2Hz",
    )
    await communicate.save(output_path)


def get_audio_duration(audio_path):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


def build_video(image_path, audio_path, hook_text, output_path="short.mp4"):
    duration = get_audio_duration(audio_path) + 0.5
    total_frames = int(duration * 30)
    safe_text = hook_text.replace("'", "").replace(":", " -")

    vf = (
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        f"zoompan=z='min(zoom+0.001,1.10)':d={total_frames}:"
        "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30,"
        f"drawtext=text='{safe_text}':fontcolor=white:fontsize=54:"
        "box=1:boxcolor=black@0.65:boxborderw=18:"
        "x=(w-text_w)/2:y=220:enable='between(t,0,3.5)'"
    )
    cmd = [
        "ffmpeg", "-y",
        "-i", image_path,
        "-i", audio_path,
        "-vf", vf,
        "-t", f"{duration:.2f}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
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
            "tags": ["Monica", "Shorts", "Comedy", "Relatable", "Indian"],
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
    ep = pick_episode()
    print("Generating episode:", ep["avatar_label"], "|", ep["hook_text"])
    generate_image(ep["image_prompt"], "monica.jpg")
    asyncio.run(generate_voice(ep["script"], "voice.mp3"))
    build_video("monica.jpg", "voice.mp3", ep["hook_text"], "short.mp4")
    upload_youtube("short.mp4", ep["title"], ep["description"])
