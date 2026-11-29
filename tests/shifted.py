"""Restore surviving slices after a byte insertion or deletion and compare both PAR2 tools."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
WIDTH = 1024
MIB = 1024 * 1024
NAME = "资料/archive.bin"
ORIGINAL = hashlib.shake_256(b"MoonPar2 shifted slices").digest(64 * WIDTH + 37)


def run(command, folder, expected=0):
    proc = subprocess.run(command, cwd=folder, capture_output=True, encoding="utf-8", errors="replace")
    assert proc.returncode == expected, (command, proc.returncode, proc.stdout, proc.stderr)
    return proc.stdout.splitlines()


def assess(cli, folder, options, state, missing, recovery):
    lines = run([*cli, "plan", *options, "set.par2"], folder, int(state == "insufficient"))
    for line in (f"plan {state}", f"missing slices {missing}", f"recovery blocks {recovery}"):
        assert line in lines, (line, lines)
    return lines


def check(folder):
    for name, expected in ((NAME, ORIGINAL), ("note", b"unchanged")):
        assert file_hash(folder / name) == hashlib.sha256(expected).hexdigest(), name


def exercise(root, cli, reference, writer):
    clean = root / "clean"
    (clean / NAME).parent.mkdir(parents=True)
    (clean / NAME).write_bytes(ORIGINAL)
    (clean / "note").write_bytes(b"unchanged")
    if writer == "MoonPar2":
        run([*cli, "create", "--slice-size", str(WIDTH), "--recovery-blocks", "1",
             "--volume-blocks", "1", "set.par2", NAME, "note"], clean)
    else:
        run([reference, "c", "-q", "-t1", "-s1024", "-c1", "-n1", "set.par2", NAME, "note"], clean)
    boundary = 2 * WIDTH
    cases = [
        ("inserted", ORIGINAL[:boundary] + b"extra" + ORIGINAL[boundary:], 63, 0),
        ("deleted", ORIGINAL[:boundary + 17] + ORIGINAL[boundary + 20:], 63, 1),
        ("same-length", ORIGINAL[:boundary] + b"extra" + ORIGINAL[boundary:40 * WIDTH + 17]
         + ORIGINAL[40 * WIDTH + 22:], 39, 1),
    ]
    results = []
    for name, changed, fixed, missing in cases:
        folder = root / name
        shutil.copytree(clean, folder)
        (folder / NAME).write_bytes(changed)
        run([*cli, "verify", "set.par2"], folder, 1)
        assess(cli, folder, [], "insufficient", fixed, 1)
        only_index = ["--resync", "--no-discovery"]
        assess(cli, folder, only_index, "insufficient" if missing else "repairable", missing, 0)
        if missing:
            run([*cli, "repair", *only_index, "out", "set.par2"], folder, 2)
            assert not (folder / "out").exists()
        options = ["--resync"] if missing else only_index
        assess(cli, folder, options, "repairable", missing, missing)
        run([*cli, "repair", *options, "out", "set.par2"], folder)
        check(folder / "out")
        assert (folder / NAME).read_bytes() == changed
        # The reference reader sees only the damaged files and allowed PAR2 inputs.
        oracle = root / (name + "-reference")
        (oracle / NAME).parent.mkdir(parents=True)
        (oracle / NAME).write_bytes(changed)
        shutil.copyfile(clean / "note", oracle / "note")
        shutil.copyfile(clean / "set.par2", oracle / "set.par2")
        if missing:
            for volume in clean.glob("set.vol*.par2"):
                shutil.copyfile(volume, oracle / volume.name)
        run([reference, "r", "-q", "-t1", "set.par2"], oracle)
        check(oracle)
        results.append({"writer": writer, "edit": name, "fixed_offset_missing": fixed,
                        "after_resync": missing, "recovery_blocks_used": missing,
                        "restored_by": ["MoonPar2", "par2cmdline"]})
        if writer == "MoonPar2" and name == "inserted":
            (folder / "note").rename(folder / "renamed-note")
            assess(cli, folder, only_index, "insufficient", 1, 0)
            combined = [*only_index, "--search", "renamed-note"]
            assess(cli, folder, combined, "repairable", 0, 0)
            run([*cli, "repair", *combined, "combined", "set.par2"], folder)
            check(folder / "combined")
    return results


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(MIB), b""):
            digest.update(block)
    return digest.hexdigest()


def large_balanced(folder, cli, reference, mib):
    folder.mkdir()
    source = folder / "archive.bin"
    partial = folder / "edited"
    # Vary every slice. A repeated MiB would let one match satisfy most of the archive.
    with source.open("wb") as clean, partial.open("wb") as damaged:
        for index in range(mib):
            block = hashlib.shake_256(f"shifted slice {index}".encode()).digest(MIB)
            clean.write(block)
            if index == 1:
                damaged.write(b"123")
            damaged.write(block[:17] + block[20:] if index == mib - 1 else block)
        tail = hashlib.shake_256(b"short tail").digest(37)
        clean.write(tail)
        damaged.write(tail)
    expected = file_hash(source)
    changed = file_hash(partial)
    run([reference, "c", "-q", "-t1", "-s1048576", "-c1", "-n1", "set.par2", source.name], folder)
    partial.replace(source)
    probe = folder / "rss.cjs"
    probe.write_text("process.on('exit', () => console.log('RSS ' + process.resourceUsage().maxRSS));",
                     encoding="utf-8")
    bounded = ["node", "--max-old-space-size=256", "--require", probe, cli[1]]
    assess(bounded, folder, [], "insufficient", mib - 1, 1)
    start = perf_counter()
    plan = assess(bounded, folder, ["--resync"], "repairable", 1, 1)
    middle = perf_counter()
    repair = run([*bounded, "repair", "--resync", "out", "set.par2"], folder)
    end = perf_counter()
    assert file_hash(folder / "out" / source.name) == expected
    assert file_hash(source) == changed
    peaks = {}
    for command, lines in (("plan", plan), ("repair", repair)):
        peak, = [int(line.split()[1]) for line in lines if line.startswith("RSS ")]
        peaks[command] = round(peak / 1024, 1)
    return {"bytes": source.stat().st_size, "fixed_offset_missing": mib - 1, "after_resync": 1,
            "sha256": expected, "node_heap_limit_mib": 256, "peak_rss_mib": peaks,
            "seconds": {"plan": round(middle - start, 3), "repair": round(end - middle, 3)}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "_build/js/debug/build/cmd/main/main.js")
    parser.add_argument("--par2", required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--large-mib", type=int, default=16, help="same-length edited file in MiB plus 37 bytes")
    parser.add_argument("--temp-root", type=Path)
    args = parser.parse_args()
    if not 4 <= args.large_mib <= 8192:
        parser.error("--large-mib must be in the range 4 through 8192")
    cli = ["node", str(args.cli.resolve())]
    with tempfile.TemporaryDirectory(prefix="moonpar2-shifted-", dir=args.temp_root) as folder:
        root = Path(folder).resolve()
        cases = [case for writer in ("MoonPar2", "par2cmdline")
                 for case in exercise(root / writer, cli, args.par2, writer)]
        large = large_balanced(root / "large", cli, args.par2, args.large_mib)
    report = {"cases": cases, "archive_sha256": hashlib.sha256(ORIGINAL).hexdigest(),
              "search_with_resync": "passed", "large_same_length": large}
    print(json.dumps(report, indent=2))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
