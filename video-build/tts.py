"""Voiceover per scene from VIDEO-SCRIPT.md via ElevenLabs (with timestamps). Key read from .env, never printed."""
import base64, json, re, sys, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / "audio"; OUT.mkdir(exist_ok=True)
key = next(l.split("=",1)[1].strip().strip('"') for l in (ROOT/".env").read_text().splitlines() if l.startswith("ELEVENLABS_API_KEY="))
md = (ROOT/"docs/demo/VIDEO-SCRIPT.md").read_text(encoding="utf-8")
scenes = re.findall(r"### (\d+b?)\. .*?\n.*?\*\*Voiceover:\*\*\n  > (.*?)\n", md, re.S)
only = set(sys.argv[1:])
for n, text in scenes:
    if only and n not in only: continue
    req = urllib.request.Request(
        "https://api.elevenlabs.io/v1/text-to-speech/fgwwd077zIMIy22u7je1/with-timestamps?output_format=mp3_44100_128",
        data=json.dumps({"text": text, "model_id": "eleven_multilingual_v2",
                         "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}}).encode(),
        headers={"xi-api-key": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r: d = json.load(r)
    (OUT/f"s{n}.mp3").write_bytes(base64.b64decode(d["audio_base64"]))
    (OUT/f"s{n}.json").write_text(json.dumps({"text": text, "alignment": d["alignment"]}))
    print("scene", n, "ok", len(text.split()), "words")
