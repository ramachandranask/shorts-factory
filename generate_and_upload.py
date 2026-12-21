import os
import math
import time
import wave
import struct
import random
import subprocess
from PIL import Image, ImageDraw, ImageFont
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from daily_game_picker import pick_daily_template, build_image_prompt

today_game = pick_daily_template()
today_image_prompt = build_image_prompt(today_game)

WIDTH, HEIGHT = 1080, 1920
FPS = 30
DURATION_SEC = 7.5  # 5.5s challenge + 2.0s reveal loop
TOTAL_FRAMES = int(FPS * DURATION_SEC)

THEMES = [
    {"name": "Neon Matrix", "bg": (12, 14, 28), "card": (22, 27, 50), "main": (56, 189, 248), "odd": (45, 212, 191), "accent": (250, 204, 21)},
    {"name": "Crimson Pulse", "bg": (24, 10, 18), "card": (42, 18, 32), "main": (244, 63, 94), "odd": (251, 113, 133), "accent": (253, 224, 71)},
    {"name": "Emerald Vault", "bg": (8, 22, 18), "card": (16, 40, 34), "main": (16, 185, 129), "odd": (52, 211, 153), "accent": (251, 191, 36)},
    {"name": "Royal Gold", "bg": (18, 15, 10), "card": (34, 28, 18), "main": (234, 179, 8), "odd": (250, 204, 21), "accent": (248, 113, 113)},
    {"name": "Cyber Violet", "bg": (17, 12, 32), "card": (31, 22, 58), "main": (168, 85, 247), "odd": (192, 132, 252), "accent": (56, 189, 248)},
]

HOOKS = [
    "ONLY 2% SPOT IT IN 5 SECONDS",
    "99% FAIL THIS EYE TEST",
    "FIND THE ODD ONE BEFORE 0:00",
    "ARE YOUR EYES FAST ENOUGH?",
    "PAUSE Challenge: SPOT THE GLITCH",
]


def generate_audio(wav_path: str):
    """Synthesize crisp countdown ticks and a reveal chime with zero external audio files."""
    sample_rate = 44100
    total_samples = int(sample_rate * DURATION_SEC)
    samples = [0.0] * total_samples

    # Add subtle heartbeat/tick every 0.5s during first 5.5s
    for step in range(11):
        t_start = step * 0.5
        freq = 880.0 if step % 2 == 0 else 660.0
        if step >= 8:
            freq = 1046.5  # Higher urgency in final 1.5s
        start_idx = int(t_start * sample_rate)
        tick_len = int(0.07 * sample_rate)
        for i in range(tick_len):
            if start_idx + i < total_samples:
                env = math.exp(-i / (sample_rate * 0.018))
                samples[start_idx + i] += 0.35 * env * math.sin(2 * math.pi * freq * (i / sample_rate))

    # Reveal chord at 5.5s
    reveal_idx = int(5.5 * sample_rate)
    chord_freqs = [523.25, 659.25, 783.99, 1046.50]
    chord_len = int(1.6 * sample_rate)
    for i in range(chord_len):
        if reveal_idx + i < total_samples:
            env = math.exp(-i / (sample_rate * 0.45))
            val = sum(math.sin(2 * math.pi * f * (i / sample_rate)) for f in chord_freqs) / len(chord_freqs)
            samples[reveal_idx + i] += 0.45 * env * val

    with wave.open(wav_path, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        for s in samples:
            clamped = max(-1.0, min(1.0, s))
            wf.writeframes(struct.pack("<h", int(clamped * 32767)))


def get_font(size: int):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def draw_shape(draw, shape_type: str, cx: float, cy: float, r: float, color, angle_deg: float = 0):
    if shape_type == "circle_notch":
        bbox = [cx - r, cy - r, cx + r, cy + r]
        draw.pieslice(bbox, start=35 + angle_deg, end=325 + angle_deg, fill=color)
    elif shape_type == "diamond":
        pts = []
        for k in range(4):
            rad = math.radians(angle_deg + k * 90)
            pts.append((cx + r * math.cos(rad), cy + r * math.sin(rad)))
        draw.polygon(pts, fill=color)
    elif shape_type == "ring":
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=max(6, int(r * 0.28)))
        # Inner dot offset by angle
        rad = math.radians(angle_deg)
        ix = cx + (r * 0.22) * math.cos(rad)
        iy = cy + (r * 0.22) * math.sin(rad)
        ir = r * 0.24
        draw.ellipse([ix - ir, iy - ir, ix + ir, iy + ir], fill=color)
    else:  # rounded_square
        draw.rounded_rectangle([cx - r, cy - r, cx + r, cy + r], radius=int(r * 0.35), fill=color)


def build_video(output_mp4: str):
    theme = random.choice(THEMES)
    hook_text = random.choice(HOOKS)
    cols = random.choice([6, 7])
    rows = random.choice([8, 9])
    shape_type = random.choice(["circle_notch", "diamond", "ring", "rounded_square"])
    difference_mode = random.choice(["color", "angle", "size"])

    odd_r = random.randint(0, rows - 1)
    odd_c = random.randint(0, cols - 1)

    font_hook = get_font(54)
    font_timer = get_font(64)
    font_sub = get_font(38)

    frames_dir = "frames_tmp"
    os.makedirs(frames_dir, exist_ok=True)

    grid_top = 420
    grid_bottom = 1560
    grid_left = 70
    grid_right = WIDTH - 70
    cell_w = (grid_right - grid_left) / cols
    cell_h = (grid_bottom - grid_top) / rows
    base_radius = min(cell_w, cell_h) * 0.34

    for f in range(TOTAL_FRAMES):
        t = f / FPS
        is_reveal = t >= 5.5
        img = Image.new("RGB", (WIDTH, HEIGHT), theme["bg"])
        draw = ImageDraw.Draw(img)

        # Header Hook Banner
        draw.rounded_rectangle([60, 120, WIDTH - 60, 260], radius=28, fill=theme["card"], outline=theme["accent"], width=3)
        bbox = draw.textbbox((0, 0), hook_text, font=font_hook)
        tw = bbox[2] - bbox[0]
        draw.text(((WIDTH - tw) / 2, 162), hook_text, fill=(255, 255, 255), font=font_hook)

        # Countdown Progress Bar
        progress = max(0.0, min(1.0, (5.5 - t) / 5.5))
        bar_left, bar_right = 90, WIDTH - 90
        draw.rounded_rectangle([bar_left, 305, bar_right, 345], radius=20, fill=theme["card"])
        if progress > 0:
            fill_w = bar_left + (bar_right - bar_left) * progress
            bar_color = theme["accent"] if progress > 0.3 else (239, 68, 68)
            draw.rounded_rectangle([bar_left, 305, fill_w, 345], radius=20, fill=bar_color)

        # Grid Container
        draw.rounded_rectangle([45, grid_top - 25, WIDTH - 45, grid_bottom + 25], radius=34, fill=theme["card"])

        for r in range(rows):
            for c in range(cols):
                cx = grid_left + (c + 0.5) * cell_w
                cy = grid_top + (r + 0.5) * cell_h
                is_odd = (r == odd_r and c == odd_c)

                color = theme["main"]
                radius = base_radius
                angle = 0

                if is_odd:
                    if difference_mode == "color":
                        color = theme["odd"]
                    elif difference_mode == "angle":
                        angle = 45 if shape_type != "ring" else 180
                    elif difference_mode == "size":
                        radius = base_radius * 0.78

                draw_shape(draw, shape_type, cx, cy, radius, color, angle)

                # Highlight ring on reveal
                if is_odd and is_reveal:
                    pulse = 1.0 + 0.12 * math.sin((t - 5.5) * 14)
                    hr = base_radius * 1.45 * pulse
                    draw.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], outline=theme["accent"], width=9)

        # Footer CTA / Reveal Text
        footer_msg = (
            f"FOUND IT! Row {odd_r + 1}, Col {odd_c + 1} — Comment if you spotted it!"
            if is_reveal
            else f"Level: {theme['name']} • Double-tap if you see it!"
        )
        fb = draw.textbbox((0, 0), footer_msg, font=font_sub)
        fw = fb[2] - fb[0]
        draw.text(((WIDTH - fw) / 2, 1650), footer_msg, fill=theme["accent"] if is_reveal else (203, 213, 225), font=font_sub)

        img.save(os.path.join(frames_dir, f"frame_{f:04d}.png"))

    wav_path = "audio_tmp.wav"
    generate_audio(wav_path)

    cmd = [
        "ffmpeg", "-y",
        "-framerate", str(FPS),
        "-i", os.path.join(frames_dir, "frame_%04d.png"),
        "-i", wav_path,
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        output_mp4,
    ]
    subprocess.run(cmd, check=True)
    return odd_r + 1, odd_c + 1, theme["name"]


def upload_to_youtube(video_path: str, row_num: int, col_num: int, theme_name: str):
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    youtube = build("youtube", "v3", credentials=creds)

    titles = [
        f"Only 2% Spot The Odd One In 5 Seconds 👀 ({theme_name}) #Shorts",
        f"99% Fail This 5-Second Eye Test! Did You See It? #Shorts",
        f"Can Your Eyes Spot The Hidden Glitch Before 0:00? #Shorts",
    ]
    title = random.choice(titles)
    description = (
        f"Did you spot the odd one out before the timer ended? Comment your time below!\n\n"
        f"#shorts #eyetest #brainteaser #puzzle #opticalillusion #challenge"
    )

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": ["shorts", "eye test", "spot the difference", "brain teaser", "puzzle"],
            "categoryId": "24",  # Entertainment
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(video_path, mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = request.execute()
    print(f"Uploaded Short successfully! Video ID: {response.get('id')} (Answer: R{row_num}C{col_num})")


if __name__ == "__main__":
    mp4_file = "daily_short.mp4"
    r, c, t_name = build_video(mp4_file)
    upload_to_youtube(mp4_file, r, c, t_name)
