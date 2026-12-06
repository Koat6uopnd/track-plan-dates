#!/usr/bin/env python3
"""Synthetic regression tests. All artifact fixtures are temporary files."""
import contextlib
import copy
import errno
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import check_plan as checker


def event(day, zone="Asia/Shanghai", clock=None):
    return {"label": "Synthetic event", "date": day, "time": clock,
            "timezone": zone, "status": "approved", "source": "Synthetic test authorization"}


def plan():
    return {"schema_version": 1, "plan_id": "synthetic-trip", "revision": 1,
            "updated_at": "2030-01-01T12:00:00Z",
            "events": {"start": event("2030-06-03"), "end": event("2030-06-17")},
            "constraints": [{"id": "away", "kind": "inclusive_calendar_days",
                             "start_event": "start", "end_event": "end",
                             "timezone": "Asia/Shanghai", "maximum": 15}],
            "history": [{"revision": 1, "source": "Synthetic initial authorization", "changes": []}]}


class PlanTests(unittest.TestCase):
    def test_timezone_preflight_checks_requested_zones(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = checker.main(["check-timezones", "UTC", "Asia/Shanghai", "UTC"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["timezones"], [
            {"name": "UTC", "available": True}, {"name": "Asia/Shanghai", "available": True}])

    def test_timezone_preflight_defaults_to_utc(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(checker.main(["check-timezones"]), 0)
        self.assertEqual(json.loads(output.getvalue())["timezones"], [{"name": "UTC", "available": True}])

    def test_missing_timezone_database_has_actionable_json_error(self):
        output = io.StringIO()
        with mock.patch.object(checker, "ZoneInfo", side_effect=checker.ZoneInfoNotFoundError("unavailable")):
            with contextlib.redirect_stdout(output):
                code = checker.main(["check-timezones", "Asia/Shanghai"])
        result = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])
        self.assertIn("timezone data is unavailable", result["errors"][0])
        self.assertIn("tzdata", result["errors"][0])
        self.assertNotIn("unknown IANA timezone", result["errors"][0])

    def test_unknown_timezone_is_distinct_from_missing_database(self):
        with self.assertRaisesRegex(checker.CheckError, "unknown IANA timezone"):
            checker.get_zone("Invalid/SyntheticZone", "test")

    def test_invalid_timezone_path_is_rejected(self):
        with self.assertRaisesRegex(checker.CheckError, "invalid IANA timezone name"):
            checker.get_zone("../outside", "test")

    def test_inclusive_fifteen_passes_sixteen_fails(self):
        value = plan()
        self.assertEqual(checker.validate_plan(value)[0]["inclusive_calendar_days"], 15)
        value["events"]["end"]["date"] = "2030-06-18"
        with self.assertRaisesRegex(checker.CheckError, "16 inclusive"):
            checker.validate_plan(value)

    def test_dateline_requires_conversion_and_known_time(self):
        value = plan()
        value["events"]["end"] = event("2030-06-16", "America/Los_Angeles", "11:00")
        self.assertEqual(checker.validate_plan(value)[0]["inclusive_calendar_days"], 15)
        value["events"]["end"]["time"] = None
        with self.assertRaisesRegex(checker.CheckError, "insufficient precision"):
            checker.validate_plan(value)

    def test_same_zone_date_only_is_preserved(self):
        value = plan()
        self.assertIsNone(value["events"]["end"]["time"])
        self.assertEqual(checker.validate_plan(value)[0]["inclusive_calendar_days"], 15)

    def test_dst_nonexistent_and_ambiguous_conversion_fail(self):
        for day, clock, message in [("2026-03-08", "02:30", "nonexistent"),
                                    ("2026-11-01", "01:30", "ambiguous")]:
            with self.subTest(day=day), self.assertRaisesRegex(checker.CheckError, message):
                checker.event_date_in_zone(event(day, "America/New_York", clock), "UTC", "transition")

    def test_normal_cross_zone_time_converts(self):
        day = checker.event_date_in_zone(event("2030-06-16", "America/Los_Angeles", "23:30"), "Asia/Shanghai", "end")
        self.assertEqual(day.isoformat(), "2030-06-17")

    def test_unknown_date_and_unknown_constraint_fail(self):
        value = plan()
        value["events"]["end"]["date"] = None
        value["events"]["end"]["status"] = "unresolved"
        with self.assertRaisesRegex(checker.CheckError, "unresolved"):
            checker.validate_plan(value)
        value = plan()
        value["constraints"][0]["kind"] = "business_days"
        with self.assertRaisesRegex(checker.CheckError, "not implemented"):
            checker.validate_plan(value)

    def test_approved_unknown_date_fails_even_without_constraints(self):
        value = plan()
        value["constraints"] = []
        value["events"]["end"]["date"] = None
        with self.assertRaisesRegex(checker.CheckError, "approved event requires a known date"):
            checker.validate_plan(value)
        value["events"]["end"]["status"] = "unresolved"
        self.assertEqual(checker.validate_plan(value), [])

    def test_unresolved_timezone_is_allowed_until_constraint_needs_it(self):
        for clock in (None, "12:00"):
            with self.subTest(time=clock):
                value = plan()
                constraints = value["constraints"]
                value["constraints"] = []
                value["events"]["end"]["timezone"] = None
                value["events"]["end"]["time"] = clock
                self.assertEqual(checker.validate_plan(value), [])
                value["constraints"] = constraints
                with self.assertRaisesRegex(checker.CheckError, "timezone unresolved; cannot evaluate constraint"):
                    checker.validate_plan(value)

    def test_edit_without_revision_or_history_fails(self):
        old = plan()
        new = copy.deepcopy(old)
        new["events"]["end"]["date"] = "2030-06-16"
        with self.assertRaisesRegex(checker.CheckError, "increased revision"):
            checker.compare_previous(new, old)
        new["revision"] = 2
        new["history"].append({"revision": 2, "source": "Synthetic correction", "changes": []})
        with self.assertRaisesRegex(checker.CheckError, "Unrecorded event change"):
            checker.compare_previous(new, old)

    def test_exact_revision_history_passes_and_bad_chain_fails(self):
        old = plan()
        new = copy.deepcopy(old)
        new["events"]["end"]["date"] = "2030-06-16"
        new["revision"] = 2
        new["history"].append({"revision": 2, "source": "Synthetic correction", "changes": [
            {"event": "end", "field": "date", "from": "2030-06-17", "to": "2030-06-16"}]})
        checker.validate_plan(new)
        checker.compare_previous(new, old)
        new["history"][-1]["changes"][0]["from"] = "2030-06-15"
        with self.assertRaisesRegex(checker.CheckError, "previous/current"):
            checker.compare_previous(new, old)
        new["history"][-1]["changes"][0]["to"] = "2030-06-14"
        with self.assertRaisesRegex(checker.CheckError, "final value"):
            checker.validate_plan(new)

    def test_history_cannot_be_rewritten_or_lack_source(self):
        old = plan()
        new = copy.deepcopy(old)
        new["history"][0]["source"] = "Rewritten source"
        with self.assertRaisesRegex(checker.CheckError, "append-only"):
            checker.compare_previous(new, old)
        new["history"][0]["source"] = " "
        with self.assertRaisesRegex(checker.CheckError, "nonempty source"):
            checker.validate_plan(new)

    def test_constraint_only_revision_is_source_backed(self):
        old = plan()
        new = copy.deepcopy(old)
        new["constraints"][0]["maximum"] = 16
        with self.assertRaisesRegex(checker.CheckError, "increased revision"):
            checker.compare_previous(new, old)
        new["revision"] = 2
        new["history"].append({"revision": 2, "source": "Synthetic maximum changed 15 to 16", "changes": []})
        checker.validate_plan(new)
        checker.compare_previous(new, old)

    def test_timezone_aware_stamp_and_integer_revision_required(self):
        for field, value in [("updated_at", "2030-01-01T12:00:00"), ("revision", True)]:
            candidate = plan()
            candidate[field] = value
            with self.subTest(field=field), self.assertRaises(checker.CheckError):
                checker.validate_plan(candidate)


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.plan = plan()

    def manifest(self, content="Arrival: 2030-06-17", suffix=".txt", visual=False):
        path = self.base / ("artifact" + suffix)
        data = content.encode("utf-8") if isinstance(content, str) else content
        path.write_bytes(data)
        artifact = {"id": "itinerary", "path": path.name, "sha256": checker.digest_bytes(data),
                    "plan_revision": 1, "bindings": [{"event": "end", "pattern": r"Arrival:\s*(\d{4}-\d{2}-\d{2})", "format": "iso"}]}
        if visual:
            artifact["visual_review"] = {"sha256": artifact["sha256"], "note": "Synthetic review record of all visible dates and layout"}
        return {"schema_version": 1, "plan_id": self.plan["plan_id"], "plan_revision": 1,
                "plan_sha256": checker.canonical_digest(self.plan), "artifacts": [artifact]}

    def run_audit(self, manifest, delivery=False):
        return checker.audit(self.plan, manifest, self.base, delivery)

    def test_positive_and_unrelated_old_note_not_blocked(self):
        manifest = self.manifest("Arrival: 2030-06-17\nEarlier proposal in a historical note: 2030-06-16\nArrival: 2030-06-17")
        result = self.run_audit(manifest)
        self.assertEqual(result["artifacts"][0]["bindings"][0]["matches"], 2)
        self.assertEqual(result["delivery"], "not checked")

    def test_conflicting_second_capture_fails(self):
        with self.assertRaisesRegex(checker.CheckError, "conflicting captured date"):
            self.run_audit(self.manifest("Arrival: 2030-06-17\nArrival: 2030-06-16"))

    def test_normalized_whitespace_dashes_and_formats(self):
        samples = [("iso", "2030–06–17"), ("en_long", "June  17,\n2030"),
                   ("en_short", "Jun 17, 2030"), ("zh", "2030年6月17日")]
        for style, text in samples:
            with self.subTest(style=style):
                manifest = self.manifest("Arrival: " + text)
                binding = manifest["artifacts"][0]["bindings"][0]
                binding.update({"pattern": r"Arrival: (.+)", "format": style})
                self.run_audit(manifest)
        manifest = self.manifest("arrival: june 17, 2030")
        manifest["artifacts"][0]["bindings"][0].update({"pattern": r"(?i)Arrival: (.+)", "format": "en_long"})
        self.run_audit(manifest)

    def test_proposed_date_cannot_be_audited_as_approved(self):
        self.plan["events"]["end"]["status"] = "proposed"
        with self.assertRaisesRegex(checker.CheckError, "must be approved"):
            self.run_audit(self.manifest())

    def test_stale_plan_revision_digest_and_artifact_revision_fail(self):
        for field in ("plan_revision", "plan_sha256", "artifact_revision"):
            with self.subTest(field=field):
                manifest = self.manifest()
                if field == "artifact_revision":
                    manifest["artifacts"][0]["plan_revision"] = 0
                else:
                    manifest[field] = "0" * 64 if field == "plan_sha256" else 0
                with self.assertRaisesRegex(checker.CheckError, "stale|digest"):
                    self.run_audit(manifest)

    def test_changed_artifact_bytes_fail(self):
        manifest = self.manifest()
        (self.base / manifest["artifacts"][0]["path"]).write_text("Changed content", encoding="utf-8")
        with self.assertRaisesRegex(checker.CheckError, "artifact bytes changed"):
            self.run_audit(manifest)

    def test_bindings_required_regex_one_group_and_ids_unique(self):
        for pattern in [r"Arrival: \d+", r"Arrival: (\d+)-(\d+)", "(", r"Missing: (\d+)"]:
            with self.subTest(pattern=pattern):
                manifest = self.manifest()
                manifest["artifacts"][0]["bindings"][0]["pattern"] = pattern
                with self.assertRaises(checker.CheckError):
                    self.run_audit(manifest)
        manifest = self.manifest()
        manifest["artifacts"][0]["bindings"] = []
        with self.assertRaisesRegex(checker.CheckError, "nonempty array"):
            self.run_audit(manifest)
        manifest = self.manifest()
        manifest["artifacts"].append(copy.deepcopy(manifest["artifacts"][0]))
        with self.assertRaisesRegex(checker.CheckError, "Duplicate artifact"):
            self.run_audit(manifest)

    def docx(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            for part in ("document", "header1", "footer1", "footnotes", "endnotes"):
                archive.writestr(f"word/{part}.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                                 '<w:p><w:r><w:t>Arrival: 2030-</w:t></w:r><w:r><w:t>06-17</w:t></w:r></w:p></w:document>')
        return output.getvalue()

    def test_docx_extracts_all_required_parts_and_requires_visual_record(self):
        manifest = self.manifest(self.docx(), ".docx", visual=True)
        result = self.run_audit(manifest)
        self.assertEqual(result["artifacts"][0]["bindings"][0]["matches"], 5)
        del manifest["artifacts"][0]["visual_review"]
        with self.assertRaisesRegex(checker.CheckError, "visual_review requires"):
            self.run_audit(manifest)

    def test_review_hash_cannot_be_reused_after_artifact_change(self):
        manifest = self.manifest(self.docx(), ".docx", visual=True)
        artifact = manifest["artifacts"][0]
        artifact["visual_review"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(checker.CheckError, "changed after visual review"):
            self.run_audit(manifest)

    def test_delivery_is_exact_bytes_and_receipt_required(self):
        manifest = self.manifest("Arrival: 2030-06-17\n")
        with self.assertRaisesRegex(checker.CheckError, "required delivery receipt"):
            self.run_audit(manifest, True)
        download = self.base / "download.txt"
        download.write_bytes(b"Arrival: 2030-06-17\n")
        manifest["artifacts"][0]["delivery"] = {"identity": "synthetic-provider:file-1", "version": "version-7", "path": download.name}
        self.assertEqual(self.run_audit(manifest, True)["delivery"], "exact bytes verified")
        download.write_bytes(b"Arrival: 2030-06-17\r\n")
        with self.assertRaisesRegex(checker.CheckError, "byte identity not established"):
            self.run_audit(manifest, True)

    def test_floating_delivery_version_is_rejected(self):
        manifest = self.manifest()
        manifest["artifacts"][0]["delivery"] = {"identity": "synthetic:file", "version": "latest", "path": "artifact.txt"}
        with self.assertRaisesRegex(checker.CheckError, "mutable alias"):
            self.run_audit(manifest, True)

    def test_delivery_source_is_rejected(self):
        manifest = self.manifest()
        source = self.base / manifest["artifacts"][0]["path"]
        manifest["artifacts"][0]["delivery"] = {"identity": "synthetic:file", "version": "version-7", "path": source.name}
        with self.assertRaisesRegex(checker.CheckError, "separate retrieved artifact is required"):
            self.run_audit(manifest, True)

    def check_delivery_link(self, kind):
        manifest = self.manifest()
        source = self.base / manifest["artifacts"][0]["path"]
        link = self.base / ("retrieved-" + kind + ".txt")
        try:
            if kind == "symlink":
                link.symlink_to(source)
            else:
                link.hardlink_to(source)
        except OSError as exc:
            if exc.errno in {errno.EPERM, errno.EACCES, errno.ENOSYS, errno.ENOTSUP} or getattr(exc, "winerror", None) in {5, 50, 1314}:
                self.skipTest(f"{kind} creation unavailable in this environment (errno={exc.errno}, winerror={getattr(exc, 'winerror', None)})")
            raise
        manifest["artifacts"][0]["delivery"] = {"identity": "synthetic:file", "version": "version-7", "path": link.name}
        with self.assertRaisesRegex(checker.CheckError, "separate retrieved artifact is required"):
            self.run_audit(manifest, True)

    def test_delivery_symlink_is_rejected(self):
        self.check_delivery_link("symlink")

    def test_delivery_hardlink_is_rejected(self):
        self.check_delivery_link("hardlink")

    def test_missing_pdf_extractor_cannot_use_sidecar(self):
        manifest = self.manifest(b"%PDF-1.7\nSynthetic fixture", ".pdf", visual=True)
        (self.base / "artifact.txt").write_text("Arrival: 2030-06-17", encoding="utf-8")
        with mock.patch.object(checker.importlib, "import_module", side_effect=ImportError), mock.patch.object(checker.shutil, "which", return_value=None):
            with self.assertRaisesRegex(checker.CheckError, "sidecar text is not accepted"):
                self.run_audit(manifest)

    def test_unknown_and_empty_formats_fail(self):
        for content, suffix in [("Arrival: 2030-06-17", ".html"), (" ", ".txt")]:
            with self.subTest(suffix=suffix), self.assertRaises(checker.CheckError):
                self.run_audit(self.manifest(content, suffix))

    def test_cli_outputs_json_for_malformed_missing_and_duplicate_inputs(self):
        malformed = self.base / "malformed.json"
        for content in ("{", '{"revision":1,"revision":2}', "[]"):
            malformed.write_text(content, encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = checker.main(["validate", str(malformed)])
            self.assertEqual(code, 1)
            self.assertFalse(json.loads(output.getvalue())["ok"])
            self.assertNotIn("Traceback", output.getvalue())
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = checker.main(["validate", str(self.base / "missing.json")])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(output.getvalue())["ok"])

    def test_canonical_digest_ignores_json_layout_not_values(self):
        first, second = self.base / "first.json", self.base / "second.json"
        first.write_text(json.dumps(self.plan, indent=2), encoding="utf-8")
        second.write_text(json.dumps(self.plan, sort_keys=True, separators=(",", ":")), encoding="utf-8")
        self.assertNotEqual(checker.digest_bytes(first.read_bytes()), checker.digest_bytes(second.read_bytes()))
        self.assertEqual(checker.canonical_digest(checker.load_json(first)), checker.canonical_digest(checker.load_json(second)))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = checker.main(["digest", str(first), "--canonical-json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["sha256"], checker.canonical_digest(self.plan))


if __name__ == "__main__":
    unittest.main()
