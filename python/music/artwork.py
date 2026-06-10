# /// script
# requires-python = ">=3.14"
# dependencies = [
#   "mutagen>=1.47.0",
#   "pillow>=12.2.0",
# ]
# ///

"""
Detect artwork (embedded cover art) size in music files under a directory (non-recursive).

Usage:
    python artwork.py [MUSIC_PATH] [-d] [-b]

    MUSIC_PATH   Directory to scan (default: D:\\CloudMusic, or interactive prompt)
    -d           Sort by duration (descending)
    -b           Sort by bitrate (descending)
"""

import argparse
import base64
import io
import os
import sys
from pathlib import Path

# ── ANSI color helpers ──
def _use_color() -> bool:
    """Return True if stdout supports ANSI color codes."""
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()

RED = "\033[31m" if _use_color() else ""
GREEN = "\033[32m" if _use_color() else ""
YELLOW = "\033[33m" if _use_color() else ""
RESET = "\033[0m" if _use_color() else ""

try:
    from mutagen import File as MutagenFile
    from mutagen.flac import FLAC, Picture
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4
    from mutagen.oggopus import OggOpus
    from mutagen.oggvorbis import OggVorbis
except ImportError:
    print("Error: 'mutagen' is required. Install it with: pip install mutagen")
    exit(1)

try:
    from PIL import Image
except ImportError:
    print("Error: 'Pillow' is required. Install it with: pip install Pillow")
    exit(1)

# ── Supported music file extensions ──
MUSIC_EXTENSIONS = {
    ".mp3", ".flac", ".m4a", ".mp4", ".aac",
    ".ogg", ".oga", ".opus", ".wma", ".wav",
    ".aiff", ".aif", ".ape", ".wv", ".dsf", ".dff",
}


def fmt_duration(seconds: float | None) -> str:
    """Format seconds as M:SS or H:MM:SS."""
    if seconds is None or seconds <= 0:
        return "--:--"
    s = int(seconds)
    h, m, s = s // 3600, (s % 3600) // 60, s % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def fmt_bitrate(bps: int | None) -> str:
    """Format bitrate in kbps."""
    if bps is None or bps <= 0:
        return "-- kbps"
    return f"{bps // 1000} kbps"


def get_file_info(filepath: Path) -> dict:
    """Extract artwork, duration and bitrate from a music file.

    Returns dict with keys: artworks, duration, bitrate, error.
    """
    info = {
        "artworks": [],
        "duration": None,
        "bitrate": None,
        "error": None,
    }

    try:
        audio = MutagenFile(str(filepath))
    except Exception as e:
        info["error"] = str(e)
        return info

    if audio is None:
        return info

    # ── Duration & bitrate ──
    if audio.info is not None:
        info["duration"] = getattr(audio.info, "length", None)
        info["bitrate"] = getattr(audio.info, "bitrate", None)

    # ── MP3 (ID3 APIC) ──
    if isinstance(audio, MP3):
        for tag in audio.tags.values():
            if tag.FrameID == "APIC":
                try:
                    img = Image.open(io.BytesIO(tag.data))
                    info["artworks"].append({
                        "mime": tag.mime,
                        "width": img.width,
                        "height": img.height,
                        "size_bytes": len(tag.data),
                    })
                except Exception:
                    info["artworks"].append({
                        "mime": tag.mime,
                        "width": None,
                        "height": None,
                        "size_bytes": len(tag.data),
                    })

    # ── FLAC ──
    elif isinstance(audio, FLAC):
        for pic in audio.pictures:
            try:
                img = Image.open(io.BytesIO(pic.data))
                info["artworks"].append({
                    "mime": pic.mime,
                    "width": img.width,
                    "height": img.height,
                    "size_bytes": len(pic.data),
                })
            except Exception:
                info["artworks"].append({
                    "mime": pic.mime,
                    "width": None,
                    "height": None,
                    "size_bytes": len(pic.data),
                })

    # ── MP4 / M4A ──
    elif isinstance(audio, MP4):
        covr_list = audio.tags.get("covr", [])
        for covr in covr_list:
            try:
                img = Image.open(io.BytesIO(covr))
                info["artworks"].append({
                    "mime": "image/jpeg" if covr[:2] == b"\xff\xd8" else "image/png",
                    "width": img.width,
                    "height": img.height,
                    "size_bytes": len(covr),
                })
            except Exception:
                info["artworks"].append({
                    "mime": "image/jpeg" if covr[:2] == b"\xff\xd8" else "image/png",
                    "width": None,
                    "height": None,
                    "size_bytes": len(covr),
                })

    # ── Ogg Vorbis / Opus ──
    elif isinstance(audio, (OggVorbis, OggOpus)):
        pics = audio.get("metadata_block_picture", [])
        for b64_data in pics:
            try:
                raw_data = base64.b64decode(b64_data)
                pic = Picture(raw_data)
                img = Image.open(io.BytesIO(pic.data))
                info["artworks"].append({
                    "mime": pic.mime,
                    "width": img.width,
                    "height": img.height,
                    "size_bytes": len(pic.data),
                })
            except Exception:
                pass

    return info


def main():
    parser = argparse.ArgumentParser(
        description="Detect artwork size in music files (non-recursive)."
    )
    parser.add_argument(
        "path", nargs="?", default=None,
        help="Music directory path (default: D:\\CloudMusic, or interactive prompt)"
    )
    parser.add_argument("-d", action="store_true", help="Sort by duration (descending)")
    parser.add_argument("-b", action="store_true", help="Sort by bitrate (descending)")
    args = parser.parse_args()

    # ── Resolve MUSIC_PATH ──
    if args.path:
        music_path = Path(args.path)
    else:
        user_input = input("MUSIC_PATH [default: D:\\CloudMusic]: ").strip()
        music_path = Path(user_input) if user_input else Path(r"D:\CloudMusic")

    if not music_path.exists():
        print(f"Error: Path does not exist: {music_path}")
        return
    if not music_path.is_dir():
        print(f"Error: Path is not a directory: {music_path}")
        return

    print(f"\nScanning: {music_path}")
    if args.d and args.b:
        print(f"Sort: duration ↓ then bitrate ↓")
    elif args.d:
        print(f"Sort: duration ↓")
    elif args.b:
        print(f"Sort: bitrate ↓")
    print(f"{'='*80}")

    # ── Collect music files (non-recursive) ──
    music_files = sorted(
        f for f in music_path.iterdir()
        if f.is_file() and f.suffix.lower() in MUSIC_EXTENSIONS
    )

    if not music_files:
        print("No music files found in this directory.")
        return

    # ── Gather file info ──
    file_infos = []
    for filepath in music_files:
        info = get_file_info(filepath)
        info["filepath"] = filepath
        file_infos.append(info)

    # ── Sort ──
    if args.d and args.b:
        file_infos.sort(key=lambda x: (
            -(x["duration"] or 0),
            -(x["bitrate"] or 0),
        ))
    elif args.d:
        file_infos.sort(key=lambda x: -(x["duration"] or 0))
    elif args.b:
        file_infos.sort(key=lambda x: -(x["bitrate"] or 0))

    total = len(file_infos)
    has_artwork = 0
    no_artwork = 0
    errors = 0

    for idx, info in enumerate(file_infos, 1):
        filepath = info["filepath"]
        dur = fmt_duration(info["duration"])
        br = fmt_bitrate(info["bitrate"])

        # ── Line 1: filename + duration + bitrate ──
        print(f"[{idx:>3}/{total}] {filepath.name}  {dur}  {br}")

        # ── Line 2: artwork / error / no artwork ──
        if info["error"]:
            errors += 1
            print(f"         {RED}(parse error: {info['error']}){RESET}")
        elif info["artworks"]:
            has_artwork += 1
            for i, art in enumerate(info["artworks"]):
                dims = f"{art['width']}×{art['height']}" if art['width'] else "?×?"
                size_kb = art['size_bytes'] / 1024
                label = f"  artwork[{i}]" if len(info["artworks"]) > 1 else "  artwork"
                print(f"         {GREEN}{label}  {dims}  {size_kb:.1f} KB  {art.get('mime', '?')}{RESET}")
        else:
            no_artwork += 1
            print(f"         {YELLOW}(no artwork){RESET}")

    # ── Summary ──
    print(f"\n{'='*80}")
    print(f"Total files scanned : {total}")
    print(f"With artwork        : {has_artwork}")
    print(f"Without artwork     : {no_artwork}")
    if errors:
        print(f"Parse errors        : {RED}{errors}{RESET}")


if __name__ == "__main__":
    main()
