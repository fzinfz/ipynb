# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
Copy FLAC files from D:\\CloudMusic\\ to F:\\_music\\jp\\
and also copy the matching .lrc file for each FLAC (if it exists).
"""

import shutil
from pathlib import Path

SRC_DIR = Path(r"D:\CloudMusic")
DST_DIR = Path(r"F:\_music\jp")


def main() -> None:
    DST_DIR.mkdir(parents=True, exist_ok=True)

    flac_files = sorted(SRC_DIR.glob("*.flac"))
    if not flac_files:
        print("No .flac files found in", SRC_DIR)
        return

    copied_flac = 0
    copied_lrc = 0
    skipped = 0

    for flac in flac_files:
        dst_flac = DST_DIR / flac.name
        if dst_flac.exists():
            print(f"  [skip]  {flac.name}")
            skipped += 1
        else:
            shutil.copy2(flac, dst_flac)
            print(f"  [flac]  {flac.name}")
            copied_flac += 1

        # copy matching .lrc if present
        lrc = flac.with_suffix(".lrc")
        if lrc.exists():
            dst_lrc = DST_DIR / lrc.name
            if not dst_lrc.exists():
                shutil.copy2(lrc, dst_lrc)
                print(f"  [lrc ]  {lrc.name}")
                copied_lrc += 1

    print(
        f"\nDone. copied {copied_flac} flac + {copied_lrc} lrc, "
        f"skipped {skipped} (already exist)."
    )


if __name__ == "__main__":
    main()
