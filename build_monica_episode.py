from build_monica_episode import build_monica_episode

# 1. Get today's Monica episode data
episode = build_monica_episode("monica_character.json")

# 2. Pass these variables into your existing functions:
image_prompt = episode["cover_image_prompt"]      # -> Send to your image generator (with assets/monica_master.png as face ref)
script_text = episode["voiceover_script"]         # -> Send to your TTS generator (e.g., en-IN-NeerjaNeural)
caption_text = episode["hook_overlay_text"]       # -> Burn onto the first 2-3 seconds in FFmpeg
video_title = episode["youtube_title"]            # -> Pass to your YouTube upload function
