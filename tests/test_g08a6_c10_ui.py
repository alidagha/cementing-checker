"""Selective UI-copy transactions use original C10 and independently entered inputs."""
from copy import deepcopy
from io import BytesIO
import json
import pytest
from docx import Document
import g07_report as g
from test_c08 import operator as program_operator
from test_g07 import submitted


@pytest.fixture(scope='module')
def copy_control():
    # Reuse the accepted independent program inputs; no unused C09 Word render.
    program = program_operator('CSG 7"')
    inputs = submitted(program['cement_operator'])
    inputs['fluids'] = {'job_type':program['job_type'], 'mud_type':'WBM', 'fluids':deepcopy(program['fluids'])}
    inputs['hardware'] = {'job_type':program['job_type'], 'hardware':deepcopy(program['hardware'])}
    inputs['procedure'] = {'program':program, 'preparation':{'Main':{
        'tank_name':'Mud Reserve Tanks', 'dead_volume_bbl':5, 'surface_hardened_hours':8}},
        'well_geometry':{'version':1, 'type':'Vertical', 'td_m':1000}}
    s = g.PrivateSession(); source = s.folder/'source.docx'
    g.c04_runtime.call({'action':'fixture','operator':inputs['cement'],'docx':str(source),
        'fixture':{'Main':{'dead':5,'tank':'Mud Reserve Tanks'}}})
    original = source.read_bytes(); d = Document(BytesIO(original))
    data = next(t for t in d.tables if t.cell(0,0).text == 'Main Cement Slurry Data')
    blend = next(t for t in d.tables if t.cell(0,0).text == 'Main Cement Slurry Blend Data')
    data.rows[4].cells[1].text = '9.900 cuft/sk'; blend.rows[2].cells[3].text = '999.9 sks'
    stream = BytesIO(); d.save(stream); path = s.store('synthetic.docx', stream.getvalue())
    before = deepcopy(s.check(path, inputs))
    return s, path, before, source, original


@pytest.fixture(scope='module')
def proof(copy_control):
    s, path, before, _, _ = copy_control
    inspection = deepcopy(s.inspect_copy_proposals()); copies = {}
    for field in ('yield','sacks'):
        ids = [p['finding_id'] for p in inspection['proposal']['proposals'] if p['action']=='SELECTABLE' and p['field']==field]
        assert len(ids) == 1
        copies[field] = deepcopy(s.create_selected_copy(ids, True))
    return {'inspection':inspection, 'copies':copies}


@pytest.fixture
def checked(copy_control, proof):
    s, path, before, _, _ = copy_control
    s.result = deepcopy(before); s.document = path; s.revision = before['receipt']['revision']
    s.volume_preview = None; s.volume_request_sha = None; s.dv_preview = None; s.dv_request_sha = None
    s._clear_copy(); s.copy_proposal = deepcopy(proof['inspection'])
    return s, path, deepcopy(before)


def ids(proof, field):
    return [p['finding_id'] for p in proof['inspection']['proposal']['proposals'] if p['field']==field and p['action']=='SELECTABLE']


def retain_copy(s, value):
    s.copy_output = deepcopy(value); s.copy_choice_sha = value['receipt']['choice_sha256']


def test_explicit_selected_Yield_copy_uses_C10_and_keeps_other_claims(checked, copy_control, proof):
    from hashlib import sha256
    import zipfile
    s, path, before = checked; _, _, _, source, original = copy_control
    result = proof['copies']['yield']; retain_copy(s, result)
    after = result['transaction']['comparison_after']; rows = {f['field']:f for f in after['findings'] if f['field'] in ('yield','sacks')}
    assert rows['yield']['result']=='MATCH' and rows['yield']['raw_reported_text']=='1.818 cuft/sk'
    assert rows['sacks']['result']=='DISCREPANCY' and rows['sacks']['raw_reported_text']=='999.9 sks'
    assert result['transaction']['dependency_group_complete'] is False
    assert result['receipt']['output_sha256']==sha256(result['bytes']).hexdigest()
    assert s.current_created_copy(ids(proof,'yield'),True)==result and s.current()==before
    with zipfile.ZipFile(BytesIO(path.read_bytes())) as old, zipfile.ZipFile(BytesIO(result['bytes'])) as new:
        assert old.namelist()==new.namelist() and old.comment==new.comment
        assert [n for n in old.namelist() if old.read(n)!=new.read(n)]==['word/document.xml']
        assert old.read('word/document.xml').replace(b'9.900 cuft/sk',b'1.818 cuft/sk',1)==new.read('word/document.xml')
        for a,b in zip(old.infolist(),new.infolist()):
            assert (a.filename,a.date_time,a.extra,a.comment,a.external_attr,a.flag_bits)==(b.filename,b.date_time,b.extra,b.comment,b.external_attr,b.flag_bits)
    assert source.read_bytes()==original and 'output_path' not in result['transaction']
    assert not list((g.ROOT/'tmp').glob('g07-c10-*'))


def test_explicit_Sacks_copy_and_unselected_Yield_are_source_rechecked(checked, proof):
    s, path, before = checked; result=proof['copies']['sacks']; retain_copy(s,result)
    rows={f['field']:f for f in result['transaction']['comparison_after']['findings'] if f['field'] in ('yield','sacks')}
    assert rows['sacks']['result']=='MATCH' and rows['sacks']['raw_reported_text']=='154.4 sks'
    assert rows['yield']['result']=='DISCREPANCY' and rows['yield']['raw_reported_text']=='9.900 cuft/sk'
    assert result['transaction']['comparison_before']==before['results']['C03']['c02']
    assert s.current_created_copy(ids(proof,'sacks'),True)==result and s.current()==before


def test_no_implicit_selection_consent_or_unadmitted_transport(checked, proof, monkeypatch):
    import c10_corrections as c
    s, path, before=checked; y=ids(proof,'yield')
    def unexpected(*a):pytest.fail('Invalid selection/admission reached C10 transport')
    monkeypatch.setattr(c,'apply',unexpected);monkeypatch.setattr(c,'propose',unexpected)
    for selection,consent in (([],True),(None,True),(y,False),(y,None),(y,1),(y*2,True),(['forged'],True),([True],True)):
        retain_copy(s,proof['copies']['yield'])
        with pytest.raises(ValueError):s.create_selected_copy(selection,consent)
        assert s.copy_output is None and s.current()==before
    for kind in ('absent','incomplete','rejected','operator','c03','foreign'):
        s.result=deepcopy(before);s.document=path;s.copy_proposal=deepcopy(proof['inspection'])
        if kind=='absent':s.result=None
        elif kind=='incomplete':s.result['run_outcome']='INPUT_INCOMPLETE'
        elif kind=='rejected':s.result['receipt']['cement_admission']['status']='INPUT_REJECTED'
        elif kind=='operator':s.result['receipt']['inputs_snapshot']['cement']['slurries']['Main']['client_volume_bbl']=99
        elif kind=='c03':s.result['results']['C03']['status']='INPUT_REJECTED'
        else:
            alias=s.folder/'alias.docx';alias.symlink_to(path);s.document=alias
        if s.result is not None:
            s.result['report_id']=g.report_identity(s.result);s.result['receipt']['report_id']=s.result['report_id']
        with pytest.raises(ValueError):s.create_selected_copy(y,True)
        assert s.copy_output is None


def test_choice_consent_run_and_foreign_session_invalidate_copies(checked, proof):
    s,path,before=checked;y=ids(proof,'yield');other=ids(proof,'sacks')
    retain_copy(s,proof['copies']['yield'])
    assert s.current_created_copy(other,True) is None and s.current_created_copy(y,True) is None
    retain_copy(s,proof['copies']['yield'])
    with pytest.raises(ValueError):s.current_created_copy(y,False)
    assert s.current_created_copy(y,True) is None
    for kind in ('bytes','choice','receipt','proposal'):
        s.copy_proposal=deepcopy(proof['inspection']);retain_copy(s,proof['copies']['yield'])
        if kind=='bytes':s.copy_output['bytes']+=b'forged'
        elif kind=='choice':s.copy_output['receipt']['choice']['selected_ids']=other
        elif kind=='receipt':s.copy_output['receipt']['request']['session_id']='foreign'
        else:s.copy_proposal['proposal']['proposals'][0]['replacement']='forged'
        with pytest.raises(ValueError):s.current_created_copy(y,True)
        assert s.copy_output is None
    s.copy_proposal=deepcopy(proof['inspection']);retain_copy(s,proof['copies']['yield'])
    foreign=g.PrivateSession();foreign.result=deepcopy(before);foreign.document=path
    foreign.copy_proposal=deepcopy(proof['inspection']);retain_copy(foreign,proof['copies']['yield'])
    with pytest.raises(ValueError):foreign.current_created_copy(y,True)
    assert foreign.copy_output is None and s.current()==before
    assert s.invalidate('changed-independent-input') and s.copy_proposal is s.copy_output is None


def test_original_source_receipts_and_recheck_failures_cannot_enable_download(checked, proof, monkeypatch):
    import c10_corrections as c
    s,path,before=checked;y=ids(proof,'yield');original=path.read_bytes()
    def replay(value):
        def run(source,operator,selection,output):
            assert selection=={'schema':'c10.1','bindings':proof['inspection']['proposal']['bindings'],
                'selected':proof['copies']['yield']['transaction']['selected']}
            assert source.parent.parent==g.ROOT/'tmp' and source.stat().st_mode & 0o077==0
            assert source.parent.stat().st_mode & 0o077==0 and source.read_bytes()==original
            output.write_bytes(proof['copies']['yield']['bytes'])
            result=deepcopy(value);result['output_path']=str(output);return result
        return run
    for kind in ('preview','binding','before','selected','unselected','after','source','calls','hash','package','dependency'):
        bad=deepcopy(proof['copies']['yield']['transaction'])
        if kind=='preview':bad['transaction_status']='PREVIEW_ONLY'
        elif kind=='binding':bad['bindings']['source_sha']='forged'
        elif kind=='before':bad['comparison_before']['findings']=[]
        elif kind=='selected':bad['selected']=[]
        elif kind=='unselected':bad['unselected']=[]
        elif kind=='after':bad['comparison_after']['findings'][0]['result']='NOT_VERIFIABLE'
        elif kind=='source':bad['comparison_after']['reference']['slurries']={}
        elif kind=='calls':bad['comparison_after']['reference']['source_calls']=[]
        elif kind=='hash':bad['new_document_sha256']='forged'
        elif kind=='package':bad['unchanged_package_parts']=False
        else:bad['dependency_group_complete']=True
        monkeypatch.setattr(c,'apply',replay(bad))
        with pytest.raises(ValueError):s.create_selected_copy(y,True)
        assert s.copy_output is None and s.current()==before and path.read_bytes()==original
        assert not list((g.ROOT/'tmp').glob('g07-c10-*'))


def test_timeout_output_collision_symlink_and_cleanup_fail_closed(checked, proof, monkeypatch):
    from subprocess import TimeoutExpired
    from pathlib import Path
    import c10_corrections as c
    s,path,before=checked;y=ids(proof,'yield');original=path.read_bytes();factory=g.tempfile.mkdtemp
    def failed(*a):raise TimeoutExpired('/private/SECRET',120,stderr='SECRET-PAYLOAD')
    monkeypatch.setattr(c,'apply',failed)
    with pytest.raises(ValueError) as error:s.create_selected_copy(y,True)
    assert 'SECRET' not in str(error.value) and '/private/' not in str(error.value)
    for kind in ('collision','symlink'):
        def changed_directory(*a,**kw):
            folder=Path(factory(*a,**kw))
            if kw.get('prefix')=='g07-c10-':
                if kind=='collision':(folder/'selected-copy.docx').write_bytes(b'occupied')
                else:(folder/'input.docx').symlink_to(path)
            return str(folder)
        monkeypatch.setattr(g.tempfile,'mkdtemp',changed_directory)
        with pytest.raises(ValueError):s.create_selected_copy(y,True)
        assert s.copy_output is None and path.read_bytes()==original
        assert not list((g.ROOT/'tmp').glob('g07-c10-*'))
    monkeypatch.setattr(g.tempfile,'mkdtemp',factory)
    rmdir=Path.rmdir;left=[]
    def blocked(folder):
        if folder.name.startswith('g07-c10-'):left.append(folder);raise OSError('cleanup unavailable')
        return rmdir(folder)
    def valid(source,operator,selection,output):
        output.write_bytes(proof['copies']['yield']['bytes'])
        result=deepcopy(proof['copies']['yield']['transaction']);result['output_path']=str(output);return result
    monkeypatch.setattr(c,'apply',valid);monkeypatch.setattr(Path,'rmdir',blocked)
    try:
        with pytest.raises(ValueError):s.create_selected_copy(y,True)
        assert left and s.copy_output is None and s.current()==before
    finally:
        monkeypatch.setattr(Path,'rmdir',rmdir)
        for folder in left:assert not list(folder.iterdir());folder.rmdir()


def test_real_hidden_claim_is_manual_and_never_selected(checked, monkeypatch):
    import c10_corrections as c
    from docx.oxml import OxmlElement
    s,path,before=checked;d=Document(path)
    table=next(t for t in d.tables if t.cell(0,0).text=='Main Cement Slurry Data')
    table.rows[4].cells[1].paragraphs[0].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    stream=BytesIO();d.save(stream);other=g.PrivateSession();p=other.store('hidden.docx',stream.getvalue())
    # Physical C10 admission consumes cement only; optional unrelated adapters
    # are exercised on the complete positive sibling control, not repeated here.
    baseline=deepcopy(other.check(p,submitted(before['receipt']['inputs_snapshot']['cement'])))
    inspection=other.inspect_copy_proposals();manual=next(p for p in inspection['proposal']['proposals'] if p['field']=='yield')
    assert manual['action']=='MANUAL_CORRECTION_REQUIRED' and manual['replacement'] is None
    def unexpected(*a):pytest.fail('Manual item reached C10 apply')
    monkeypatch.setattr(c,'apply',unexpected)
    with pytest.raises(ValueError):other.create_selected_copy([manual['finding_id']],True)
    assert other.copy_output is None and other.current()==baseline


def test_actual_G06_previews_and_C09_message_survive_C10_transaction(checked, proof):
    s,path,before=checked
    a=deepcopy(s.preview_volume('Main',55));b=deepcopy(s.preview_dead_volume('Main',0))
    assert before['receipt']['C09_operator_sha256']==g.digest(before['receipt']['inputs_snapshot']['procedure'])
    assert before['results']['C09']['reference']['operator_input_sha256']==before['receipt']['C09_operator_sha256']
    result=s.create_selected_copy(ids(proof,'yield'),True)
    assert result['transaction']['transaction_status']=='COPY_CREATED' and s.current()==before
    assert s.current_volume_preview('Main',55)==a and s.current_dead_volume_preview('Main',0)==b
    assert s.current()['message']==before['message']


def test_resealed_copy_metadata_still_requires_current_source_and_run(checked, proof):
    s, _, before = checked
    for kind in ('request','bindings','status','output-hash','before'):
        retain_copy(s,proof['copies']['yield']);value=s.copy_output
        if kind=='request':value['receipt']['request']['session_id']='foreign'
        elif kind=='bindings':value['transaction']['bindings']['source_sha']='forged'
        elif kind=='status':value['transaction']['transaction_status']='PREVIEW_ONLY'
        elif kind=='output-hash':value['transaction']['new_document_sha256']='forged'
        else:value['transaction']['comparison_before']['findings']=[]
        value['receipt']['transaction_sha256']=g.digest(value['transaction'])
        value['copy_id']=g.digest({k:v for k,v in value.items() if k not in ('bytes','copy_id')})
        with pytest.raises(ValueError):s.current_created_copy(ids(proof,'yield'),True)
        assert s.copy_output is None and s.current()==before


def test_r3_new_source_cells_use_current_session_receipts_and_explicit_consent():
    from test_c10 import operator
    from c03.c03_source import request,HERE
    import tempfile
    from pathlib import Path
    from docx.oxml.ns import qn
    op=operator(additives=[{'Name':'R3 Dry','Material Type':'Custom Powder','Physical State':'Powder','Mix Method':'Dry Blend','User Input':2,'Density':2.5}])
    with tempfile.TemporaryDirectory(dir=HERE/'tmp',prefix='r3-g07-') as folder:
        source=Path(folder)/'source.docx';request({'action':'render_fixture','operator':op,'docx':str(source),'fixture':{'Main':{'dead':5,'tank':'Mud Reserve Tanks'}}});original=source.read_bytes();d=Document(source)
        for t in d.tables:
            for row in t.rows:
                cells=row.cells
                if t.cell(0,0).text=='Main Cement Slurry Data':
                    for i,c in enumerate(cells[:-1]):
                        if c.text=='Slurry Weight':next(cells[i+1]._tc.iter(qn('w:t'))).text='999.0 pcf'
                elif t.cell(0,0).text=='Main Cement Slurry Blend Data' and cells[1].text=='R3 Dry':next(cells[3]._tc.iter(qn('w:t'))).text='99999 lb'
        stream=BytesIO();d.save(stream);s=g.PrivateSession();path=s.store('source.docx',stream.getvalue());baseline=deepcopy(s.check(path,submitted(op)));inspection=s.inspect_copy_proposals();offers=[p for p in inspection['proposal']['proposals'] if p['action']=='SELECTABLE'];assert {p['field'] for p in offers}=={'density','field_additive'};ids=[p['finding_id'] for p in offers]
        for selection,consent in (([],True),(ids,False)):
            with pytest.raises(ValueError):s.create_selected_copy(selection,consent)
            assert s.copy_output is None
        result=s.create_selected_copy(ids,True);assert result['transaction']['dependency_group_complete'] is False and s.current()==baseline
        assert all(f['result']=='MATCH' for f in result['transaction']['comparison_after']['findings'] if f['field'] in ('density','field_additive'))
        other=g.PrivateSession();other.copy_output=deepcopy(result)
        with pytest.raises(ValueError):other.current_created_copy(ids,True)
        with pytest.raises(ValueError):s.current_created_copy([],True)
        assert s.copy_output is None and source.read_bytes()==original


from test_c10 import r3_source_control


def test_r3b_original_additives_current_session_copy(r3_source_control):
    path,op,source,original=r3_source_control
    s=g.PrivateSession();upload=s.store('original-grid.docx',path.read_bytes());before=deepcopy(s.check(upload,submitted(op)))
    inspection=s.inspect_copy_proposals();offers=[p for p in inspection['proposal']['proposals'] if p['action']=='SELECTABLE' and p['replacement'] in ('165.9','15.08 gal')]
    assert len(offers)==2
    chosen=[offers[0]['finding_id']]
    with pytest.raises(ValueError):s.create_selected_copy(chosen,False)
    result=s.create_selected_copy(chosen,True);assert result['transaction']['transaction_status']=='COPY_CREATED' and result['transaction']['dependency_group_complete'] is False
    after=result['transaction']['comparison_after']['findings'];key=g.digest(offers[0]['locator'])
    assert any(f['result']=='MATCH' and f['raw_reported_text']==offers[0]['replacement'] and g.digest(f['locator'])==key for f in after)
    assert any(f['result']=='DISCREPANCY' and f['raw_reported_text']==offers[1]['original_raw_text'] and f['locator']==offers[1]['locator'] for f in after)
    assert s.current()==before
    other=g.PrivateSession();other.copy_output=deepcopy(result)
    with pytest.raises(ValueError):other.current_created_copy(chosen,True)
    with pytest.raises(ValueError):s.current_created_copy([],True)
    assert s.copy_output is None and source.read_bytes()==original


from test_c10 import r3c_group_control


def test_r3c_current_group_receipt_and_forged_program_refused(r3c_group_control):
    s,path,op,prep,source,original,_,baseline=r3c_group_control;inspection=s.inspect_copy_proposals();group=inspection['proposal']['row_groups'][0];ids=group['required_ids']
    with pytest.raises(ValueError):s.create_selected_copy(ids,False)
    created=s.create_selected_copy(ids,True);assert created['transaction']['completed_additives_rows']==[group['group_id']]
    assert s.current()==baseline
    other=g.PrivateSession();other.copy_output=deepcopy(created)
    with pytest.raises(ValueError):other.current_created_copy(ids,True)
    # Resealing transport metadata cannot authenticate forged B4 source identity.
    value=deepcopy(created);value['transaction']['program_after']['reference']['source_module_sha256']['phase_5_cement.py']='0'*64
    value['receipt']['transaction_sha256']=g.digest(value['transaction']);value['copy_id']=g.digest({k:v for k,v in value.items() if k not in ('bytes','copy_id')});s.copy_output=value
    with pytest.raises(ValueError):s.current_created_copy(ids,True)
    assert s.copy_output is None and source.read_bytes()==original and s.current()==baseline


def audit_text(raw):
    doc=Document(BytesIO(raw))
    return '\n'.join([p.text for p in doc.paragraphs]+[c.text for t in doc.tables for row in t.rows for c in row.cells])


def test_r4_baseline_copy_projection_immutable_and_no_source_calls(checked,proof,monkeypatch,tmp_path):
    import audit_report as a
    import c10_corrections as c
    import engineering_source as source
    s,path,before=checked;original=path.read_bytes();snapshot=g.digest(before)
    def forbidden(*args,**kwargs):pytest.fail('Audit invoked engineering/source execution')
    monkeypatch.setattr(c,'propose',forbidden);monkeypatch.setattr(c,'apply',forbidden);monkeypatch.setattr(source,'request',forbidden)
    baseline=s.generate_audit();text=audit_text(baseline['bytes']);assert 'Original Program Review' in text and 'No corrections made' in text
    assert before['document_sha256'] not in text and before['report_id'] not in text
    assert 'V. Cementing Program' in text and 'Yield' in text and '9.900 cuft/sk' in text
    model=a.projection(before,s.copy_proposal,None,baseline['receipt']['generated_utc'])
    assert model['private']['report_id']==before['report_id'] and model['private']['original_sha256']==before['document_sha256']
    assert len(model['private']['judgments'])==sum(len(row['Judgments']) for row in before['rows'])
    assert all(item['disposition'] for item in model['private']['judgments'])
    assert 'Tubular and Casing Hardware' not in text
    with pytest.raises(ValueError):s.current_created_copy([],False)
    assert s.current_audit()==baseline  # ordinary no-selection rerun does not revoke baseline
    retain_copy(s,proof['copies']['yield']);copy=deepcopy(s.copy_output);artifact=s.generate_audit();text=audit_text(artifact['bytes'])
    assert 'Corrected Program Review' in text and 'Corrections made' in text and '1.818 cuft/sk' in text
    assert copy['receipt']['output_sha256'] not in text
    assert a.projection(before,s.copy_proposal,copy,artifact['receipt']['generated_utc'])['private']['copy_sha256']==copy['receipt']['output_sha256']
    assert 'Original finding — not rechecked after correction' in text and '999.9 sks' in text
    assert 'Outstanding discrepancies' in text and 'Laboratory Report' in text
    assert all(value not in text for value in ('PARTIAL_FINDINGS_ONLY','NOT_VERIFIABLE','UNIMPLEMENTED','SHA256','body_block','dependency_group_complete','C02','C10','W2 HOLD','Golden'))
    assert g.digest(s.current())==snapshot and s.copy_output==copy and path.read_bytes()==original
    assert all(value not in text for value in (s.session_id,str(s.folder)))
    for value,name in ((baseline,'baseline-audit.docx'),(artifact,'copy-audit.docx')):(tmp_path/name).write_bytes(value['bytes'])
    a.validate(artifact['bytes'],a.projection(before,s.copy_proposal,copy,artifact['receipt']['generated_utc']))


def test_r4_invalidation_failure_and_literal_bounds(checked,proof,monkeypatch):
    import audit_report as a
    s,_,before=checked
    with pytest.raises(ValueError):g.PrivateSession().generate_audit()
    initial=s.generate_audit();forged=deepcopy(initial);forged['bytes']+=b'bad';s.audit_output=forged
    with pytest.raises(ValueError):s.current_audit()
    assert s.audit_output is None
    sealed=s.generate_audit();bad=deepcopy(sealed);bad['receipt']['generated_utc']='2000-01-01T00:00:00+00:00';bad['audit_id']=g.digest(bad['receipt']);s.audit_output=bad
    with pytest.raises(ValueError):s.current_audit()
    retained=s.generate_audit();retain_copy(s,proof['copies']['yield'])
    with pytest.raises(ValueError):s.current_audit()
    current=s.generate_audit()
    with pytest.raises(ValueError):s.current_created_copy(ids(proof,'yield'),False)
    assert s.current_audit() is None
    assert a.literal(0)=='0' and a.literal(None)!='0' and a.literal('-')=='-' and a.literal('N/A')=='N/A'
    assert '\\u0001' in a.literal('literal\x01<cmd> & text')
    with pytest.raises(ValueError):a.literal('/workspace/private-file')
    raw=a.render({'schema':a.SCHEMA,'blocks':[{'paragraph':'Literal <script> & https://example.invalid text'}]})
    with pytest.raises(ValueError):a.validate(raw,{'blocks':[{'paragraph':'forged'}]})
    monkeypatch.setattr(a,'LIMIT',10)
    with pytest.raises(ValueError):s.generate_audit()
    assert s.audit_output is None and s.current()==before


def test_r4_group_audit_keeps_B4_authority_and_no_edit_member(r3c_group_control,tmp_path):
    s,path,op,prep,source,original,_,baseline=r3c_group_control;inspection=s.inspect_copy_proposals();group=inspection['proposal']['row_groups'][0]
    created=s.create_selected_copy(group['required_ids'],True);artifact=s.generate_audit();text=audit_text(artifact['bytes'])
    assert 'Cementing Program' in text and 'Other values in the selected material row were rechecked' in text
    assert 'C02' not in text and 'UNIMPLEMENTED' not in text and created['receipt']['output_sha256'] not in text
    import audit_report as a
    model=a.projection(baseline,inspection,created,artifact['receipt']['generated_utc'])
    assert model['private']['copy_sha256']==created['receipt']['output_sha256']
    assert model['private']['completed_additives_rows']==created['transaction']['completed_additives_rows']
    assert len(model['private']['judgments'])==sum(len(row['Judgments']) for row in baseline['rows'])
    assert all(e['disposition'] for e in model['private']['judgments'])
    raw_only=[e for e in model['private']['judgments'] if e['adapter']=='C02' and e['original']['result']=='UNIMPLEMENTED']
    assert raw_only and all(e['original']['result']=='UNIMPLEMENTED' for e in raw_only)
    assert '168.8' in text and '9999' in text and 'Corrected' in text
    assert 'Group Liquid' in text and '15.34 gal' in text and 'Original finding — not rechecked after correction' in text
    assert len(model['private']['selected_edits'])==3
    assert not any(e['parameter']=='(lbs or gal)/bbl' for e in model['private']['selected_edits'])
    assert s.current()==baseline and source.read_bytes()==original
    (tmp_path/'group-audit.docx').write_bytes(artifact['bytes'])


def test_r4_actual_incomplete_run_and_complete_literal_projection(tmp_path):
    import audit_report as a
    from test_c02 import fixture,operator
    from test_g07 import submitted
    s=g.PrivateSession();source=fixture(s.folder/'incomplete-control.docx');op=operator();op['slurries']['Main']['density_pcf']=None
    path=s.store('incomplete.docx',source.read_bytes());before=deepcopy(s.check(path,submitted(op)))
    assert before['run_outcome']=='INPUT_INCOMPLETE'
    artifact=s.generate_audit();text=audit_text(artifact['bytes']);assert 'Original Program Review' in text and 'The review is incomplete' in text and 'No corrections made' not in text
    assert 'Corrections made' not in text and 'INPUT_INCOMPLETE' not in text
    assert 'Engineering review required' in text or 'Further engineering review' in text
    assert 'not program approval' in text and 'SHA256' not in text
    model=a.projection(before,None,None,artifact['receipt']['generated_utc'])
    assert model['private']['report_id']==before['report_id']
    assert len(model['private']['judgments'])==sum(len(r['Judgments']) for r in before['rows'])
    assert all(e['disposition'] for e in model['private']['judgments'])
    assert s.current()==before and s.current_audit()==artifact
    with pytest.raises(ValueError):s.current_created_copy([],False)
    assert s.current_audit()==artifact
    s.invalidate('new-independent-input')
    assert s.current_audit() is None
    (tmp_path/'incomplete-audit.docx').write_bytes(artifact['bytes'])


def test_r4_engineering_projection_conflicts_and_template_boundary(checked,proof):
    import audit_report as a
    s,_,before=checked
    stamp='2026-12-30T00:00:00+00:00'
    row=next(row for row in before['rows'] if any(j['finding'].get('field')=='yield' for j in row['Judgments']))
    actual=next(j for j in row['Judgments'] if j['finding'].get('field')=='yield')
    model=a.projection(before,None,None,stamp)
    assert len(model['private']['judgments'])==sum(len(r['Judgments']) for r in before['rows'])
    # Adversarial projection-only shape, never source/session-admitted evidence:
    # preserve the actual numbers but introduce conflicting result judgments.
    conflict=deepcopy(before);target=next(r for r in conflict['rows'] if r['Judgments'][0]['finding'].get('locator')==actual['finding']['locator'])
    opposite=deepcopy(actual);opposite['finding']['result']='MATCH';target['Judgments'].append(opposite)
    shown=a.projection(conflict,None,None,stamp)
    text='\n'.join(b['paragraph'] if 'paragraph' in b else str(b['table']) for b in shown['blocks'])
    assert 'Conflicting findings' in text and actual['finding']['raw_reported_text'] in text
    assert len(shown['private']['judgments'])==len(model['private']['judgments'])+1
    hidden=deepcopy(before);target=next(r for r in hidden['rows'] if r['Judgments'][0]['finding'].get('locator')==actual['finding']['locator']);target['Status']+=' UI: NOT_VERIFIABLE'
    hidden_model=a.projection(hidden,None,None,stamp)
    refused=[e for e in hidden_model['private']['judgments'] if e['field']=='yield']
    assert len(refused)==1 and refused[0]['disposition']=='review'
    with pytest.raises(ValueError):a.projection(hidden,proof['inspection'],proof['copies']['yield'],stamp)
    duplicate_copy=deepcopy(proof['copies']['yield']);duplicate_copy['transaction']['selected']*=2
    with pytest.raises(ValueError):a.projection(before,proof['inspection'],duplicate_copy,stamp)
    unknown=deepcopy(before);target=next(r for r in unknown['rows'] if r['Judgments'][0]['finding'].get('locator')==actual['finding']['locator']);target['Judgments'][0]['finding']['field']='unknown_internal_label'
    mapped=a.projection(unknown,None,None,stamp)
    assert any(e['field']=='unknown_internal_label' and e['disposition']=='discrepancy' for e in mapped['private']['judgments'])
    assert 'Yield' in str(mapped['blocks']) and 'unknown_internal_label' not in str(mapped['blocks'])
    assert a._shown(0)=='0' and a._shown('')=='Blank' and a._shown('-')=='-' and a._shown('N/A')=='N/A'
    assert s.current()==before


def test_r4_same_name_rows_use_printed_material_identity(tmp_path):
    """Original source admission; distinct physical rows, no new correction scope."""
    import audit_report as a
    import c10_corrections as c
    from engineering_source import request
    from test_c02 import operator
    from docx.oxml.ns import qn
    op=operator(additives=[
        {'Name':'Shared Material','Material Type':'Custom Powder','Physical State':'Powder','Mix Method':'In Mix Water','User Input':1,'Density':1.4},
        {'Name':'Shared Material','Material Type':'Custom Liquid','Physical State':'Liquid','Mix Method':'In Mix Water','User Input':0.1,'Density':1.2}])
    s=g.PrivateSession();source=c.ROOT/'tmp'/('r4-same-name-'+s.session_id+'.docx')
    request('render_cement',{'cement_operator':op,'preparation':{'Main':{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':5}}},docx=str(source))
    original=source.read_bytes();doc=Document(source)
    table=next(t for t in doc.element.body if t.tag==qn('w:tbl') and c.text_of(t.findall(qn('w:tr'))[0])=='Main Cement Slurry Additives Data')
    rows=table.findall(qn('w:tr'))[2:];assert len(rows)==2
    identities=[[c.text_of(cell) for cell in row.findall(qn('w:tc'))[:3]] for row in rows]
    assert identities==[['1','Shared Material','Custom Powder'],['2','Shared Material','Custom Liquid']]
    for row,text in zip(rows,['9999','9999 gal']):
        texts=list(row.findall(qn('w:tc'))[3].iter(qn('w:t')));assert len(texts)==1;texts[0].text=text
    stream=BytesIO();doc.save(stream);path=s.store('same-name.docx',stream.getvalue());raw=path.read_bytes();input_sha=g.digest(op)
    baseline=deepcopy(s.check(path,submitted(op)));inspection=s.inspect_copy_proposals()
    offers=[p for p in inspection['proposal']['proposals'] if p['field']=='field_additive' and p['action']=='SELECTABLE']
    # The source admits both rows; existing C02 intentionally withholds same-name
    # correction authority. Distinct physical review items still need labels.
    assert offers==[]
    reference=baseline['results']['C03']['c02']['reference'];source_rows=reference['slurries']['Main']['additives']
    assert [[str(row['Item']),row['Name'],row['Material Type']] for row in source_rows]==identities
    findings=[f for f in baseline['results']['C03']['c02']['findings'] if f.get('field')=='field_additive']
    assert len(findings)==2 and all(f['result']=='NOT_VERIFIABLE' and f['mapping_state']=='AMBIGUOUS' for f in findings)
    assert len({g.digest(f['locator']) for f in findings})==2
    wrong=Document(path);row=wrong.element.body[findings[0]['locator']['body_block']].findall(qn('w:tr'))[findings[0]['locator']['row']]
    next(row.findall(qn('w:tc'))[2].iter(qn('w:t'))).text='Custom Liquid'
    with pytest.raises(ValueError):c.source_edit(wrong,findings[0],reference['slurries']['Main'])
    artifact=s.generate_audit();text=audit_text(artifact['bytes'])
    assert 'Shared Material (Material Type: Custom Powder)' in text
    assert 'Shared Material (Material Type: Custom Liquid)' in text
    assert '9999' in text and '9999 gal' in text and 'Corrections made' not in text
    model=a.projection(baseline,inspection,None,artifact['receipt']['generated_utc'])
    assert len(model['private']['judgments'])==sum(len(r['Judgments']) for r in baseline['rows'])
    # Match/review context retains the same printed identity, not only edited rows.
    contexts=[a._context(e['original'],next((r for r in baseline['original_records'] if r['locator']==e['locator']),None),a._vocabulary(),baseline['original_records'],['Main']) for e in model['private']['judgments'] if e['locator'] in [f['locator'] for f in findings]]
    assert {ctx['material_label'] for ctx in contexts if ctx}=={'Shared Material (Material Type: Custom Powder)','Shared Material (Material Type: Custom Liquid)'}
    # Projection-only untrusted printed-shape control: when Type cannot
    # distinguish rows, the actual printed Item can. No admission is claimed.
    same_type=deepcopy(baseline['original_records'])
    for record in same_type:
        if record['locator'].get('body_block')==findings[0]['locator']['body_block'] and record['locator'].get('column')==2 and record['locator'].get('row',0)>1:record['raw_text']='Custom Powder'
    assert a._material_label('Shared Material',['1','Shared Material','Custom Powder'],findings[0]['locator'],same_type)=='Shared Material (Item 1)'
    assert a._material_label('Shared Material',['2','Shared Material','Custom Powder'],findings[1]['locator'],same_type)=='Shared Material (Item 2)'
    assert a._material_label('Unique Material',['1','Unique Material','Custom Powder'],findings[0]['locator'],baseline['original_records'])=='Unique Material'

    assert s.current()==baseline and source.read_bytes()==original and path.read_bytes()==raw and g.digest(op)==input_sha
    (tmp_path/'same-name-review.docx').write_bytes(artifact['bytes'])


def test_revision_design_keeps_authenticated_check_copy_and_audit_separate(checked,proof):
    from fluid_revision import SessionRevision
    from test_g07 import revision_single
    s,path,before=checked
    copy=deepcopy(proof['copies']['yield']);retain_copy(s,copy)
    audit=s.generate_audit();original=path.read_bytes()
    model=SessionRevision.open(s,'independent-original.docx',original,revision_single())
    try:
        start=model.current(model.owner,model.head)
        assert model._check['check']==before['receipt']
        assert model._check['session_id']==s.session_id
        changed=deepcopy(start['inputs']);changed['fluids_config']['params']['Main']['volume']=12
        value=model.revise(model.owner,model.head,changed)
        assert value['source']['fluid_data']['Main']['volume']==12
        assert s.current()==before and s.current_created_copy(ids(proof,'yield'),True)==copy
        assert s.current_audit()==audit and path.read_bytes()==original
        unrelated=g.PrivateSession()
        with pytest.raises(ValueError):
            SessionRevision.open(unrelated,'arbitrary.docx',b'not a DOCX',changed)
        with pytest.raises(ValueError):model.current(unrelated.session_id,model.head)
        s.invalidate(g.digest({'new_check_inputs':True}))
        with pytest.raises(ValueError):model.current(model.owner,model.head)
        assert path.read_bytes()==original
    finally:model.close()


def test_revision_typed_ui_commits_native_draft_and_hides_stale_outputs():
    from streamlit.testing.v1 import AppTest
    script='''
from io import BytesIO
from docx import Document
import streamlit as st
import g07_report as g
import fluid_revision_ui as ui
if '_private' not in st.session_state:
    st.session_state['_private']=g.PrivateSession()
    stream=BytesIO();d=Document();d.add_heading('V. Cementing Program',1);d.save(stream)
    st.session_state['_original']=stream.getvalue()
class Upload(BytesIO):name='synthetic-independent.docx'
s=st.session_state['_private']
ui.render(s,s.source_catalog,Upload(st.session_state['_original']))
'''
    app=AppTest.from_string(script,default_timeout=90).run()
    def widget(kind,label):return next(x for x in getattr(app,kind) if x.label==label)
    def enter_main(volume):
        widget('multiselect','Design active fluids').set_value(['Main']).run()
        for label,value in [('Main — Programmed volume (bbl)',volume),('Main — Target density (pcf)',104.0),
                            ('Main — Dead Volume (bbl)',2.0),('Design BHCT (°F)',150.0),
                            ('Design total depth (m MD)',1000.0),('Design surface temperature (°F)',80.0),
                            ('Design BHST or temperature gradient',180.0)]:
            widget('number_input',label).set_value(value).run()
        for label,value in [('Main — Pump rate (bbl/min; source range syntax allowed)','2'),
                            ('Design Mud Weight (pcf; source range syntax allowed)','75')]:
            widget('text_input',label).set_value(value).run()
        for label,value in [('Main — Base cement','Cement G Delijan'),('Main — Mixing tank','Mud Reserve Tanks'),
                            ('Design well profile','Vertical'),('Design temperature source','BHST')]:
            widget('selectbox',label).select(value).run()
        widget('checkbox','Main — Explicit neat cement formulation').check().run()
    try:
        app.selectbox(key='revision:job').select('CSG 20"').run()
        app.selectbox(key='revision:mud').select('WBM').run()
        enter_main(50.0)
        assert not app.exception
        typed=deepcopy(app.session_state['revision:typed'])
        assert typed['fluids_config']['params']['Main']=={'volume':50.0,'pump_rate':'2','density':104.0}
        assert typed['cement_params']['Main']['cmt_sg_source']=='catalog'
        widget('button','Recalculate design').click().run()
        assert not app.exception
        assert not app.error, [x.value for x in app.error]
        model=app.session_state['revision:model'];value=model.current(model.owner,model.head)
        from fluid_revision import digest as revision_digest
        assert value['inputs']==typed
        assert value['input_sha256']==revision_digest(typed)
        assert value['source']['fluid_data']['Main']['volume']==50
        assert value['source']['slurries']['Main']['parameters']['cmt_sg_source']=='catalog'
        assert value['source']['slurries']['Main']['parameters']['cmt_sg']>0
        injected=deepcopy(typed);injected['cement_params']['Main']['cmt_sg']=999
        with pytest.raises(ValueError,match='source-owned'):model.revise(model.owner,model.head,injected)
        assert model.current(model.owner,model.head)==value
        assert any(x.value=='Calculated design draft' for x in app.success)
        assert app.session_state['_private'].current() is None
        assert all('Generate Word' not in x.label for x in app.button)
        widget('number_input','Main — Programmed volume (bbl)').set_value(55.0).run()
        assert not app.success and model.current(model.owner,model.head)==value
        widget('button','Recalculate design').click().run()
        assert not app.exception
        changed=model.current(model.owner,model.head)
        assert changed['source']['fluid_data']['Main']['volume']==55 and changed['parent']==value['revision']
        widget('checkbox','Main — Enter measured laboratory data').check().run()
        widget('button','Recalculate design').click().run()
        assert not app.exception and not app.error and app.success
        changed=model.current(model.owner,model.head)
        assert 'cement_lab_lots' not in changed['inputs']  # Untouched placeholders are not observations.
        assert not changed['source']['review_current']['Main']
        widget('number_input','Main — Target density (pcf)').set_value(None).run()
        widget('button','Recalculate design').click().run()
        assert not app.exception and not app.success
        assert model.current(model.owner,model.head)==changed
        app.selectbox(key='revision:job').select('CMT PLUG WITH CT').run()
        assert not app.exception and widget('multiselect','Design active fluids').value==[]
        assert 'revision:accepted' not in app.session_state
        with pytest.raises(ValueError):model.current(model.owner,model.head)
        enter_main(20.0)
        widget('button','Recalculate design').click().run()
        assert not app.exception and not app.error
        assert widget('selectbox','Design CT Main stage count').options==['2','3']
        widget('selectbox','Design CT Main stage count').select(2).run()
        widget('button','Recalculate design').click().run()
        ct=app.session_state['revision:model'];v=ct.current(ct.owner,ct.head)
        assert len(v['source']['ct_stages']['cement_bbl'])==2
        widget('number_input','Main — Programmed volume (bbl)').set_value(30.0).run()
        assert not app.success
        widget('button','Recalculate design').click().run()
        assert not app.exception and not app.error
        assert widget('selectbox','Design CT Main stage count').value is None
        widget('selectbox','Design CT Main stage count').select(3).run()
        widget('button','Recalculate design').click().run()
        assert len(ct.current(ct.owner,ct.head)['source']['ct_stages']['cement_bbl'])==3
    finally:
        if 'revision:model' in app.session_state:app.session_state['revision:model'].close()
