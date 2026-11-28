# W2-WIN-01 continuation — cache policy and portable source membership

**WINDOWS_NATIVE_NOT_VERIFIED — native Windows acceptance HOLD.**
Owner-authorized continuation dated 28 November 2026; existing PR #33 and branch
`feat/checker/w2-windows-offline-compatibility`. This section supersedes only the
current bootstrap diagnosis/instructions. Every older failure and cost record
below remains historical. No merge, READY_OFFLINE, authentic Golden, native Word
or whole-program certification is granted (`whole_program_certification=false`).

## Two distinct reproduced mechanisms

The authentic Owner traceback was `PROVISION_IDENTITY_OR_ISOLATION_FAILURE`,
then `tools/provision.py:100`, `ValueError: Private/generated candidate content`.
Its literal offending Owner-machine path remains **NOT_VERIFIABLE**.

On baseline `3e5914af930499e15e88642b4153e67815eaaf67`, actual provisioning of
the unchanged 143-object bundle passed from a clean source archive under a path
containing spaces and Unicode. Ordinary Python compilation, after inventory,
then reproduced the exception for `__pycache__/checker_parser.cpython-312.pyc`
and separately `tools/__pycache__/provision.cpython-312.pyc`. Source inventory
was unchanged: inventory ignored caches, whereas copy traversal entered them.
Linux CI's clean checkout and disabled bytecode/cache generation missed this
cache-bearing setup condition. These are equivalent RED controls, not recovery
of the historical Owner path.

A second actual `source_proof()` RED used the genuine snapshot with only its
relative-name spelling supplied as `PureWindowsPath`: 102 nested lock paths
use `/`, while Windows `str(relative_path)` uses `\`. This is a Linux platform
semantic control, **not native Windows execution**. The sole approved CI-tool
change is `.as_posix()` on relative snapshot membership; exact membership,
manifest SHA256, file SHA256/Git blobs and alias/escape refusals remain intact.

Inventory and provisioning now share `candidate_paths()`. Its fixed path list
contains exactly the existing 98 public candidate paths, not additional files.
It prunes only real `__pycache__`/`.pytest_cache` directory subtrees, checking
aliases before pruning. Root Git metadata is excluded; the exact verified engine
archive is inventory input but is not duplicated in the runtime. Unknown files
and directories, even empty directories or a cache-named regular file, refuse
before runtime creation. `.runtime`, private DOCX, extra Python, missing source,
altered accepted/engine identities and aliases are negative controls. Ignored
cache contents are never read/copied or treated as source. Future approved
release-path additions must explicitly update this list and its fixed test digest.

Setup failures now show the phase, child exit status or TIMEOUT, and a unique
private `setup-diagnostic-*.log` path under the install/runtime. At most the last
64 KiB of captured child output is retained, with no raw output echoed. Inspect
that trace locally; it may contain private machine/package diagnostics. Keep it
outside Git and do not paste customer data or credentials. A failed phase stays
nonzero and cannot publish completion metadata. Rerun Setup after resolving the
reported cause; preserve all partial runtimes, venvs, documents and logs.

## Evidence boundaries and targeted audit

Linux controls cover clean/cache-bearing provisioning and stable manifests,
post-inventory caches, source path/integrity negatives, bounded diagnostics,
partial/completed setup simulation, localhost/offline-launch simulation, and
existing selected-copy/no-clobber and session-bound delivery protections. The
final handoff and exact-head Hosted artifacts give the actual fresh commands,
results, timing and hashes; this document does not predeclare an unrun PASS.

CPython 3.12 selection, quoted CMD paths, LOCALAPPDATA/venv layout, local bundle
extraction, seed imports/temp/cache variables, exclusive installation metadata,
source/package drift, port 8502/health/browser/cleanup and C10's staged same-volume
`os.link()` were traced. No speculative ACL, launcher, UI or correction redesign
was added. Linux filesystem/model controls cannot settle native drive/case,
junction, wheel availability, CMD/browser/CTRL_BREAK, offline reboot or Word
behavior: each remains **NOT_VERIFIABLE** until the following native check.

## Owner-machine UAT (native Windows 10/11, Python 3.12)

Use a new folder, preserving `C:\Checker-W2-New` and all old installs/documents.
The Git commands below require Git only to acquire the source; daily Run does not.
Alternatively extract the exact reviewed GitHub commit ZIP into a new folder.
Do not CRLF-convert locked files. Compare `git rev-parse HEAD` with the exact
published SHA in the final handoff before continuing.

```bat
git clone -c core.autocrlf=false --single-branch --branch feat/checker/w2-windows-offline-compatibility https://github.com/alidagha/cementing-checker.git "%USERPROFILE%\Checker W2 UAT é"
cd /d "%USERPROFILE%\Checker W2 UAT é"
git rev-parse HEAD
ver
py -3.12 -c "import platform,sys; print(platform.platform(), platform.machine()); print(sys.version)"
py -3.12 -m py_compile checker_parser.py tools\provision.py
call Setup_Checker_Windows.cmd
echo Setup exit: %errorlevel%
py -3.12 -B -c "from tools.windows_checker import location,preflight; b,i,f=location(); p,r=preflight(i,f); print('install:',i); print('python:',p); print('runtime:',r)"
call Setup_Checker_Windows.cmd
```

Expected: first Setup completes only after Provision, Seed, runtime/source and
exact package verification, with exit 0; second Setup says SETUP_ALREADY_COMPLETE
and performs no dependency reinstall. Inventory/copy ignore the generated caches.
The diagnostic preflight command independently reruns source/package proof using
the installed interpreter. Record OS, Python architecture, reviewed SHA, output
and exit codes. The success marker retains WINDOWS_NATIVE_NOT_VERIFIED until the
Owner records acceptance; successful code execution does not certify itself.

For failure/retry acceptance, interrupt the first incomplete Setup with Ctrl+C
before completion, retain its files, then run Setup again. Record that prior
documents and partial runtime contents remain unchanged and the retry publishes
one verified installation.json pointing at a fresh runtime. Do not delete an
install or modify a lock to simulate recovery. If already completed, record
recovery NOT RUN rather than damaging it to obtain a test case.

Disconnect internet (including Wi-Fi/VPN) after setup, then:

```bat
call Run_Checker_Windows.cmd
```

In a second CMD window:

```bat
curl.exe --noproxy "*" --fail http://127.0.0.1:8502/_stcore/health
```

Expected health `ok`, browser at `http://127.0.0.1:8502`, no pip/Git/download or
Cementing App changes. Ctrl+C stops this Checker. Restart/reboot, remain offline,
repeat Run and health. Check that starting another instance refuses occupied port
8502 without stopping another program.

Use a synthetic independently sourced DOCX and complete independent inputs first.
Record the committed input review/current source receipt. Select only one proved
ordinary Yield or Sacks correction, give consent, and create/download a new copy.
Verify only the selected claim changed, the unselected discrepancy remains and
the original SHA256 is identical before/after:

```bat
certutil -hashfile "C:\path\to\synthetic-original.docx" SHA256
certutil -hashfile "C:\path\to\selected-new-copy.docx" SHA256
```

Use a fresh filename; never overwrite the original or another output. In browser
developer tools record the owning session's actual `/c10-copy/` POST 200. Replay
its proof from a distinct browser profile/session: 403 with no DOCX bytes. Change
the independent inputs/selection/consent, then replay the original request: 403.
Keep tokens/documents private. Do not replace this with a visible button check
or claim backend/Linux ASGI tests prove native browser delivery. Native Word,
authentic J01–J15/X01–X22 Goldens and untested configurations remain uncertified.

After exact-head Hosted A/B/C/regression review and recorded Owner-machine UAT,
the Independent Architect must review acceptance. PR remains open/unmerged;
any merge/release requires its separate decision.

---

# W2 Owner revision — ordinary Windows user filesystem behavior

**WINDOWS_NATIVE_NOT_VERIFIED — OWNER MACHINE UAT REQUIRED.**
This 15 November 2026 revision deliberately removes the W2-only NTFS/Win32
security framework. The dated report below is retained as historical evidence;
its custom ACL requirements and adversarial NTFS acceptance policy are superseded
by the Owner's single-user, local/offline deployment specification.

## Verified cause and bounded repair

Owner-machine UAT on NTFS C:, Python 3.12.10, exact head
`2449db71869219a9db2e5fd78bbc70cae524d81f` created the environment/runtime but
failed `UNSUPPORTED_WINDOWS_SECURITY`: BASE/INSTALL and runtime-path/NTFS passed,
RUNTIME_ACL failed (WinError 0), and installation.json was absent. This is
Owner-supplied native failure evidence, not a new Linux reproduction of Win32.
The installer created the runtime using ordinary pathlib permissions while
private_files.py required a bespoke owner-only DACL. The Owner rejected that
policy; no permission changes, administrator access, WSL or cleanup are required.

The entire private_files.py framework is removed. G07 uses ordinary exclusive
creation and retains session, revision, source/document hashes, directory bounds
and current-receipt checks. Windows C10 uses an exclusive temporary file, the
unchanged source-backed reparse/recompare, current input/source hashes and a
standard-library atomic no-clobber hard link into a **new** destination. It cleans
its temporary file on failure; it never edits the original or an existing output.
The pre-W2 POSIX descriptor-relative path is unchanged. No custom ACL, SID,
CreateFileW, filesystem permission gate or substitute platform-security framework
remains. This intentionally does not promise protection from a malicious process
running as the same Windows account or adversarial filesystem substitution races.

Setup reuses an existing partial venv when available and preserves every old
runtime/document. Without installation.json it provisions a fresh uniquely named
runtime, seeds and verifies it, then exclusively writes completion metadata.
A completed installation is verified/reused without reinstalling or silently
overwriting it. Source-bound install identities may differ across Checker
versions; older incomplete installations remain preserved and need no manual
cleanup. Failed attempts can leave preserved runtime directories; setup can be
run again without deleting them. Daily Run checks locked bytes/packages and only
starts approved c10_delivery.py at 127.0.0.1:8502, max upload 32 MB, telemetry off;
it does not install packages, invoke Git or fetch source.

All eleven accepted identities, upstream 143 resources/template, requirements51,
CI and schedule are unchanged relative to the reviewed W2 head. The three-wrapper
hash chain recorded in the historical note remains unchanged in this revision.
Ledger changes only mechanically align the changed G07 producer hashes/AST lines;
all scope, maturity and authentic-Golden counters remain unchanged.

## Local verification and simple Owner retest

Focused controls cover ordinary exclusive no-clobber creation, Windows-branch
stdlib correction/recheck failure/collision/changed-stage cleanup, interrupted
setup recovery without losing an old document, completed-setup reuse, code-drift
refusal, and offline repeated launch using subprocess argument lists with spaces.
These are Linux-hosted tests/simulations, **not native Windows success evidence**.
Final executed commands, actual root/phase counts, failures and durations are
reported against the new exact commit in the PR handoff. Historical passes below
are not substituted for this revision's required final Linux three-shard gates.

After obtaining the revised exact PR head in a separate Checker directory,
with CPython 3.12 installed, double-click in this order:

1. `Setup_Checker_Windows.cmd` — initial dependency setup may use internet.
   It automatically handles incomplete setup and preserves previous data.
2. Disconnect internet, then `Run_Checker_Windows.cmd` — confirm browser at
   `http://127.0.0.1:8502`, independent inputs/receipt and source findings.

Repeat offline Run after shutdown/reboot. Verify G06 previews and selected C10
Yield/Sacks copy, original-file invariance, current own-session download and
foreign/stale denial. No App environment, installation or port is changed.
No READY_OFFLINE, native Windows success or full feature acceptance is asserted
before Owner-machine UAT. Genuine J01–J15/X01–X22 Goldens/native Word parity remain
NOT_RUN; `whole_program_certification=false`. Seven exclusions remain zero credit.

All previous STOPs, clock overruns and unexplained gaps below remain historical
facts; this Owner revision does not retroactively make them compliant.

---

## Historical W2 verification report (superseded filesystem policy)

# W2 — WINDOWS_NATIVE_NOT_VERIFIED — OWNER MACHINE UAT REQUIRED

This is a compatibility **review candidate**, not a Windows-ready installation,
release or engineering acceptance. Native Windows 10/11, offline restart and NTFS
security/session parity have not been tested. No Windows runner is available.
The Owner permits publication for review after final Linux gates; merge still
requires independent Architect review and separately authorized Windows UAT.

Baseline: `ed12777809d0193eb54687b6ac6e1bb23c648755`.
Branch: `feat/checker/w2-windows-offline-compatibility`.
Base tree: `0cf6a7cfc2b35a311d6f22be44d011a6970baf40`.
No App installation, package environment, engine formula, template, UI control,
CI workflow, test schedule or delivery authorization policy was changed.

## Migration and security boundary

| Existing site | Preserved draft change | Evidence boundary |
|---|---|---|
| C02 slash-prefix trace | Resolved component containment, exact manifest membership and byte hash; shared by engineering, narrative and Golden trace consumers | Linux containment/alias/foreign-source negatives and original accepted numerical/source-call oracle; Windows path models are not native execution |
| C03/C04 embedded C02 SHA | Mechanically dependent pins and exactly three accepted lock entries | Original -> revised identities below; other eight accepted identities and all accepted tests unchanged |
| G07 POSIX-only exclusive/private operations | Shared private-file helper, preserving POSIX no-follow/exclusive behavior | Linux full regression; owner-only Win32 DACL/NTFS behavior not kernel-verified |
| C10 POSIX descriptor-relative publication | Existing POSIX branch retained; separate Win32 ancestor handles, identity/readback and handle-based no-replace publication | Linux real selected-copy/security plus protocol models; no native NTFS race-equivalence claim |
| Provisioning | Byte-preserving UTF-8/LF manifest and source-alias rejection | Local bundled 143-file provisioning and hash/blob checks; no source fetch |
| Setup/daily launch | Separate Checker venv/runtime; approved `c10_delivery.py`, loopback 8502, max upload 32 MB, telemetry disabled | CMD scripts and Windows setup/offline execution NOT_RUN |
| Final two isolation repairs retained | Reject unsafe setup destinations before filesystem writes; reject nonlocal Windows volumes before opening filesystem paths | Fresh actual-filesystem setup control and Win32 protocol-model negative; native Windows NOT_VERIFIABLE |

The source route remains independent UI inputs -> immutable G07 revision/receipt ->
existing C02–C09 wrappers -> unchanged pinned source -> physical DOCX findings.
G06 previews and selected C10 ordinary Yield/Sacks retain their existing scope.
Pure Mix Water, Solution, preparation water, explicit DV and independent Client
Requested Volume remain separate. Original DOCX is never overwritten.

The Windows backend is intended to require owner-only DACLs, local NTFS,
no-reparse ancestors, restrictive sharing, staged identity/byte checks and
`SetFileInformationByHandle` no-replace publication. A replaced staging identity
is refused rather than deleted as owned. Native sharing/ACL inheritance,
junction/reparse/parent races, hard-link aliases and complete adversarial cleanup
remain **NOT_VERIFIABLE**. Models cannot certify these OS guarantees; an
unsupported security precondition must fail closed.

## Final-byte Linux verification recovery

**FRESH PASS (Linux only): 810 unique roots / 2,430 complete phases**:
A272/816, B273/819, C265/795. All 802 baseline roots remain, with exactly one
unchanged whole-module owner and no orphan/duplicate roots. Every phase passed;
zero warnings, errors, skips or xfails. The unchanged strict native certifier
accepted the actual discovery and all three audit identities/order/phase sets.
Its authority is **LOCAL_ONLY_NOT_CERTIFICATION**, with local uncommitted identity;
this is not a Hosted certificate.

The full native modules include all **13 permanent guards**, the four W2
migration additions, accepted C01R–C04, C05–C10/G06/G07 siblings, ledger mutation
controls and both final isolation fixes. The cheap-first gate independently
passed 59 roots/177 phases, including the complete 17-test migration module,
27 ledger tests, original accepted C02 source-call oracle and C10 stale/protocol
negatives. Functional/test/ledger bytes stayed identical throughout the recovery;
only evidence documentation changed afterward and its affected migration/ledger,
identity, whitespace and export checks are publication prerequisites.

Product runtime: Linux CPython **3.12.14**, all **51 exact pinned packages**,
Streamlit 1.64.0; browser Chromium **154.0.8037.57**.
The unchanged Hosted workflow specifies Python 3.12.15. Local results are not
Hosted certification or evidence that native Windows wheels are available.

Commands ran in separately provisioned, Git-free private runtimes:

```text
python -B tools/provision.py --destination NEW_PRIVATE_DIRECTORY
python -B tools/provision.py --seed
python -B -m pytest -p no:cacheprovider -vv <unchanged whole-module shard paths> --audit-file PRIVATE_AUDIT
python -B tools/ci.py collect --evidence PRIVATE_EVIDENCE
python -B tools/ci.py run --shard A --evidence PRIVATE_EVIDENCE
sha256sum -- tools/test-schedule.json
```

The initial complete A/B/C execution passed every test, but A's local harness
module order differed from native discovery. The unchanged strict aggregator
correctly rejected that A audit. The first audit/log is retained unchanged;
A was rerun through `tools/ci.py run` rather than sorting or editing evidence.
B/C already matched native discovery. This was a local runner-order defect,
not a product failure and not a reason to relax certification.

Fresh Linux Chromium (one approved single-process loopback `c10_delivery.py`
instance) used real entered/committed independent inputs, native Hardware cells,
current source receipt, selected Yield correction and immutable original bytes.
It proved owner POST **200**, independently isolated foreign context **403**,
selection-change revocation **403**, source-admitted Procedure/read-only
narrative evidence and changed invalid input/stale download **403**.
Bodies were recorded privately before assertions and compared by exact hashes.
No URL, credential, customer document, raw operator payload or screenshot is
published. The synthetic original SHA256 was
`70a6e79dbc6cdac9017701b4208d0f45502cbac89b63763059d73c89f7d3f5c2`;
authorized corrected copy SHA256
`c896aeb00d53d8b44e694055097d1f69b5ae02be38b14ae267de6f0f0a70f874`.
Original bytes remained identical. This proves Linux component/session behavior,
not native Windows or authentic Word/Golden acceptance.

## Immutable identities and protected hash chain

Original source: `60dffefb8c941ad90cb7caba0992126a35803717`, all **143**
resources verified against existing SHA256/Git blobs.
Bundle SHA256:
`2aee7c402ae0b6849bef38b71e8646fb3a92f152a3f1de874c1e642b2dbf97a5`.
Template SHA256:
`a1128b0e9352e1dd7c8768eecc9335c50858356cee80ed33c0ec275e26c4d08b`.
Requirements SHA256:
`1150bfa58cbf8020eaa86e11e8034259830886dff1be832ad14151bb846b09b2`.
Schedule command, executed from checkout root:

```text
sha256sum -- tools/test-schedule.json
a3e1689ff764c4ae46798fe0b590f335c5c8e7b79b5ca8b3db73531114d10ba9  tools/test-schedule.json
```

Schedule/digest diff is empty. No module was added or rebalanced.

| Authorized accepted wrapper | Original SHA256 | Revised SHA256 |
|---|---|---|
| `c02/c02_engine.py` | `b3327b430b37df45421d81f6bed7087c381eca02cf66dc12b0df6f4262ede6bd` | `6a1d9d28cdeb1fc1125b2a951ba06141dd96fee9cc6db46a0e364d7a3846cd4e` |
| `c03/c03_source.py` | `aca286244e1909e9112f04c3e938c701bd47b5b4954897a0d365d0e918feeea0` | `85ac0146d521b3bf0c81d7ea8d8c10e9400adc814ec215d6830459b579113ca5` |
| `c04/c04_runtime.py` | `da9cefa372c771885d52ffeba02eb90477bfd82aa1bb218b35a4dc790dc65a68` | `75f941c67d299cb2faaa33f3c6960d37462805d14a13ce15be9a9a3d6d1c0b06` |

C02 attribution is the substantive accepted-wrapper change. C03 embeds C02's
new hash; C04 embeds both resulting hashes. All eight remaining accepted
identities and every existing accepted test/assertion retain original bytes.
Existing nonaccepted test bodies also remain unchanged; W2 tests are additions.
The ledger only aligns producer SHA/AST references: original 406 candidate
patterns, J01–J15, X01–X22, 330 applicability cells, maturity and zero authentic
verified-claim counts remain unchanged.

## Exact 19-path candidate

```text
README.md
Run_Checker_Windows.cmd
Setup_Checker_Windows.cmd
accepted.lock.json
c02/c02_engine.py
c03/c03_source.py
c04/c04_runtime.py
c10_corrections.py
docs/coverage/W2-windows-native-offline.md
docs/coverage/claim-coverage-ledger.v1.json
engineering_source.py
g07_report.py
golden_source.py
narrative_source.py
private_files.py
tests/test_c10.py
tests/test_migration.py
tools/provision.py
tools/windows_checker.py
```

All functional/test/ledger bytes were preserved from the stopped draft during
this recovery. Only README and this evidence note were updated to disclose final
verification and the Windows boundary. Private preflight backups, per-file
SHA256 attestations, original diffs, full audit/phase logs, failed attempts,
browser evidence and final export scan remain outside Git. An empty historical
ignored pytest log was privately preserved/relocated, not committed.
No private fixtures, expanded source, DOCX, credentials or runtime logs enter Git.
Native CMD files deliberately use CRLF; a CRLF-aware whitespace check and
intentional trailing-space negative distinguish line endings from actual errors.

## Owner-machine UAT — not yet executed

First publish/review this branch; use the **exact PR head**, byte-preserving source
files and local NTFS outside every App/Checker checkout runtime. Do not reuse or
modify Cementing App's Python environment, directories, launcher or port.
Existing CPython 3.12 and Windows 10/11 are prerequisites. The commands below
are UAT instructions, **not a READY_OFFLINE claim**.

From CMD in the downloaded exact Checker candidate directory (paths may contain
spaces or Unicode):

```bat
py -3.12 --version
call Setup_Checker_Windows.cmd
```

Initial dependency installation may require internet once. Verify all 51 exact
packages, local bundle/template checks and a newly created private Checker
runtime/venv. Do not overwrite an existing runtime or upgrade App packages.
Disconnect internet, then:

```bat
call Run_Checker_Windows.cmd
```

Confirm only `http://127.0.0.1:8502`, approved `c10_delivery.py`, upload limit
32 MB and telemetry disabled; no pip/Git/source fetch during launch.
Repeat after shutdown and reboot with network disconnected. Stop only this
Checker with Ctrl+C in its console.

Run the following using the setup-selected **Checker venv Python**, from its
Git-free private runtime; these must execute the actual native OS branch:

```text
python -B -m pytest -p no:cacheprovider -vv tests/test_c10.py::test_selected_copy_independent_red_green_and_unselected_discrepancy tests/test_c10.py::test_stale_forged_or_implicit_selection_never_writes tests/test_c10.py::test_recheck_failure_cleans_staged_copy
```

Also perform actual typed/commit/readback UI with independent source inputs,
synthetic positive and invalid/stale controls, source attribution, G06-A/B,
admitted Lab/Hardware and C08/C09, selected-only new-private-copy readback/recheck,
own-session POST 200 and foreign/stale 403 with zero unauthorized DOCX bytes.
Record original/download hashes privately. Test drive/UNC/prefix/traversal
lookalikes, outside-snapshot imports, symlink/junction/reparse and hard-link
substitution, input mutation during a run, output-parent/staging swaps and
existing output collision. Prove refusal before unauthorized output.
Linux mocks do not substitute for those native NTFS tests.

Every native Windows item above remains **NOT_RUN / NOT_VERIFIABLE** until actual
evidence exists. No native MS Word or production-Golden claim is made.

## Historical failures, clocks and continuation authority

- Initial W2: **35m54s total**, **23m41s verification** against 20m:
  original limit **NOT MET**. First focused run failed (29 passed/5 failed);
  corrected fixture/AST controls passed 34 plus the accepted oracle, not full
  regression. These failures are retained, not reclassified as Windows proof.
- Prior renewal: **3h29m02s**, including an unexplained **2h45m44s** interval.
  The gap is not treated as idle. Earlier 808 roots/2,424 phases and Linux
  browser 200/403 preceded the final two repairs and are historical only.
  Two focused repair controls alone did not provide final-byte clearance.
- Owner-authorized final-byte recovery starts **2026-11-14 11:56:27 UTC**.
  Absolute verification deadline **12:56:27 UTC**; publication/execution deadline
  **13:26:27 UTC**. All wall time, interruptions and harness failures count;
  every command/action is journaled privately and bounded by the remaining
  deadline. No prior clock was reset or made retroactively compliant.
- At evidence-note finalization **2026-11-14 12:40:31 UTC**,
  new continuously charged elapsed time is **44m04s**.
  Final document-coupled audits/publication follow within the same deadlines;
  the final handoff/action journal records actual completion time, not a reset.

No new product repair was made in this recovery. Original first/second control
attempts remain historical; the aggregation-order harness correction is retained
as a distinct fresh verification attempt. No native Windows campaign was run.

The review PR must state **HOSTED CI PENDING — NOT YET VERIFIED**. Codex stops
immediately after confirming PR URL and exact remote head: no Hosted CI polling,
merge, deployment or next Batch. Independent Architect exact-head diff/full
Hosted A/B/C + regression review and separately authorized native Windows
acceptance/Owner merge decision remain necessary.

Seven exclusions retain zero credit: cover/document control, Survey,
Centralizer, pore/fracture pressure, IOD, figures/schematics, attachments/TOC.
Hardware remains in scope.
`whole_program_certification=false`. All genuine J01–J15/X01–X22 Goldens and
native Microsoft Word parity remain **NOT_RUN**.
