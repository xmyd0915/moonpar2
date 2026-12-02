"""Recover an absent file using independently named partial copies and PAR2 metadata."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
NAME = "照片/旅行/archive.bin"
WIDTH = 1024
MIB = 1024 * 1024
ORIGINAL = hashlib.shake_256(b"MoonPar2 fragments").digest(16 * WIDTH + 71)
NOTE = b"keep the other member intact"


def run(command, cwd, expected=0):
    p = subprocess.run(command, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace")
    assert p.returncode == expected, (command, p.returncode, p.stdout, p.stderr)
    return p.stdout.splitlines()


def assess(cli, folder, options, missing, recovery, fragments=None):
    state = "repairable" if missing <= recovery else "insufficient"
    lines = run([*cli, "plan", *options, "set.par2"], folder, int(state == "insufficient"))
    for line in (f"plan {state}", f"missing slices {missing}", f"recovery blocks {recovery}"):
        assert line in lines, (line, lines)
    if fragments is not None:
        assert f"slices from fragments {fragments}" in lines, lines
    return lines


def check(folder):
    for name, original in ((NAME, ORIGINAL), ("note", NOTE)):
        assert hashlib.sha256((folder / name).read_bytes()).digest() == hashlib.sha256(original).digest(), name


def exercise(root, cli, par2, writer):
    clean = root / "clean"
    (clean / NAME).parent.mkdir(parents=True)
    (clean / NAME).write_bytes(ORIGINAL)
    (clean / "note").write_bytes(NOTE)
    if writer == "MoonPar2":
        run([*cli, "create", "--slice-size", "1024", "--recovery-blocks", "1",
             "--volume-blocks", "1", "set.par2", NAME, "note"], clean)
    else:
        run([par2, "c", "-q", "-t1", "-s1024", "-c1", "-n1", "set.par2", NAME, "note"], clean)
    results = []
    for gap in (0, 1):
        work = root / f"gap-{gap}"
        shutil.copytree(clean, work)
        (work / NAME).unlink()
        parts = work / "找回的文件"
        parts.mkdir()
        first = b"prefix!" + ORIGINAL[:8 * WIDTH]
        second = b"moved:" + ORIGINAL[(8 + gap) * WIDTH:]
        (parts / "first.tmp").write_bytes(first)
        (parts / "second.tmp").write_bytes(second)
        metadata = work
        base = []
        search = ["--search", parts.name]
        if gap:
            metadata = root / "metadata"
            metadata.mkdir()
            for volume in work.glob("*.par2"):
                volume.rename(metadata / volume.name)
            base = ["--base-dir", work]
            search = ["--search", Path(parts.name) / "first.tmp", "--search", parts / "second.tmp"]
        options = [*base, "--resync", *search]
        assess(cli, metadata, [*base, *search], 17, 1)
        assess(cli, metadata, [*base, "--resync"], 17, 1)
        assess(cli, metadata, [*options, "--no-discovery"], gap, 0, 17 - gap)
        output = work / "out"
        if gap:
            run([*cli, "repair", *options, "--no-discovery", output, "set.par2"], metadata, 2)
            assert not output.exists()
        selected = options if gap else [*options, "--no-discovery"]
        assess(cli, metadata, selected, gap, gap, 17 - gap)
        run([*cli, "repair", *selected, output, "set.par2"], metadata)
        check(output)
        assert not (work / NAME).exists()
        assert (parts / "first.tmp").read_bytes() == first and (parts / "second.tmp").read_bytes() == second

        # The reference reader receives only the same available bytes.
        oracle = root / f"reference-{gap}"
        (oracle / NAME).parent.mkdir(parents=True)
        (oracle / "note").write_bytes(NOTE)
        shutil.copyfile(clean / "set.par2", oracle / "set.par2")
        if gap:
            for volume in clean.glob("set.vol*.par2"):
                shutil.copyfile(volume, oracle / volume.name)
        (oracle / "first.tmp").write_bytes(first)
        (oracle / "second.tmp").write_bytes(second)
        run([par2, "r", "-q", "-t1", "set.par2", "first.tmp", "second.tmp"], oracle)
        check(oracle)
        results.append({"writer": writer, "initial_missing": 17, "remaining_missing": gap,
                        "recovery_blocks": gap, "restored_by": ["MoonPar2", "par2cmdline"]})
    return results


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(MIB), b""):
            h.update(block)
    return h.hexdigest()


def large_archive(work, cli, par2, mib):
    parts = work / "parts"
    parts.mkdir(parents=True)
    source = work / "archive.bin"
    even = parts / "even.tmp"
    odd = parts / "odd.tmp"
    tail = hashlib.shake_256(b"fragment tail").digest(61)
    with source.open("wb") as clean, even.open("wb") as left, odd.open("wb") as right:
        left.write(b"start:" + tail + b"!")
        right.write(b"fragment two:")
        for index in range(mib):
            block = hashlib.shake_256(f"fragment slice {index}".encode()).digest(MIB)
            clean.write(block)
            if index != mib // 2:
                (right if index % 2 else left).write(block)
        clean.write(tail)
    expected = digest(source)
    donor_hashes = [digest(even), digest(odd)]
    run([par2, "c", "-q", "-t1", "-s1048576", "-c1", "-n1", "set.par2", source.name], work)
    source.unlink()
    probe = work / "rss.cjs"
    probe.write_text("process.on('exit', () => console.log('RSS ' + process.resourceUsage().maxRSS));",
                     encoding="utf-8")
    bounded = ["node", "--max-old-space-size=256", "--require", probe, cli[1]]
    assess(bounded, work, ["--search", parts.name], mib + 1, 1)
    options = ["--resync", "--search", parts.name]
    start = perf_counter()
    plan = assess(bounded, work, options, 1, 1, mib)
    middle = perf_counter()
    repair = run([*bounded, "repair", *options, "out", "set.par2"], work)
    end = perf_counter()
    restored = work / "out" / source.name
    assert digest(restored) == expected and not source.exists()
    assert [digest(even), digest(odd)] == donor_hashes
    peaks = {}
    for command, lines in (("plan", plan), ("repair", repair)):
        peak, = [int(line.split()[1]) for line in lines if line.startswith("RSS ")]
        peaks[command] = round(peak / 1024, 1)
    return {"bytes": restored.stat().st_size, "slices_from_fragments": mib, "remaining_missing": 1,
            "donors": 2, "sha256": expected, "node_heap_limit_mib": 256, "peak_rss_mib": peaks,
            "seconds": {"plan": round(middle - start, 3), "repair": round(end - middle, 3)}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "_build/js/debug/build/cmd/main/main.js")
    parser.add_argument("--par2", required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--large-mib", type=int, default=16)
    parser.add_argument("--temp-root", type=Path)
    args = parser.parse_args()
    if not 4 <= args.large_mib <= 8192:
        parser.error("--large-mib must be in the range 4 through 8192")
    with tempfile.TemporaryDirectory(prefix="moonpar2-fragments-", dir=args.temp_root) as tmp:
        cli = ["node", str(args.cli.resolve())]
        root = Path(tmp).resolve()
        rows = [row for writer in ("MoonPar2", "par2cmdline")
                for row in exercise(root / writer, cli, args.par2, writer)]
        large = large_archive(root / "large", cli, args.par2, args.large_mib)
    report = {"cases": rows, "archive_sha256": hashlib.sha256(ORIGINAL).hexdigest(),
              "large_archive": large}
    print(json.dumps(report, indent=2))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
