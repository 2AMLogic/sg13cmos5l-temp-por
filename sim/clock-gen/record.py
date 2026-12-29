"""Grade a returned KLT campaign and write an exclusive-create JSON record."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from campaign import Point, SIM
from grade import grade, read_raw


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unscored(reason):
    return {"status": "not scored", "reason": reason}


def grade_run(point, raw, stdout, stderr, *, exit_code, timed_out, expected_sha256):
    if timed_out:
        return unscored("simulator timeout")
    # ngspice can return zero after an aborted transient; a partial raw file
    # can still be written by the following command in its .control block.
    for stream in (stderr, stdout):
        for line in stream.read_text(errors="replace").splitlines():
            if re.search(r"timestep too small|simulation\(s\) aborted|^\s*(error|fatal)\b", line, re.I):
                return unscored(line.strip()[:300])
    if exit_code != 0:
        return unscored(f"simulator exit {exit_code}")
    data = raw.read_bytes()   # hash and grade the same bytes
    if not expected_sha256:
        return unscored("no completion digest for the waveform")
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        return unscored("waveform digest differs from the simulator output")
    return grade(point, read_raw(data))


def completion_digest(artifacts, name, unit, deck_hash):
    """The waveform digest KLT wrote when this unit finished this deck, else None.

    ``unit.json`` is the completion record; older KLT reports carry no digest.
    A digest in the report, or of either log, must agree where it is recorded.
    """
    try:
        done = json.loads((artifacts / "unit.json").read_text())
        expected = done["output_sha256"]["clock.raw"]
        if done["result"]["id"] != name or done["key"]["deck_sha256"] != deck_hash:
            return None
        reported = (unit.get("output_sha256") or {}).get("clock.raw")
        if reported and reported != expected:
            return None
        for stream in ("stdout", "stderr"):
            logged = done["result"].get(f"{stream}_sha256")
            if logged and digest(artifacts / f"{stream}.bin") != logged:
                return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return expected


def worker_stamps(report):
    """Unit id -> PDK stamp of the batch job that ran it (None if not reported).

    A split run has one job per shard. An unsplit job ran only the units that
    were not resumed, so a resumed unit gets no stamp from it.
    """
    remote = report["environment"].get("remote") or {}

    def stamp(job):
        return (((job or {}).get("worker_environment") or {}).get("pdk") or {}).get("stamp_text")

    if "shards" in remote:
        stamps = {}
        for shard in remote["shards"]:
            found = stamp(shard.get("remote"))
            for name in shard["unit_ids"]:
                # Conflicting jobs for one unit leave it without provenance.
                stamps[name] = found if stamps.get(name, found) == found else None
        return stamps
    resumed = set((report["environment"].get("resume") or {}).get("resumed_ids") or [])
    return {unit["id"]: stamp(remote) for unit in report["units"]
            if not unit.get("resumed") and unit["id"] not in resumed}


def not_run(unit):
    """Why KLT never ran a deck (for example no fleet capacity), else None."""
    if unit.get("exit_code") is None and not unit.get("timed_out"):
        codes = [d["code"] for d in unit.get("diagnostics") or [] if d.get("severity") == "error"]
        return f"deck did not run: {', '.join(codes) or unit.get('status')}"


def collect(directory):
    report = json.loads((directory / "report.json").read_text())
    env = json.loads((directory / "toolchain.json").read_text())
    units = {unit["id"]: unit for unit in report["units"]}
    pin = json.loads((SIM / "pdk.json").read_text())["source"]["commit"]
    batch = env["backend"] == "batch"
    stamps = worker_stamps(report) if batch else {}
    if not batch and env["submitter_pdk"] != pin:
        raise ValueError("local PDK differs from pinned commit")
    env["klt"] = report["environment"].get("klt_version")
    result = {}
    for name, fields in json.loads((directory / "points.json").read_text()).items():
        unit = units.get(name)
        artifacts = directory / "out" / name
        deck_hash = digest(directory / "decks" / f"{name}.spice")
        row = {"point": fields, "deck_sha256": deck_hash}
        if not unit:
            verdict = unscored("missing unit")
        elif not_run(unit):
            verdict = unscored(not_run(unit))
        elif unit.get("deck_sha256") != deck_hash:
            verdict = unscored("executed deck does not match request")
        elif batch and stamps.get(name) != f"store:{pin}":
            verdict = unscored(f"no worker PDK stamp matching the pin: {stamps.get(name)}")
        else:
            if batch:
                row["worker_pdk"] = stamps[name]
            row.update(engine=unit.get("engine_version") or report["environment"].get("engine_version"),
                       duration_s=unit["duration_s"])
            try:
                raw = artifacts / "clock.raw"
                verdict = grade_run(Point(**fields), raw, artifacts / "stdout.bin",
                                    artifacts / "stderr.bin", exit_code=unit["exit_code"],
                                    timed_out=unit["timed_out"],
                                    expected_sha256=completion_digest(artifacts, name, unit,
                                                                      deck_hash))
                if raw.is_file():
                    row["raw_sha256"] = digest(raw)
                if unit["status"] != "pass" and verdict["status"] != "not scored":
                    verdict = unscored(f"KLT unit status {unit['status']}")
            except (OSError, ValueError, KeyError) as e:
                verdict = unscored(str(e))
        result[name] = {**row, **verdict}
    return {"environment": env, "report_sha256": digest(directory / "report.json"), "points": result}


def exit_status(rows):
    """0 when all normal decks pass and swapped decks demonstrate a reversed rotation."""
    if any(row["status"] == "not scored" for row in rows):
        return 2
    for row in rows:
        if row["point"]["swap"]:
            if row["status"] != "fail" or not row.get("reason", "").startswith("wrong phase order"):
                return 1
        elif row["status"] != "pass":
            return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    record = collect(args.campaign)
    with args.record.open("x") as stream:
        json.dump(record, stream, indent=2, allow_nan=False)
        stream.write("\n")
    sys.exit(exit_status(record["points"].values()))
