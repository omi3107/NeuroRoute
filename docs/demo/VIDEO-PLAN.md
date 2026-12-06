# Demo video plan (YouTube)

Status: **noted, not started**. Start only when the user says so (after the final UI and deploy).

## Requirements (user, 6 Dec 2026)
- Length: **≤ 5 min**, for YouTube.
- Claude scripts, records, and edits it.
- Voiceover: **ElevenLabs**, voice id `oxFqodqN3UQDFjJc3bZe` (https://elevenlabs.io/voices/oxFqodqN3UQDFjJc3bZe).
- Captions on screen, synced to the voiceover.
- Built as **scenes**. Each scene states: what is on screen, the voiceover line, and the caption. That way, every part can be checked without watching the video.

## Plan
1. Script: scene table (scene, duration, screen, voiceover, caption).
2. Voiceover: ElevenLabs API, one audio file per scene. Timings measured from the audio.
3. Screen: Playwright records each scene from the live app (real API calls, paced).
4. Edit: ffmpeg joins the scenes, burns in captions, adds title cards, and outputs an MP4 (1080p).
5. Check: frames at each scene boundary, total duration, audio/video sync. The user watches the final cut once.

## Needs from the user
- `ELEVENLABS_API_KEY` in `.env` (Claude never reads `.env`).
- README disclosure: ElevenLabs (third-party API).

## Verified
- ffmpeg 9.0.2 is installed.
