    if ep["mode"] == "music_only":
        target_len = 60.0
        generate_music_track(target_len, style=ep.get("music_style", "energetic_percussion"), output_path="music.wav")
        audio_file = "music.wav"
        subtitle_text = ""
        show_subs = False
    else:
        asyncio.run(generate_dialogue_voice(ep["voice_script"], "voice.mp3"))
        audio_file = "voice.mp3"
        subtitle_text = ep["voice_script"]
        show_subs = True
