---
name: track-plan-dates
description: Keep evolving plans and their deliverables aligned with the latest approved dates. Use for travel itineraries, events, graduation visits, project milestones, deadlines, or any multi-turn plan with date changes, timezone boundaries, duration limits, or multiple output files. Use especially when the user says dates changed, an older version is wrong, or documents must agree (改日期、改行程、以最新版为准、日期不一致). Track decisions, invalidate affected outputs, and verify the files actually delivered.
---

# Track Plan Dates

Maintain one current plan, preserve the decisions that established it, and check every delivered artifact against that plan. Match the user's language. Keep routine updates autonomous; do not turn this workflow into repeated approval requests.

## 1. Establish the current plan

Read the relevant conversation, existing plan state, and source artifacts before generating outputs. Prefer the **latest explicit user decision about each field** over an earlier proposal or an older document. Scope approval narrowly: approving a hotel does not approve every date in the surrounding draft.

- Treat “use June 3–16” as an approved change. Treat “could June 3 work?” as a proposal.
- Preserve unrelated accepted decisions and constraints when applying a change.
- Record externally confirmed bookings or deadlines separately from the user's preferred plan. Surface conflicts; do not rewrite either fact to make them agree.
- Keep “user says the certificate was updated” distinct from “opened and verified the updated certificate.” A filename or modification time is not proof of its contents.
- Do not invent a year, timezone, arrival date, booking, approval, or missing fact. Keep an unknown timezone null until its location or source resolves it.

For a multi-turn or multi-file task, maintain `plan-state.json` and a separate artifact manifest in the task's persistent workspace. Read [references/state-and-checks.md](references/state-and-checks.md) for the schema and checker. Use [assets/example-plan.json](assets/example-plan.json) only as a fictional structural example; replace its values before using it for real work. Keep private plan data outside the reusable skill package and its public repository.

For a simple one-date answer, use the same reasoning without creating unnecessary files.

## 2. Give each date a meaning

Use stable event IDs, such as `home_departure`, `flight_departure`, `destination_arrival`, `hotel_checkout`, `return_flight_departure`, `home_arrival`, and `submission_deadline`. Store ISO dates, IANA timezones, known local times, date precision, status, and source.

- Distinguish **leave the destination** from **arrive home**. Preserve both when crossing timezones or the international date line.
- Resolve relative phrases such as “next Friday” from the date and timezone of the original message, not the current turn.
- Leave uncertain values unresolved. Clearly label estimates and derived dates.
- State duration semantics: calendar days, elapsed hours, nights, or business days; include the endpoints and counting timezone.
- For inclusive calendar days, convert known endpoints into the chosen counting timezone, then calculate `end_date - start_date + 1`. Do not convert a date-only event to another timezone by guessing a time.
- Use an authoritative calendar for business days, holidays, ceremony dates, or external deadlines. Record its source and verification date when it affects the plan.

If an ambiguity materially changes feasibility or a required document, ask one concise question after doing the useful work already possible. Reuse established answers; do not ask again whether an already defined return date means departure or arrival.

## 3. Apply changes and invalidate dependent outputs

When an approved field changes:

1. Preserve the previous plan snapshot. Update only the authorized scope and necessary derived fields.
2. Increment the plan revision; append the source and exact before/after changes to its history. Preserve existing history.
3. Recalculate affected durations, connections, buffers, deadlines, reservations, and constraints. Flag an infeasible constraint instead of silently shortening the plan or relaxing the limit.
4. Mark every affected derivative output stale: invitation, itinerary, calendar, summary, PDF, DOCX, spreadsheet, or other requested format. Track indirect dependencies, such as “submit 30 days before departure.”
5. Regenerate affected outputs from the same current state. Carry unaffected outputs forward only after checking their dependencies and recording the current revision.

Keep alternatives outside the approved current view. Do not treat a later hypothetical option as authorization to replace the plan. Keep historical receipts and third-party originals unchanged; regenerate only outputs the task authorizes you to change.

At resumption or after context compression, read the current state, its decision sources, and the artifact manifest. Reconcile any newer user instruction before proceeding. Before saving or delivering, re-read the plan and confirm that its revision and digest still match the generation snapshot. If a new instruction arrived during generation, invalidate the affected outputs again.

## 4. Generate and check the complete output set

Briefly state the settled dates, their meanings, and relevant duration limit before generating a batch. This is a progress update, not a request for repeated approval.

Use filenames that distinguish revisions, such as `Itinerary_2030-06-03_to_06-16_r03.pdf`. If that range means departure from home through departure from the destination, explicitly show the separate home-arrival date in the document. Do not hide a different counting boundary behind a filename.

Maintain an artifact inventory with the plan revision and digest, source and final paths, covered event IDs, file digest, verification status, and delivery identity. Include **every requested output**, not just the document most recently edited.

Check in this order:

1. **Plan:** Validate approved dates, constraints, provenance, and revision history.
2. **Content:** Extract text from each final artifact, including tables, headers, and footers. Bind date checks to semantic labels or sections and derive expected values from the current plan.
3. **Contradictions:** Inspect every relevant occurrence. A correct departure date on page one does not excuse an old departure date in an appendix. Keep legitimate old dates in clearly labeled historical records; never globally replace every occurrence of an old number.
4. **Rendered output:** Inspect actual PDF/DOCX pages and any dates in images, charts, or clipped text. Record which final file digest was inspected. Text extraction alone does not establish visual correctness.
5. **Package:** Confirm every requested current output agrees with the same approved revision. Explicitly identify any historical or unresolved item.

Use the bundled read-only checker for deterministic date, digest, and declared binding checks:

```bash
python3 /absolute/path/to/track-plan-dates/scripts/check_plan.py check-timezones UTC Asia/Shanghai
python3 /absolute/path/to/track-plan-dates/scripts/check_plan.py validate plan-state.json --previous previous-plan.json
python3 /absolute/path/to/track-plan-dates/scripts/check_plan.py audit plan-state.json artifact-manifest.json
```

Use the actual installed skill path; its directory may have a generated name. Run the timezone check with the zones needed by the plan when first using an environment. A missing timezone database is different from an invalid timezone name; resolve the environment without inventing a replacement zone. Never install dependencies automatically; follow the user's installation permissions. Read the reference for supported formats and limitations. Do not claim that a script inspected undeclared dates or performed a visual review. Fix a failure at its source; do not weaken the expected dates, discard a binding, or falsely mark an inspection complete to obtain a pass.

## 5. Verify the delivered version

After saving or uploading through the authorized destination:

1. Record the returned file identity and specific version, immutable object ID, or content-addressed reference.
2. Retrieve **that delivered object through the delivery mechanism**. Opening the local source again is not a delivery check.
3. Compare its bytes with the locally verified artifact. Re-run content checks if the delivery pipeline can transform the file. Check that the user-facing link resolves to the verified version, or state when only a mutable latest-version link is available.
4. If bytes differ because of a documented export or signing transformation, inspect the retrieved text and rendered pages, and record semantic/visual equivalence separately. Do not report byte identity. A matching text extraction alone is insufficient.
5. If retrieval is unavailable, state exactly which checks passed and that the delivered copy is unverified. Do not invent a successful read-back.

For a byte-preserving delivery, run:

```bash
python3 /absolute/path/to/track-plan-dates/scripts/check_plan.py audit plan-state.json artifact-manifest.json --require-delivery
```

This strict check intentionally fails for transformed bytes; use the separately recorded review above rather than bypassing the check. Follow the destination's version and concurrency safeguards. Avoid blind retries that may create duplicate uploads or replace unrelated files.

## 6. Recover from a reported mismatch

Take the user's report seriously and preserve the latest approved plan. Compare, in order, the plan state, generated source, rendered export, saved version, retrieved delivery, and the user's shown file when available. Separate **observed**, **established**, **suspected**, and **unknown** findings.

Do not blame a cache or the user's download without evidence. A corrected local file does not disprove that the user received an older version. State an unknown cause as unknown.

Correct all affected outputs, give them distinct revision names, and repeat verification through delivery. Stop linking superseded copies as current. Do not delete the user's originals or history without authorization.

## Completion criteria

Report the current date boundaries, important unresolved constraints, and verified deliverables. Make each verification claim match the evidence actually collected. Every requested output must be updated and verified, clearly historical, or explicitly unresolved; never describe a partly checked package as fully synchronized.

Preserve the plan state and manifest for the next turn. Continue routine propagation under the user's existing authorization; ask only for a new substantive choice, a missing essential fact, or an independently required external-action permission.
