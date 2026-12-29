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


def grade_run(point, raw, stdout, stderr, *, exit_code, timed_out):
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
    return grade(point, read_raw(raw.read_bytes()))


def collect(directory):
    report = json.loads((directory / "report.json").read_text())
    env = json.loads((directory / "toolchain.json").read_text())
    pin = json.loads((SIM / "pdk.json").read_text())["source"]["commit"]
    if env["backend"] == "batch":
        remote = report["environment"]["remote"]
        env["worker_pdk"] = remote["worker_environment"]["pdk"]["stamp_text"]
        if env["worker_pdk"] != f"store:{pin}":
            raise ValueError("worker PDK stamp differs from pinned commit")
    elif env["submitter_pdk"] != pin:
        raise ValueError("local PDK differs from pinned commit")
    env["klt"] = report["environment"].get("klt_version")
    units = {unit["id"]: unit for unit in report["units"]}
    result = {}
    for name, fields in json.loads((directory / "points.json").read_text()).items():
        unit = units.get(name)
        artifacts = directory / "out" / name
        deck_hash = digest(directory / "decks" / f"{name}.spice")
        row = {"point": fields, "deck_sha256": deck_hash}
        if not unit:
            verdict = unscored("missing unit")
        elif unit.get("deck_sha256") != deck_hash:
            verdict = unscored("executed deck does not match request")
        else:
            row.update(engine=unit.get("engine_version") or report["environment"].get("engine_version"),
                       duration_s=unit["duration_s"])
            try:
                raw = artifacts / "clock.raw"
                verdict = grade_run(Point(**fields), raw, artifacts / "stdout.bin",
                                    artifacts / "stderr.bin", exit_code=unit["exit_code"],
                                    timed_out=unit["timed_out"])
                if raw.is_file():
                    row["raw_sha256"] = digest(raw)
                    expected = (unit.get("output_sha256") or {}).get("clock.raw")
                    if expected and expected != row["raw_sha256"]:
                        verdict = unscored("waveform digest differs from the simulator output")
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
