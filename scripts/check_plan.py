#!/usr/bin/env python3
"""Read-only checks for versioned plan dates, bound artifacts, and delivery bytes.

Canonical JSON is UTF-8, sorted keys, compact separators, and ensure_ascii=False.
Only inclusive calendar-day constraints are implemented. Visual-review records
are checked for byte identity; this program does not perform visual inspection.
"""
import argparse
import hashlib
import importlib
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import date, datetime, time, timezone
from pathlib import Path
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

EVENT_FIELDS = {"label", "date", "time", "timezone", "status", "source"}
STATUSES = {"proposed", "approved", "unresolved", "canceled"}
SCOPE = ("Only inclusive_calendar_days constraints are checked; business days and general chronology are not implemented. "
         "History records event fields; constraint-only revisions may use source-backed empty changes.")
MONTHS = ("January February March April May June July August September October November December").split()


class CheckError(Exception):
    """An actionable input or verification failure."""


def need(condition, message):
    if not condition:
        raise CheckError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def integer(value, minimum=1):
    return type(value) is int and value >= minimum


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        need(key not in obj, f"Duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def load_json(path):
    def reject_constant(value):
        raise CheckError(f"Non-finite JSON number is not permitted: {value}")
    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=unique_object, parse_constant=reject_constant)


def digest_bytes(data):
    return hashlib.sha256(data).hexdigest()


def canonical_digest(value):
    return digest_bytes(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                   separators=(",", ":"), allow_nan=False).encode("utf-8"))


def get_zone(name, context):
    need(nonempty(name), f"{context}: timezone must be an IANA zone name")
    try:
        return ZoneInfo(name)
    except ValueError as exc:
        raise CheckError(f"{context}: invalid IANA timezone name {name!r}") from exc
    except ZoneInfoNotFoundError as exc:
        try:
            ZoneInfo("UTC")
        except ZoneInfoNotFoundError:
            raise CheckError(
                f"{context}: IANA timezone data is unavailable (UTC lookup also failed). "
                "Provide a system timezone database or install the first-party tzdata package "
                "from PyPI after approval. No package was installed by this checker."
            ) from exc
        raise CheckError(f"{context}: unknown IANA timezone {name!r}") from exc


def event_date_in_zone(event, target, event_id):
    need(event["timezone"] is not None, f"{event_id}: timezone unresolved; cannot evaluate constraint")
    need(event["date"] is not None, f"{event_id}: date is unresolved; cannot evaluate constraint")
    day = date.fromisoformat(event["date"])
    if event["timezone"] == target:
        return day
    need(event["time"] is not None,
         f"{event_id}: insufficient precision to convert {event['timezone']} to {target}; a date-only value needs a known time")
    local = datetime.combine(day, time.fromisoformat(event["time"]))
    source_zone = get_zone(event["timezone"], event_id)
    instants = set()
    for fold in (0, 1):
        candidate = local.replace(tzinfo=source_zone, fold=fold)
        instant = candidate.astimezone(timezone.utc)
        if instant.astimezone(source_zone).replace(tzinfo=None) == local:
            instants.add(instant)
    need(instants, f"{event_id}: nonexistent local time during a timezone transition; conversion is not defined")
    need(len(instants) == 1,
         f"{event_id}: ambiguous local time during a timezone transition; precision is insufficient and fold will not be guessed")
    return next(iter(instants)).astimezone(get_zone(target, event_id)).date()


def validate_plan(plan, evaluate_constraints=True):
    need(isinstance(plan, dict), "Plan must be a JSON object")
    need(type(plan.get("schema_version")) is int and plan["schema_version"] == 1, "Plan schema_version must be 1")
    need(nonempty(plan.get("plan_id")), "Plan plan_id must be nonempty")
    need(integer(plan.get("revision")), "Plan revision must be an integer >= 1")
    stamp = plan.get("updated_at")
    need(isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})", stamp),
         "updated_at must be an ISO timestamp with a timezone")
    parsed_stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    need(parsed_stamp.utcoffset() is not None, "updated_at must be timezone-aware")
    events = plan.get("events")
    need(isinstance(events, dict) and events, "Plan events must be a nonempty object")
    for event_id, event in events.items():
        need(nonempty(event_id) and isinstance(event, dict), "Each event needs a stable ID and an object")
        need(EVENT_FIELDS <= event.keys(), f"{event_id}: missing event fields {sorted(EVENT_FIELDS - event.keys())}")
        need(nonempty(event["label"]) and nonempty(event["source"]), f"{event_id}: label and source must be nonempty")
        need(isinstance(event["status"], str) and event["status"] in STATUSES, f"{event_id}: unsupported status")
        need(event["status"] != "approved" or event["date"] is not None,
             f"{event_id}: an approved event requires a known date; use unresolved status for an unknown date")
        if event["timezone"] is not None:
            get_zone(event["timezone"], event_id)
        if event["date"] is not None:
            need(isinstance(event["date"], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", event["date"]), f"{event_id}: date must be YYYY-MM-DD or null")
            date.fromisoformat(event["date"])
        if event["time"] is not None:
            need(isinstance(event["time"], str) and re.fullmatch(r"\d{2}:\d{2}(?::\d{2})?", event["time"]), f"{event_id}: time must be HH:MM[:SS] or null")
            time.fromisoformat(event["time"])
            need(event["date"] is not None, f"{event_id}: a time requires a known date")
    history = plan.get("history")
    need(isinstance(history, list) and history, "Plan history must be a nonempty array")
    last_revision, recorded = 0, {}
    for entry in history:
        need(isinstance(entry, dict) and integer(entry.get("revision")), "Each history entry requires an integer revision")
        need(last_revision < entry["revision"] <= plan["revision"], "History revisions must be strictly increasing and not exceed plan revision")
        need(nonempty(entry.get("source")), "Every history entry requires a nonempty source")
        need(isinstance(entry.get("changes"), list), "History changes must be an array")
        seen = set()
        for change in entry["changes"]:
            need(isinstance(change, dict) and {"event", "field", "from", "to"} <= change.keys(), "Each history change requires event, field, from, and to")
            need(nonempty(change["event"]) and isinstance(change["field"], str) and change["field"] in EVENT_FIELDS, "History change must identify a stable event ID and supported event field")
            key = (change["event"], change["field"])
            need(key not in seen, f"Duplicate history change for {key} in revision {entry['revision']}")
            if key in recorded:
                need(recorded[key] == change["from"], f"History from/to chain is broken for {key}")
            seen.add(key)
            recorded[key] = change["to"]
        last_revision = entry["revision"]
    need(last_revision == plan["revision"], "Final history revision must equal plan revision")
    for (event_id, field), value in recorded.items():
        need(events.get(event_id, {}).get(field) == value, f"History final value differs from current {event_id}.{field}")
    constraints = plan.get("constraints")
    need(isinstance(constraints, list), "Plan constraints must be an array")
    seen, results = set(), []
    for rule in constraints:
        need(isinstance(rule, dict) and nonempty(rule.get("id")), "Each constraint requires an ID")
        need(rule["id"] not in seen, f"Duplicate constraint ID: {rule['id']}")
        seen.add(rule["id"])
        need(rule.get("kind") == "inclusive_calendar_days", f"{rule['id']}: unsupported constraint kind; {SCOPE}")
        need(integer(rule.get("maximum")), f"{rule['id']}: maximum must be an integer >= 1")
        get_zone(rule.get("timezone"), rule["id"])
        for key in ("start_event", "end_event"):
            need(isinstance(rule.get(key), str) and rule[key] in events, f"{rule['id']}: unknown {key}")
        if evaluate_constraints:
            start = event_date_in_zone(events[rule["start_event"]], rule["timezone"], rule["start_event"])
            end = event_date_in_zone(events[rule["end_event"]], rule["timezone"], rule["end_event"])
            count = (end - start).days + 1
            need(count >= 1, f"{rule['id']}: end precedes start in {rule['timezone']}")
            need(count <= rule["maximum"], f"{rule['id']}: {count} inclusive calendar days exceeds maximum {rule['maximum']}")
            results.append({"id": rule["id"], "inclusive_calendar_days": count, "maximum": rule["maximum"], "timezone": rule["timezone"]})
    return results


def compare_previous(plan, previous):
    validate_plan(previous, evaluate_constraints=False)
    need(plan["plan_id"] == previous["plan_id"], "Previous plan_id differs from current plan_id")
    need(plan["revision"] >= previous["revision"], "Plan revision cannot decrease")
    old_history = previous["history"]
    need(plan["history"][:len(old_history)] == old_history, "Previous history prefix was modified; history must be append-only")
    semantic = lambda value: {key: val for key, val in value.items() if key not in {"revision", "updated_at", "history"}}
    if semantic(plan) != semantic(previous):
        need(plan["revision"] > previous["revision"], "Semantic plan changes require an increased revision")
    new_changes = {}
    for entry in plan["history"][len(old_history):]:
        for change in entry["changes"]:
            new_changes.setdefault((change["event"], change["field"]), []).append(change)
    for event_id in previous["events"].keys() | plan["events"].keys():
        old_event, new_event = previous["events"].get(event_id, {}), plan["events"].get(event_id, {})
        for field in EVENT_FIELDS:
            before, after = old_event.get(field), new_event.get(field)
            changes = new_changes.get((event_id, field), [])
            need(before == after or changes, f"Unrecorded event change: {event_id}.{field}")
            if changes:
                need(changes[0]["from"] == before and changes[-1]["to"] == after,
                     f"History from/to does not match previous/current {event_id}.{field}")
    for event_id, field in new_changes:
        need(event_id in previous["events"] or event_id in plan["events"], f"New history refers to unknown event: {event_id}.{field}")


def normalized(text):
    return " ".join(text.translate(str.maketrans({ch: "-" for ch in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe63\uff0d"})).split())


def date_text(value, style):
    day = date.fromisoformat(value)
    if style == "iso":
        return day.isoformat()
    if style == "en_long":
        return f"{MONTHS[day.month - 1]} {day.day}, {day.year}"
    if style == "en_short":
        return f"{MONTHS[day.month - 1][:3]} {day.day}, {day.year}"
    if style == "zh":
        return f"{day.year}年{day.month}月{day.day}日"
    raise CheckError(f"Unsupported binding format: {style!r}")


def extract_pdf(data):
    problems = []
    try:
        module = importlib.import_module("pypdf")
        text = "\n".join(page.extract_text() or "" for page in module.PdfReader(io.BytesIO(data)).pages)
        if text.strip():
            return text
        problems.append("pypdf returned no text")
    except ImportError:
        problems.append("pypdf is not installed")
    except Exception as exc:
        problems.append(f"pypdf extraction failed: {exc}")
    binary = shutil.which("pdftotext")
    if binary:
        try:
            result = subprocess.run([binary, "-layout", "-enc", "UTF-8", "-", "-"], input=data,
                                    capture_output=True, timeout=60, check=False)
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.decode("utf-8")
            problems.append("pdftotext failed or returned no text")
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            problems.append(f"pdftotext extraction failed: {exc}")
    else:
        problems.append("pdftotext is not installed")
    raise CheckError("PDF is not extractable: " + "; ".join(problems) + ". Install an extractor or provide an extractable PDF; sidecar text is not accepted.")


def extract_text(path, data):
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md", ".json"}:
        text = data.decode("utf-8-sig")
    elif suffix == ".pdf":
        text = extract_pdf(data)
    elif suffix == ".docx":
        paragraphs = []
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            need("word/document.xml" in archive.namelist(), "DOCX is missing word/document.xml")
            for name in sorted(archive.namelist()):
                if re.fullmatch(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes)\.xml", name):
                    root = ET.fromstring(archive.read(name))
                    for paragraph in root.iter(ns + "p"):
                        paragraphs.append("".join(node.text or "" if node.tag == ns + "t" else " "
                                                  for node in paragraph.iter() if node.tag in {ns + "t", ns + "tab", ns + "br"}))
        text = "\n".join(paragraphs)
    else:
        raise CheckError(f"Unsupported artifact format: {suffix or '(no extension)'}")
    need(text.strip(), f"Artifact has no extractable text: {path.name}")
    return normalized(text)


def check_digest(value, context):
    need(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value), f"{context}: sha256 must be 64 lowercase hexadecimal characters")


def artifact_path(value, base, context):
    need(nonempty(value), f"{context}: file path is required")
    path = Path(value)
    return path if path.is_absolute() else base / path


def audit(plan, manifest, base, require_delivery=False):
    constraints = validate_plan(plan)
    need(isinstance(manifest, dict), "Manifest must be a JSON object")
    need(type(manifest.get("schema_version")) is int and manifest["schema_version"] == 1, "Manifest schema_version must be 1")
    need(manifest.get("plan_id") == plan["plan_id"], "Manifest plan_id is stale or belongs to another plan")
    need(type(manifest.get("plan_revision")) is int and manifest["plan_revision"] == plan["revision"], "Manifest plan_revision is stale")
    check_digest(manifest.get("plan_sha256"), "Manifest plan_sha256")
    need(manifest["plan_sha256"] == canonical_digest(plan), "Manifest plan_sha256 differs from canonical plan digest")
    artifacts = manifest.get("artifacts")
    need(isinstance(artifacts, list) and artifacts, "Manifest artifacts must be a nonempty array")
    seen, results = set(), []
    for item in artifacts:
        need(isinstance(item, dict) and nonempty(item.get("id")), "Each artifact requires a nonempty ID")
        artifact_id = item["id"]
        need(artifact_id not in seen, f"Duplicate artifact ID: {artifact_id}")
        seen.add(artifact_id)
        need(type(item.get("plan_revision")) is int and item["plan_revision"] == plan["revision"], f"{artifact_id}: artifact plan_revision is stale")
        path = artifact_path(item.get("path"), base, artifact_id)
        data = path.read_bytes()
        actual = digest_bytes(data)
        check_digest(item.get("sha256"), artifact_id)
        need(actual == item["sha256"], f"{artifact_id}: artifact bytes changed; sha256 differs")
        review = item.get("visual_review")
        if path.suffix.lower() in {".pdf", ".docx"} or review is not None:
            need(isinstance(review, dict) and nonempty(review.get("note")), f"{artifact_id}: visual_review requires a note describing what was inspected")
            check_digest(review.get("sha256"), f"{artifact_id} visual_review")
            need(review["sha256"] == actual, f"{artifact_id}: artifact changed after visual review; review digest differs")
        bindings = item.get("bindings")
        need(isinstance(bindings, list) and bindings, f"{artifact_id}: bindings must be a nonempty array")
        text = extract_text(path, data)
        checked_bindings = []
        for binding in bindings:
            need(isinstance(binding, dict) and isinstance(binding.get("event"), str) and binding["event"] in plan["events"], f"{artifact_id}: binding refers to an unknown event")
            event_id, event = binding["event"], plan["events"][binding["event"]]
            need(event["status"] == "approved" and event["date"] is not None, f"{artifact_id}: {event_id} must be approved and have a known date")
            expected = date_text(event["date"], binding.get("format"))
            need(nonempty(binding.get("pattern")), f"{artifact_id}: binding pattern is required")
            try:
                pattern = re.compile(binding["pattern"])
            except re.error as exc:
                raise CheckError(f"{artifact_id}: invalid binding regex: {exc}") from exc
            need(pattern.groups == 1, f"{artifact_id}: binding regex must have exactly one capturing group")
            matches = list(pattern.finditer(text))
            need(matches, f"{artifact_id}: binding for {event_id} matched no dates")
            for match in matches:
                captured = match.group(1)
                actual_date = normalized(captured) if captured is not None else None
                expected_date = normalized(expected)
                if pattern.flags & re.IGNORECASE:
                    actual_date = actual_date.casefold() if actual_date is not None else None
                    expected_date = expected_date.casefold()
                need(actual_date == expected_date,
                     f"{artifact_id}: conflicting captured date for {event_id}: {captured!r}; expected {expected!r}")
            checked_bindings.append({"event": event_id, "expected": expected, "matches": len(matches)})
        receipt_status = "not checked"
        if require_delivery:
            receipt = item.get("delivery")
            need(isinstance(receipt, dict) and nonempty(receipt.get("identity")) and nonempty(receipt.get("version")),
                 f"{artifact_id}: required delivery receipt needs identity, specific version, and downloaded file path")
            need(receipt["version"].strip().casefold() not in {"latest", "current", "head", "main", "master", "default"},
                 f"{artifact_id}: delivery version must identify a specific version, not a mutable alias")
            downloaded = artifact_path(receipt.get("path"), base, f"{artifact_id} delivery")
            need(not downloaded.samefile(path),
                 f"{artifact_id}: a separate retrieved artifact is required; delivery.path refers to the source file, including a possible symlink or hardlink")
            need(downloaded.read_bytes() == data,
                 f"{artifact_id}: delivery bytes differ; may require separately recorded semantic and visual review; byte identity not established")
            receipt_status = "exact bytes verified"
        results.append({"id": artifact_id, "sha256": actual, "bindings": checked_bindings,
                        "visual_review": "recorded evidence matches bytes; visual inspection was not performed by this checker" if review else "not required for this format",
                        "delivery": receipt_status})
    return {"plan_id": plan["plan_id"], "revision": plan["revision"], "constraints": constraints,
            "artifacts": results, "delivery": "exact bytes verified" if require_delivery else "not checked", "scope": SCOPE}


class JSONArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise CheckError(message)


def main(argv=None):
    args = None
    try:
        parser = JSONArgumentParser(description=__doc__)
        commands = parser.add_subparsers(dest="command", required=True)
        zones = commands.add_parser("check-timezones", help="Check IANA timezone data without installing anything")
        zones.add_argument("zones", nargs="*", help="IANA names to check; defaults to UTC")
        validate = commands.add_parser("validate", help="Check a plan and optional previous version")
        validate.add_argument("plan", type=Path)
        validate.add_argument("--previous", type=Path)
        digest = commands.add_parser("digest", help="Compute byte or canonical JSON SHA-256")
        digest.add_argument("file", type=Path)
        digest.add_argument("--canonical-json", action="store_true")
        check = commands.add_parser("audit", help="Check artifact bindings and optional delivery bytes")
        check.add_argument("plan", type=Path)
        check.add_argument("manifest", type=Path)
        check.add_argument("--require-delivery", action="store_true")
        args = parser.parse_args(argv)
        if args.command == "check-timezones":
            names = list(dict.fromkeys(args.zones or ["UTC"]))
            result = {"timezones": [{"name": name, "available": bool(get_zone(name, "Timezone check"))}
                                    for name in names],
                      "scope": "Timezone data availability only; plan dates were not validated."}
        elif args.command == "digest":
            value = canonical_digest(load_json(args.file)) if args.canonical_json else digest_bytes(args.file.read_bytes())
            result = {"path": str(args.file), "sha256": value, "canonical_json": args.canonical_json}
        else:
            plan = load_json(args.plan)
            if args.command == "validate":
                constraints = validate_plan(plan)
                if args.previous:
                    compare_previous(plan, load_json(args.previous))
                result = {"plan_id": plan["plan_id"], "revision": plan["revision"], "constraints": constraints,
                          "previous_checked": bool(args.previous), "scope": SCOPE}
            else:
                result = audit(plan, load_json(args.manifest), args.manifest.parent, args.require_delivery)
        print(json.dumps({"ok": True, "command": args.command, **result}, ensure_ascii=False, indent=2))
        return 0
    except (CheckError, OSError, ValueError, TypeError, KeyError, ET.ParseError, zipfile.BadZipFile) as exc:
        result = {"ok": False, "command": getattr(args, "command", None), "errors": [str(exc)]}
        if getattr(args, "command", None) == "audit":
            result["delivery"] = "not verified" if args.require_delivery else "not checked"
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
