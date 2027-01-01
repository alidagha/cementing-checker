"""Small mutation controls for source locking, public exclusion and CI admission."""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import tarfile
import pytest
from tools import ci,provision,public_scan

def certificate_fixture():
    schedule={'A':['test_a.py'],'B':['test_b.py'],'C':['test_c.py']}
    nodes=[m[0]+'::test_one' for m in schedule.values()]
    discovery={'nodeids':nodes,'exitstatus':0,'warnings':[]}
    shards={s:{'nodeids':[m[0]+'::test_one'],'exitstatus':0,'warnings':[],
        'reports':[{'nodeid':m[0]+'::test_one','phase':p,'outcome':'passed','xfail':False} for p in ('setup','call','teardown')]} for s,m in schedule.items()}
    return schedule,discovery,shards

def test_complete_native_routing_and_phase_evidence(tmp_path):
    s,d,r=certificate_fixture()
    assert ci.certify(d,r,s)['tests']==3
    for kind in ('gap','overlap','skip','phase','missing-shard','warning','drift'):
        ss,dd,rr=deepcopy((s,d,r))
        if kind=='gap':ss['A']=[]
        if kind=='overlap':ss['B']+=ss['A']
        if kind=='skip':rr['A']['reports'][1]['outcome']='skipped'
        if kind=='phase':rr['A']['reports'].pop()
        if kind=='missing-shard':rr.pop('C')
        if kind=='warning':rr['A']['warnings']=['warning']
        if kind=='drift':rr['A']['nodeids']=['test_a.py::unknown']
        with pytest.raises(ValueError):ci.certify(dd,rr,ss)
    progress_controls(tmp_path)


def progress_controls(tmp_path):
    """Real hook completion/TERM survival; diagnostic evidence never certifies tests."""
    import os
    import signal
    import shutil
    import subprocess
    import sys
    import time
    from tools.ci_progress import Journal, read_journal
    root = Path(__file__).resolve().parents[1]
    mini = tmp_path/'diagnostic-control'
    (mini/'tools').mkdir(parents=True)
    for name in ('conftest.py', 'tools/ci.py', 'tools/ci_progress.py', 'upstream.lock.json',
                 'accepted.lock.json', 'requirements.txt', 'tools/test-schedule.json'):
        shutil.copyfile(root/name, mini/name)
    identity = dict(ci.lock_identity(mini), head='a'*40, tree='b'*40, run='123', attempt='1')
    binding = {k:identity[k] for k in ('head', 'tree', 'run', 'attempt')}
    binding['shard'] = 'A'
    proof = mini/'proof.json'
    proof.write_text(json.dumps(identity))
    control = mini/'test_control.py'
    control.write_text("import time\ndef test_normal(): assert True\ndef test_terminated(): time.sleep(30)\n")
    # A nested control must not load the owning runtime's conftest as well as
    # its copied conftest. Make that isolation requirement location-independent.
    (tmp_path/'conftest.py').write_text(
        "def pytest_addoption(parser): parser.addoption('--audit-file')\n")
    env = dict(os.environ, GITHUB_ACTIONS='true', CHECKER_SHARD='A', CHECKER_TESTED_HEAD='a'*40,
               GITHUB_RUN_ID='123', GITHUB_RUN_ATTEMPT='1', CHECKER_CHECKOUT_PROOF=str(proof),
               PYTHONDONTWRITEBYTECODE='1')
    command = [sys.executable, '-B', '-m', 'pytest', '-p', 'no:cacheprovider',
               '--rootdir', str(mini)]
    isolated = [*command, '--confcutdir', str(mini)]
    env.pop('CHECKER_DIAGNOSTIC_FILE', None)
    unisolated = subprocess.run([*command, '-q', 'test_control.py::test_normal'],
        cwd=mini, env=env, capture_output=True, timeout=20)
    (mini/'unisolated.stdout').write_bytes(unisolated.stdout)
    (mini/'unisolated.stderr').write_bytes(unisolated.stderr)
    assert unisolated.returncode != 0
    assert b"option names {'--audit-file'} already added" in unisolated.stderr
    timings = {}
    for enabled in (False, True):
        journal = mini/'normal.jsonl'
        if enabled: env['CHECKER_DIAGNOSTIC_FILE'] = str(journal)
        else: env.pop('CHECKER_DIAGNOSTIC_FILE', None)
        started = time.monotonic()
        result = subprocess.run([*isolated, '-q', 'test_control.py::test_normal'],
            cwd=mini, env=env, capture_output=True, timeout=20)
        (mini/('normal-'+str(enabled)+'.stdout')).write_bytes(result.stdout)
        (mini/('normal-'+str(enabled)+'.stderr')).write_bytes(result.stderr)
        timings[str(enabled)] = time.monotonic()-started
        assert result.returncode == 0, 'Diagnostic normal-completion control failed'
    records = read_journal(journal, binding)
    assert [(r['phase'], r['edge']) for r in records if r['kind']=='phase'] == [
        (phase, edge) for phase in ('setup', 'call', 'teardown') for edge in ('start', 'finish')]
    assert any(r['kind']=='resources' and r['available'] for r in records)
    # Generous absolute overhead ceiling catches a broken sampler/fsync path, not host noise.
    assert timings['True']-timings['False'] < 2
    (tmp_path/'diagnostic-overhead.json').write_text(json.dumps(timings))
    raw = journal.read_bytes()
    for name, altered in [('malformed', b'not-json\n'), ('tampered', raw.replace(b'"seq":0', b'"seq":9', 1))]:
        bad = mini/(name+'.jsonl'); bad.write_bytes(altered)
        with pytest.raises((ValueError, KeyError)): read_journal(bad, binding)
    with pytest.raises(ValueError): read_journal(journal, dict(binding, attempt='2'))
    with pytest.raises(FileNotFoundError): read_journal(mini/'missing.jsonl', binding)
    privacy = mini/'privacy.jsonl'
    writer = Journal(privacy, binding)
    writer.phase(1, 'test_control.py::test_private[SECRET_INPUT_/private/location]', 'call', 'start')
    writer.close()
    assert b'SECRET_INPUT' not in privacy.read_bytes() and b'/private/location' not in privacy.read_bytes()
    # TERM the actual pytest process group after its fsynced in-flight call record.
    interrupted = mini/'interrupted.jsonl'; audit = mini/'unfinished-audit.json'
    env['CHECKER_DIAGNOSTIC_FILE'] = str(interrupted)
    child = subprocess.Popen([*isolated,
        '--audit-file', str(audit), '-q', 'test_control.py::test_terminated'], cwd=mini, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic()+15
        while time.monotonic() < deadline:
            # O_EXCL creates the file before Journal writes its first binding.
            if interrupted.exists() and interrupted.stat().st_size:
                seen = read_journal(interrupted, binding)
                if any(r['kind']=='phase' and r['phase']=='call' and r['edge']=='start' for r in seen): break
            time.sleep(.02)
        else: raise AssertionError('No native in-flight phase before deadline')
    finally:
        if child.poll() is None: os.killpg(child.pid, signal.SIGTERM)
        child.wait(timeout=5)
    seen = read_journal(interrupted, binding)
    assert child.returncode == -signal.SIGTERM and not audit.exists()
    assert [(r['phase'], r['edge']) for r in seen if r['kind']=='phase'][-1] == ('call', 'start')
    assert not any(r['kind']=='observer_stop' for r in seen)

def test_final_schedule_bytes_hash_and_mutation(tmp_path):
    (tmp_path/'tools').mkdir()
    raw=json.dumps(certificate_fixture()[0]).encode()
    schedule=tmp_path/'tools/test-schedule.json';schedule.write_bytes(raw)
    (tmp_path/'tools/test-schedule.sha256').write_text(hashlib.sha256(raw).hexdigest())
    assert ci.load_schedule(tmp_path)==certificate_fixture()[0]
    schedule.write_bytes(raw+b' ')
    with pytest.raises(ValueError,match='digest'):ci.load_schedule(tmp_path)

def archive(name='root/file.py',data=b'original',link=False):
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w:gz') as t:
        m=tarfile.TarInfo(name)
        if link:m.type=tarfile.SYMTYPE;m.linkname='/tmp/escape'
        else:m.size=len(data)
        t.addfile(m,None if link else io.BytesIO(data))
    return stream.getvalue()

def test_external_source_lock_and_archive_escape_fail_closed():
    data=b'original';lock={'files':[{'path':'file.py','sha256':hashlib.sha256(data).hexdigest(),
        'git_blob':hashlib.sha1(b'blob 8\0'+data).hexdigest()}]}
    assert provision.verify_members(archive(),lock)=={'file.py':data}
    for raw in (archive(data=b'changed'),archive('../escape'),archive(link=True),archive('root/extra.py')):
        with pytest.raises(ValueError):provision.verify_members(raw,lock)

def test_public_inventory_and_secret_private_controls(tmp_path):
    p=tmp_path/'readme.md';p.write_text('Fresh generic test text')
    assert public_scan.scan(tmp_path)[0]['classification'].startswith('PROPOSED PUBLIC')
    p.write_text('ghp_'+'x'*36)
    with pytest.raises(ValueError):public_scan.scan(tmp_path)
    p.write_text('ok');(tmp_path/'private.docx').write_bytes(b'not public')
    with pytest.raises(ValueError):public_scan.scan(tmp_path)

def test_accepted_source_and_test_identity():
    provision.verify_candidate(Path(__file__).resolve().parents[1])

def test_provision_never_overwrites_or_uses_candidate(tmp_path):
    with pytest.raises(ValueError,match='new'):provision.create(tmp_path)
    with pytest.raises(ValueError,match='separate'):provision.create(provision.ROOT/'new-child')


def copy_public_candidate(checkout):
    """Copy only the reviewed release paths out of the generated private runtime."""
    import shutil
    original=Path(__file__).resolve().parents[1]
    for name in sorted(provision.CANDIDATE_FILES):
        if name.startswith('checker_engine/'):continue
        target=checkout/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(original/name,target)


def add_actual_source_bundle(checkout):
    """All 143 unchanged locked bytes; fresh transport, never historical RED."""
    original=Path(__file__).resolve().parents[1]
    lock=json.loads((checkout/'upstream.lock.json').read_text());stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w:gz') as transport:
        for row in lock['files']:
            raw=(original/'snapshot'/row['path']).read_bytes()
            member=tarfile.TarInfo('pinned/'+row['path']);member.size=len(raw)
            transport.addfile(member,io.BytesIO(raw))
    path=checkout/'checker_engine'/(lock['commit']+'.tar.gz')
    path.parent.mkdir();path.write_bytes(stream.getvalue())
    return path

def test_provision_from_actual_git_checkout_excludes_only_git(tmp_path,monkeypatch):
    import shutil
    import subprocess
    checkout=tmp_path/'checkout';checkout.mkdir()
    template=tmp_path/'empty-template';template.mkdir()
    subprocess.run(['git','init','-q','--template='+str(template),'--initial-branch=fixture',str(checkout)],check=True)
    (checkout/'.git/private-marker').write_text('metadata must never be copied')
    original=Path(__file__).resolve().parents[1]
    copy_public_candidate(checkout)
    # A tiny independently hashed transport fixture exercises the real verifier;
    # hosted provisioning separately verifies every one of the 143 pinned files.
    data=b'original';manifest=hashlib.sha256(data).hexdigest()+'  snapshot/file.py\n'
    lock=json.loads((original/'upstream.lock.json').read_text())
    lock['files']=[{'path':'file.py','sha256':hashlib.sha256(data).hexdigest(),
                   'git_blob':hashlib.sha1(b'blob 8\0'+data).hexdigest()}]
    lock['snapshot_manifest_sha256']=hashlib.sha256(manifest.encode()).hexdigest()
    (checkout/'upstream.lock.json').write_text(json.dumps(lock))
    monkeypatch.setattr(provision,'ROOT',checkout)
    # The same independently hashed transport fixture is now Checker-local.
    bundle=checkout/'checker_engine'/(lock['commit']+'.tar.gz')
    bundle.parent.mkdir();bundle.write_bytes(archive())
    destination=tmp_path/'runtime'
    import socket
    import urllib.request
    attempts=[]
    def network_forbidden(*args,**kwargs):
        attempts.append(True)
        raise AssertionError('Local provisioning attempted network access')
    with monkeypatch.context() as denied:
        denied.setattr(urllib.request,'urlopen',network_forbidden)
        denied.setattr(socket.socket,'connect',network_forbidden)
        denied.setattr(socket,'getaddrinfo',network_forbidden)
        result=provision.create(destination)
    assert attempts==[]
    assert result['verified_source_files']==1
    assert (destination/'snapshot/file.py').read_bytes()==data
    assert not any('.git' in p.relative_to(destination).parts for p in destination.rglob('*'))
    assert not (destination/'checker_engine').exists()
    assert result['source_transport']=='LOCAL_VERIFIED_BUNDLE'
    provision.verify_candidate(destination)
    foreign=tmp_path/'foreign-worktree';(foreign/'.git').mkdir(parents=True)
    with pytest.raises(ValueError,match='Git worktree'):
        provision.create(foreign/'runtime')
    assert not (foreign/'runtime').exists()
    # Missing template/source, changed bytes, extra member, traversal and links
    # refuse before a destination is created, with no network fallback.
    original_bundle=bundle.read_bytes()
    for raw in (archive(data=b'changed'),archive('root/extra.py'),archive('../escape'),archive(link=True)):
        bundle.write_bytes(raw)
        rejected=tmp_path/'reject-bundle'
        with pytest.raises(ValueError):provision.create(rejected)
        assert not rejected.exists()
    bundle.unlink()
    with pytest.raises(ValueError):provision.create(tmp_path/'reject-missing')
    bundle.symlink_to(tmp_path/'outside')
    with pytest.raises(ValueError):provision.create(tmp_path/'reject-bundle-link')
    bundle.unlink();bundle.write_bytes(original_bundle)
    extra=bundle.parent/'unexpected';extra.write_text('extra')
    with pytest.raises(ValueError):provision.create(tmp_path/'reject-bundle-extra')
    extra.unlink()
    (checkout/'escape').symlink_to(tmp_path/'outside')
    with pytest.raises(ValueError,match='symlink'):provision.create(tmp_path/'reject-link')
    (checkout/'escape').unlink()
    (checkout/'.runtime').mkdir();(checkout/'.runtime/private').write_text('private generated data')
    with pytest.raises(ValueError,match='generated'):provision.create(tmp_path/'reject-generated')

def test_strict_hosted_identity_and_nonpassing_evidence_controls():
    s,d,r=certificate_fixture()
    identity={'head':'a'*40,'tree':'b'*40,'run':'123','attempt':'2','schedule':'c'*64,
              'source_lock':'d'*64,'accepted_lock':'e'*64,'requirements':'f'*64}
    d['identity']=deepcopy(identity)
    for shard in r.values():shard['identity']=deepcopy(identity)
    assert ci.certify(d,r,s,identity)['identity']==identity
    for key in identity:
        dd,rr=deepcopy((d,r));dd['identity'][key]='stale'
        for shard in rr.values():shard['identity'][key]='stale'
        with pytest.raises(ValueError):ci.certify(dd,rr,s,identity)
    for kind in ('missing-identity','duplicate-phase','xfail','setup-fail','teardown-fail'):
        dd,rr=deepcopy((d,r))
        if kind=='missing-identity':dd.pop('identity')
        elif kind=='duplicate-phase':rr['A']['reports'].append(deepcopy(rr['A']['reports'][0]))
        elif kind=='xfail':rr['A']['reports'][1]['xfail']=True
        elif kind=='setup-fail':rr['A']['reports'][0]['outcome']='failed'
        else:rr['A']['reports'][2]['outcome']='failed'
        with pytest.raises(ValueError):ci.certify(dd,rr,s,identity)

def test_artifact_manifest_checksum_allowlist_and_attempt_controls(tmp_path):
    identity={'head':'a'*40,'run':'123','attempt':'2'}
    for name in ('collection.json','A.json','source.json','environment.json'):
        (tmp_path/name).write_text('{}')
    ci.seal(tmp_path,'A',identity)
    assert ci.read_bundle(tmp_path,'A',identity)[1]['identity']==identity
    with pytest.raises(ValueError):ci.read_bundle(tmp_path,'A',dict(identity,attempt='1'))
    (tmp_path/'A.json').write_text('{"changed":true}')
    with pytest.raises(ValueError,match='checksum'):ci.read_bundle(tmp_path,'A',identity)
    (tmp_path/'A.json').write_text('{}');(tmp_path/'extra.json').write_text('{}')
    with pytest.raises(ValueError,match='Unexpected'):ci.read_bundle(tmp_path,'A',identity)
    (tmp_path/'extra.json').unlink();(tmp_path/'source.json').unlink()
    with pytest.raises(ValueError):ci.read_bundle(tmp_path,'A',identity)

def test_checkout_proof_uses_real_clean_git_head(tmp_path,monkeypatch):
    import shutil
    import subprocess
    checkout=tmp_path/'checkout';checkout.mkdir()
    template=tmp_path/'template';template.mkdir()
    def git(*args):
        return subprocess.check_output(['git','-C',str(checkout),*args],text=True).strip()
    git('init','-q','--template='+str(template),'--initial-branch=fixture')
    git('config','user.name','CI Fixture');git('config','user.email','fixture@example.invalid')
    root=Path(__file__).resolve().parents[1]
    names=[x['path'] for x in json.loads((root/'accepted.lock.json').read_text())['files']]
    names+=['accepted.lock.json','upstream.lock.json','requirements.txt','tools/test-schedule.json']
    for name in names:
        target=checkout/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,target)
    git('add','--',*names);git('-c','commit.gpgsign=false','commit','-qm','Synthetic checkout identity control')
    head=git('rev-parse','HEAD');proof=tmp_path/'proof.json'
    monkeypatch.setenv('CHECKER_TESTED_HEAD',head);monkeypatch.setenv('GITHUB_RUN_ID','123');monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')
    actual=ci.capture_checkout(checkout,proof)
    assert actual['head']==head and actual['tree']==git('rev-parse','HEAD^{tree}')
    monkeypatch.setenv('GITHUB_ACTIONS','true');monkeypatch.setenv('CHECKER_CHECKOUT_PROOF',str(proof))
    assert ci.execution_identity(checkout)==actual
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','3')
    with pytest.raises(ValueError):ci.execution_identity(checkout)
    monkeypatch.setenv('CHECKER_TESTED_HEAD','0'*40)
    with pytest.raises(ValueError,match='Checkout'):ci.capture_checkout(checkout,tmp_path/'rejected.json')


def test_ci01_workflow_event_and_dependency_structure():
    text=(Path(__file__).resolve().parents[1]/'.github/workflows/checker-regression.yml').read_text()
    assert text.split('permissions:',1)[0]==('name: checker-regression\non:\n'
        '  pull_request:\n    branches: [main]\n  push:\n    branches: [main]\n')
    fast=text.split('  fast-gate:\n',1)[1].split('  focused:\n',1)[0]
    focused=text.split('  focused:\n',1)[1].split('  regression:\n',1)[0]
    aggregate=text.split('  regression:\n',1)[1]
    for block in (fast,focused,aggregate):
        assert 'fetch-depth: 0' in block and 'python -B tools/ci.py checkout' in block
        assert 'test "$(git rev-parse HEAD)" = "$CHECKER_TESTED_HEAD"' in block
    assert 'pip install' not in fast and 'provision.py' not in fast and 'ci.py collect' not in fast
    assert "    if: github.event_name == 'pull_request'\n    needs: fast-gate\n" in focused
    assert 'fail-fast: false' in focused and 'shard: [A, B, C]' in focused
    assert '    if: always()\n    needs: [fast-gate, focused]\n' in aggregate
    assert 'CHECKER_NEEDS_JSON: ${{ toJSON(needs) }}' in aggregate
    assert aggregate.index('python -B tools/ci.py gate')<aggregate.index('actions/download-artifact@')
    # Every artifact/certificate step is PR-only; main cannot manufacture a certificate.
    for step in aggregate.split('      - ')[1:]:
        if 'download-artifact@' in step or 'ci.py certify' in step or 'upload-artifact@' in step:
            assert "if: github.event_name == 'pull_request'" in step
    assert 'native-${{ github.run_id }}-${{ github.run_attempt }}-*' in aggregate
    assert 'certificate-${{ github.run_id }}-${{ github.run_attempt }}' in aggregate


def test_ci01_event_and_dependency_gate_is_fail_closed():
    pr={'fast-gate':{'result':'success','outputs':{}},'focused':{'result':'success','outputs':{}}}
    main=deepcopy(pr);main['focused']['result']='skipped'
    assert ci.dependency_gate('pull_request','refs/pull/9/merge','main',pr)['mode']=='PR_FULL'
    actual=ci.dependency_gate('push','refs/heads/main','',main)
    assert actual['mode']=='MAIN_FAST_ONLY' and actual['full_regression_certified'] is False
    for event,ref,base in [('workflow_dispatch','refs/heads/main',''),('push','refs/heads/feature',''),
            ('push','refs/heads/main','main'),('pull_request','refs/heads/main','main'),
            ('pull_request','refs/pull/9/merge','develop'),('pull_request','refs/pull/no/merge','main')]:
        with pytest.raises(ValueError):ci.dependency_gate(event,ref,base,pr)
    for event,ref,base,valid in [('pull_request','refs/pull/9/merge','main',pr),('push','refs/heads/main','',main)]:
        for state in ('failure','cancelled','skipped','missing'):
            invalid=deepcopy(valid)
            if state=='missing':invalid.pop('fast-gate')
            else:invalid['fast-gate']['result']=state
            with pytest.raises(ValueError):ci.dependency_gate(event,ref,base,invalid)
        for state in ('failure','cancelled','missing','skipped' if event=='pull_request' else 'success'):
            invalid=deepcopy(valid)
            if state=='missing':invalid.pop('focused')
            else:invalid['focused']['result']=state
            with pytest.raises(ValueError):ci.dependency_gate(event,ref,base,invalid)
    for invalid in (None,[],{},dict(pr,unknown={'result':'success'}),dict(pr,focused=None)):
        with pytest.raises(ValueError):ci.dependency_gate('pull_request','refs/pull/9/merge','main',invalid)
    # A green aggregate dependency alone never substitutes for all three sealed test artifacts.
    schedule,discovery,shards=certificate_fixture();shards.pop('C')
    with pytest.raises(ValueError):ci.certify(discovery,shards,schedule)


def test_ci01_checkout_and_gate_cli_real_git_mutations(tmp_path):
    import os
    import shutil
    import subprocess
    import sys
    checkout=tmp_path/'checkout';checkout.mkdir();template=tmp_path/'template';template.mkdir()
    def git(*args):return subprocess.check_output(['git','-C',str(checkout),*args],text=True).strip()
    git('init','-q','--template='+str(template),'--initial-branch=fixture')
    git('config','user.name','CI Fixture');git('config','user.email','fixture@example.invalid')
    root=Path(__file__).resolve().parents[1]
    names=[x['path'] for x in json.loads((root/'accepted.lock.json').read_text())['files']]
    names+=['accepted.lock.json','upstream.lock.json','requirements.txt','tools/ci.py',
            'tools/test-schedule.json','tools/test-schedule.sha256']
    for name in names:
        p=checkout/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,p)
    def commit():
        git('add','--',*names);git('-c','commit.gpgsign=false','commit','-qm','Synthetic CI policy control')
        return git('rev-parse','HEAD')
    head=commit();proof=tmp_path/'checkout.json'
    env=dict(os.environ,GITHUB_ACTIONS='true',GITHUB_EVENT_NAME='push',GITHUB_REF='refs/heads/main',
        GITHUB_BASE_REF='',CHECKER_TESTED_HEAD=head,GITHUB_RUN_ID='123',GITHUB_RUN_ATTEMPT='2',
        CHECKER_CHECKOUT_PROOF=str(proof),PYTHONDONTWRITEBYTECODE='1')
    def run(action):
        return subprocess.run([sys.executable,'-B',str(checkout/'tools/ci.py'),action],cwd=checkout,
                              env=env,capture_output=True,text=True)
    assert run('checkout').returncode==0
    assert json.loads(proof.read_text())['head']==head
    env['CHECKER_TESTED_HEAD']='0'*40
    assert run('checkout').returncode!=0
    env['CHECKER_TESTED_HEAD']=head
    for name,reason in [(names[0],'Accepted source/test identity mismatch'),
                        ('accepted.lock.json','Accepted source/test identity mismatch'),
                        ('tools/test-schedule.json','Schedule final-byte digest mismatch')]:
        p=checkout/name;original=p.read_bytes()
        if name=='accepted.lock.json':
            lock=json.loads(original);lock['files'][0]['sha256']='0'*64;p.write_text(json.dumps(lock))
        else:p.write_bytes(original+b'\n')
        env['CHECKER_TESTED_HEAD']=commit();proof.unlink(missing_ok=True)
        rejected=run('checkout')
        assert rejected.returncode!=0 and reason in rejected.stderr and not proof.exists()
        p.write_bytes(original);env['CHECKER_TESTED_HEAD']=commit()
    assert run('checkout').returncode==0
    env.update(GITHUB_EVENT_NAME='pull_request',GITHUB_REF='refs/pull/9/merge',GITHUB_BASE_REF='main',
        CHECKER_NEEDS_JSON=json.dumps({'fast-gate':{'result':'success'},'focused':{'result':'success'}}))
    assert run('checkout').returncode==0
    gate=run('gate');assert gate.returncode==0 and json.loads(gate.stdout)['mode']=='PR_FULL'
    env['CHECKER_NEEDS_JSON']='{"fast-gate":{"result":"success"},"focused":{"result":"skipped"}}'
    assert run('gate').returncode!=0
    env.update(GITHUB_EVENT_NAME='push',GITHUB_REF='refs/heads/main',GITHUB_BASE_REF='')
    gate=run('gate');assert gate.returncode==0 and json.loads(gate.stdout)['full_regression_certified'] is False
    for value in ('{}','not-json','null'):
        env['CHECKER_NEEDS_JSON']=value
        assert run('gate').returncode!=0
    env['GITHUB_REF']='refs/heads/feature';assert run('checkout').returncode!=0


def test_w2_source_origin_is_pinned_component_contained_and_not_an_alias(tmp_path):
    import os
    import c10_corrections  # Existing bootstrap selects the actual private engine.
    from c02_engine import source_origin,SNAPSHOT
    genuine=SNAPSHOT/'phase_5_cement.py'
    assert source_origin(str(genuine))==genuine.resolve()
    for wrong in ['phase_5_cement.py',str(SNAPSHOT)+'-other/phase_5_cement.py',
                  str(SNAPSHOT/'../outside.py'),r'C:\outside\snapshot\phase_5_cement.py',
                  r'\\server\share\phase_5_cement.py']:
        assert source_origin(wrong) is None
    external=tmp_path/'outside.py';external.write_text('unverified = True\n')
    alias=SNAPSHOT/'w2-alias.py'
    try:
        alias.symlink_to(external)
        assert source_origin(str(alias)) is None
    finally:
        if alias.is_symlink():alias.unlink()
    link=SNAPSHOT/'w2-hard-link.py'
    try:
        os.link(external,link)
        assert source_origin(str(link)) is None  # Even a non-symlink unknown source is not pinned.
    finally:
        if link.exists():link.unlink()


def test_w2_standard_exclusive_creation_preserves_existing_bytes(tmp_path):
    import os
    from g07_report import exclusive_create
    folder=tmp_path/'ordinary permissions';folder.mkdir()
    p=folder/'original';fd=exclusive_create(p)
    with os.fdopen(fd,'wb') as out:out.write(b'unchanged')
    with pytest.raises(FileExistsError):exclusive_create(p)
    alias=folder/'alias';alias.symlink_to(p)
    with pytest.raises(FileExistsError):exclusive_create(alias)
    assert p.read_bytes()==b'unchanged'


def test_w2_setup_rejects_git_private_destination_before_any_environment_write(tmp_path,monkeypatch):
    """Real private filesystem/source validation; no native Windows claim or install."""
    from tools import windows_checker
    root=Path(__file__).resolve().parents[1]
    source=tmp_path/'source';source.mkdir()
    copy_public_candidate(source)
    lock=json.loads((source/'upstream.lock.json').read_text());bundle=io.BytesIO()
    with tarfile.open(fileobj=bundle,mode='w:gz') as archive:
        for row in lock['files']:
            raw=(root/'snapshot'/row['path']).read_bytes();info=tarfile.TarInfo('source/'+row['path']);info.size=len(raw);archive.addfile(info,io.BytesIO(raw))
    (source/'checker_engine').mkdir();(source/'checker_engine'/(lock['commit']+'.tar.gz')).write_bytes(bundle.getvalue())
    foreign=tmp_path/'foreign-checkout';(foreign/'.git').mkdir(parents=True);local=foreign/'LocalData';local.mkdir()
    monkeypatch.setattr(windows_checker,'ROOT',source);monkeypatch.setenv('LOCALAPPDATA',str(local))
    touched=[]
    def environment_write(*args):
        touched.append(True);raise RuntimeError('ENVIRONMENT_WRITE_REACHED_INSIDE_GIT')
    monkeypatch.setattr(windows_checker.venv.EnvBuilder,'create',environment_write)
    with pytest.raises(ValueError,match='PRIVATE_INSTALL_OUTSIDE_CHECKOUTS_REQUIRED'):
        windows_checker.setup()
    assert not touched and not (local/'CementingCheckerW2').exists()
    clean=tmp_path/'private-local';clean.mkdir();monkeypatch.setenv('LOCALAPPDATA',str(clean))
    with pytest.raises(RuntimeError,match='ENVIRONMENT_WRITE_REACHED_INSIDE_GIT'):
        windows_checker.setup()
    assert touched and (clean/'CementingCheckerW2').is_dir()


@pytest.mark.parametrize('interruption',['existing-runtime','failed-seed'])
def test_w2_incomplete_setup_recovers_without_deleting_data(tmp_path,monkeypatch,interruption):
    """Bootstrap simulation with real spaced paths; pinned-source guards are separate."""
    from tools import windows_checker as w
    source=tmp_path/'Checker source with spaces';source.mkdir()
    (source/'checker_ui.py').write_bytes(b'current checked source')
    files={'checker_ui.py':hashlib.sha256((source/'checker_ui.py').read_bytes()).hexdigest(),
           'checker_engine/pinned.tar.gz':'locked archive identity'}
    (source/'upstream.lock.json').write_text('{}')
    install=tmp_path/'Local App Data'/'Checker install';install.mkdir(parents=True)
    old=install/'runtime';old.mkdir();(old/'user document.docx').write_bytes(b'preserve user data')
    python=install/'python/Scripts/python.exe';python.parent.mkdir(parents=True);python.write_bytes(b'existing interpreter')
    monkeypatch.setattr(w,'ROOT',source);monkeypatch.setattr(w,'location',lambda:(install.parent,install,files))
    monkeypatch.setattr(provision,'verify_candidate',lambda root:None)
    monkeypatch.setattr(provision,'bundled_source',lambda root,lock:({},'verified by separate source controls'))
    calls=[];fail=[interruption=='failed-seed']
    def checked(args,code,**kwargs):
        calls.append((args,kwargs));assert not kwargs.get('shell',False)
        assert args[0]==str(python) and python.is_file()
        if '--destination' in args:
            runtime=Path(args[-1]);runtime.mkdir();(runtime/'checker_ui.py').write_bytes((source/'checker_ui.py').read_bytes())
        if '--seed' in args and fail[0]:
            fail[0]=False;raise ValueError('SOURCE_SEED_FAILED')
    monkeypatch.setattr(w,'run_checked',checked)
    if interruption=='failed-seed':
        with pytest.raises(ValueError,match='SOURCE_SEED_FAILED'):w.setup()
        assert not (install/'installation.json').exists()
        failed={p for p in install.glob('runtime-*')};assert len(failed)==1
    else:failed=set()
    w.setup();state=json.loads((install/'installation.json').read_text());runtime=Path(state['runtime'])
    assert state['schema']=='w2.2' and runtime!=old and runtime.parent==install
    assert not runtime in failed and all(p.exists() for p in failed)
    assert (old/'user document.docx').read_bytes()==b'preserve user data'
    assert w.preflight(install,files)==(python,runtime)
    state_bytes=(install/'installation.json').read_bytes();calls.clear();w.setup()
    assert (install/'installation.json').read_bytes()==state_bytes
    assert not any('pip' in args for args,_ in calls)  # Completed setup never reinstalls.
    calls.clear();w.preflight(install,files);assert len(calls)==1 and 'pip' not in calls[0][0]
    (runtime/'checker_ui.py').write_bytes(b'changed')
    with pytest.raises(ValueError,match='RUNTIME_CODE_DRIFT'):w.preflight(install,files)


def test_w2_daily_launch_is_offline_and_space_safe(tmp_path,monkeypatch):
    """Subprocess/health/browser simulation, not native CMD or Windows proof."""
    import subprocess,urllib.request
    from tools import windows_checker as w
    runtime=tmp_path/'runtime with spaces';runtime.mkdir()
    python=tmp_path/'python with spaces'/'python.exe';calls=[];opened=[]
    monkeypatch.setattr(w,'location',lambda:(tmp_path,tmp_path,{}))
    monkeypatch.setattr(w,'preflight',lambda install,files:(python,runtime))
    monkeypatch.setattr(subprocess,'CREATE_NEW_PROCESS_GROUP',512,raising=False)
    class Child:
        done=False
        def poll(self):return 0 if self.done else None
        def wait(self,**kwargs):self.done=True;return 0
    def popen(args,**kwargs):
        calls.append((args,kwargs));assert not kwargs.get('shell',False);return Child()
    monkeypatch.setattr(subprocess,'Popen',popen)
    class Health:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self):return b'ok'
    class LocalOnly:
        def open(self,url,**kwargs):
            assert url=='http://127.0.0.1:8502/_stcore/health';return Health()
    monkeypatch.setattr(urllib.request,'build_opener',lambda *args:LocalOnly())
    monkeypatch.setattr(w.webbrowser,'open',opened.append)
    # Use a real bind probe; no server or internet connection is opened by this control.
    w.launch();w.launch()
    assert len(calls)==2 and opened==['http://127.0.0.1:8502']*2
    for args,kwargs in calls:
        assert args[:6]==[str(python),'-B','-m','streamlit','run','c10_delivery.py']
        assert args[args.index('--server.address')+1]=='127.0.0.1'
        assert args[args.index('--server.port')+1]=='8502'
        assert args[args.index('--server.maxUploadSize')+1]=='32'
        assert args[args.index('--browser.gatherUsageStats')+1]=='false'
        assert not any(v in args for v in ('pip','git','install'))
        assert kwargs['cwd']==runtime and kwargs['env']['TMPDIR']==str(runtime/'tmp')


@pytest.mark.parametrize('cache',['__pycache__','tools/__pycache__',
                                 '.pytest_cache','tools/.pytest_cache'])
def test_w2_cache_after_inventory_keeps_exact_source_and_manifest(tmp_path,monkeypatch,cache):
    import py_compile
    import subprocess
    from tools import windows_checker as w
    checkout=tmp_path/'Checker source é with spaces';checkout.mkdir()
    copy_public_candidate(checkout);add_actual_source_bundle(checkout)
    monkeypatch.setattr(provision,'ROOT',checkout)
    files=w.source_files(checkout)
    assert len(files)==102
    assert hashlib.sha256(''.join(n+'\n' for n in sorted(files)).encode()).hexdigest()==(
        '8e7d7c358980bf6ecbe4d71e216d70701058386778d892fcfcf021e65c02cc33')
    clean=tmp_path/'clean';assert provision.create(clean)['verified_source_files']==176
    template=tmp_path/'empty-template';template.mkdir()
    subprocess.run(['git','init','-q','--template='+str(template),
                    '--initial-branch=fixture',str(checkout)],check=True)
    (checkout/'.git/private-marker').write_text('never copy checkout metadata')
    folder=checkout/cache
    if folder.name=='__pycache__':
        module=checkout/('tools/provision.py' if folder.parent.name=='tools' else 'checker_parser.py')
        py_compile.compile(str(module),doraise=True)
    else:
        (folder/'v/cache').mkdir(parents=True)
        (folder/'v/cache/nodeids').write_text('[]')
    assert folder.is_dir() and any(folder.rglob('*'))
    assert w.source_files(checkout)==files  # Cache appeared after inventory.
    cached=tmp_path/'cached';assert provision.create(cached)['verified_source_files']==176
    assert (cached/'evidence/snapshot.sha256').read_bytes()==(clean/'evidence/snapshot.sha256').read_bytes()
    for name in files:
        if not name.startswith('checker_engine/'):
            assert hashlib.sha256((cached/name).read_bytes()).hexdigest()==files[name]
            assert (cached/name).read_bytes()==(clean/name).read_bytes()
    assert not any(p.name in provision.CACHE_DIRECTORIES for p in cached.rglob('*'))
    assert not (cached/'.git').exists()
    assert folder.exists()  # Never clean up the candidate to force success.
    assert ci.source_proof(cached)['verified_files']==176


@pytest.mark.parametrize('unsafe',['.runtime/private','user document.docx','extra.py',
                                  'unrelated/secret.txt','empty-directory',
                                  '__pycache__','.pytest_cache','cache-link','source-link',
                                  'accepted-mutation','accepted-lock-mutation',
                                  'upstream-pin-mutation','bundle-mutation','missing-source'])
def test_w2_candidate_inverse_controls_fail_before_copy(tmp_path,monkeypatch,unsafe):
    from tools import windows_checker as w
    checkout=tmp_path/'candidate';checkout.mkdir()
    copy_public_candidate(checkout);bundle=add_actual_source_bundle(checkout)
    monkeypatch.setattr(provision,'ROOT',checkout)
    if unsafe=='empty-directory':(checkout/unsafe).mkdir()
    elif unsafe=='cache-link':
        outside=tmp_path/'outside';outside.mkdir()
        (checkout/'__pycache__').symlink_to(outside,target_is_directory=True)
    elif unsafe=='source-link':
        original=checkout/'checker_parser.py';outside=tmp_path/'outside.py'
        original.rename(outside);original.symlink_to(outside)
    elif unsafe=='accepted-mutation':
        name=json.loads((checkout/'accepted.lock.json').read_text())['files'][0]['path']
        with (checkout/name).open('ab') as out:out.write(b'\n# modified pinned source\n')
    elif unsafe=='accepted-lock-mutation':
        path=checkout/'accepted.lock.json';lock=json.loads(path.read_text())
        lock['files'][0]['sha256']='0'*64;path.write_text(json.dumps(lock))
    elif unsafe=='upstream-pin-mutation':
        path=checkout/'upstream.lock.json';lock=json.loads(path.read_text())
        lock['commit']='0'*40;path.write_text(json.dumps(lock))
    elif unsafe=='bundle-mutation':bundle.write_bytes(archive(data=b'changed'))
    elif unsafe=='missing-source':(checkout/'checker_ui.py').rename(tmp_path/'preserved-source.py')
    else:
        path=checkout/unsafe;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'private synthetic data')
    destination=tmp_path/'rejected-runtime'
    with pytest.raises(ValueError):provision.create(destination)
    assert not destination.exists()
    if unsafe not in ('accepted-mutation','accepted-lock-mutation','upstream-pin-mutation','bundle-mutation'):
        with pytest.raises(ValueError):w.source_files(checkout)


def test_w2_source_proof_portable_membership_and_integrity_negatives(tmp_path,monkeypatch):
    """Windows path semantics on Linux, explicitly not native Windows acceptance."""
    from pathlib import PureWindowsPath
    checkout=tmp_path/'source';checkout.mkdir()
    copy_public_candidate(checkout);add_actual_source_bundle(checkout)
    monkeypatch.setattr(provision,'ROOT',checkout)
    runtime=tmp_path/'runtime';provision.create(runtime)
    assert ci.source_proof(runtime)['verified_files']==176
    snapshot=runtime/'snapshot';native_rglob=Path.rglob
    class WindowsRelativeFile:
        def __init__(self,path):self.path=path
        def is_file(self):return self.path.is_file()
        def relative_to(self,root):return PureWindowsPath(self.path.relative_to(root).as_posix())
    def windows_relative_names(path,pattern):
        paths=native_rglob(path,pattern)
        return (WindowsRelativeFile(p) for p in paths) if path==snapshot else paths
    nested=next(x['path'] for x in json.loads((runtime/'upstream.lock.json').read_text())['files'] if '/' in x['path'])
    assert str(PureWindowsPath(nested))!=nested and PureWindowsPath(nested).as_posix()==nested
    with monkeypatch.context() as model:
        model.setattr(Path,'rglob',windows_relative_names)
        assert ci.source_proof(runtime)['verified_files']==176
    # Independent mutations retain membership, manifest, SHA, blob and alias checks.
    lock_path=runtime/'upstream.lock.json';lock_raw=lock_path.read_bytes()
    for kind in ('missing','extra','bytes','manifest','blob','symlink'):
        path=snapshot/nested;raw=path.read_bytes();path.chmod(0o644)
        manifest=runtime/'evidence/snapshot.sha256';manifest_raw=manifest.read_bytes()
        extra=snapshot/'unexpected.py'
        if kind=='missing':path.rename(tmp_path/'preserved')
        elif kind=='extra':extra.write_text('unexpected')
        elif kind=='bytes':path.write_bytes(raw+b'\n')
        elif kind=='manifest':manifest.write_bytes(manifest_raw+b'\n')
        elif kind=='blob':
            lock=json.loads(lock_raw)
            next(x for x in lock['files'] if x['path']==nested)['git_blob']='0'*40
            lock_path.write_text(json.dumps(lock))
        else:
            path.rename(tmp_path/'preserved');path.symlink_to(tmp_path/'preserved')
        with pytest.raises(ValueError):ci.source_proof(runtime)
        if kind in ('missing','symlink'):
            if path.is_symlink():path.unlink()
            (tmp_path/'preserved').rename(path)
        elif kind=='extra':extra.unlink()
        elif kind=='bytes':path.write_bytes(raw)
        manifest.write_bytes(manifest_raw);lock_path.write_bytes(lock_raw)
        assert ci.source_proof(runtime)['verified_files']==176


@pytest.mark.parametrize('failure',['exit','timeout'])
def test_w2_failed_subprocess_exposes_private_bounded_diagnostic(tmp_path,failure):
    import subprocess,sys
    from tools import windows_checker as w
    secret='SYNTHETIC_PRIVATE_CONTENT_NOT_FOR_CONSOLE'
    script="import sys,time;print('x'*100000);print("+repr(secret)+",flush=True);"+(
        "sys.exit(7)" if failure=='exit' else 'time.sleep(30)')
    with pytest.raises(ValueError) as caught:
        w.run_checked([sys.executable,'-B','-c',script],'SOURCE_SEED_FAILED',cwd=tmp_path,
                      timeout=5 if failure=='exit' else .5)
    reason=str(caught.value)
    assert 'SOURCE_SEED_FAILED' in reason and 'private diagnostic:' in reason
    assert ('exit=7' if failure=='exit' else 'exit=TIMEOUT') in reason
    assert secret not in reason and 'rerun Setup' in reason
    logs=list(tmp_path.glob('setup-diagnostic-*.log'));assert len(logs)==1
    assert secret.encode() in logs[0].read_bytes() and logs[0].stat().st_size<66000
    result=w.run_checked([sys.executable,'-B','-c','pass'],'SOURCE_SEED_FAILED',cwd=tmp_path)
    assert result.returncode==0 and list(tmp_path.glob('setup-diagnostic-*.log'))==logs


@pytest.mark.parametrize('mode',['valid','invalid','unrelated','wrong-code','wrong-path','dynamic-code','wrong-pin',
                                'opcode-disabled','caught-violation','nested'])
def test_sync_projection_guard_prevents_state_access_in_real_worker(tmp_path,mode):
    """Exact source code, independent access tripwire, no production state substitute."""
    import subprocess,sys
    script=r'''
import sys,types
import engineering_source
from test_c02 import operator
import c02_engine as engine
engine.reference(operator())
import phase_10_procedure as report
class Tripwire:
    accesses=0
    @property
    def session_state(self):
        self.accesses+=1
        raise AssertionError('Actual live state access reached')
tripwire=Tripwire(); report.st=tripwire
guard=engine.ProjectionIsolation()
mode=sys.argv[1]
if mode=='wrong-pin':engine.SOURCE_SHA='0'*40
if mode=='wrong-code':
    report._word_fluid_rows.__code__=report._word_fluid_rows.__code__.replace(co_firstlineno=1)
if mode=='wrong-path':
    report._word_fluid_rows.__code__=report._word_fluid_rows.__code__.replace(co_filename='unverified-source.py')
if mode=='dynamic-code':
    namespace={}
    exec(compile("def _word_fluid_rows(rows): return getattr(st, 'session_state')",report.__file__,'exec'),namespace)
    report._word_fluid_rows=types.FunctionType(namespace['_word_fluid_rows'].__code__,report.__dict__)
def trace(frame,event,arg):
    inside=engine.source_origin(frame.f_code.co_filename) is not None
    if inside or (event=='call' and frame.f_code.co_name=='_word_fluid_rows'):
        guard.check(frame,event)
        if mode=='opcode-disabled' and event=='call':frame.f_trace_opcodes=False
    return trace if inside else None
trace._projection_guard=guard
previous=sys.gettrace();trace_frame=sys._getframe();previous_opcodes=trace_frame.f_trace_opcodes
trace_frame.f_trace_opcodes=True
sys.settrace(trace);refused=False;result=None
try:
    if mode=='nested':
        engine.reference(operator())
        assert sys.gettrace() is trace
    if mode=='unrelated':report.synchronize_report_texts()
    else:
        rows=[{'name':'independent','duration_min':.01 if mode in ('invalid','caught-violation') else 1,
               'cumul_time_min':.01 if mode in ('invalid','caught-violation') else 1}]
        try:result=report._word_fluid_rows(rows)
        except RuntimeError:
            refused=True
            if mode=='caught-violation':result=report._word_fluid_rows([])
except RuntimeError:refused=True
finally:
    active=sys.gettrace() is trace
    trace_frame.f_trace_opcodes=previous_opcodes
    sys.settrace(previous)
    try:guard.finish(active)
    except RuntimeError:refused=True
assert sys.gettrace() is previous
assert tripwire.accesses==0
assert refused==(mode not in ('valid','nested'))
if not refused:assert result[0]['duration_str']=='00:01'
print('STATE_GUARD_CONTROL_PASS')
'''
    result=subprocess.run([sys.executable,'-B','-c',script,mode],cwd=Path(__file__).resolve().parents[1],
                          capture_output=True,text=True,timeout=60)
    (tmp_path/'worker.stdout').write_text(result.stdout)
    (tmp_path/'worker.stderr').write_text(result.stderr)
    assert result.returncode==0,result.stderr[-1500:]
    assert result.stdout.strip()=='STATE_GUARD_CONTROL_PASS'
    if mode=='invalid':
        unsafe=script.replace('guard.check(frame,event)','None  # deliberately disabled in private mutation control')
        mutation=subprocess.run([sys.executable,'-B','-c',unsafe,mode],
            cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=60)
        (tmp_path/'unsafe-control.stderr').write_text(mutation.stderr)
        assert mutation.returncode!=0 and 'Actual live state access reached' in mutation.stderr
