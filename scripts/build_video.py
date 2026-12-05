"""Assemble Cook Oredi? <=3-minute demo video from slides/clips + Gemini TTS + Lyria BGM."""
from __future__ import annotations

import concurrent.futures
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VID_DIR = ROOT / "devlog" / "video"
STORYBOARD_PATH = VID_DIR / "storyboard.json"
SLIDES_DIR = VID_DIR / "slides"
CLIPS_DIR = VID_DIR / "clips"
AUDIO_DIR = VID_DIR / "audio"
PARTS_DIR = VID_DIR / "parts"
PARTS_DIR.mkdir(parents=True, exist_ok=True)
OUT_MP4 = VID_DIR / "cook-oredi-demo.mp4"


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        print("FFMPEG FAILED:", " ".join(cmd), file=sys.stderr)
        print(proc.stderr[-2000:], file=sys.stderr)
        sys.exit(proc.returncode)


def build_scene_part(
    sid: str,
    audio_path: Path,
    slide_path: Path,
    clip_override: Path | None,
    pad_tail: float,
    is_first: bool,
    is_last: bool,
) -> tuple[Path, float]:
    tts_dur = probe_duration(audio_path)
    total_dur = round(tts_dur + pad_tail, 3)
    fps = 30
    frames = max(1, int(round(total_dur * fps)))
    part_path = PARTS_DIR / f"{sid}.mp4"

    fade_in = 0.45 if is_first else 0.25
    fade_out = 0.85 if is_last else 0.25
    fade_out_st = max(0.0, total_dur - fade_out)

    # Pad narration with 0.20s lead-in silence and pad_tail at end, normalized to 48kHz stereo
    a_filter = (
        f"aresample=48000,aformat=channel_layouts=stereo,"
        f"adelay=180|180,apad=whole_dur={total_dur:.3f}"
    )

    if clip_override and clip_override.exists():
        # User-provided screen recording override (fitted cleanly into 1920x1080)
        v_filter = (
            f"scale=1920:1080:force_original_aspect_ratio=decrease,"
            f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=#f9fafb,fps={fps},"
            f"fade=t=in:st=0:d={fade_in:.2f},fade=t=out:st={fade_out_st:.2f}:d={fade_out:.2f}"
        )
        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(clip_override),
            "-i", str(audio_path),
            "-t", f"{total_dur:.3f}",
            "-map", "0:v:0", "-map", "1:a:0",
            "-vf", v_filter,
            "-af", a_filter,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            str(part_path),
        ]
    else:
        # Subtle, razor-sharp Ken Burns zoom (1.00 -> 1.024) from 1920x1080 slide
        v_filter = (
            f"scale=2880:1620:flags=lanczos,"
            f"zoompan=z='1+0.022*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s=1920x1080:fps={fps},"
            f"fade=t=in:st=0:d={fade_in:.2f},fade=t=out:st={fade_out_st:.2f}:d={fade_out:.2f}"
        )
        cmd = [
            "ffmpeg", "-y",
            "-loop", "1", "-i", str(slide_path),
            "-i", str(audio_path),
            "-t", f"{total_dur:.3f}",
            "-map", "0:v:0", "-map", "1:a:0",
            "-vf", v_filter,
            "-af", a_filter,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            str(part_path),
        ]

    run(cmd)
    return part_path, probe_duration(part_path)


def main() -> None:
    sb = json.loads(STORYBOARD_PATH.read_text())
    scenes = sb["scenes"]
    bgm_vol = float(sb.get("bgm_volume", 0.11))
    max_seconds = float(sb.get("max_seconds", 178))

    # Pre-check total narration length so we pick comfortable padding under 180s
    raw_durs = [probe_duration(AUDIO_DIR / f"{s['id']}.wav") for s in scenes]
    raw_total = sum(raw_durs)
    avail_pad = max(0.25 * len(scenes), min(0.65 * len(scenes), max_seconds - raw_total - 1.0))
    per_scene_pad = round(avail_pad / len(scenes), 2)
    print(f"Raw TTS total: {raw_total:.2f}s | per-scene pad: {per_scene_pad:.2f}s", flush=True)

    results: dict[int, tuple[Path, float]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {}
        for idx, scene in enumerate(scenes):
            sid = scene["id"]
            audio_path = AUDIO_DIR / f"{sid}.wav"
            slide_path = SLIDES_DIR / f"{sid}.png"
            clip_override = CLIPS_DIR / f"{sid}.mp4"
            pad = per_scene_pad + (0.45 if idx == len(scenes) - 1 else 0.0)
            fut = ex.submit(
                build_scene_part,
                sid=sid,
                audio_path=audio_path,
                slide_path=slide_path,
                clip_override=clip_override if clip_override.exists() else None,
                pad_tail=pad,
                is_first=(idx == 0),
                is_last=(idx == len(scenes) - 1),
            )
            futs[fut] = (idx, sid)
        for fut in concurrent.futures.as_completed(futs):
            idx, sid = futs[fut]
            part_path, dur = fut.result()
            results[idx] = (part_path, dur)
            print(f"[PART] {sid}: {dur:.2f}s", flush=True)

    parts: list[Path] = []
    timeline: list[dict] = []
    cursor = 0.0
    for idx, scene in enumerate(scenes):
        part_path, dur = results[idx]
        parts.append(part_path)
        timeline.append(
            {
                "id": scene["id"],
                "label": scene["label"],
                "start_s": round(cursor, 2),
                "end_s": round(cursor + dur, 2),
                "duration_s": round(dur, 2),
            }
        )
        cursor += dur

    # Concatenate parts losslessly into a voice-only master
    concat_txt = PARTS_DIR / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in parts) + "\n")
    voice_master = PARTS_DIR / "voice_master.mp4"
    run(
        [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-c", "copy",
            str(voice_master),
        ]
    )
    total_dur = probe_duration(voice_master)
    print(f"Concatenated video duration: {total_dur:.2f}s", flush=True)

    # Mix Lyria 3.5 background music (or clean ambient pad fallback) gently underneath narration
    bgm_path = AUDIO_DIR / "lyria_bgm.mp3"
    if not bgm_path.exists():
        bgm_path = AUDIO_DIR / "ambient_bgm.wav"
    if bgm_path.exists():
        fade_out_st = max(0.0, total_dur - 2.6)
        filter_complex = (
            f"[1:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"afade=t=in:st=0:d=1.4,afade=t=out:st={fade_out_st:.2f}:d=2.6,"
            f"volume={bgm_vol:.3f}[bgm];"
            f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume=1.08[vox];"
            f"[vox][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
            f"alimiter=limit=0.95[aout]"
        )
        run(
            [
                "ffmpeg", "-y",
                "-i", str(voice_master),
                "-stream_loop", "-1", "-i", str(bgm_path),
                "-t", f"{total_dur:.3f}",
                "-filter_complex", filter_complex,
                "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart",
                str(OUT_MP4),
            ]
        )
    else:
        run(["ffmpeg", "-y", "-i", str(voice_master), "-c", "copy", "-movflags", "+faststart", str(OUT_MP4)])

    final_dur = probe_duration(OUT_MP4)
    size_mb = OUT_MP4.stat().st_size / (1024 * 1024)
    (VID_DIR / "timeline.json").write_text(
        json.dumps({"output": str(OUT_MP4), "duration_s": round(final_dur, 2), "size_mb": round(size_mb, 2), "scenes": timeline}, indent=2)
    )
    print(f"FINAL_MP4={OUT_MP4} | duration={final_dur:.2f}s | size={size_mb:.2f}MB")
    if final_dur > 180.0:
        print(f"WARNING: duration {final_dur:.2f}s exceeds 180s!", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
