"""Download the public-domain source documents (opt-in; about 13 MB).

* NIST SP 800-53 Rev. 5 control catalog in OSCAL JSON, from NIST's official repository.
* FAR (48 CFR chapter 1) parts 3, 4, 24 and 39 as HTML, from acquisition.gov.

Both are works of the US government and in the public domain. The files land in
``data/public/`` (git-ignored). ``make sample`` cuts the committed excerpt in ``data/sample/`` from
them; CI and the default demo use only that excerpt, so nothing here is needed to run the project.

Usage: ``uv run python data/fetch_public.py [--out data/public]``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

SOURCES = {
    "nist-sp800-53r5-catalog.json": (
        "https://raw.githubusercontent.com/usnistgov/oscal-content/main/"
        "nist.gov/SP800-53/rev5/json/NIST_SP-800-53_rev5_catalog.json"
    ),
    "far-part-3.html": "https://www.acquisition.gov/far/part-3",
    "far-part-4.html": "https://www.acquisition.gov/far/part-4",
    "far-part-24.html": "https://www.acquisition.gov/far/part-24",
    "far-part-39.html": "https://www.acquisition.gov/far/part-39",
}
USER_AGENT = "secure-rag-platform/0.1 (public-domain corpus fetch)"
MAX_BYTES = 25_000_000  # refuse anything far larger than the files we expect


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310 - fixed https URLs above
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
        data: bytes = resp.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise RuntimeError(f"{url} is larger than {MAX_BYTES} bytes; refusing")
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "public")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for name, url in SOURCES.items():
        data = fetch(url)
        (args.out / name).write_bytes(data)
        manifest[name] = {"url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        print(f"{name}: {len(data):,} bytes")
    manifest_doc = {"fetchedAt": datetime.now(UTC).isoformat(timespec="seconds"), "files": manifest}
    (args.out / "manifest.json").write_text(json.dumps(manifest_doc, indent=2) + "\n")


if __name__ == "__main__":
    main()
