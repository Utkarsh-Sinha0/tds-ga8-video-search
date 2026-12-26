#!/usr/bin/env python3
"""Download English transcripts for TDS video IDs using yt-dlp.

Usage:
  python fetch_transcripts.py --ids-file ids.txt --out transcripts [--limit N] [--workers 4]
"""

import argparse, json, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def parse_json3(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    lines = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs:
            continue
        text = "".join(s.get("utf8", "") for s in segs)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        t = ev.get("tStartMs", 0) / 1000.0
        if lines and abs(t - lines[-1][0]) < 0.01:
            lines[-1][1] += " " + text
        else:
            lines.append([round(t, 2), text])
    return lines


def fetch_one(vid: str, out_dir: Path, tmp_root: Path):
    out_file = out_dir / f"{vid}.json"
    if out_file.exists() and out_file.stat().st_size > 100:
        return vid, "skip", out_file.stat().st_size
    tmp = tmp_root / vid
    tmp.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--skip-download",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        "en.*,en",
        "--sub-format",
        "json3",
        "--no-warnings",
        "--no-progress",
        "--retries",
        "3",
        "--socket-timeout",
        "20",
        "--js-runtimes",
        "node",
        "-o",
        str(tmp / "%(id)s.%(ext)s"),
        f"https://www.youtube.com/watch?v={vid}",
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        files = sorted(tmp.glob("*.json3"))
        if not files:
            err = (r.stderr or r.stdout or "").strip().splitlines()
            return vid, "fail:" + (err[-1][:160] if err else "no subs"), 0

        # Prefer manual en, then en-orig, then any
        def rank(p):
            n = p.name.lower()
            if n.endswith(".en.json3") and "orig" not in n:
                return 0
            if "orig" in n:
                return 1
            return 2

        files.sort(key=rank)
        lines = []
        for f in files:
            try:
                lines = parse_json3(f)
                if lines:
                    break
            except Exception:
                continue
        if not lines:
            return vid, "fail:empty", 0
        out_file.write_text(
            json.dumps(
                {"id": vid, "lines": lines}, ensure_ascii=False, separators=(",", ":")
            ),
            encoding="utf-8",
        )
        return vid, "ok", out_file.stat().st_size
    except Exception as e:
        return vid, f"err:{type(e).__name__}:{str(e)[:120]}", 0
    finally:
        try:
            for f in tmp.glob("*"):
                f.unlink()
            tmp.rmdir()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids-file", default="ids.txt")
    ap.add_argument("--out", default="transcripts")
    ap.add_argument("--tmp", default="tmp_subs")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--sleep", type=float, default=0.0)
    args = ap.parse_args()

    ids = [l.strip() for l in Path(args.ids_file).read_text().split() if l.strip()]
    if args.limit:
        ids = ids[: args.limit]
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_root = Path(args.tmp)
    tmp_root.mkdir(parents=True, exist_ok=True)
    ok = fail = skip = 0
    failures = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_one, v, out_dir, tmp_root): v for v in ids}
        for i, fut in enumerate(as_completed(futs), 1):
            vid, status, size = fut.result()
            if status == "ok":
                ok += 1
            elif status == "skip":
                skip += 1
            else:
                fail += 1
                failures.append((vid, status))
            if status.startswith(("fail", "err")):
                print(f"[{i}/{len(ids)}] {vid} {status}", flush=True)
            elif i % 20 == 0:
                print(f"[{i}/{len(ids)}] ok={ok} skip={skip} fail={fail}", flush=True)
            if args.sleep:
                time.sleep(args.sleep)
    print(f"DONE ok={ok} skip={skip} fail={fail}")
    for vid, st in failures[:30]:
        print("FAILED", vid, st)
    Path("fetch_summary.json").write_text(
        json.dumps(
            {"ok": ok, "skip": skip, "fail": fail, "failures": failures}, indent=1
        )
    )


if __name__ == "__main__":
    main()
