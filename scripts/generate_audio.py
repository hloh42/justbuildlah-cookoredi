"""Generate per-scene Gemini 3.8 Flash TTS narration and Lyria 3.5 background music."""
from __future__ import annotations

import base64
import concurrent.futures
import json
import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

ROOT = Path(__file__).resolve().parent.parent
STORYBOARD_PATH = ROOT / "devlog" / "video" / "storyboard.json"
AUDIO_DIR = ROOT / "devlog" / "video" / "audio"
AUDIO_DIR.mkdir(parents=True, exist_ok=True)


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


def generate_tts_scene(scene: dict, voice: str, style: str, force: bool = False) -> tuple[str, Path, float]:
    out_path = AUDIO_DIR / f"{scene['id']}.wav"
    if out_path.exists() and out_path.stat().st_size > 1000 and not force:
        return scene["id"], out_path, probe_duration(out_path)

    client = genai.Client(http_options={"api_version": "v1beta"})
    interaction = client.interactions.create(
        model="gemini-3.8-flash-tts",
        input=[
            {
                "type": "user_input",
                "content": [
                    {
                        "type": "text",
                        "text": scene["narration"],
                        "annotations": [
                            {
                                "type": "speech_metadata",
                                "style": style,
                            }
                        ],
                    }
                ],
            }
        ],
        response_format={"type": "audio"},
        generation_config={"speech_config": [{"voice": voice}]},
    )
    if not interaction.output_audio or not interaction.output_audio.data:
        raise RuntimeError(f"No audio returned for scene {scene['id']}")
    out_path.write_bytes(base64.b64decode(interaction.output_audio.data))
    dur = probe_duration(out_path)
    return scene["id"], out_path, dur


def generate_lyria_bgm(prompt: str, force: bool = False) -> tuple[Path, float]:
    out_path = AUDIO_DIR / "lyria_bgm.mp3"
    if out_path.exists() and out_path.stat().st_size > 10000 and not force:
        return out_path, probe_duration(out_path)

    client = genai.Client(http_options={"api_version": "v1beta", "timeout": 60000})
    last_err: Exception | None = None
    for model_name in ("lyria-3-clip-preview", "lyria-3.5", "lyria-3-pro-preview"):
        try:
            print(f"[LYRIA] requesting {model_name}...", flush=True)
            interaction = client.interactions.create(
                model=model_name,
                input=prompt,
            )
            if interaction.output_audio and interaction.output_audio.data:
                out_path.write_bytes(base64.b64decode(interaction.output_audio.data))
                print(f"[LYRIA] succeeded with model={model_name}", flush=True)
                return out_path, probe_duration(out_path)
            print(f"[LYRIA] {model_name} returned no output_audio (status={getattr(interaction, 'status', None)})", flush=True)
        except Exception as exc:
            last_err = exc
            print(f"[LYRIA] {model_name} failed: {exc}", flush=True)
    raise RuntimeError(f"All Lyria models failed: {last_err}")


def main() -> None:
    load_dotenv(ROOT / ".env")
    if not os.environ.get("GEMINI_API_KEY"):
        print("ERROR: GEMINI_API_KEY not found in environment or .env", file=sys.stderr)
        sys.exit(1)

    force = "--force" in sys.argv
    sb = json.loads(STORYBOARD_PATH.read_text())
    voice = sb.get("voice", "Kore")
    style = sb.get("voice_style", "confident, warm, energetic product demo narrator")

    durations: dict[str, float] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        tts_futs = {
            ex.submit(generate_tts_scene, scene, voice, style, force): scene["id"]
            for scene in sb["scenes"]
        }
        bgm_fut = ex.submit(generate_lyria_bgm, sb["lyria_prompt"], force)

        for fut in concurrent.futures.as_completed(tts_futs):
            sid, path, dur = fut.result()
            durations[sid] = round(dur, 2)
            print(f"[TTS] {sid}: {dur:.2f}s -> {path.name}", flush=True)

        bgm_path, bgm_dur = bgm_fut.result()
        print(f"[LYRIA] {bgm_path.name}: {bgm_dur:.2f}s", flush=True)

    total_tts = sum(durations[s["id"]] for s in sb["scenes"])
    print(f"TOTAL_TTS_SECONDS={total_tts:.2f}s (scenes={len(sb['scenes'])})")
    (AUDIO_DIR / "durations.json").write_text(
        json.dumps({"scenes": durations, "total_tts_s": round(total_tts, 2), "bgm_s": round(bgm_dur, 2)}, indent=2)
    )


if __name__ == "__main__":
    main()
