"""
Optional downloader for NASA C-MAPSS FD001 turbofan degradation dataset.
Downloads into config.verticals.industrial.cmapss.local_dir if not already present.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sensors.config import load_platform_config


def download_cmapss(force: bool = False) -> Path:
    """Download NASA C-MAPSS FD001 training data from configured mirror URLs."""
    cfg = load_platform_config()
    cmapss_cfg = cfg.verticals.industrial.cmapss
    out_dir = ROOT / cmapss_cfg.local_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"train_{cmapss_cfg.subset}.txt"

    if target.exists() and target.stat().st_size > 0 and not force:
        print(f"[OK] C-MAPSS dataset already cached at {target}")
        return target

    last_err: Exception | None = None
    for url in cmapss_cfg.download_urls:
        try:
            print(f"[INFO] Attempting download from {url} ...")
            resp = httpx.get(url, timeout=30.0, follow_redirects=True)
            resp.raise_for_status()
            target.write_bytes(resp.content)
            print(f"[OK] Saved {len(resp.content):,} bytes to {target}")
            return target
        except Exception as exc:
            last_err = exc
            print(f"[WARN] Mirror failed ({url}): {exc}")

    raise RuntimeError(f"Failed to download C-MAPSS dataset from all mirrors: {last_err}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download NASA C-MAPSS FD001 dataset")
    parser.add_argument("--force", action="store_true", help="Re-download even if cached")
    args = parser.parse_args()
    download_cmapss(force=args.force)
