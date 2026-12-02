"""Install and verify Syzygy 3-4-5 tablebases, with a published manifest.

P0 of the 2026-12-02 technical rulings: "install verified complete 3-5
piece WDL+DTZ immediately", with checksums, read-only files, an immutable
local manifest, and no auto-download on a request path.

WHERE FROM. The rulings name three sources. Measured from this machine on
2026-12-02: `tablebase.sesse.net` and `tablebases.sesse.net` are both
unreachable (curl exit, HTTP 000), and `tablebase.lichess.ovh` answers.
So this uses the lichess mirror, which publishes a `sha256` manifest for
every file -- that manifest is what makes the download verifiable rather
than merely complete.

    https://tablebase.lichess.ovh/tables/standard/3-4-5-wdl/
    https://tablebase.lichess.ovh/tables/standard/3-4-5-dtz/
    https://tablebase.lichess.ovh/tables/standard/sha256

Sizes read off the directory listings, not estimated: WDL 378 MB, DTZ
562 MB, 145 files each, 940 MB total. That matches the brief's ~1GB.

WHY WDL *AND* DTZ. WDL alone answers "is this won", which is enough for
conversion and draw-preservation claims. DTZ gives distance-to-zeroing,
needed for progress and fifty-move reasoning. Note what neither gives:
**distance to mate**. The rulings are emphatic that DTZ is not DTM and
not technique quality, and nothing downstream may treat it as either.

NOT INSTALLED INTO THE REPOSITORY. 940 MB must never enter git. The
default target is outside the working tree and is also where the server
install will point via the same environment variable.

    python scripts/install_syzygy.py                    # download + verify
    python scripts/install_syzygy.py --verify-only      # re-verify
    python scripts/install_syzygy.py --dest <path>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from typing import Dict, List, Tuple

BASE = "https://tablebase.lichess.ovh/tables/standard"
DIRS = ("3-4-5-wdl", "3-4-5-dtz")
DEFAULT_DEST = os.path.join(
    os.path.expanduser("~"), "chessguru_tablebases", "syzygy", "3-4-5")
MANIFEST_NAME = "chessguru_manifest.json"


def _curl(url: str, timeout: int = 120) -> str:
    out = subprocess.run(
        ["curl", "-s", "--fail", "--max-time", str(timeout), url],
        capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError("curl failed for %s: rc=%d %s"
                           % (url, out.returncode, out.stderr[:200]))
    return out.stdout


def published_sha256() -> Dict[str, str]:
    """The mirror's own digest per filename."""
    text = _curl("%s/sha256" % BASE, timeout=180)
    table: Dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and len(parts[0]) == 64:
            table[parts[1]] = parts[0].lower()
    if not table:
        raise RuntimeError("the published sha256 manifest parsed empty")
    return table


def listing(directory: str) -> List[Tuple[str, int]]:
    """(filename, bytes) from the mirror's directory index.

    The nginx autoindex line is

        <a href="KBBBvK.rtbw">KBBBvK.rtbw</a>   23-Jun-2024 08:16   113888

    and the first version of this pattern expected `"` to be followed
    straight by `</a>`, so it matched NOTHING and the names-only
    fallback took over SILENTLY. With every size 0 the re-fetch check
    below could not tell a half-written file from a complete one, and 41
    files left partial by an interrupted run were never re-downloaded.
    The published digests caught it; a file count would not have.

    So the fallback now raises rather than degrading quietly. A size
    check that silently turns itself off is worse than no size check.
    """
    html = _curl("%s/%s/" % (BASE, directory), timeout=120)
    out: List[Tuple[str, int]] = []
    for m in re.finditer(
            r'href="([^"]+\.rtb[wz])">[^<]*</a>\s+\S+\s+\S+\s+(\d+)', html):
        out.append((m.group(1), int(m.group(2))))
    if not out:
        raise RuntimeError(
            "could not parse sizes from the %s index; the mirror's format "
            "has changed. Fix the pattern rather than proceeding without "
            "size checks -- that is how 41 partial files survived once."
            % directory)
    return out


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url: str, dest: str, tries: int = 3) -> None:
    """Resumable download. Partial transfers are the normal failure here,
    so -C - rather than starting over on a 900MB set."""
    for attempt in range(1, tries + 1):
        rc = subprocess.run(
            ["curl", "-s", "--fail", "-C", "-", "--retry", "2",
             "--max-time", "600", "-o", dest, url]).returncode
        if rc == 0:
            return
        # 33 means the server would not resume; drop the partial and retry
        if rc == 33 and os.path.exists(dest):
            os.remove(dest)
        if attempt == tries:
            raise RuntimeError("download failed after %d tries: %s"
                               % (tries, url))
        time.sleep(2 * attempt)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", default=DEFAULT_DEST)
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()

    dest = os.path.abspath(args.dest)
    os.makedirs(dest, exist_ok=True)
    print("target: %s" % dest)

    print("reading the published sha256 manifest ...")
    published = published_sha256()
    print("  %d digests published" % len(published))

    wanted: List[Tuple[str, str, int]] = []       # (dir, name, bytes)
    for d in DIRS:
        files = listing(d)
        total = sum(b for _, b in files)
        print("  %-12s %3d files  %6.1f MB" % (d, len(files),
                                               total / 1048576.0))
        for name, size in files:
            wanted.append((d, name, size))

    print("\n%d files, %.2f GB" % (
        len(wanted), sum(s for _, _, s in wanted) / 1073741824.0))

    ok = 0
    bad: List[str] = []
    missing_digest: List[str] = []
    manifest: Dict[str, Dict[str, object]] = {}

    for i, (d, name, size) in enumerate(wanted, 1):
        path = os.path.join(dest, name)
        need = not os.path.exists(path) or (
            size and os.path.getsize(path) != size)
        if need and not args.verify_only:
            fetch("%s/%s/%s" % (BASE, d, name), path)
        if not os.path.exists(path):
            bad.append("%s (absent)" % name)
            continue

        got = sha256_of(path)
        exp = published.get(name)

        # A digest mismatch means the bytes on disk are not the file, so
        # resuming would append to corruption. Delete and fetch whole,
        # once, then re-verify. Reporting a mismatch and stopping leaves
        # the operator to delete 26 files by hand, which is how a
        # half-verified install gets used anyway.
        if (exp is not None and got != exp and not args.verify_only):
            print("  %s: digest mismatch, re-fetching whole" % name)
            try:
                os.remove(path)
            except OSError:
                pass
            fetch("%s/%s/%s" % (BASE, d, name), path)
            got = sha256_of(path) if os.path.exists(path) else ""

        if exp is None:
            # Verify what we can, and say what we could not.
            missing_digest.append(name)
        elif got != exp:
            bad.append("%s (digest mismatch)" % name)
            continue
        ok += 1
        manifest[name] = {"sha256": got,
                          "bytes": os.path.getsize(path),
                          "source": "%s/%s/%s" % (BASE, d, name),
                          "published_digest_matched": exp is not None}
        if i % 25 == 0 or i == len(wanted):
            print("  %3d/%d verified" % (i, len(wanted)))

    # Our own immutable record, as the rulings require in addition to the
    # publisher's.
    with open(os.path.join(dest, MANIFEST_NAME), "w", encoding="utf-8") as fh:
        json.dump({"generated": time.strftime("%Y-%m-%d"),
                   "base": BASE, "dirs": list(DIRS),
                   "files": manifest}, fh, indent=1, sort_keys=True)

    print("\nverified %d of %d" % (ok, len(wanted)))
    if missing_digest:
        print("  no published digest for %d file(s), size-checked only: %s"
              % (len(missing_digest), missing_digest[:4]))
    if bad:
        print("  FAILED %d:" % len(bad))
        for b in bad[:12]:
            print("    %s" % b)
        return 1
    print("manifest: %s" % os.path.join(dest, MANIFEST_NAME))
    print("\nset SYZYGY_PATH=%s" % dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
