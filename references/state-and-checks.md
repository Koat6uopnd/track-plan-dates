# Plan state and deterministic checks

## Contents

1. State and revision history
2. Artifact manifest and date bindings
3. Commands and supported formats
4. Delivered versions and evidence limits
5. Change-handling examples

## 1. State and revision history

Keep the user's real state in their task workspace, separate from this skill. The bundled example is fictional and has no connection to a real booking. It demonstrates a 15-day inclusive interval whose return flight and arrival home have different local dates.

Use `assets/example-plan.json` as the schema example. Required top-level keys:

| Key | Meaning |
| --- | --- |
| `schema_version` | `1` for this checker |
| `plan_id` | Stable identity for this plan |
| `revision` | Positive integer; increase when plan content changes |
| `updated_at` | ISO timestamp with timezone offset |
| `events` | Object keyed by stable semantic event ID |
| `constraints` | Array of explicit duration constraints |
| `history` | Append-only revision entries, ending at the current revision |

An event contains `label`, `date`, `time`, `timezone`, `status`, and `source`:

```json
{
  "label": "Arrive home",
  "date": "2030-06-17",
  "time": null,
  "timezone": "Asia/Shanghai",
  "status": "approved",
  "source": "User explicitly specified arrival home on June 17."
}
```

Use `date: null` with `status: "unresolved"` when unknown. Use `time: null` for date-only precision; do not invent midnight. Use a valid IANA timezone rather than ambiguous abbreviations, or `timezone: null` when the location/timezone is unknown. A known local date can still be approved with an unresolved timezone, but constraints requiring that event cannot be evaluated until its timezone is resolved. Checking its displayed date does not establish an instant or cross-zone conversion. Supported status values are `proposed`, `approved`, `unresolved`, and `canceled`. An approved event is an agreed planning assumption, not proof of a purchased ticket. Store external confirmations and their provenance separately, such as an optional `external_facts` object.

For a proposed alternative, preserve the approved event and record the alternative in a separate optional `alternatives` field. Do not replace the current event just to evaluate an option. When a proposal becomes approved, record that decision and its scope.

Supported programmatic constraint:

```json
{
  "id": "maximum-days-away",
  "kind": "inclusive_calendar_days",
  "start_event": "home_departure",
  "end_event": "home_arrival",
  "timezone": "Asia/Shanghai",
  "maximum": 15
}
```

Count both endpoint dates in the declared timezone. A cross-zone conversion needs a known wall-clock time. Ambiguous or nonexistent daylight-saving times require a resolved source; the checker rejects guessing. Other constraints, such as working days, route feasibility, elapsed hours, and minimum connection buffers, require separate calculations and evidence. Do not label them checked because this command passed.

Each history entry has `revision`, `source`, and `changes`. Represent event changes as `{ "event": "home_departure", "field": "date", "from": "2030-06-01", "to": "2030-06-03" }`. Include changes to source and status when those fields change. Preserve previous entries exactly.

For constraint-only or other non-event changes, increment the revision and describe the old value, new value, and authority in `source`; `changes` may be empty. Optional structured metadata can record additional changed paths. The checker verifies exact event field changes when given `--previous`; non-event change explanations still require review. Retain the previous snapshot before editing. Without it, a checker cannot establish that earlier history was preserved.

## 2. Artifact manifest and date bindings

Keep the manifest separate from the plan so that generation and delivery receipts do not continually change the plan's digest. Use one inventory for every requested deliverable, including alternative formats.

Minimum structure:

```json
{
  "schema_version": 1,
  "plan_id": "fictional-family-visit",
  "plan_revision": 2,
  "plan_sha256": "REPLACE_WITH_CANONICAL_PLAN_DIGEST",
  "artifacts": [
    {
      "id": "english-itinerary",
      "path": "Itinerary_2030-06-03_to_06-16_r02.pdf",
      "sha256": "REPLACE_WITH_FINAL_FILE_DIGEST",
      "plan_revision": 2,
      "bindings": [
        {
          "event": "home_departure",
          "pattern": "Depart China:\\s*(\\d{4}-\\d{2}-\\d{2})",
          "format": "iso"
        }
      ],
      "visual_review": {
        "sha256": "REPLACE_WITH_THE_INSPECTED_FILE_DIGEST",
        "note": "Record the pages, tables, headers, footers, and date-bearing images actually inspected."
      },
      "delivery": {
        "identity": "REPLACE_WITH_ACTUAL_PROVIDER_OBJECT_ID_OR_URL",
        "version": "REPLACE_WITH_SPECIFIC_VERSION_OR_IMMUTABLE_ID",
        "path": "downloaded/Itinerary_2030-06-03_to_06-16_r02.pdf"
      }
    }
  ]
}
```

The replacement markers above describe fields; never submit them as verification evidence. Omit `delivery` until an actual retrieval has occurred. A source on disk and a manually copied duplicate are not evidence of remote delivery.

Resolve paths relative to the manifest location or supply absolute paths. A binding uses exactly one regular-expression capture group containing the entire displayed date. Derive the expected value from its referenced event. Every match must agree; no match fails. Add bindings for all relevant representations, sections, and dates in each document. The script cannot discover that an entire requested file or an important date binding was omitted.

Supported display formats for the fictional date 2030-06-03:

| `format` | Expected text |
| --- | --- |
| `iso` | `2030-06-03` |
| `en_long` | `June 3, 2030` |
| `en_short` | `Jun 3, 2030` |
| `zh` | `2030年6月3日` |

Whitespace and common Unicode dash variants are normalized. Use contextual labels or section text in patterns; an unscoped search for any date is not a semantic check. Capture all duplicate current representations of an event. Keep historical dates outside current-date bindings rather than banning them everywhere.

For dates in images, charts, unsupported date formats, or complicated layout, add a recorded manual check against the plan. Do not weaken an assertion to make a failure disappear. The built-in verifier does not perform OCR, infer all natural-language dates, or assess document completeness.

## 3. Commands and supported formats

Run with Python 3.10 or later. Resolve `SKILL_DIR` to the installed skill's actual directory; do not assume a pre-installation folder name remains unchanged.

```bash
python3 "$SKILL_DIR/scripts/check_plan.py" check-timezones UTC Asia/Shanghai America/Los_Angeles
python3 "$SKILL_DIR/scripts/check_plan.py" validate plan-state.json
python3 "$SKILL_DIR/scripts/check_plan.py" validate plan-state.json --previous previous-plan.json
python3 "$SKILL_DIR/scripts/check_plan.py" digest plan-state.json --canonical-json
python3 "$SKILL_DIR/scripts/check_plan.py" digest itinerary.pdf
python3 "$SKILL_DIR/scripts/check_plan.py" audit plan-state.json artifact-manifest.json
python3 "$SKILL_DIR/scripts/check_plan.py" audit plan-state.json artifact-manifest.json --require-delivery
```

Output is JSON and an unsuccessful check has a nonzero exit status. `digest` measures identity; it does not validate dates. `validate` may assess the feasibility of a proposed event without approving it. `audit` requires approved, known dates for every bound event.

Canonical plan hashing uses UTF-8 JSON with sorted keys, no insignificant whitespace, Unicode preserved, and non-finite numbers rejected. Formatting the JSON again does not change this digest; changing its content does.

The checker is read-only and performs no network operations or automatic installation. Plain text, Markdown, JSON, and DOCX extraction use the Python standard library, but timezone validation also requires IANA timezone data. Python reads an available system database or the first-party `tzdata` package from PyPI. Some Windows environments have neither. `check-timezones` checks the supplied IANA names (or UTC if omitted) and returns JSON with a nonzero exit status on failure. If a requested zone and UTC both fail to load, it reports unavailable timezone data; if UTC works but the requested name does not, it reports an unknown timezone. It does not validate the dates in a plan.

If timezone data is missing, obtain approval under the user's installation rules before installing `tzdata` or configuring a system database. See [Python's zoneinfo data sources](https://docs.python.org/3/library/zoneinfo.html#data-sources). A timezone check must pass before evaluating timezone-dependent plans; do not replace a real zone with UTC to make the check pass.

DOCX extraction reads the document and supported header/footer/note XML. PDF extraction uses `pypdf` when available, otherwise the installed `pdftotext` command. Missing or empty extraction fails visibly; never substitute an unrelated text sidecar. Image-only PDFs require an appropriate OCR/visual workflow outside the checker.

PDF and DOCX audits require a manual visual-review record bound to the final file's byte digest. The tool validates the record's presence and identity, not whether an agent actually looked at the pages. Perform that inspection before recording it.

Run the bundled fictional example:

```bash
python3 "$SKILL_DIR/scripts/check_plan.py" audit "$SKILL_DIR/assets/example-plan.json" "$SKILL_DIR/assets/example-manifest.json"
```

It checks three current dates while preserving a correctly labeled older proposal. It deliberately makes no delivery-verification claim.

The example manifest contains a byte digest for the bundled itinerary. Keep its LF line endings, enforced by `.gitattributes` for Git checkouts. CRLF conversion changes bytes and is correctly rejected. Preserve the strict check; when intentionally editing an artifact, regenerate its digest only after checking the new content.

Run regression tests from the repository root with `python -m unittest discover -s scripts -p "test_*.py" -v`. Source-file, symlink, and hardlink checks are independent. A link-creation test skips only when the filesystem or process permissions do not support that operation; report skips separately from passes.

## 4. Delivered versions and evidence limits

Use the real destination's tools to save and retrieve files. Record the upload receipt and retrieve the specific version, then point `delivery.path` to those downloaded bytes. Keep receipt evidence with the task; do not include secrets or temporary signed URLs in a public repository.

With `--require-delivery`, every artifact needs a delivery identity, version, and local retrieved file. The checker compares exact bytes and rejects the source file itself, including a symlink or hardlink to it, as the supposed retrieved copy. It cannot independently prove that an identity, version, source quotation, or manual review is genuine; those come from the agent's actual tool observations.

If a provider legitimately changes bytes, the strict audit fails. Preserve that result. Separately extract and compare all relevant content and inspect rendered pages from the delivered copy. Record the provider version, local and delivered digests, known transformation, examined pages, reviewer, and result as a semantic/visual equivalence review. State the verification method accurately; never call differing bytes identical.

If no read-back is possible, keep delivery status unverified and explain that narrow limitation. Do not call the whole package verified merely because one local file passed.

## 5. Change-handling examples

| User or source situation | Action |
| --- | --- |
| “Use June 3–16 instead.” | Update the relevant approved boundaries, retain the separately established home-arrival date unless it must change, recompute constraints, and regenerate dependent outputs. |
| “Could we leave June 4 instead?” | Evaluate an alternative without replacing the approved departure. |
| “By the 17th we need to be back home.” | Record an arrival-home deadline; do not treat the 17th as permission to depart the destination that day. |
| A booked flight contradicts an approved plan. | Preserve both evidence records and resolve the substantive conflict. |
| A source is corrected but the retrieved PDF is old. | Treat delivery verification as failed and investigate the specific source/export/version path. |
| A date changes during generation. | Compare the current revision and digest before delivery; rebuild affected outputs from the latest approved state. |
| A document contains a previous date in a change log. | Preserve the historical date and check only its actual semantic role. |
| A final file is modified after visual inspection. | Invalidate its digest-bound review and inspect the new final version. |
| An external certificate is described as updated but not opened. | Record the user's statement without claiming its contents were verified. |
