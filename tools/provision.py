"""Build a fresh private runtime from the immutable Checker-local engine bundle."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]

# Exact reviewed public path set, shared by ZIP/checkout inventory and copying.
# ponytail: adding a release file requires updating this list; no Git is needed.
CANDIDATE_FILES = frozenset("""
.codex/skills/streamlit-browser-testing/SKILL.md
.github/workflows/checker-regression.yml
.gitignore
AGENTS.md
README.md
Run_Checker_Windows.cmd
Setup_Checker_Windows.cmd
accepted.lock.json
audit_report.py
c02/c02_compare.py
c02/c02_engine.py
c02/test_c02.py
c03/c03_source.py
c03/c03_water.py
c03/conftest.py
c03/test_c03.py
c04/c04_preview.py
c04/c04_runtime.py
c04/conftest.py
c04/test_c04.py
c05_fluids.py
c06_well.py
c07_lab.py
c08_summary.py
c09_procedure.py
c09_source.py
c10_corrections.py
c10_delivery.py
checker_engine/52f94bebaf1e37571db075784e53ffc8845a8f93.tar.gz
checker_parser.py
checker_ui.py
cement_program.py
comparison_records.py
conftest.py
docs/architecture/local-engine-bundle.md
docs/checkpoints/recovery-reference.md
docs/ci/native-test-runtime-policy.md
docs/codex_operative_card_v5_5_rev1.md
docs/coverage/R2A-inventory.md
docs/coverage/R2B-input-binding.md
docs/coverage/R2C-fluid-spacer.md
docs/coverage/R2D-lab-recipe.md
docs/coverage/R2E-hardware-placement.md
docs/coverage/R2F-ct-special-stage.md
docs/coverage/R2G-claim-reconciliation.md
docs/coverage/R2G2-narrative-proof.md
docs/coverage/W2-windows-native-offline.md
docs/coverage/claim-coverage-ledger.v1.json
docs/governance/authority.md
docs/handoffs/M00.md
docs/specifications/C10-safe-copy.md
docs/specifications/R4-audit-report.md
docs/specifications/CI01-event-policy.md
docs/specifications/bounded-contract.md
docs/specifications/c05.md
docs/specifications/c06.md
docs/specifications/c07.md
docs/specifications/c08-narrative.md
docs/specifications/c09-narrative.md
docs/specifications/g06a-client-volume.md
docs/specifications/g06b-dead-volume.md
docs/specifications/g07-ui-report.md
docs/uat/G03-admission-contract.md
docs/uat/cross-case-matrix.json
docs/uat/job-manifest.json
engineering_source.py
fluid_revision.py
fluid_revision_ui.py
g06a_client_volume.py
g06b_dead_volume.py
g07_report.py
golden_admission.py
golden_source.py
narrative_source.py
pytest.ini
requirements.txt
test_checker_parser.py
tests/test_c05.py
tests/test_c06.py
tests/test_c07.py
tests/test_c08.py
tests/test_c09.py
tests/test_c10.py
tests/test_g03_admission.py
tests/test_g06a.py
tests/test_g06b.py
tests/test_g07.py
tests/test_g08a4_preview.py
tests/test_g08a5_dv_preview.py
tests/test_g08a6_c10_ui.py
tests/test_g08a7_delivery.py
tests/test_migration.py
tests/test_r2a_coverage.py
tools/ci.py
tools/ci_progress.py
tools/provision.py
tools/public_scan.py
tools/test-schedule.json
tools/test-schedule.sha256
tools/tmp_factory.py
tools/windows_checker.py
upstream.lock.json
zero_regression_contract.md
""".strip().splitlines())
CACHE_DIRECTORIES = frozenset(('__pycache__', '.pytest_cache'))


def candidate_paths(root):
    """Prune ephemeral cache directories, never aliases or unknown content."""
    root = Path(root)
    if alias(root):
        raise ValueError('Candidate symlink prohibited')
    directories_expected = {str(parent) for name in CANDIDATE_FILES
                            for parent in PurePosixPath(name).parents if str(parent) != '.'}
    found = {}
    for directory, directories, names in os.walk(root, followlinks=False):
        for name in directories + names:
            if alias(Path(directory)/name):
                raise ValueError('Candidate symlink prohibited')
        for name in list(directories):
            relative = (Path(directory)/name).relative_to(root).as_posix()
            if name in CACHE_DIRECTORIES or relative == '.git':
                directories.remove(name)  # Exclude the complete subtree before entry.
            elif relative not in directories_expected:
                raise ValueError('Private/generated or unexpected candidate directory')
        for name in names:
            path = Path(directory)/name
            relative = path.relative_to(root).as_posix()
            if relative == '.git':
                continue  # A real worktree marker, checked for aliases above.
            if relative not in CANDIDATE_FILES or not path.is_file():
                raise ValueError('Private/generated or unexpected candidate file')
            found[relative] = path
    if set(found) != CANDIDATE_FILES:
        raise ValueError('Incomplete candidate source inventory')
    return [found[name] for name in sorted(found)]


def alias(path):
    path=Path(path)
    return path.is_symlink() or path.resolve()!=path.absolute()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verify_members(raw, lock):
    wanted = {x['path']: x for x in lock['files']}
    found = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        for member in archive:
            parts = PurePosixPath(member.name).parts
            if not parts or '..' in parts or member.name.startswith('/'):
                raise ValueError('Unsafe archive member')
            if member.isdir():
                continue
            name = '/'.join(parts[1:])
            if not member.isfile() or name not in wanted or name in found:
                raise ValueError('Unexpected/linked/duplicate source member')
            if member.size > 32*1024*1024 or sum(len(v) for v in found.values())+member.size > 32*1024*1024:
                raise ValueError('Expanded source archive too large')
            data = archive.extractfile(member).read()
            blob = hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
            if sha(data) != wanted[name]['sha256'] or blob != wanted[name]['git_blob']:
                raise ValueError('Pinned source bytes mismatch: '+name)
            found[name] = data
    if set(found) != set(wanted):
        raise ValueError('Incomplete pinned source')
    return found


def verify_candidate(root):
    for item in json.loads((root/'accepted.lock.json').read_text())['files']:
        if sha((root/item['path']).read_bytes()) != item['sha256']:
            raise ValueError('Accepted Checker identity mismatch: '+item['path'])


def bundled_source(root, lock):
    """Only the exact locally packaged pin is eligible; never fall back to network."""
    commit = lock['commit']
    if len(commit)!=40 or any(c not in '0123456789abcdef' for c in commit):
        raise ValueError('Invalid bundled source pin')
    folder = Path(root)/'checker_engine'
    name = commit+'.tar.gz'
    if alias(folder) or not folder.is_dir() or {p.name for p in folder.iterdir()}!={name}:
        raise ValueError('Missing/extra/symlinked local engine bundle')
    path = folder/name
    if alias(path) or not path.is_file() or path.stat().st_size>32*1024*1024:
        raise ValueError('Invalid local engine bundle')
    raw = path.read_bytes()
    return verify_members(raw, lock), sha(raw)


def create(destination):
    verify_candidate(ROOT)
    destination = Path(destination).absolute()
    # Never overwrite, follow links, or populate either ancestor or child of candidate.
    if destination.exists() or destination.is_symlink():
        raise ValueError('Runtime destination must be new')
    if destination.parent.resolve() != destination.parent:
        raise ValueError('Symlinked runtime parent')
    if destination.is_relative_to(ROOT) or ROOT.is_relative_to(destination):
        raise ValueError('Runtime must be separate from public candidate')
    if any((p/'.git').exists() for p in (destination.parent, *destination.parents)):
        raise ValueError('Runtime cannot be inside a Git worktree')
    lock = json.loads((ROOT/'upstream.lock.json').read_text())
    files, bundle_sha = bundled_source(ROOT, lock)
    sources = candidate_paths(ROOT)
    destination.mkdir()
    for source in sources:
        relative = source.relative_to(ROOT)
        if relative.parts[0] == 'checker_engine':
            continue  # Verified build input, not a second runtime source copy.
        if alias(source):
            raise ValueError('Candidate symlink prohibited')
        target = destination/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
    for name, data in files.items():
        target = destination/'snapshot'/name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o444)
    inventory = ''.join(x['sha256']+'  snapshot/'+x['path']+'\n' for x in lock['files'])
    if sha(inventory.encode()) != lock['snapshot_manifest_sha256']:
        raise ValueError('Accepted inventory ordering mismatch')
    (destination/'evidence').mkdir()
    (destination/'evidence/snapshot.sha256').write_bytes(inventory.encode('utf-8'))
    for group in ('', 'c02', 'c03', 'c04'):
        for folder in ('tmp','cache','fixtures','output','evidence'):
            (destination/group/folder).mkdir(parents=True, exist_ok=True)
    return {'runtime':str(destination), 'source_transport':'LOCAL_VERIFIED_BUNDLE',
            'archive_sha256':bundle_sha,'verified_source_files':len(files),
            'source_commit':lock['commit'],'template_blob':lock['template_blob']}


def seed():
    """Fresh runtime equivalents, NOT historical RED or accepted fixture byte parity."""
    verify_candidate(ROOT)
    if not (ROOT/'snapshot/master_template.docx').is_file():
        raise ValueError('Provision pinned runtime first')
    sys.path[:0] = [str(ROOT),str(ROOT/'c02'),str(ROOT/'c03'),str(ROOT/'c04')]
    from test_c02 import operator as neat, fixture
    from test_c03 import operator as recipe
    from c03_source import request
    from c04_runtime import call
    op = neat()
    (ROOT/'c02/fixtures/operator-neat.json').write_text(json.dumps(op,indent=2))
    fixture(ROOT/'c02/fixtures/independent-neat-claims.docx')
    red = ROOT/'c03/fixtures/red-baseline-equivalent.docx'
    request({'action':'render_fixture','operator':op,'docx':str(red),
             'fixture':{'Main':{'dead':5,'tank':'Mud Reserve Tanks'}}})
    inspected = request({'action':'inspect','operator':op,'docx':str(red)})
    (ROOT/'c03/evidence/red-baseline.json').write_text(json.dumps(inspected))
    gross = recipe()
    gross['slurries']['Main']['additives']=[{'Material Type':'Custom Powder','Name':'C03 Powder',
        'Physical State':'Powder','Mix Method':'In Mix Water','User Input':1,'Density':1.4}]
    request({'action':'render_fixture','operator':gross,'docx':str(ROOT/'c03/fixtures/red-gross.docx'),
             'fixture':{'Main':{'dead':5,'tank':'Mud Reserve Tanks'}}})
    main = recipe(mixed=True)
    # C04's cross-boundary symlink control needs this C03 fixture even when
    # shard C runs on a different machine. Use the unchanged source renderer.
    request({'action':'render_fixture','operator':main,
             'docx':str(ROOT/'c03/fixtures/mixed5.docx'),
             'fixture':{'Main':{'dead':5,'tank':'Mud Reserve Tanks'}}})
    doc = ROOT/'c04/fixtures/synthetic-main.docx'
    result = call({'action':'fixture','operator':main,'docx':str(doc),
                   'fixture':{'Main':{'dead':5,'tank':'Mud Reserve Tanks'}}})
    (ROOT/'c04/fixtures/operator-main.json').write_text(json.dumps(main,indent=2))
    (ROOT/'c04/fixtures/synthetic-main-source.json').write_text(json.dumps(result))
    (ROOT/'c04/fixtures/edit-main.json').write_text('{"slurry":"Main","corrected_dead_volume_bbl":10}')
    baseline = call({'action':'baseline','operator':main,'docx':str(doc)})
    (ROOT/'c04/evidence/c03-baseline.json').write_text(json.dumps(baseline))
    assert baseline['status']=='PARTIAL_FINDINGS_ONLY'
    print(json.dumps({'generated':'fresh synthetic runtime equivalents','historical_red':False,
                      'private_original_fixtures_copied':False,'c03_status':baseline['status']}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination')
    parser.add_argument('--seed',action='store_true')
    args=parser.parse_args()
    if args.seed:
        seed()
    elif args.destination:
        print(json.dumps(create(args.destination),indent=2))
    else:
        parser.error('Choose --destination NEW_DIRECTORY or --seed within provisioned runtime')
