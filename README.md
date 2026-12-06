# Planning Date Tracker

Keep the latest approved dates, revision history, and planning documents aligned.

An agent skill with a read-only Python checker for plans that change across conversations: travel itineraries, events, deadlines, and project milestones. It helps the agent preserve confirmed decisions, keep proposals separate, and verify the files it actually delivers.

[中文说明](#中文说明) · [Skill instructions](SKILL.md) · [State and checker reference](references/state-and-checks.md)

## What it helps with

- **Confirmed vs. proposed dates:** “Could we leave a day later?” does not overwrite an approved departure.
- **Revision history:** approved changes retain their source and before/after values.
- **Cross-document consistency:** track affected outputs, then check declared date bindings against the current plan.
- **Timezone-aware counting:** distinguish departure from arrival and state exactly which calendar dates count.
- **Delivery verification:** separate a local file check from a check of the version retrieved from the destination.

## Try the checker

Use Python 3.10+ with an IANA timezone database. From this repository's root:

```sh
python scripts/check_plan.py check-timezones UTC Asia/Shanghai America/Los_Angeles
python scripts/check_plan.py audit assets/example-plan.json assets/example-manifest.json
```

Use `python3` instead of `python` if that is your Python command. On Windows, `py` may also be available. The successful example returns `"ok": true`, a 15-day inclusive interval, three checked date bindings, and `"delivery": "not checked"`.

The example is fictional. Its June 16 return flight and June 17 arrival home are different events. A historical June 1 proposal remains in the document without being mistaken for the approved June 3 departure.

### Dependencies

The checker never installs packages or accesses the network.

- Text, Markdown, JSON, and DOCX extraction use the Python standard library.
- Timezone checks require system IANA data or the first-party [`tzdata`](https://pypi.org/project/tzdata/) package. Some Windows environments need the latter. The preflight reports missing data separately from an unknown zone name.
- PDF text extraction needs an existing [`pypdf`](https://pypi.org/project/pypdf/) installation or `pdftotext`. OCR and visual inspection use separate tools.

If timezone data is missing, review and approve the package installation for your environment before running:

```sh
python -m pip install --index-url https://pypi.org/simple tzdata
```

This command installs only `tzdata`; it is not needed when your system already provides usable data. See [Python's timezone data guidance](https://docs.python.org/3/library/zoneinfo.html#data-sources).

## Use as an agent skill

Review the files before installation. For local Codex use, place this whole folder at `.agents/skills/track-plan-dates/` in your project, or at `~/.agents/skills/track-plan-dates/` for user-wide availability. Keep `SKILL.md`, `agents/`, `scripts/`, `references/`, and `assets/` together. Do not overwrite an existing installation without reviewing its changes.

Invoke it with:

```text
Use $track-plan-dates to maintain this plan. Keep proposed alternatives separate
from approved dates, record approved changes, and check all related deliverables.
```

In ChatGPT, select the installed skill through the skill selector when available. Installation and Python tool access depend on the host; copying this repository locally does not update a separately installed ChatGPT skill. See the [official skills guide](https://learn.chatgpt.com/docs/build-skills).

Keep real `plan-state.json`, previous snapshots, artifact manifests, and delivered files in a separate task workspace. Use the bundled examples only as structural templates.

## A small change-handling demo

1. Confirm departure on June 3 and arrival home on June 17, 2030.
2. Ask whether June 4 would work. The approved plan remains unchanged.
3. Explicitly approve June 4. Increment the revision and mark dependent outputs stale.
4. Regenerate the itinerary and other affected documents from that revision.
5. Audit declared dates. Retrieve the specific delivered versions before claiming delivery verification.

## Verification boundaries

The checker validates declared fields, constraints, digests, and regex date bindings. **It cannot discover every omitted document or undeclared date.** The agent must inventory requested outputs and define adequate bindings.

Only `inclusive_calendar_days` constraints are implemented. Business days, general chronology, connection buffers, and route feasibility need separate checks. Cross-zone conversion of a date-only value is rejected rather than assigned an invented time.

PDF/DOCX visual-review records must refer to inspected file bytes, but the checker does not look at rendered pages. Delivery checks compare local source bytes with a separate retrieved file; the checker does not upload, download, authenticate receipt metadata, or prove that a supplied copy came from a remote provider. A transformed delivery needs separate semantic and visual review.

## Tests

```sh
python -m unittest discover -s scripts -p "test_*.py" -v
```

Symlink and hardlink tests are separate from the source-file test. They report a skip when the current filesystem or permissions cannot create a link. A skip is not a pass for that capability.

The [CI workflow](.github/workflows/checks.yml) runs the tests and bundled example on Windows and Linux with Python 3.10 and 3.14. It uses pinned official GitHub Actions and installs `tzdata` from PyPI on the CI runners.

`.gitattributes` keeps source fixtures in LF format so Git's Windows line-ending conversion does not invalidate the bundled byte digest. The audit still rejects actual byte changes.

## Privacy

Only fictional examples belong in this repository. Keep personal names, contact details, real bookings, credentials, task documents, and provider receipts outside it. `.gitignore` excludes common local state/output filenames but is not a privacy scanner. Inspect staged content and commit metadata before pushing; use a project identity without a personal email for release commits.

## License

[MIT](LICENSE). Use, modification, distribution, and commercial use are permitted under its terms. Keep the copyright and license notices. The software is supplied without warranty.

## 中文说明

这个 skill 用于维护多轮 planning 中不断变化的日期：把 confirmed dates 和 proposed alternatives 分开，保留 revision history，并检查相关文件的 date bindings 是否与当前 plan 一致。

先运行上面的 `check-timezones` 和 fictional example，再按你的 host 的 skill 安装方式加入整个文件夹。Timezone data 缺失时会提示需要配置的内容，不会自动安装。真实行程和个人资料应保存在独立的 task workspace。

它不会自动扫描所有遗漏的日期，也不会自行完成 visual review 或 remote retrieval。README 中的 verification boundaries 同样适用于宣传和实际交付。
