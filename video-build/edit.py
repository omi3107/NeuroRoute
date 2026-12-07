"""Assemble the demo video: per-scene segment (visual + voiceover + burned captions), then concat."""
import json, re, subprocess
from pathlib import Path

B = Path(__file__).resolve().parent
ROOT = B.parent
SEG = B / "seg"; SEG.mkdir(exist_ok=True)
PAD = 0.7  # silence after each scene's voiceover
md = (ROOT / "docs/demo/VIDEO-SCRIPT.md").read_text(encoding="utf-8")
CAPS = dict(re.findall(r"### (\d+b?)\. .*?\*\*Caption:\*\* (.*?)\n", md, re.S))


def run(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)


def dur(f):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]))


def ev(name):
    return json.loads((B / f"clips/{name}.json").read_text())["ev"]


def ts(t):
    h, r = divmod(max(t, 0), 3600); m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def ass(n: str, total: float) -> Path:
    a = json.loads((B / f"audio/s{n}.json").read_text())["alignment"]
    chars, st, en = a["characters"], a["character_start_times_seconds"], a["character_end_times_seconds"]
    words, cur, t_s = [], "", None
    for c, s, e in zip(chars, st, en):
        if c.isspace():
            if cur: words.append((cur, t_s, e_last)); cur = ""
            continue
        if not cur: t_s = s
        cur += c; e_last = e
    if cur: words.append((cur, t_s, e_last))
    lines, chunk = [], []
    for w in words:
        chunk.append(w)
        if len(chunk) >= 9 or (w[0][-1] in ".?!," and len(chunk) >= 4):
            lines.append(chunk); chunk = []
    if chunk: lines.append(chunk)
    ev_lines = []
    for i, ch in enumerate(lines):
        start = ch[0][1]
        end = lines[i + 1][0][1] if i + 1 < len(lines) else ch[-1][2] + 0.4
        text = " ".join(w[0] for w in ch).replace("{", "(").replace("}", ")")
        ev_lines.append(f"Dialogue: 0,{ts(start)},{ts(end)},Sub,,0,0,0,,{text}")
    cap = CAPS.get(n, "").replace("{", "(").replace("}", ")")
    ev_lines.append(f"Dialogue: 1,{ts(0)},{ts(total)},Cap,,0,0,0,,{cap}")
    f = SEG / f"s{n}.ass"
    f.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,Segoe UI,46,&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,1,0,0,0,100,100,0,0,3,14,0,2,160,160,48,1
Style: Cap,Segoe UI,30,&H00FFE0C8,&H00FFFFFF,&H00000000,&HB4101010,1,0,0,0,100,100,0,0,3,12,0,8,120,120,22,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(ev_lines) + "\n", encoding="utf-8")
    return f


CROP = "crop=1600:900:0:0,scale=1920:1080:flags=lanczos,setsar=1,fps=30"


def clip_part(out, name, start, length, crop=True):
    """Live clip from `start`; frozen last frame if the clip is shorter than `length`."""
    run("-ss", f"{start:.2f}", "-i", str(B / f"clips/{name}.webm"), "-t", f"{length:.2f}",
        "-vf", f"{CROP if crop else 'scale=1920:1080,setsar=1,fps=30'},tpad=stop_mode=clone:stop_duration={length:.2f}", "-t", f"{length:.2f}",
        "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(out))


def still_part(out, png, length, zoom=False):  # no zoompan: it jitters
    vf = "scale=1920:1080,setsar=1,fps=30"
    if zoom:
        frames = int(length * 30)
        vf = (f"scale=3840:2160,zoompan=z='1+0.04*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
              f":d={frames}:s=1920x1080:fps=30,setsar=1")
    run("-loop", "1", "-i", str(png), "-t", f"{length:.2f}", "-vf", vf, "-an",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(out))


def frame_png(name, t, out):
    run("-ss", f"{t:.2f}", "-i", str(B / f"clips/{name}.webm"), "-frames:v", "1", "-vf", "crop=1600:900:0:0,scale=1920:1080", str(out))
    return out


def concat(parts, out):
    lst = SEG / (out.stem + ".txt")
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    run("-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out))


def word_time(n, word):
    """Start time of the char run `word` in scene n's voiceover."""
    a = json.loads((B / f"audio/s{n}.json").read_text())["alignment"]
    text = "".join(a["characters"])
    return a["character_start_times_seconds"][text.index(word)] - 0.3


C = B / "cards"
plan = {
    "1": lambda L: [("clip", "s1", ev("s1")["ready"], L)],
    "1b": lambda L: [("still", C / "title.png", L)],
    "2": lambda L: [("still", C / "problem.png", L)],
    "3": lambda L: [("still", C / "flow.png", L)],
    "4": lambda L: [("clip", "s4", ev("s4")["send"] - 1.0, L)],
    "5": lambda L: [("clip", "s5", ev("s5")["send"] - 1.0, L)],
    "6": lambda L: [("clip", "s6a_take1", ev("s6a_take1")["send"] - 1.0, L)],
    "7": lambda L: [("still", C / "stack.png", word_time("7", "RAG,")), ("clip", "s7gh", ev("s7gh")["ready"], L - word_time("7", "RAG,"), False)],
    "8": lambda L: [("still", frame_png("s8", ev("s8")["ready"] + 1.0, SEG / "bench.png"), L)],
    "9": lambda L: [("still", C / "end.png", L)],
}

scenes = []
for n in ["1", "1b", *map(str, range(2, 10))]:
    audio = B / f"audio/s{n}.mp3"
    L = dur(audio) + PAD
    parts = []
    for i, (kind, src, *rest) in enumerate(plan[n](L)):
        p = SEG / f"s{n}_{i}.mp4"
        if kind == "still": still_part(p, src, rest[0])
        else: clip_part(p, src, *rest)
        parts.append(p)
    raw = SEG / f"s{n}_raw.mp4"
    concat(parts, raw)
    a = ass(n, L)
    out = SEG / f"scene{n}.mp4"
    assp = a.as_posix().replace(":", r"\:")
    run("-i", str(raw), "-i", str(audio), "-filter_complex",
        f"[0:v]ass='{assp}'[v];[1:a]apad=whole_dur={L:.2f},aresample=48000[a]",
        "-map", "[v]", "-map", "[a]", "-t", f"{L:.2f}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-r", "30", "-c:a", "aac", "-b:a", "192k", str(out))
    scenes.append(out)
    print("scene", n, f"{L:.1f}s")

final = B / "NeuroRoute-demo.mp4"
concat(scenes, final)
print("total", f"{dur(final):.1f}s ->", final)
