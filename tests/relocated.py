"""Check complete-file discovery with moved sources and independently written PAR2 sets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CLI = ROOT / "_build/js/debug/build/cmd/main/main.js"
PHOTO = "照片/旅行/月.bin"
NOTE = "文档/note.txt"
DATA = {PHOTO: hashlib.shake_256(b"relocated-photo").digest(65536), NOTE: b"original note"}
MIB = 1024 * 1024


def run(command, cwd, expected=0, env=None):
    p = subprocess.run(command, cwd=cwd, env=env, capture_output=True,
                       encoding="utf-8", errors="replace")
    assert p.returncode == expected, (command, p.returncode, p.stdout, p.stderr)
    return p.stdout.splitlines()


def plan(cli, cwd, options, state, missing, parity):
    lines = run([*cli, "plan", *options, "set.par2"], cwd, int(state == "insufficient"))
    for line in (f"plan {state}", f"missing slices {missing}", f"recovery blocks {parity}"):
        assert line in lines, (line, lines)
    return lines


def write_files(folder, contents):
    for name, data in contents.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(MIB), b""):
            digest.update(block)
    return digest.hexdigest()


def check_files(folder, contents):
    for name, expected in contents.items():
        assert sha256_file(folder / name) == hashlib.sha256(expected).hexdigest(), name


def mixed_damage(work, cli, par2, writer):
    data = work / "data"
    write_files(data, DATA)
    if writer == "MoonPar2":
        run([*cli, "create", "--slice-size", "1024", "--recovery-blocks", "1",
             "--volume-blocks", "1", "set.par2", *DATA], data)
    else:
        run([par2, "c", "-q", "-t1", "-s1024", "-c1", "-n1", "set.par2", *DATA], data)
    volumes = work / "volumes"
    volumes.mkdir()
    for path in data.glob("*.par2"):
        path.rename(volumes / path.name)
    donor = work / "移动" / "相册" / "renamed.bin"
    donor.parent.mkdir(parents=True)
    (data / PHOTO).rename(donor)
    (data / NOTE).write_bytes(b"broken note")
    decoy = work / "decoy.bin"
    decoy.write_bytes(DATA[PHOTO][:-1] + bytes([DATA[PHOTO][-1] ^ 1]))
    base = ["--base-dir", data]
    search = [*base, "--search", decoy, "--search", "../移动"]
    plan(cli, volumes, base, "insufficient", 65, 1)
    false_match = plan(cli, volumes, [*base, "--search", decoy], "insufficient", 65, 1)
    assert not any(line.startswith("matched ") for line in false_match)
    found = plan(cli, volumes, search, "repairable", 1, 1)
    assert f"matched {PHOTO} <- {donor}" in found
    plan(cli, volumes, [*search, "--no-discovery"], "insufficient", 1, 0)
    output = work / "restored"
    run([*cli, "repair", *search, "--no-discovery", output, "set.par2"], volumes, 2)
    assert not output.exists()
    run([*cli, "repair", *search, output, "set.par2"], volumes)
    check_files(output, DATA)
    run([*cli, "verify", "--base-dir", output, "set.par2"], volumes)
    run([*cli, "verify", *base, "set.par2"], volumes, 1)
    assert not (data / PHOTO).exists() and (data / NOTE).read_bytes() == b"broken note"
    assert donor.read_bytes() == DATA[PHOTO]
    # par2cmdline accepts extra source arguments under its own base directory.
    reference_data = work / "reference"
    write_files(reference_data, {NOTE: b"broken note"})
    (reference_data / PHOTO).parent.mkdir(parents=True)
    copyfile(donor, reference_data / "moved.bin")
    run([par2, "r", "-q", "-t1", f"-B{reference_data}", volumes / "set.par2", "moved.bin"], reference_data)
    check_files(reference_data, DATA)
    return {"writer": writer, "missing_before": 65, "missing_after": 1, "recovery_blocks": 1,
            "restored_by": ["MoonPar2", "par2cmdline"], "photo_sha256": hashlib.sha256(DATA[PHOTO]).hexdigest()}


def swapped(work, cli):
    originals = {"docs/first": b"left contents", "docs/second": b"right content"}
    write_files(work, originals)
    run([*cli, "create", "--slice-size", "4", "--volume-blocks", "1", "set.par2", "docs"], work)
    first, second = originals
    switched = {first: originals[second], second: originals[first]}
    write_files(work, switched)
    options = ["--no-discovery", "--search", "docs"]
    lines = plan(cli, work, options, "repairable", 0, 0)
    assert f"matched {first} <- {work / second}" in lines
    assert f"matched {second} <- {work / first}" in lines
    run([*cli, "repair", *options, "out", "set.par2"], work)
    check_files(work / "out", originals)
    check_files(work, switched)


def changed_after_matching(work, cli):
    contents = {"note": b"complete original"}
    write_files(work, contents)
    run([*cli, "create", "--slice-size", "4", "--volume-blocks", "1", "set.par2", "note"], work)
    candidate = work / "copy"
    (work / "note").rename(candidate)
    # This file fits in one search read. Change it on the next open as repair starts.
    hook = work / "edit-on-reopen.cjs"
    hook.write_text("""
const fs = require('node:fs');
const path = require('node:path');
const open = fs.openSync;
let reads = 0;
fs.openSync = function(file, flags, ...args) {
  if (typeof file === 'string' && path.resolve(file) === process.env.MOONPAR2_TEST_COPY && ++reads === 2) {
    const fd = open(file, 'r+');
    try { fs.writeSync(fd, Buffer.from('!'), 0, 1, 0); }
    finally { fs.closeSync(fd); }
  }
  return open.call(this, file, flags, ...args);
};
""", encoding="utf-8")
    env = {**os.environ, "MOONPAR2_TEST_COPY": str(candidate)}
    options = ["--no-discovery", "--search", candidate, "out", "set.par2"]
    lines = run(["node", "--require", hook, cli[1], "repair", *options], work, 2, env)
    assert f"matched note <- {candidate}" in lines
    assert candidate.read_bytes() == b"!omplete original"
    assert not (work / "out").exists() and not list(work.glob(".moonpar2-stage-*"))
    candidate.write_bytes(contents["note"])
    run([*cli, "repair", *options], work)
    check_files(work / "out", contents)


def large_renamed(work, cli, par2, mib):
    work.mkdir()
    source = work / "archive.bin"
    block = hashlib.shake_256(b"MoonPar2 complete-file search").digest(MIB)
    with source.open("wb") as file:
        for _ in range(mib):
            file.write(block)
        file.write(b"!")
    expected = sha256_file(source)
    run([par2, "c", "-q", "-t1", "-s1048576", "-c1", "-n1", "set.par2", source.name], work)
    donor = work / "relocated.bin"
    source.rename(donor)
    probe = work / "rss.cjs"
    probe.write_text("process.on('exit', () => console.log('RSS ' + process.resourceUsage().maxRSS));",
                     encoding="utf-8")
    bounded = ["node", "--max-old-space-size=256", "--require", probe, cli[1]]
    options = ["--no-discovery", "--search", donor.name]
    assessment = plan(bounded, work, options, "repairable", 0, 0)
    restored = run([*bounded, "repair", *options, "out", "set.par2"], work)
    assert sha256_file(work / "out" / source.name) == sha256_file(donor) == expected
    assert not source.exists()
    peaks = {}
    for command, lines in (("plan", assessment), ("repair", restored)):
        peak, = [int(line.split()[1]) for line in lines if line.startswith("RSS ")]
        peaks[command] = round(peak / 1024, 1)
    return {"bytes": donor.stat().st_size, "sha256": expected, "recovery_blocks_read": 0,
            "node_heap_limit_mib": 256, "peak_rss_mib": peaks}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=DEFAULT_CLI)
    parser.add_argument("--par2", required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--large-mib", type=int, default=64, help="test a renamed file of N MiB plus one byte")
    parser.add_argument("--temp-root", type=Path)
    args = parser.parse_args()
    if not 1 <= args.large_mib <= 8192:
        parser.error("--large-mib must be in the range 1 through 8192")
    cli = ["node", str(args.cli.resolve())]
    with tempfile.TemporaryDirectory(prefix="moonpar2-relocated-", dir=args.temp_root) as tmp:
        root = Path(tmp).resolve()
        mixed = [mixed_damage(root / writer, cli, args.par2, writer) for writer in ("MoonPar2", "par2cmdline")]
        swapped(root / "swapped", cli)
        changed_after_matching(root / "modified", cli)
        large = large_renamed(root / "large", cli, args.par2, args.large_mib)
    report = {"mixed_damage": mixed, "swapped_names_without_parity": "passed",
              "candidate_changed_after_match_then_retried": "passed", "large_renamed": large}
    print(json.dumps(report, indent=2))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
