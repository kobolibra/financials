"""Private, local scan triage. Recognized lines are never ledger amounts."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def read_cover(page, folder):
    import pymupdf

    swift = shutil.which("swift")
    if sys.platform != "darwin" or not swift:
        return {"status": "NO_LOCAL_VISION"}
    command = [swift, str(Path(__file__).with_name("vision_lines.swift"))]
    # A single bounded native render is for triage, never corroboration.
    scale = min(1.0, 1600 / max(page.rect.width, page.rect.height))
    png = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png")
    image = folder / "cover.png"
    image.write_bytes(png)
    output = subprocess.run(
        command + [str(image)], check=True, text=True, capture_output=True, timeout=45
    )
    lines = json.loads(output.stdout)
    return dict(
        status="COVER_ONLY" if lines else "NO_MATCH",
        image_sha256=hashlib.sha256(png).hexdigest(),
        coordinate_system="normalized bottom-left",
        observations=lines,
    )


def check_scan(pdf, root):
    from fin_intake import pymupdf

    with pymupdf().open(pdf) as doc:
        if not len(doc) or doc.needs_pass or any(p.get_text().strip() for p in doc):
            return
        if not doc[0].get_images():
            return
        with TemporaryDirectory() as temp:
            try:
                evidence = read_cover(doc[0], Path(temp))
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                evidence = {
                    "status": "LOCAL_VISION_UNAVAILABLE",
                    "reason": type(exc).__name__,
                }
        with Path(pdf).open("rb") as src:
            digest = hashlib.file_digest(src, "sha256").hexdigest()
        root.mkdir(parents=True, exist_ok=True)
        (root / "scan-evidence.json").write_text(
            json.dumps(
                dict(page=1, sha256=digest, amounts_verified=False, **evidence),
                ensure_ascii=False,
                indent=2,
            )
        )
        raise ValueError("IMAGE_ONLY_SOURCE_CELLS_UNVERIFIED")
