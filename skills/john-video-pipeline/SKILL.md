---
name: john-video-pipeline
description: Autonomous audio and video generation pipeline combining ElevenLabs TTS, Modal serverless GPU jobs, FFmpeg assembly, and WhatsApp media delivery.
---

# John Video Pipeline

Use when Lord Rafid asks to generate narrated videos, reels, voiceovers, or GPU-rendered clips.

## Prerequisites (Env Keys in Owner `.env`, Never Committed)
- `ELEVENLABS_API_KEY`: ElevenLabs text-to-speech API.
- `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET`: Modal serverless GPU runner (`modal` CLI).
- `ffmpeg` and `ffprobe`: local assembly, subtitle burn-in, and compression.

If a required key or CLI is missing, report the exact missing env var name without printing any secret value.

## Standard Flow
1. **Script & storyboard:** Write concise narration + scene JSON in `~/projects/video-<slug>/`.
2. **Voiceover (ElevenLabs):** Call ElevenLabs REST API (`https://api.elevenlabs.io/v1/text-to-speech/<voice_id>`) and save `audio.mp3`. Measure duration via `ffprobe`.
3. **Visuals / Render (Modal or local):**
   - Use Modal (`modal run render.py`) for GPU video/image generation or heavy renders.
   - Use FFmpeg or Remotion for lightweight edits, captions, and aspect-ratio crops (`1080x1920` for Reels/Shorts).
4. **Deliver to Owner DM:** Verify file exists, is playable, and size fits WhatsApp limits before sending the MP4 to Owner DM. Clean up large scratch artifacts afterward.
