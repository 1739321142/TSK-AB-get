#!/usr/bin/env python3
"""Merge a pose/expression animation into an idle animation for Spine 4.x.

The script accepts Spine JSON directly. For .skel input it calls the local
SpineSkeletonDataConverter.exe, then writes JSON and (optionally) .skel output.
It keeps the idle animation as the base, replaces character bone timelines with
pose timelines up to the idle duration, copies face-slot timelines from pose,
and can force eye attachments to remain open.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_CONVERTER_NAME = "SpineSkeletonDataConverter.exe"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path, help="Spine .json or .skel")
    p.add_argument("--pose-animation", default="cut_1")
    p.add_argument("--idle-animation", default="wait_45F")
    p.add_argument("--output-animation", default=None)
    p.add_argument("--output", type=Path, default=None, help="output JSON path")
    p.add_argument("--skel-output", type=Path, default=None)
    p.add_argument("--converter", type=Path, default=None, help="SkeletonDataConverter.exe")
    p.add_argument("--pose-duration", type=float, default=None,
                   help="pose clip length in seconds; default is idle duration")
    p.add_argument("--pose-scope", choices=("body", "all"), default="body",
                   help="body excludes environment/camera bones; all copies every pose bone track")
    p.add_argument("--pose-bone-regex", default=None,
                   help="override body selection with a regex matched against bone names")
    p.add_argument("--face-slot-regex", default=r"(?i)(face|eye|mouth|brow|cheek)")
    p.add_argument("--eye-slot-regex", default=r"(?i)(^|_)(eye|eyes)(_|$)")
    p.add_argument("--open-eye-attachment", default=None,
                   help="attachment name to hold; default prefers names containing open/normal/idle, then first pose eye attachment")
    p.add_argument("--no-eye-lock", action="store_true", help="keep normal eye animation")
    p.add_argument("--no-skel", action="store_true")
    p.add_argument("--atlas", type=Path, default=None,
                   help="atlas to copy beside output skel (defaults to input stem atlas)")
    p.add_argument("--verbose", action="store_true")
    return p.parse_args()


def converter_path(arg: Path | None) -> Path:
    """Find the converter beside this script first, then beside the process cwd."""
    candidates: list[Path] = []
    if arg:
        candidates.append(arg)
    script_dir = Path(__file__).resolve().parent
    candidates.extend([
        script_dir / DEFAULT_CONVERTER_NAME,
        Path.cwd() / DEFAULT_CONVERTER_NAME,
    ])
    for c in candidates:
        if c and c.exists():
            return c.resolve()
    searched = "\n  ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        "SpineSkeletonDataConverter.exe not found. Put it beside spine_merge_pose_idle.py "
        f"or pass --converter. Searched:\n  {searched}"
    )


def run_converter(exe: Path, source: Path, target: Path) -> None:
    result = subprocess.run([str(exe), str(source), str(target)],
                            capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError((result.stdout + "\n" + result.stderr).strip())


def load_json(path: Path, exe: Path | None) -> tuple[dict[str, Any], Path | None]:
    if path.suffix.lower() == ".json":
        return json.loads(path.read_text(encoding="utf-8")), None
    if path.suffix.lower() != ".skel":
        raise ValueError("input must be .json or .skel")
    exe = converter_path(exe)
    fd, temp_name = tempfile.mkstemp(suffix=".json", prefix="spine-merge-")
    os.close(fd)
    temp = Path(temp_name)
    try:
        run_converter(exe, path, temp)
        return json.loads(temp.read_text(encoding="utf-8")), temp
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def max_time(anim: dict[str, Any]) -> float:
    values: list[float] = []
    for group in ("bones", "slots", "deform", "events", "draworder"):
        data = anim.get(group, {})
        if isinstance(data, list):
            values.extend(float(x.get("time", 0)) for x in data if isinstance(x, dict))
        elif isinstance(data, dict):
            def visit(x: Any) -> None:
                if isinstance(x, list):
                    for y in x:
                        if isinstance(y, dict) and "time" in y:
                            values.append(float(y["time"]))
                        visit(y)
                elif isinstance(x, dict):
                    for y in x.values(): visit(y)
            visit(data)
    return max(values, default=0.0)


def copy_clip(frames: list[dict[str, Any]], duration: float) -> list[dict[str, Any]]:
    """Keep keys through duration and add a held end key if the source has keys."""
    out = [copy.deepcopy(f) for f in frames if float(f.get("time", 0)) <= duration + 1e-7]
    if not out:
        return []
    # A key at the exact loop end avoids falling back to idle/default on the last frame.
    if float(out[-1].get("time", 0)) < duration - 1e-7:
        end = copy.deepcopy(out[-1])
        end["time"] = duration
        end.pop("curve", None)
        out.append(end)
    return out


def is_environment(name: str) -> bool:
    low = name.lower()
    return (low in {"root", "camera", "chara", "chara_motion"} or
            low.startswith(("bg", "umi", "effect", "eff", "weather", "screen")) or
            "splash" in low or "petal" in low)


def choose_open_eye(j: dict[str, Any], pose: dict[str, Any], eye_re: re.Pattern[str]) -> str | None:
    attachments = j.get("skins", [{}])[0].get("attachments", {})
    candidates: list[str] = []
    for slot_name, timeline in pose.get("slots", {}).items():
        if not eye_re.search(slot_name):
            continue
        for frames in timeline.values():
            for frame in frames:
                name = frame.get("name")
                if name and name in attachments.get(slot_name, {}) and name not in candidates:
                    candidates.append(name)
    # Common naming conventions are safer than assuming the first key is open.
    for hint in ("open", "normal", "idle", "default", "eye_1", "_1_eye"):
        for name in candidates:
            if hint.lower() in name.lower():
                return name
    return candidates[0] if candidates else None


def lock_eyes(j: dict[str, Any], anim: dict[str, Any], eye_re: re.Pattern[str], requested: str | None) -> list[str]:
    locked: list[str] = []
    slots = anim.setdefault("slots", {})
    skin = j.get("skins", [{}])[0].get("attachments", {})
    for slot_name in list(slots):
        if not eye_re.search(slot_name):
            continue
        available = skin.get(slot_name, {})
        name = requested if requested in available else None
        if not name:
            # Prefer the first attachment already used by this animation.
            for timeline in slots[slot_name].values():
                for frame in timeline:
                    if frame.get("name") in available:
                        name = frame["name"]
                        break
                if name: break
        if not name and available:
            name = next(iter(available))
        if not name:
            continue
        slots[slot_name] = {"attachment": [{"name": name}, {"name": name, "time": max_time(anim)}]}
        locked.append(slot_name)
    # Remove squash/stretch and any other eye bone timelines.
    bones = anim.get("bones", {})
    for bone_name in list(bones):
        if eye_re.search(bone_name):
            del bones[bone_name]
    return locked


def merge(j: dict[str, Any], args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    animations = j.get("animations", {})
    if args.pose_animation not in animations or args.idle_animation not in animations:
        raise KeyError(f"animations must contain {args.pose_animation!r} and {args.idle_animation!r}")
    idle = copy.deepcopy(animations[args.idle_animation])
    pose = animations[args.pose_animation]
    duration = args.pose_duration if args.pose_duration is not None else max_time(idle)
    if duration <= 0:
        raise ValueError("idle animation has no duration; pass --pose-duration")
    bone_re = re.compile(args.pose_bone_regex) if args.pose_bone_regex else None
    face_re = re.compile(args.face_slot_regex)
    eye_re = re.compile(args.eye_slot_regex)
    # Replace selected pose bone timelines, while preserving idle-only environment tracks.
    for bone_name, timeline in pose.get("bones", {}).items():
        selected = bone_re.search(bone_name) if bone_re else (args.pose_scope == "all" or not is_environment(bone_name))
        if not selected:
            continue
        clipped = {kind: copy_clip(frames, duration) for kind, frames in timeline.items()}
        clipped = {kind: fs for kind, fs in clipped.items() if fs}
        if clipped:
            idle.setdefault("bones", {})[bone_name] = clipped
    # Face/expression slot timelines come from the pose animation.
    for slot_name, timeline in pose.get("slots", {}).items():
        if face_re.search(slot_name):
            clipped = {kind: copy_clip(frames, duration) for kind, frames in timeline.items()}
            clipped = {kind: fs for kind, fs in clipped.items() if fs}
            if clipped:
                idle.setdefault("slots", {})[slot_name] = clipped
    if not args.no_eye_lock:
        requested = args.open_eye_attachment or choose_open_eye(j, pose, eye_re)
        locked = lock_eyes(j, idle, eye_re, requested)
    else:
        locked = []
    name = args.output_animation or f"{args.idle_animation}_{args.pose_animation}_merged"
    animations[name] = idle
    if args.verbose:
        print(f"created {name!r}, duration={duration:g}s, locked eye slots={locked}")
    return j, idle


def main() -> int:
    args = parse_args()
    if args.output is None:
        args.output = args.input.with_name(args.input.stem + "_merged.json")
    if args.skel_output is None and not args.no_skel:
        args.skel_output = args.output.with_suffix(".skel")
    exe = converter_path(args.converter) if args.skel_output or args.input.suffix.lower() == ".skel" else None
    data, temp = load_json(args.input, exe)
    try:
        data, _ = merge(data, args)
        args.output.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        if args.skel_output:
            run_converter(exe or converter_path(args.converter), args.output, args.skel_output)
            atlas = args.atlas or args.input.with_suffix(".atlas")
            dst_atlas = args.skel_output.with_suffix(".atlas")
            if atlas.exists() and atlas.resolve() != dst_atlas.resolve():
                shutil.copy2(atlas, dst_atlas)
            elif not dst_atlas.exists():
                print(f"warning: atlas not found; copy one beside {dst_atlas.name}", file=sys.stderr)
        print(f"JSON: {args.output}")
        if args.skel_output: print(f"SKEL: {args.skel_output}")
        return 0
    finally:
        if temp:
            # Windows may briefly retain the converter's input handle after it exits.
            for attempt in range(5):
                try:
                    temp.unlink(missing_ok=True)
                    break
                except PermissionError:
                    if attempt == 4:
                        print(f"warning: temporary JSON could not be removed: {temp}", file=sys.stderr)
                    else:
                        time.sleep(0.2)


if __name__ == "__main__":
    raise SystemExit(main())
