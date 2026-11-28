# MPC Ummah Opportunity Manager (MPC OMA)

A local command-line application for the **MPC Ummah Opportunity** initiative. It takes the
opportunity research you collect from anywhere (ChatGPT, Claude, Grok, Perplexity, DeepSeek,
websites, emails), and turns it into the weekly publication:

```
collect anywhere → oma import / oma paste → automatic processing → oma review → oma approve → oma publish
```

What it does for you:

- **Reads research in any shape**: numbered lists, `Label: value` blocks, one-line entries,
  Markdown tables, plain paragraphs, CSV, JSON, Word (.docx) and text-based PDF files, or text
  pasted straight into the terminal. Many opportunities per file are fine.
- **Extracts each opportunity** (title, organiser, who can apply, levels, disciplines, what it
  offers, cost/funding, deadline, status, application link, official source, notes) and **never
  invents** a missing detail. Missing fields are marked missing.
- **Keeps the original text** of every imported file and every extracted block, so each record can
  be traced back to its source (`oma show ID --sources`).
- **Suggests one of the six official categories** (you can always change it).
- **Checks Nigerian eligibility and audience** (SS3, awaiting admission, 100L, 200L), disciplines,
  restrictions (institution, state, gender, age) and funding (never assumes "free").
- **Detects duplicates** against everything it has ever seen: exact duplicates are consolidated
  automatically; likely duplicates and related opportunities are flagged; new application
  cycles are kept as new records linked to earlier cycles.
- **Quality-controls every record** with a status and a list of reasons.
- **Publishes only approved records**: a Word document in the established MPC format plus
  Markdown, a CSV tracker and a summary, in `output/<week>/`.
- **Remembers everything** between weeks in a local SQLite database, with backups.

It runs **entirely on your computer**, needs **no AI subscription or API**, and makes **no network
requests** unless you explicitly switch on the optional link checker.

---

## 1. Installation (macOS)

You need Python 3.11 or newer. Check with `python3 --version`. If it is older, install a newer
one with [Homebrew](https://brew.sh) (`brew install python@3.12`) or from
[python.org](https://www.python.org/downloads/macos/).

```bash
cd path/to/this/folder
./setup.sh
```

`setup.sh` creates a private environment in `.venv/`, installs MPC OMA into it, and creates the
database. Then run commands with:

```bash
./oma help
```

or activate the environment once per Terminal window and use plain `oma`:

```bash
source .venv/bin/activate
oma help
```

Manual installation (any OS): `python3 -m venv .venv && source .venv/bin/activate && pip install -e . && oma init`.

### Folders

| Folder | Purpose |
|---|---|
| `input/incoming/` | Drop research files here, then run `oma import` |
| `archive/originals/` | A copy of every file and paste you imported (by date) |
| `data/oma.db` | The SQLite database (all records and history) |
| `output/<week>/` | Weekly publications; `output/exports/` for exports |
| `backups/` | Backup archives |
| `logs/oma.log` | Application log (no research text is logged) |
| `oma.yaml` | Configuration |

---

## 2. Importing research

```bash
oma import research.txt                     # one file
oma import chatgpt.md perplexity.docx a.csv # several files
oma import ./some/folder/                   # every supported file in a folder (recursively)
oma import                                  # everything in input/incoming/
oma import grok.txt --source Grok           # remember where it came from (internal only)
oma paste                                   # paste text, then type END on its own line
oma add                                     # type one opportunity in, field by field
```

Supported: `.txt`, `.md`, `.csv`, `.json`, `.docx`, `.pdf` (text PDFs; scanned images cannot be
read). You do **not** need any special format. These all work:

```
1. **Sample Scholarship 2026**
- Organizer: Sample Trust
- Who Can Apply: Nigerian 100-level students
- Deadline: 30 June 2026
- Apply: https://...

2. Sample Essay Prize – Deadline: 1 May 2026 – https://...

| Course | Provider | Cost | Link |
|---|---|---|---|
| Sample Course | Sample Academy | Free | https://... |

The Sample Fellowship is open to young Nigerians aged 16-22. Apply by 5 May 2026 at https://...
```

Tips:
- Category headings in your research (`## Scholarships`, `Internships:`) are used as hints.
- Re-importing a file with identical content is recorded as a *repeated submission* and not
  processed twice (`--force` overrides).
- Files imported from `input/incoming/` are moved out of it after import (a copy is always kept
  in `archive/originals/`).
- The `--source` label and any mention of AI tools in the text are **never** published. Tracking
  tags such as `?utm_source=chatgpt.com` are removed from links.

Processing runs automatically after each import and prints a summary: imports processed,
opportunities extracted, new records, exact duplicates consolidated (and how many were previously
published or rejected), new application cycles, likely duplicates, possible related
opportunities, possible deadline extensions, updated links, and the status of every new record.
Run `oma process` manually if you imported with `--no-process`.

---

## 3. Quality statuses

| Status | Meaning |
|---|---|
| READY FOR REVIEW | Complete and no problems found. Still needs your approval. |
| REQUIRES VERIFICATION | Something must be checked by a person (Nigerian eligibility not stated, ambiguous deadline, link from unlabelled text, aggregator or shortened link, uncertain category, no "why it is worth exploring"…) |
| INCOMPLETE INFORMATION | An essential field is missing (title, who can apply, what it offers, deadline, application link) |
| DUPLICATE SUSPECTED | Has an unresolved duplicate flag |
| EXPIRED | Deadline has passed (or the source says it is closed) |
| NOT ELIGIBLE FOR TARGET AUDIENCE | Not open to Nigerians, or only for postgraduates / final years / professionals, or an age limit outside the audience |
| APPROVED FOR PUBLICATION | Approved by you. Only these are published. |
| REJECTED | Rejected by you, with a reason. Kept in the database. |

Nothing is ever silently discarded. Every record lists the reasons for its status (`oma show ID`).

---

## 4. Reviewing and approving

```bash
oma review                 # interactive: shows each record, then a/r/e/c/n/d/s/k/q
oma review --list          # just the list
oma list --status verify   # ready | verify | incomplete | duplicate | expired | not-eligible | approved | rejected | pending
oma list --category 3
oma show 12                # full record and quality checks
oma show 12 --sources      # plus the original imported text
oma approve 12 14 15       # approve several
oma approve 20 --force     # approve despite a blocking issue (expired, incomplete, …)
oma reject 9 -r "Only open to US citizens"
oma note 12 "Confirmed on the official website"
oma reopen 12              # send back to review
```

Editing (re-checks the record automatically):

```bash
oma edit 12                                   # interactive menu
oma edit 12 --set deadline="31 July 2026"
oma edit 12 --set link=https://... --set source=https://...
oma edit 12 --set nigeria=yes --set levels="ss3, awaiting, 100l"
oma edit 12 --set funding="fully funded" --set cost="Covers tuition and accommodation"
oma edit 12 --set why="Gives practical experience in a bank, useful for commercial students."
oma category 12 2                             # change category (1-6)
```

Editable fields: `title, institution, category, country, location, who, levels, disciplines,
nigeria, offers, funding, cost, deadline, link, source, why, notes, description, cycle`.

### Duplicates and application cycles

```bash
oma duplicates                 # open flags with the reasons
oma resolve 3 distinct         # different opportunities: keep both
oma resolve 3 merge            # same opportunity: consolidate the new record into the existing one
oma resolve 3 update           # same, but the new deadline/link replace the old (extension / new link)
oma resolve 3 new-cycle        # a new application cycle of the earlier record
oma new-cycle 18 --previous 7 --label 2027
```

- **Exact duplicate** (same normalised title, compatible organiser/link/deadline/cycle):
  consolidated automatically; missing fields are filled but nothing is overwritten.
- **Likely duplicate** (reworded title, changed deadline, different link) and **possible related
  opportunity** (similar title, same organiser or source): flagged for you.
- Titles that merely look alike are never merged automatically. Different years/cohorts or
  deadlines far apart are treated as **new cycles**, linked to the earlier cycle.

---

## 5. Generating the weekly publication

```bash
oma publish --preview           # see the dashboard and numbered list; nothing is written
oma publish                     # this ISO week, e.g. output/2026-W48/
oma publish --week 2026-W49
oma publish --week 2026-W48 --overwrite   # replace an existing publication (asks otherwise)
```

Files in `output/<week>/`:

| File | Contents |
|---|---|
| `MPC_Ummah_Opportunity_<week>.docx` | The publication (Word) |
| `MPC_Ummah_Opportunity_<week>.md` | The same in Markdown |
| `Opportunity_Tracker_<week>.csv` | One row per published opportunity |
| `Publication_Summary_<week>.md` | Counts, items, and approved records left out (and why) |

The document follows the established format: header (MPC Ummah Opportunity, Weekly
Opportunities Report, reporting period, week), the **Opportunity Dashboard** (count per official
category and total), then the categories in their fixed order (only those with approved items),
with each opportunity as:

```
[Serial]. Opportunity Title
Who Can Apply: / What It Offers: / Cost/Funding: / Deadline: /
Why It Is Worth Exploring: / Application Link: / Official Source:
```

Serial numbers run continuously across categories and restart at 1 each week. Links are
clickable; pages are numbered. Records already published in an earlier week are left out unless
you give a reason: `oma republish 12 -r "Deadline extended"` (merging an *update* on an approved
record does this for you). Approved records whose deadline has passed are left out and listed in
the summary.

### Previous publications

```bash
oma history              # all weeks
oma history 2026-W48     # what was published that week, with file paths
```

### Search, dashboard, export

```bash
oma search northstar     # searches every record, including rejected and published ones
oma dashboard            # counts by status, approved per category, imports, recent weeks
oma export               # CSV of all records -> output/exports/
oma export --format json --status approved --out approved.json
```

---

## 6. Backup and restore

```bash
oma backup                               # backups/oma-backup-YYYYMMDD-HHMMSS.zip
oma restore                              # list backups
oma restore backups/oma-backup-....zip   # verify, then restore
```

A backup contains a consistent copy of the database, `oma.yaml`, the `output/` folder and a
manifest with SHA-256 checksums. Restore checks the manifest, every checksum, the database
integrity and every path in the archive before changing anything, and first saves the current
state as a `before-restore` backup. Copy the `backups/` folder somewhere safe (an external drive
or your own cloud storage) from time to time.

---

## 7. Optional link checking

**Off by default.** With it off, MPC OMA makes no network requests at all.

```bash
oma check-links --allow-network          # one-off run
oma check-links 12 14 --allow-network    # specific records
```

or set `link_check: enabled: true` in `oma.yaml`. It requests only the URL itself (HEAD, then
GET if needed) with a timeout, a delay between requests to the same site, a cap per run, and it
respects `robots.txt`. No research text or student information is sent. Results are stored as
*reachable / not reachable*, plus a note if the link redirects to a different site.

**A reachable link does not prove an opportunity is genuine, and says nothing about eligibility.**
Always confirm details on the organiser's official website.

Offline link checks always run during processing: malformed URLs, `http://` links, URL shorteners
and third-party listing sites (configurable in `oma.yaml`) are flagged.

---

## 8. Sample workflow (a typical week)

```bash
# Monday-Thursday: save research from wherever you find it into input/incoming/
#   chatgpt-week48.md, perplexity.docx, newsletter.txt ...
oma import                      # imports and processes everything in input/incoming/
oma paste --source Email        # paste one more opportunity from an email, finish with END

oma duplicates                  # settle duplicates first
oma resolve 2 update
oma review                      # go through the queue: approve, reject, edit, add notes
oma approve 14 15 16

oma publish --preview           # check the numbering and gaps
oma publish                     # writes output/2026-W48/
oma backup
```

Next week, do the same: everything you imported, approved, rejected or published is remembered.

### Practising safely

`examples/sample_research_week.md` contains **fictional** opportunities. To practise without
mixing them into your real records, use a separate home folder:

```bash
mkdir -p ~/oma-practice && cp oma.yaml ~/oma-practice/
OMA_HOME=~/oma-practice ./oma import examples/
OMA_HOME=~/oma-practice ./oma review
```

---

## 9. Configuration (`oma.yaml`)

| Setting | Default | Meaning |
|---|---|---|
| `organisation_name`, `publication_title` | MPC Ummah Opportunity / Weekly Opportunities Report | Document header |
| `timezone` | Africa/Lagos | Used for "today" and week numbers |
| `import.max_file_size_mb` | 20 | Larger files are refused |
| `import.move_from_incoming_after_import` | true | Clear `input/incoming/` after import |
| `import.process_after_import` | true | Process automatically after import/paste |
| `duplicates.likely_threshold` / `possible_threshold` | 88 / 72 | Title similarity (0-100) |
| `duplicates.new_cycle_gap_days` | 120 | Same programme, deadlines this far apart = new cycle |
| `validation.require_official_source` | false | Missing source blocks "ready" (true) or only warns |
| `validation.aggregator_domains`, `shortener_domains` | lists | Flagged link domains |
| `publication.font`, `accent_color` | Calibri, 1F4E3D | Document typography and heading colour |
| `publication.exclude_expired` | true | Leave out approved records whose deadline passed |
| `link_check.*` | disabled | Optional network link checker (see section 7) |

`OMA_HOME=/path` runs MPC OMA against a different folder (its own `oma.yaml`, database and
output).

---

## 10. Privacy, security and dependencies

- Runs locally; stores data only in this folder. No telemetry, analytics, trackers, cloud
  services, AI APIs or uploads.
- The only network feature is the optional link checker (section 7); everything else works with
  the internet switched off.
- Imported files are read as text and **never executed**. YAML is read with `safe_load`. Files
  are size-limited; symbolic links, hidden files and Office temp files are skipped; DOCX/backup
  archives are checked against unsafe sizes and paths.
- CSV exports neutralise spreadsheet formulas (cells starting with `=`, `+`, `-`, `@`).
- The log never contains research text, and anything that looks like a key or token is redacted.
- SQLite runs with foreign keys on; backups use SQLite's online backup API; restore verifies
  integrity first and keeps a safety copy.

| Dependency | Purpose |
|---|---|
| typer | Command-line interface |
| rich | Tables, colours and prompts in the terminal |
| SQLAlchemy | Database layer over SQLite (SQLite itself ships with Python) |
| pydantic | Validated configuration and extracted-record models |
| python-docx | Reading .docx research and writing the Word publication |
| rapidfuzz | Title similarity for duplicate detection |
| PyYAML | Reading `oma.yaml` |
| pypdf | Reading text from PDF research |
| pytest (dev only) | Automated tests |

None of these make network connections. Link checking uses only Python's standard library.

---

## 11. Development

```bash
source .venv/bin/activate
pytest            # 106 tests: every import format, extraction, categories, eligibility,
                  # duplicates, cycles, expiry, approval, numbering, DOCX/hyperlinks, backup/restore
```

Code layout (`src/mpc_oma/`):

| Module | Responsibility |
|---|---|
| `cli.py`, `ui.py` | Commands and terminal rendering |
| `config.py`, `logging_setup.py` | Configuration, paths, logging |
| `parsers/` | File readers (txt/md/csv/json/docx/pdf) |
| `extraction.py` | Splitting research into opportunities and fields |
| `normalize.py`, `dates.py` | Text/title/URL normalisation, deadline parsing |
| `categorize.py` | Six-category suggestion |
| `eligibility.py` | Nigerian eligibility, levels, disciplines, restrictions, funding |
| `dedupe.py` | Duplicate classification and application cycles |
| `validation.py` | Quality checks and statuses |
| `pipeline.py` | Import and processing |
| `review.py` | Approve, reject, edit, notes, cycles, duplicate resolution |
| `writing.py` | Cleaning text and "Why It Is Worth Exploring" |
| `publish/` | Selection and numbering, DOCX, Markdown, CSV, summary |
| `export.py`, `backup.py`, `linkcheck.py` | Export, backup/restore, optional link checking |
| `db.py`, `enums.py` | SQLite schema and fixed vocabularies |

Test data in `tests/fixtures/` and `examples/` is synthetic (fictional organisations on
`example.org`) and must never be published.
