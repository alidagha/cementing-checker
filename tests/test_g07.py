"""Real source controls and pure/session presentation guards; browser proof is separate."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tempfile
import zipfile

from docx import Document
from docx.oxml import OxmlElement
import pytest
import g07_report as g


def submitted(op):
    return dict(job_type=op['job_type'],mud_type='WBM',active_fluids=op['active_fluids'],
        cement=deepcopy(op),fluids=None,hardware=None,lab=None,summary=None)


@pytest.fixture(scope='session')
def controls():
    op=json.loads((g.ROOT/'c02/fixtures/operator-neat.json').read_text())
    with tempfile.TemporaryDirectory(dir=g.ROOT/'c04/tmp',prefix='g07-control-') as folder:
        path=Path(folder)/'source.docx'
        g.c04_runtime.call({'action':'fixture','operator':op,'docx':str(path),
            'fixture':{'Main':{'dead':5,'tank':'Mud Reserve Tanks'}}})
        good=path.read_bytes();d=Document(path)
        table=next(t for t in d.tables if t.cell(0,0).text=='Main Cement Slurry Blend Data')
        table.rows[2].cells[3].text='999.9 sks';d.save(path)
        yield {'op':op,'good':good,'bad':path.read_bytes()}


def test_real_source_discrepancy_and_message_original_bytes_and_complete_evidence(controls):
    session=g.PrivateSession();path=session.store('independent.docx',controls['bad']);original=path.read_bytes()
    result=session.check(path,submitted(controls['op']))
    message=g.engineer_message(result)
    assert 'Main sacks: expected 154.4 sks.' in message and '999.9' not in message
    assert any('MATCH' in r['Status'] and r['Field']=='yield' for r in result['rows'])
    assert result['status']=='PARTIAL_FINDINGS_ONLY' and result['docx_written'] is result['word_modified'] is False
    assert path.read_bytes()==original and result['document_sha256']==sha256(original).hexdigest()
    assert result['results']['C03']['c02']['findings'] and result['original_records']
    assert all('NOT_RUN' in result['availability'][k] for k in ('C05','C06','C07','C08','C09','C10'))


def test_source_good_control_and_hidden_claim_cannot_produce_message(controls):
    s=g.PrivateSession();path=s.store('good.docx',controls['good']);r=s.check(path,submitted(controls['op']))
    assert 'No discrepancies detected in checks completed' in g.engineer_message(r)
    d=Document(path);t=next(t for t in d.tables if t.cell(0,0).text=='Main Cement Slurry Blend Data')
    p=t.rows[2].cells[3].paragraphs[0];p.runs[0].text='999.9 sks';p.runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    other=s.folder/'changed.docx';d.save(other)
    hidden=s.store('hidden.docx',other.read_bytes());r=s.check(hidden,submitted(controls['op']))
    assert 'expected 154.4' not in g.engineer_message(r)
    assert any('UI: NOT_VERIFIABLE' in row['Status'] for row in r['rows'])
    assert 'No discrepancies detected' not in r['message'] and 'manual review' in r['message']


@pytest.mark.parametrize('token',['-','N/A','not numeric','0','duplicate'])
def test_real_missing_malformed_zero_and_ambiguous_Word_claims(controls,token):
    s=g.PrivateSession();original=s.store('source.docx',controls['good']);d=Document(original)
    table=next(t for t in d.tables if t.cell(0,0).text=='Main Cement Slurry Blend Data')
    if token=='duplicate': table._tbl.addnext(deepcopy(table._tbl))
    else: table.rows[2].cells[3].text=token+' sks'
    changed=s.folder/'synthetic-mutation.docx';d.save(changed)
    path=s.store('mutation.docx',changed.read_bytes());r=s.check(path,submitted(controls['op']))
    sacks=[f for f in r['results']['C03']['c02']['findings'] if f['field']=='sacks']
    if token=='0':
        assert sacks[0]['result']=='DISCREPANCY' and 'expected 154.4 sks.' in g.engineer_message(r)
    else:
        assert all(f['result'] not in ('MATCH','DISCREPANCY') for f in sacks)
        assert 'expected 154.4 sks.' not in g.engineer_message(r)


@pytest.mark.parametrize('name,raw',[('bad.pdf',b'abc'),('../x.docx',b'abc'),('folder\\x.docx',b'abc'),
    ('bad.docx',b'not a zip'),('empty.docx',b''),('large.docx',b'x'*(g.LIMIT+1))])
def test_upload_name_size_actual_structure_rejected(name,raw):
    with pytest.raises((ValueError,OSError,RuntimeError,zipfile.BadZipFile)):
        g.PrivateSession().store(name,raw)


def test_session_isolation_symlink_traversal_and_stale_results(controls):
    a=g.PrivateSession();b=g.PrivateSession();assert a.folder!=b.folder
    path=a.store('a.docx',controls['good']);other=b.store('b.docx',controls['good'])
    assert a.folder.stat().st_mode & 0o077 == 0
    with pytest.raises(ValueError): b.check(path,{})
    alias=a.folder/'alias.docx';alias.symlink_to(other)
    with pytest.raises(ValueError): a.check(alias,{})
    with pytest.raises(ValueError): a.check(a.folder/'..'/a.folder.name/path.name,{})
    assert a.invalidate('revision-a') is True;a.result={'private':'session a'}
    assert not a.invalidate('revision-a') and a.result
    assert b.result is None and a.invalidate('revision-b') and a.result is None


def test_duplicate_and_overlapping_judgments_preserve_statuses_once(controls):
    f={'section':'cement','slurry':'Main','field':'sacks','locator':{'body_block':1},
        'raw_reported_text':'999.9 sks','source_rounded_expected':'154.4','unit':'sks','result':'DISCREPANCY'}
    rows=g.findings_table({'A':{'status':'PARTIAL_FINDINGS_ONLY','findings':[f,f]},'B':{'status':'PARTIAL_FINDINGS_ONLY','findings':[dict(f,result='NOT_VERIFIABLE')]}})
    assert len(rows)==1 and len(rows[0]['Judgments'])==2
    rows[0]['Message eligible']=True
    assert 'expected' not in g.engineer_message({'rows':rows,'run_outcome':'PARTIAL_FINDINGS_ONLY'})
    assert 'DISCREPANCY' in rows[0]['Status'] and 'NOT_VERIFIABLE' in rows[0]['Status']


@pytest.mark.parametrize('status',['NOT_VERIFIABLE','UNIMPLEMENTED','INPUT_REJECTED','MISSING','DASH','NA_PRINTED','AMBIGUOUS'])
def test_unknown_or_absent_tokens_never_become_discrepancy_message(status):
    f={'section':'cement','field':'unknown','result':status,'raw_reported_text':'0' if status=='MISSING' else status}
    rows=g.findings_table({'A':{'status':'PARTIAL_FINDINGS_ONLY','findings':[f]}})
    assert status in rows[0]['Status'] and g.engineer_message(rows).startswith('NOT_VERIFIABLE')


def test_english_labels_raw_provenance_and_exclusions():
    f={'section':'cement','field':'sacks','raw_reported_text':'نمونه','result':'UNIMPLEMENTED'}
    rows=g.findings_table({'A':{'status':'PARTIAL_FINDINGS_ONLY','findings':[f,dict(f,section='excluded')]}})
    assert len(rows)==1 and rows[0]['Word value'].isascii() and rows[0]['Judgments'][0]['finding']==f
    assert g.engineer_message(rows).isascii() and 'program is correct' not in g.engineer_message(rows)
    assert g.clean_rows([{'dose':0,'missing':None},{'dose':float('nan')},{'dose':''}])==[{'dose':0}]


def test_only_supplied_compatible_sections_execute_and_original_statuses_remain(controls):
    s=g.PrivateSession();p=s.store('source.docx',controls['good'])
    request=submitted(controls['op']);request['cement']=None
    request['fluids']={'job_type':'CSG 20"','fluids':{'Main':{'volume':50,'density':104,'pump_rate':5}}}
    result=s.check(p,request)
    assert set(result['results'])=={'C05'} and result['run_outcome']=='INPUT_INCOMPLETE'
    assert result['availability']['C02/C03'].startswith('INPUT_INCOMPLETE')
    assert 'No discrepancies detected' not in result['message']
    assert 'NOT_RUN' in result['availability']['C09']


def test_runtime_and_source_catalog_and_app_initial_state(monkeypatch):
    cat=g.catalog();assert len(cat['jobs'])==16 and cat['cement_names']
    assert 'Main' in cat['eligible']['CSG 20"']['WBM']
    monkeypatch.setenv('STREAMLIT_BROWSER_GATHER_USAGE_STATS','false')
    from streamlit.testing.v1 import AppTest
    from streamlit import config
    previous=config.get_option('browser.gatherUsageStats')
    try:
        config.set_option('browser.gatherUsageStats',False)
        app=AppTest.from_file(str(g.ROOT/'checker_ui.py'),default_timeout=30).run()
    finally: config.set_option('browser.gatherUsageStats',previous)
    assert not app.exception
    assert app.selectbox(key='job').value is None and app.selectbox(key='mud').value is None
    assert app.button[0].disabled
    assert any('PARTIAL_FINDINGS_ONLY' in caption.value for caption in app.caption)


def test_active_cement_missing_payload_is_explicitly_incomplete(controls):
    session=g.PrivateSession();path=session.store('source.docx',controls['bad'])
    request={'job_type':'CSG 20"','mud_type':'WBM','active_fluids':['Main'],
        'cement':None,'fluids':None,'hardware':None,'lab':None,'summary':None}
    result=session.check(path,request)
    assert result.get('run_outcome')=='INPUT_INCOMPLETE', 'Active cement silently skipped: '+str(result['availability'])
    assert 'C03' not in result['results']
    assert 'No discrepancies detected' not in result['message']
    assert result['receipt']['C02_status']=='NOT_RUN' and result['receipt']['cement_admission']['status']=='INPUT_INCOMPLETE'


def test_exact_empty_additives_source_receipt_and_run_identity(controls):
    s=g.PrivateSession();p=s.store('source.docx',controls['bad']);request=submitted(controls['op'])
    draft={'neat_confirmations':{'Main':True},'slurries':deepcopy(request['cement']['slurries'])}
    s.invalidate('submitted-revision');r=s.check(p,request,revision='submitted-revision',draft=draft)
    receipt=r['receipt'];f=receipt['sacks_findings'][0]
    assert receipt['cement_admission']['status']=='SOURCE_ADMITTED'
    assert receipt['cement_operator_sha256']==g.digest(controls['op'])
    assert receipt['submission_sha256']==g.digest(request) and receipt['inputs_snapshot']==request
    assert receipt['widget_snapshot']==draft
    assert receipt['document_sha256']==sha256(controls['bad']).hexdigest()
    assert f['mapping_state']=='IDENTIFIED' and f['result']=='DISCREPANCY'
    assert (f['source_rounded_expected'],f['raw_reported_text'],f['delta'],f['tolerance'])==('154.4','999.9 sks','845.5','1')
    assert r['report_id']==g.report_identity(r) and s.current() is r
    stored=json.loads((s.folder/('run-'+receipt['run_id']+'.json')).read_text());assert stored==r
    request['cement']['slurries']['Main']['client_volume_bbl']=55
    assert receipt['inputs_snapshot']['cement']['slurries']['Main']['client_volume_bbl']==50
    other=g.PrivateSession();other.result=r;other.document=p
    with pytest.raises(ValueError):other.current()
    assert s.invalidate('edited-revision') and s.current() is None


@pytest.mark.parametrize('mutation',['missing-value','missing-additives','invalid-number','wrong-job','extra-field','source-invalid'])
def test_active_cement_submission_schema_fails_closed(controls,mutation):
    s=g.PrivateSession();p=s.store('source.docx',controls['bad']);request=submitted(controls['op'])
    item=request['cement']['slurries']['Main']
    if mutation=='missing-value':item['cement_sg']=None
    elif mutation=='missing-additives':item['additives']=None
    elif mutation=='invalid-number':item['density_pcf']='104'
    elif mutation=='wrong-job':request['cement']['job_type']='CSG 24"'
    elif mutation=='source-invalid':item['density_pcf']=1
    else:item['invented_measurement']=0
    r=s.check(p,request)
    assert r['run_outcome'] in ('INPUT_INCOMPLETE','INPUT_REJECTED')
    assert 'C03' not in r['results'] and 'No discrepancies detected' not in r['message']
    if mutation=='source-invalid':
        assert r['receipt']['cement_source_attempted'] is True and r['receipt']['C02_status']=='INPUT_REJECTED'


def test_no_cement_applicability_and_zero_executed_coverage(controls):
    s=g.PrivateSession();p=s.store('source.docx',controls['good'])
    request={'job_type':'CSG 20"','mud_type':'WBM','active_fluids':['Displacement Fluid'],
        'cement':None,'fluids':None,'hardware':None,'lab':None,'summary':None}
    r=s.check(p,request)
    assert r['receipt']['cement_admission']['status']=='NOT_APPLICABLE'
    assert r['run_outcome']=='CHECK_NOT_RUN' and not r['completed_adapters']
    assert r['message'].startswith('CHECK_NOT_RUN')


def test_stale_submission_and_tampered_receipt_are_rejected(controls):
    s=g.PrivateSession();p=s.store('source.docx',controls['bad']);s.invalidate('current')
    with pytest.raises(ValueError):s.check(p,submitted(controls['op']),revision='stale')
    r=s.check(p,submitted(controls['op']),revision='current')
    r['receipt']['cement_operator_sha256']='0'*64
    with pytest.raises(ValueError):s.current()


def test_revision_binds_admission_and_neat_confirmation(controls):
    raw=controls['bad'];ready=submitted(controls['op']);missing=deepcopy(ready);missing['cement']=None
    draft={'neat_confirmations':{'Main':True},'slurries':deepcopy(ready['cement']['slurries'])}
    revision=g.submission_revision(raw,'a.docx',ready,draft)
    assert revision!=g.submission_revision(raw,'a.docx',missing,draft)
    altered=deepcopy(draft);altered['neat_confirmations']['Main']=False
    assert revision!=g.submission_revision(raw,'a.docx',ready,altered)
    assert revision!=g.submission_revision(controls['good'],'a.docx',ready,draft)


def test_noncement_rejected_adapter_is_not_zero_completed_success(controls):
    s=g.PrivateSession();p=s.store('source.docx',controls['good'])
    request={'job_type':'CSG 20"','mud_type':'WBM','active_fluids':['Displacement Fluid'],'cement':None,
        'fluids':{'job_type':'CSG 20"','fluids':{'Displacement Fluid':{'volume':10,'density':75,'pump_rate':0}}},
        'hardware':None,'lab':None,'summary':None}
    r=s.check(p,request)
    assert r['receipt']['cement_admission']['status']=='NOT_APPLICABLE'
    assert r['run_outcome']=='INPUT_REJECTED' and not r['completed_adapters']
    assert r['message'].startswith('INPUT_REJECTED') and 'No discrepancies detected' not in r['message']


def test_ui_main_only_persistence_and_incomplete_lead_blocks_run(controls,monkeypatch):
    # AppTest has no uploader interaction. Supply only that transport prerequisite;
    # all engineering inputs use the real widgets, without session-state injection.
    from io import BytesIO
    import streamlit as st
    from streamlit import config
    from streamlit.testing.v1 import AppTest
    upload=BytesIO(controls['bad']);upload.name='independent.docx'
    monkeypatch.setattr(st,'file_uploader',lambda *args,**kwargs:upload)
    previous=config.get_option('browser.gatherUsageStats')
    try:
        config.set_option('browser.gatherUsageStats',False)
        app=AppTest.from_file(str(g.ROOT/'checker_ui.py'),default_timeout=30).run()
        app.selectbox(key='job').select('CSG 20"').run()
        app.selectbox(key='mud').select('WBM').run()
        active=app.multiselect(key='active:CSG 20":WBM')
        active.select('Main').run()
        assert app.button[0].disabled, 'Run Check admits an incomplete active cement formulation'
        prefix='CSG 20":Main:'
        app.number_input(key=prefix+'volume').set_value(50.0)
        app.number_input(key=prefix+'density').set_value(104.0)
        app.selectbox(key=prefix+'base').select('Cement G Delijan')
        app.number_input(key=prefix+'sg').set_value(3.2)
        app.checkbox(key=prefix+'neat').check().run()
        assert not app.exception and not app.button[0].disabled
        app.run()
        assert app.multiselect(key='active:CSG 20":WBM').value==['Main']
        committed=json.loads(next(c.value for c in app.code if '"revision"' in c.value))
        assert committed['inputs']['active_fluids']==['Main']
        assert committed['inputs']['cement']['slurries']['Main']['additives']==[]
        app.button[0].click().run()
        assert not app.exception
        assert app.session_state['_private'].result['receipt']['cement_admission']['status']=='SOURCE_ADMITTED'
        assert app.text_area(key='engineer_message').value.startswith('Your program contains')
        app.multiselect(key='active:CSG 20":WBM').select('Lead').run()
        assert app.button[0].disabled
        assert app.session_state['_private'].result is None
        assert not any(t.key=='engineer_message' for t in app.text_area)
        committed=json.loads(next(c.value for c in app.code if '"revision"' in c.value))
        assert committed['inputs']['active_fluids']==['Main','Lead'] and committed['inputs']['cement'] is None
        assert committed['draft']['slurries']['Lead']['client_volume_bbl'] is None
        lead='CSG 20":Lead:'
        app.number_input(key=lead+'volume').set_value(50.0)
        app.number_input(key=lead+'density').set_value(104.0)
        app.selectbox(key=lead+'base').select('Cement G Delijan')
        app.number_input(key=lead+'sg').set_value(3.2)
        app.checkbox(key=lead+'neat').check().run()
        assert not app.button[0].disabled
        app.button[0].click().run()
        assert not app.exception
        result=app.session_state['_private'].result
        assert set(result['results']['C03']['c02']['reference']['slurries'])=={'Main','Lead'}
        assert result['receipt']['inputs_snapshot']['active_fluids']==['Main','Lead']
        app.multiselect(key='active:CSG 20":WBM').unselect('Lead').run()
        assert not app.button[0].disabled
        assert app.session_state['_private'].result is None
        assert not any(t.key=='engineer_message' for t in app.text_area)
        assert app.number_input(key=prefix+'volume').value==50.0
        assert app.multiselect(key='active:CSG 20":WBM').value==['Main']
    finally:config.set_option('browser.gatherUsageStats',previous)


def test_complete_eligible_main_and_lead_are_both_source_checked(controls):
    s=g.PrivateSession();p=s.store('independent.docx',controls['bad'])
    request=submitted(controls['op']);request['active_fluids']=['Main','Lead']
    request['cement']['active_fluids']=['Main','Lead']
    request['cement']['slurries']['Lead']=deepcopy(request['cement']['slurries']['Main'])
    r=s.check(p,request)
    assert r['receipt']['cement_admission']['status']=='SOURCE_ADMITTED'
    assert r['receipt']['cement_admission']['roles']==['Main','Lead']
    assert set(r['results']['C03']['c02']['reference']['slurries'])=={'Main','Lead'}
    assert r['receipt']['inputs_snapshot']==request
    assert r['receipt']['C02_status']==r['receipt']['C03_status']=='PARTIAL_FINDINGS_ONLY'


def test_completed_c08_discrepancy_without_safe_replacement_is_acknowledged():
    finding={'section':'summary','field':'executive_summary','result':'DISCREPANCY',
        'locator':{'body_block':4},'raw_reported_text':'Different Word narrative',
        'source_wording':'Independent reference narrative'}
    rows=g.findings_table({'C08':{'status':'PARTIAL_FINDINGS_ONLY','findings':[finding]}})
    rows[0]['Message eligible']=False
    report={'status':'PARTIAL_FINDINGS_ONLY','run_outcome':'PARTIAL_FINDINGS_ONLY',
        'completed_adapters':['C08'],'rows':rows}
    message=g.engineer_message(report)
    assert 'No discrepancies detected' not in message
    assert 'discrepanc' in message.lower() and 'manual review' in message.lower()
    assert finding['source_wording'] not in message and 'expected' not in message


def test_original_source_c08_narrative_discrepancy_gets_review_without_replacement():
    from test_c08 import operator as summary_operator
    from narrative_source import request
    from c08_summary import compare_document
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp',prefix='g07-summary-') as directory:
        path=Path(directory)/'source.docx';op=summary_operator()
        source=request(op,'render_summary',str(path));original=path.read_bytes()
        document=Document(path)
        para=next(p for p in document.paragraphs if p.text.startswith('Enclosed are our recommendations'))
        assert para.text==source['reference']['text'] and '50.0 bbl' in para.text
        para.text=para.text.replace('50.0 bbl','51.0 bbl')
        bad=Path(directory)/'changed.docx';document.save(bad);before=bad.read_bytes()
        result=compare_document(bad,op);finding=result['findings'][0]
        assert result['status']=='PARTIAL_FINDINGS_ONLY' and finding['result']=='DISCREPANCY'
        assert finding['reference_kind']=='LOCKED_SOURCE_FROM_INDEPENDENT_INPUTS'
        assert finding['source_wording']==source['reference']['text']
        assert finding.get('source_rounded_expected') is None
        rows=g.findings_table({'C08':result})
        g.literal(document.element.body[finding['locator']['body_block']],document)
        rows[0]['Message eligible']=True
        message=g.engineer_message({'run_outcome':'PARTIAL_FINDINGS_ONLY','completed_adapters':['C08'],'rows':rows})
        assert 'No discrepancies detected' not in message and 'manual review' in message
        assert finding['source_wording'] not in message and 'expected' not in message
        assert path.read_bytes()==original and bad.read_bytes()==before


@pytest.mark.parametrize('unsafe',['visibility','overlap','conflicting-expectations','locator','inferred-c03'])
def test_flagged_unsafe_discrepancy_never_gets_exact_replacement(unsafe):
    finding={'section':'cement','slurry':'Main','field':'sacks','result':'DISCREPANCY',
        'locator':{'body_block':53},'source_rounded_expected':'154.4','unit':'sks'}
    adapter='C03' if unsafe=='inferred-c03' else 'C02'
    row={'Fluid/Slurry':'Main','Field':'sacks','Message eligible':unsafe!='visibility',
        'Judgments':[{'adapter':adapter,'finding':finding}]}
    if unsafe=='overlap':row['Judgments'].append({'adapter':adapter,'finding':dict(finding,result='NOT_VERIFIABLE')})
    if unsafe=='conflicting-expectations':row['Judgments'].append({'adapter':adapter,'finding':dict(finding,source_rounded_expected='conflicting source display')})
    if unsafe=='locator':finding['locator']=None
    message=g.engineer_message({'run_outcome':'PARTIAL_FINDINGS_ONLY','completed_adapters':[adapter],'rows':[row]})
    assert 'discrepanc' in message and 'manual review' in message
    assert 'No discrepancies detected' not in message and '154.4' not in message and 'expected' not in message


def test_safe_suggestion_with_another_flagged_finding_mentions_manual_review():
    safe={'Fluid/Slurry':'Main','Field':'sacks','Message eligible':True,'Judgments':[{'adapter':'C02','finding':{
        'result':'DISCREPANCY','locator':{'body_block':53},'source_rounded_expected':'154.4','unit':'sks'}}]}
    unsafe={'Message eligible':False,'Judgments':[{'adapter':'C08','finding':{'result':'DISCREPANCY'}}]}
    message=g.engineer_message({'run_outcome':'PARTIAL_FINDINGS_ONLY','completed_adapters':['C02','C08'],'rows':[safe,unsafe]})
    assert '- Main sacks: expected 154.4 sks.' in message
    assert 'Additional table-flagged discrepancies require manual review' in message


@pytest.mark.parametrize('status',['MATCH','NOT_VERIFIABLE','UNIMPLEMENTED','INPUT_REJECTED'])
def test_completed_checks_without_flagged_discrepancy_keep_qualified_zero_wording(status):
    # Display labels do not override the structured source judgment.
    row={'Status':'DISCREPANCY','Judgments':[{'adapter':'C08','finding':{'result':status}}]}
    message=g.engineer_message({'run_outcome':'PARTIAL_FINDINGS_ONLY','completed_adapters':['C08'],'rows':[row]})
    assert message.startswith('No discrepancies detected in checks completed.')
    assert 'Unverified' in message and 'partial check' in message


def test_zero_completed_adapters_cannot_claim_completed_zero_discrepancies():
    row={'Message eligible':True,'Judgments':[{'adapter':'C08','finding':{'result':'DISCREPANCY'}}]}
    message=g.engineer_message({'run_outcome':'PARTIAL_FINDINGS_ONLY','completed_adapters':[],'rows':[row]})
    assert message.startswith('CHECK_NOT_RUN') and 'No discrepancies detected' not in message


@pytest.fixture
def ui_boundary(controls, monkeypatch):
    """Only upload transport is substituted; engineering inputs use real widgets."""
    from io import BytesIO
    import streamlit as st
    from streamlit import config
    from streamlit.testing.v1 import AppTest
    upload = BytesIO(controls['bad']); upload.name = 'independent.docx'
    uploads = [upload]
    monkeypatch.setattr(st, 'file_uploader', lambda *args, **kwargs: uploads[0])
    previous = config.get_option('browser.gatherUsageStats')
    try:
        config.set_option('browser.gatherUsageStats', False)
        yield lambda: AppTest.from_file(str(g.ROOT/'checker_ui.py'), default_timeout=30), uploads
    finally:
        config.set_option('browser.gatherUsageStats', previous)


@pytest.fixture(scope='module')
def procedure_control():
    from test_c08 import operator
    from narrative_source import request
    program = operator('CSG 7"')
    op = {'program': program, 'preparation': {'Main': {
        'tank_name': 'Mud Reserve Tanks', 'dead_volume_bbl': 5,
        'surface_hardened_hours': 8}},
        'well_geometry': {'version': 1, 'type': 'Vertical', 'td_m': 1000}}
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp', prefix='g08a3-control-') as folder:
        path = Path(folder)/'source.docx'
        source = request(op, 'render_procedure', str(path))
        inputs = submitted(program['cement_operator'])
        inputs['fluids'] = {'job_type': program['job_type'], 'mud_type': 'WBM',
                            'fluids': deepcopy(program['fluids'])}
        inputs['hardware'] = {'job_type': program['job_type'],
                              'hardware': deepcopy(program['hardware'])}
        inputs['procedure'] = op
        yield path.read_bytes(), inputs, source


def test_c09_selected_source_route_and_readonly_receipt(procedure_control):
    original, inputs, source = procedure_control
    session = g.PrivateSession(); path = session.store('procedure.docx', original)
    draft = {'procedure': procedure_context(inputs['procedure'])}
    revision = g.submission_revision(original, 'procedure.docx', inputs, draft)
    session.invalidate(revision)
    result = session.check(path, deepcopy(inputs), revision=revision, draft=draft)
    assert 'C09' in result['results']
    c09 = result['results']['C09']
    assert any(f['field'] == 'procedure' and f['result'] == 'MATCH' and f['locator']
               for f in c09['findings'])
    assert any(f['field'] == 'ordered_notes' and f['result'] == 'MATCH'
               and f['slurry'] == 'Main' for f in c09['findings'])
    assert c09['reference']['operator_input_sha256'] == source['operator_input_sha256']
    assert 'C09' in result['completed_adapters']
    assert result['receipt']['C09_operator_sha256'] == g.digest(inputs['procedure'])
    assert result['receipt']['C09_status'] == 'PARTIAL_FINDINGS_ONLY'
    assert result['status'] == 'PARTIAL_FINDINGS_ONLY'
    assert result['docx_written'] is result['word_modified'] is False
    assert path.read_bytes() == original
    assert result['receipt']['widget_snapshot'] == draft
    assert session.current() == result
    other = g.PrivateSession(); other.result = result; other.document = path
    with pytest.raises(ValueError): other.current()
    incomplete = deepcopy(draft); incomplete['procedure']['roles']['Main']['surface_hardened_hours'] = None
    revised = g.submission_revision(original, 'procedure.docx', inputs, incomplete)
    assert session.invalidate(revised) and session.current() is None
    with pytest.raises(ValueError, match='committed independent draft'):
        session.check(path, deepcopy(inputs), revision=revised, draft=incomplete)


def ready_boundary_page(ui_boundary):
    make_page, _ = ui_boundary
    app = make_page().run()
    app.selectbox(key='job').select('CSG 20"').run()
    app.selectbox(key='mud').select('WBM').run()
    app.multiselect(key='active:CSG 20":WBM').select('Main').run()
    prefix = 'CSG 20":Main:'
    app.number_input(key=prefix+'volume').set_value(50.0)
    app.number_input(key=prefix+'density').set_value(104.0)
    app.selectbox(key=prefix+'base').select('Cement G Delijan')
    app.number_input(key=prefix+'sg').set_value(3.2)
    app.checkbox(key=prefix+'neat').check().run()
    assert not app.exception and not app.button[0].disabled
    return app


def assert_no_boundary_result(app):
    assert app.session_state['_private'].result is None
    assert 'engineer_message' not in app.session_state
    assert not any(t.key == 'engineer_message' for t in app.text_area)
    assert not any(t.value.startswith('Run receipt:') for t in app.text)
    assert not any('No discrepancies detected' in c.value for c in app.code)


def test_ui_malformed_upload_page_boundary(ui_boundary, controls):
    from io import BytesIO
    app = ready_boundary_page(ui_boundary)
    app.button[0].click().run()
    assert not app.exception
    before = app.session_state['_private'].result
    assert before['receipt']['sacks_findings'][0]['source_rounded_expected'] == '154.4'
    private = app.session_state['_private']
    original = private.document.read_bytes()
    malformed = BytesIO(b'not a zip'); malformed.name = 'private-customer-marker.docx'
    ui_boundary[1][0] = malformed
    app.run()
    assert_no_boundary_result(app)
    app.button[0].click().run()
    assert not app.exception, [e.message for e in app.exception]
    assert any('INPUT_REJECTED' in e.value and 'DOCX' in e.value for e in app.error)
    assert all('private-customer-marker' not in e.value and str(private.folder) not in e.value for e in app.error)
    assert_no_boundary_result(app)
    assert private.document.read_bytes() == original
    assert any(p.read_bytes() == b'not a zip' for p in private.folder.glob('*.docx'))
    valid = BytesIO(controls['bad']); valid.name = 'independent.docx'
    ui_boundary[1][0] = valid
    app.run(); app.button[0].click().run()
    assert not app.exception
    result = private.current()
    assert result['status'] == 'PARTIAL_FINDINGS_ONLY'
    assert result['receipt']['run_id'] != before['receipt']['run_id']
    assert result['receipt']['sacks_findings'][0]['result'] == 'DISCREPANCY'
    assert private.document.read_bytes() == original


def test_ui_catalog_timeout_page_boundary(ui_boundary, monkeypatch):
    import subprocess
    make_page, _ = ui_boundary
    original_run = subprocess.run; calls = []
    def catalog_timeout(command, *args, **kwargs):
        if len(command) >= 3 and Path(command[2]).name == 'g07_report.py':
            calls.append((command, kwargs['timeout']))
            raise subprocess.TimeoutExpired(command, kwargs['timeout'], output='private-payload-marker', stderr='/private/catalog-marker')
        return original_run(command, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(subprocess, 'run', catalog_timeout)
        app = make_page()
        app.session_state['engineer_message'] = 'stale-message-marker'
        app.run()
    assert len(calls) == 1 and calls[0][1] == 60
    assert not app.exception, [e.message for e in app.exception]
    assert 'engineer_message' not in app.session_state
    assert len(app.error) == 1
    assert 'NOT_VERIFIABLE' in app.error[0].value and 'INPUT_REJECTED' not in app.error[0].value
    assert all(token not in app.error[0].value for token in ('private-payload-marker', '/private/catalog-marker', 'g07_report.py'))
    assert not app.button and not app.code
    app.run()
    assert not app.exception and app.button[0].disabled


def test_ui_source_timeout_page_boundary(ui_boundary, monkeypatch):
    import subprocess
    app = ready_boundary_page(ui_boundary)
    app.button[0].click().run()
    assert not app.exception
    private = app.session_state['_private']; before = private.current()
    original = private.document.read_bytes()
    original_run = subprocess.run; calls = []
    def source_timeout(command, *args, **kwargs):
        if len(command) >= 3 and Path(command[2]).name == 'c04_runtime.py':
            payload = json.loads(kwargs['input'])
            calls.append((payload['action'], kwargs['timeout']))
            raise subprocess.TimeoutExpired(command, kwargs['timeout'], output='private-payload-marker', stderr='/private/source-marker')
        return original_run(command, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(subprocess, 'run', source_timeout)
        app.button[0].click().run()
    assert calls == [('baseline', 90)]
    assert not app.exception, [e.message for e in app.exception]
    assert len(app.error) == 1
    assert 'NOT_VERIFIABLE' in app.error[0].value and 'INPUT_REJECTED' not in app.error[0].value
    assert all(token not in app.error[0].value for token in ('private-payload-marker', '/private/source-marker', 'c04_runtime.py', str(private.folder)))
    assert_no_boundary_result(app)
    assert private.document.read_bytes() == original
    assert app.number_input(key='CSG 20":Main:volume').value == 50.0
    app.button[0].click().run()
    assert not app.exception
    result = private.current()
    assert result['receipt']['run_id'] != before['receipt']['run_id']
    assert result['receipt']['cement_admission']['status'] == 'SOURCE_ADMITTED'
    finding = result['receipt']['sacks_findings'][0]
    assert (finding['source_rounded_expected'], finding['raw_reported_text'], finding['delta']) == ('154.4', '999.9 sks', '845.5')
    assert app.text_area(key='engineer_message').value.startswith('Your program contains')
    app.number_input(key='CSG 20":Main:density').set_value(1.0).run()
    app.button[0].click().run()
    assert not app.exception
    assert private.current()['run_outcome'] == 'INPUT_REJECTED'
    assert app.text_area(key='engineer_message').value.startswith('INPUT_REJECTED')
    assert private.document.read_bytes() == original


def test_ui_malformed_current_receipt_page_boundary(ui_boundary):
    app = ready_boundary_page(ui_boundary)
    app.button[0].click().run()
    assert not app.exception
    private = app.session_state['_private']; original_path = private.document
    original = original_path.read_bytes()
    # An untrusted/stale document pointer must not escape the receipt rejection.
    # The original is untouched; the separate malformed copy uses intake's 0600 storage.
    with pytest.raises(zipfile.BadZipFile):
        private.store('malformed-copy.docx', b'not a zip')
    private.document = private.folder/(sha256(b'not a zip').hexdigest()+'.docx')
    app.run()
    assert not app.exception, [e.message for e in app.exception]
    assert any('Run receipt rejected' in e.value for e in app.error)
    assert_no_boundary_result(app)
    assert all(str(private.folder) not in e.value for e in app.error)
    assert original_path.read_bytes() == original


@pytest.mark.parametrize('editor', ['additives', 'hardware'])
def test_ui_editors_preserve_source_numeric_types_and_text_syntax(editor):
    import pandas as pd
    from streamlit import config
    from streamlit.testing.v1 import AppTest
    previous = config.get_option('browser.gatherUsageStats')
    try:
        config.set_option('browser.gatherUsageStats', False)
        app = AppTest.from_file(str(g.ROOT/'checker_ui.py'), default_timeout=30).run()
        app.selectbox(key='job').select('CSG 20"').run()
        app.selectbox(key='mud').select('WBM').run()
        app.multiselect(key='active:CSG 20":WBM').select('Main').run()
        if editor == 'hardware':
            next(c for c in app.checkbox if c.label == 'Provide independent equipment and well prerequisites').check().run()
        assert not app.exception
        frame = app.dataframe[0 if editor == 'additives' else 1].value
        numeric = ('User Input', 'Density') if editor == 'additives' else (
            'ID (in)', 'Joint (m)', 'Weight (ppf)', 'Collapse (psi)', 'Burst (psi)')
        text = ('Material Type', 'Name', 'Physical State', 'Mix Method') if editor == 'additives' else (
            'Description', 'MD (m)', 'Size (in)', 'Grade')
        assert frame.empty  # no numeric defaults or synthesized engineering facts
        assert all(pd.api.types.is_float_dtype(frame[k]) for k in numeric), frame.dtypes
        assert all(pd.api.types.is_object_dtype(frame[k]) for k in text), frame.dtypes
        assert app.button[0].disabled
    finally:
        config.set_option('browser.gatherUsageStats', previous)


def procedure_context(operator):
    p = operator['program']; pc = p['placement_config']
    return {'selected': True, 'well_type': operator['well_geometry']['type'],
        'td_m': operator['well_geometry']['td_m'], 'geo_md': p['geo_md'],
        'target_mode': pc['target_row'], 'target_depth_m': pc.get('manual_depth_m'),
        'excess_mode': pc['chart_excess_mode'], 'excess': {}, 'no_additional_context': True,
        'roles': {name: {**setup, 'top_mode': p['tops'][name]['top_mode'],
            'top_depth': p['tops'][name]['top_depth'],
            'volume_basis': p['executive_summary_config']['per_slurry'][name]['volume_basis']}
            for name, setup in operator['preparation'].items()}}


@pytest.fixture(scope='module')
def procedure_catalog():
    return g.catalog()


@pytest.mark.parametrize('missing', ['td_m', 'geo_md', 'target_depth_m', 'target_mode',
    'no_additional_context', 'hardware', 'fluids', 'top_mode', 'volume_basis',
    'dead_volume_bbl', 'surface_hardened_hours', 'apply_excess'])
def test_c09_incomplete_independent_context_is_not_synthesized(procedure_control, procedure_catalog, missing):
    _, inputs, _ = procedure_control; inputs = deepcopy(inputs)
    context = procedure_context(inputs['procedure'])
    if missing in ('hardware', 'fluids'): inputs[missing] = None
    elif missing in context: context[missing] = None
    elif missing == 'apply_excess': context['excess_mode'] = 'apply'
    else: context['roles']['Main'][missing] = None
    op, status = g.procedure_input(inputs, context, procedure_catalog)
    assert op is None and status.startswith('NOT_RUN / NOT_VERIFIABLE')


def test_c09_catalog_identity_zero_and_surface_choice(procedure_control, procedure_catalog):
    _, inputs, _ = procedure_control; context = procedure_context(inputs['procedure'])
    op, status = g.procedure_input(inputs, context, procedure_catalog)
    assert op == inputs['procedure'] and status.startswith('READY')
    assert 'Mud Reserve Tanks' in procedure_catalog['procedure']['tanks']['CSG 7"']
    assert set(procedure_catalog['procedure']['well_types']) == {'Vertical', 'Directional'}
    context['roles']['Main'].update(dead_volume_bbl=0, surface_hardened_hours=0, top_mode='Surface', top_depth=None)
    op, _ = g.procedure_input(inputs, context, procedure_catalog)
    assert op['preparation']['Main']['dead_volume_bbl'] == op['preparation']['Main']['surface_hardened_hours'] == 0
    assert op['program']['tops']['Main']['top_depth'] == 0
    assert g.procedure_input(inputs, {'selected': False}, procedure_catalog)[0] is None


@pytest.mark.parametrize('unsupported', ['Directional', 'CMT PLUG', 'Pre Flush', 'crossed_volume'])
def test_c09_unsupported_or_crossed_inputs_do_not_become_reference(procedure_control, procedure_catalog, unsupported):
    _, inputs, _ = procedure_control; inputs = deepcopy(inputs)
    context = procedure_context(inputs['procedure'])
    if unsupported == 'Directional': context['well_type'] = unsupported
    elif unsupported == 'CMT PLUG': inputs['job_type'] = unsupported
    elif unsupported == 'Pre Flush': inputs['active_fluids'].insert(0, unsupported)
    else: inputs['fluids']['fluids']['Main']['volume'] = 49
    op, status = g.procedure_input(inputs, context, procedure_catalog)
    assert op is None and 'NOT_VERIFIABLE' in status


@pytest.mark.parametrize('failure', ['timeout', 'refused', 'source_rejected', 'crossed_operator'])
def test_c09_failure_preserves_other_adapters_and_safe_coverage(procedure_control, monkeypatch, failure):
    import c09_procedure
    from subprocess import TimeoutExpired
    original, inputs, _ = procedure_control; inputs = deepcopy(inputs)
    if failure == 'crossed_operator':
        inputs['procedure']['program']['fluids']['Main']['volume'] = 49
        monkeypatch.setattr(c09_procedure, 'compare_document', lambda *args: pytest.fail('Crossed reference was dispatched'))
    elif failure == 'source_rejected':
        inputs['procedure']['preparation']['Main']['surface_hardened_hours'] = -1
    else:
        def unavailable(*args):
            if failure == 'timeout': raise TimeoutExpired('/private/secret-worker', 90, stderr='PRIVATE-C09-STDERR')
            raise ValueError('/private/secret-worker PRIVATE-C09-STDERR')
        monkeypatch.setattr(c09_procedure, 'compare_document', unavailable)
    session = g.PrivateSession(); path = session.store('source.docx', original)
    result = session.check(path, inputs)
    assert {'C02', 'C03', 'C05'} <= set(result['completed_adapters'])
    assert result['receipt']['well_admission']['status']=='SOURCE_ADMITTED_PARTIAL_REFERENCE' and 'C06' not in result['completed_adapters']
    assert 'C09' not in result['completed_adapters'] and 'NOT_VERIFIABLE' in result['availability']['C09']
    assert 'PRIVATE-C09-STDERR' not in json.dumps(result) and '/private/secret-worker' not in json.dumps(result)
    assert result['run_outcome'] == 'PARTIAL_FINDINGS_ONLY' and path.read_bytes() == original


@pytest.mark.parametrize('mutation', ['hours', 'hidden'])
def test_c09_physical_note_conflict_and_visibility_keep_safe_message(procedure_control, mutation):
    original, inputs, _ = procedure_control; session = g.PrivateSession()
    path = session.store('source.docx', original); document = Document(path)
    before=document._element.xml;original_inputs=deepcopy(inputs)
    wording='The Surface Sample Exhibited Hardening After 8 Hours'
    matches=[p for p in document.paragraphs if p.text.startswith('NOTE ') and p.text.endswith(wording)]
    assert len(matches)==1;para=matches[0];expected_note=para.text
    assert inputs['procedure']['preparation']['Main']['surface_hardened_hours']==8
    if mutation == 'hours':
        para.text=expected_note.removesuffix(wording)+wording.replace('8 Hours','80 Hours')
        changed_note=para.text;assert changed_note!=expected_note and changed_note.endswith('After 80 Hours')
    else:
        runs=[r for r in para.runs if wording in r.text];assert len(runs)==1
        runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
        assert runs[0].text and runs[0]._r.xpath('./w:rPr/w:vanish')
    assert document._element.xml!=before
    changed = session.folder/'mutated.docx'; document.save(changed)
    retained=Document(changed);physical=[p for p in retained.paragraphs if p.text==(changed_note if mutation=='hours' else expected_note)]
    assert len(physical)==1
    if mutation=='hidden':assert any(r.text and r._r.xpath('./w:rPr/w:vanish') for r in physical[0].runs)
    path = session.store('independent.docx', changed.read_bytes());untrusted=path.read_bytes()
    result = session.check(path, deepcopy(inputs))
    if mutation == 'hours':
        from checker_parser import parse_docx
        actual=[r for r in parse_docx(path)['records'] if r['raw_text']==changed_note and r['note'] is not None]
        findings=result['results']['C09']['findings']
        wrong=[f for f in findings if f['field']=='ordered_notes' and f['raw_reported_text']==changed_note and f['source_wording']==expected_note]
        assert len(actual)==len(wrong)==1
        assert wrong[0]['result']=='DISCREPANCY' and wrong[0]['locator']==actual[0]['locator']
        assert not any(f['field']=='ordered_notes.sequence' and f['result']=='MATCH' for f in findings)
        assert wording not in result['message']
        assert 'manual review' in result['message'] and 'No discrepancies detected' not in result['message']
    else:
        c09=result['results']['C09'];findings=c09['findings']
        affected=[f for f in findings if f['field']=='ordered_notes' and f.get('raw_reported_text')==expected_note]
        assert len(affected)==1 and affected[0]['result']=='NOT_VERIFIABLE'
        assert not any(f['field']=='ordered_notes.surface_hardened_hours' and f['result']=='MATCH' for f in findings)
        assert next(f for f in findings if f['field']=='ordered_notes.sequence')['result']=='NOT_VERIFIABLE'
        assert any(f['field']=='procedure' and f['result']=='MATCH' for f in findings)
        assert c09['status']=='PARTIAL_FINDINGS_ONLY'
        assert 'unverified' in result['message'].casefold() and 'manual-review' in result['message']
    assert 'This is a partial check.' in result['message']
    assert result['docx_written'] is result['word_modified'] is False
    assert session.folder.joinpath(sha256(original).hexdigest() + '.docx').read_bytes() == original
    assert path.read_bytes()==untrusted and inputs==original_inputs


def test_c09_two_source_slurries_keep_distinct_tops_tanks_and_observations(procedure_control, procedure_catalog):
    from narrative_source import request
    _, original_inputs, _ = procedure_control; inputs = deepcopy(original_inputs); op = inputs['procedure']; p = op['program']
    recipe = p['cement_operator']['slurries']['Main']
    recipes = {'Lead': {**deepcopy(recipe), 'client_volume_bbl': 40},
               'Tail': {**deepcopy(recipe), 'client_volume_bbl': 10, 'density_pcf': 118}}
    p['cement_operator'] = {'job_type': p['job_type'], 'active_fluids': ['Lead', 'Tail'], 'slurries': recipes}
    p['fluids'] = {'Lead': {'volume': 40, 'density': 104, 'pump_rate': 2}, 'Tail': {'volume': 10, 'density': 118, 'pump_rate': 2}}
    p['tops'] = {n: {'top_job_type': p['job_type'], 'top_mode': 'Depth (m MD)', 'top_depth': v}
                 for n, v in (('Lead', 800), ('Tail', 900))}
    p['executive_summary_config']['per_slurry'] = {n: {'volume_basis': 'client_request'} for n in recipes}
    op['preparation'] = {'Lead': {'tank_name': 'Mud Reserve Tanks', 'dead_volume_bbl': 5, 'surface_hardened_hours': 8},
        'Tail': {'tank_name': 'Batch Mixer Tanks', 'dead_volume_bbl': 2, 'surface_hardened_hours': 10}}
    inputs.update(active_fluids=['Lead', 'Tail'], cement=p['cement_operator'])
    inputs['fluids']['fluids'] = p['fluids']
    bound, _ = g.procedure_input(inputs, procedure_context(op), procedure_catalog); assert bound == op
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp') as folder:
        path = Path(folder)/'two.docx'; request(op, 'render_procedure', str(path)); original = path.read_bytes()
        session = g.PrivateSession(); stored = session.store('two.docx', original); result = session.check(stored, inputs)
        notes = [f for f in result['results']['C09']['findings'] if f['field'] == 'ordered_notes' and 'Mix above' in str(f.get('source_wording'))]
        assert {f['slurry'] for f in notes if f['result'] == 'MATCH'} == {'Lead', 'Tail'}
        assert result['receipt']['inputs_snapshot']['procedure']['preparation'] == op['preparation']
        assert stored.read_bytes() == original


def test_ui_c09_incomplete_draft_invalidates_without_blocking_cement(ui_boundary, controls):
    make_page, _ = ui_boundary
    app = make_page().run(); op = controls['op']; item = op['slurries']['Main']; job = op['job_type']
    app.selectbox(key='job').select(job).run(); app.selectbox(key='mud').select('WBM').run()
    app.multiselect(key=f'active:{job}:WBM').select('Main').run()
    app.checkbox(key=f'{job}:Main:neat').check().run()
    app.number_input(key=f'{job}:Main:volume').set_value(item['client_volume_bbl']).run()
    app.number_input(key=f'{job}:Main:density').set_value(item['density_pcf']).run()
    app.selectbox(key=f'{job}:Main:base').select(item['base_cement']).run()
    app.number_input(key=f'{job}:Main:sg').set_value(item['cement_sg']).run()
    app.checkbox(key='c09:selected').check().run()
    app.selectbox(key=f'c09:{job}:well_type').select('Vertical').run()
    assert not app.exception and not app.button[0].disabled
    app.button[0].click().run()
    report = app.session_state['_private'].current()
    assert {'C02', 'C03'} <= set(report['completed_adapters']) and 'C09' not in report['completed_adapters']
    assert report['availability']['C09'].startswith('NOT_RUN')
    old_revision = report['receipt']['revision']
    app.number_input(key=f'c09:{job}:td').set_value(0).run()
    session = app.session_state['_private']
    assert session.revision != old_revision and session.current() is None
    assert not any(t.label == 'Engineer message' for t in app.text_area)
    revision = session.revision; app.run()
    assert app.number_input(key=f'c09:{job}:td').value == 0 and session.revision == revision
    assert session.current() is None and not app.exception


@pytest.fixture(scope='session')
def r2b_catalog():
    return g.catalog()


@pytest.mark.parametrize('job', ['CSG 20"', 'LNR 7"', 'CMT PLUG WITH CT', 'CMT SQUEEZE'])
@pytest.mark.parametrize('mud', ['WBM', 'OBM'])
def test_r2b_catalog_conditional_roles_preserve_source_order(r2b_catalog, job, mud):
    """Actual source projection, not a new mandatory-fluid or CT-stage rule."""
    eligible = r2b_catalog['eligible'][job][mud]
    assert eligible == [f for f in r2b_catalog['order'] if f in eligible]
    assert ('Diesel' in eligible) == (mud == 'OBM')
    roles = [f for f in eligible if f in r2b_catalog['cement_roles']]
    assert roles == (['Main'] if job == 'CMT PLUG WITH CT' else ['Scavenger', 'Main', 'Lead', 'Lead #1', 'Lead #2', 'Tail'])
    request = {'job_type': job, 'mud_type': mud, 'active_fluids': ['Main'], 'cement': None}
    assert g.cement_admission(request, r2b_catalog)['status'] == 'INPUT_INCOMPLETE'
    request['active_fluids'] = ['Displacement Fluid']
    assert g.cement_admission(request, r2b_catalog)['status'] == 'NOT_APPLICABLE'


@pytest.mark.parametrize('mutation', ['CT-lead', 'WBM-diesel', 'duplicate', 'wrong-role', 'bool', 'string', 'nonfinite'])
def test_r2b_ineligible_or_untyped_submission_cannot_be_admitted(controls, r2b_catalog, mutation):
    request = submitted(controls['op'])
    if mutation == 'CT-lead':
        request['job_type'] = 'CMT PLUG WITH CT'; request['active_fluids'] = ['Main', 'Lead']
    elif mutation == 'WBM-diesel': request['active_fluids'] = ['Diesel', 'Main']
    elif mutation == 'duplicate': request['active_fluids'] = ['Main', 'Main']
    elif mutation == 'wrong-role': request['cement']['slurries']['Lead'] = request['cement']['slurries'].pop('Main')
    else:
        request['cement']['slurries']['Main']['client_volume_bbl'] = {'bool': True, 'string': '50', 'nonfinite': float('inf')}[mutation]
    assert g.cement_admission(request, r2b_catalog)['status'] == 'INPUT_REJECTED'


@pytest.mark.parametrize('job', ['CSG 20"', 'LNR 7"', 'CMT PLUG WITH CT', 'CMT SQUEEZE'])
def test_r2b_typed_source_receipt_is_not_job_or_Golden_certification(controls, job):
    request = submitted(controls['op']); request['job_type'] = request['cement']['job_type'] = job
    request['cement']['slurries']['Main']['client_volume_bbl'] = 50.0
    draft = {'slurries': deepcopy(request['cement']['slurries']), 'neat_confirmations': {'Main': True}}
    session = g.PrivateSession(); path = session.store('synthetic-control.docx', controls['bad'])
    original = path.read_bytes(); revision = g.submission_revision(original, 'synthetic-control.docx', request, draft)
    session.invalidate(revision); result = session.check(path, request, revision=revision, draft=draft)
    receipt = result['receipt']; c02 = result['results']['C03']['c02']
    assert receipt['cement_admission']['status'] == 'SOURCE_ADMITTED'
    assert receipt['inputs_snapshot'] == request and receipt['widget_snapshot'] == draft
    assert type(receipt['inputs_snapshot']['cement']['slurries']['Main']['client_volume_bbl']) is float
    assert receipt['submission_sha256'] == g.digest(request)
    assert receipt['cement_operator_sha256'] == c02['reference']['operator_input_sha256'] == g.digest(request['cement'])
    assert c02['reference']['job_applicability'] == 'NOT_VERIFIED'
    sacks = receipt['sacks_findings']; assert len(sacks) == 1
    assert sacks[0]['mapping_state'] == 'IDENTIFIED' and sacks[0]['locator'] and sacks[0]['slurry'] == 'Main'
    assert sacks[0]['raw_reported_text'] == '999.9 sks' and sacks[0]['result'] == 'DISCREPANCY'
    assert path.read_bytes() == original and result['document_sha256'] == sha256(original).hexdigest()
    assert result['docx_written'] is False and result['word_modified'] is False
    if job == 'CMT PLUG WITH CT':
        assert all(f['status'] == 'NOT_VERIFIABLE' for f in result['results']['C03']['water_findings'])
    # Frozen source identity and role association survive caller edits; changed drafts invalidate all optional state.
    request['cement']['slurries']['Main']['client_volume_bbl'] = 51.0
    assert receipt['inputs_snapshot']['cement']['slurries']['Main']['client_volume_bbl'] == 50.0
    assert session.invalidate(g.submission_revision(original, 'synthetic-control.docx', request, draft))
    assert session.current() is None and session.volume_preview is None and session.dv_preview is None
    assert session.copy_proposal is None and session.copy_output is None


def test_r2b_unprinted_active_Lead_never_borrows_Main_claims(controls):
    request = submitted(controls['op']); request['active_fluids'] = ['Main', 'Lead']
    request['cement']['active_fluids'] = ['Main', 'Lead']
    request['cement']['slurries']['Lead'] = {**deepcopy(request['cement']['slurries']['Main']), 'client_volume_bbl': 30.0}
    session = g.PrivateSession(); path = session.store('only-Main-printed.docx', controls['bad'])
    result = session.check(path, request); c03 = result['results']['C03']; c02 = c03['c02']
    assert result['receipt']['cement_admission']['roles'] == ['Main', 'Lead']
    assert result['receipt']['inputs_snapshot']['cement']['slurries']['Lead']['client_volume_bbl'] == 30.0
    assert set(c02['reference']['slurries']) == {'Main', 'Lead'}
    assert c02['reference']['slurries']['Main']['calc']['field_sacks'] != c02['reference']['slurries']['Lead']['calc']['field_sacks']
    assert not any(r.get('association') == 'Lead' for r in result['original_records'])
    assert not any(f.get('slurry') == 'Lead' for f in c02['findings'])  # no fictional Word claim/locator
    missing = next(f for f in c03['water_findings'] if f['slurry'] == 'Lead')
    assert missing['status'] == 'NOT_VERIFIABLE' and missing['reason'] and missing.get('locator') is None
    assert c02['reference']['job_applicability'] == 'NOT_VERIFIED'
    assert path.read_bytes() == controls['bad'] and result['word_modified'] is False
    wrong = deepcopy(request); del wrong['cement']['slurries']['Lead']
    assert g.cement_admission(wrong, session.source_catalog)['status'] == 'INPUT_REJECTED'


@pytest.fixture(scope='module')
def r2c_spacer_control():
    from test_c05 import operator
    from engineering_source import request
    op = operator('Limestone + Barite'); op['job_type'] = 'CSG 20"'; op['mud_type'] = 'WBM'
    op['fluids'].pop('Main'); op['standalone_spacer']['dead_vol'] = 0.0
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp', prefix='r2c-spacer-') as folder:
        path = Path(folder)/'synthetic-Spacer.docx'; source = request('render_fluids', op, docx=str(path))
        yield {'op':op, 'bytes':path.read_bytes(), 'source':source}


def spacer_inputs(control):
    op = deepcopy(control['op'])
    inputs = {'job_type':op['job_type'], 'mud_type':'WBM', 'active_fluids':['Spacer'],
              'cement':None, 'fluids':op, 'hardware':None, 'lab':None, 'summary':None}
    draft = {'fluid_inputs':deepcopy(op['fluids']), 'standalone_spacer':dict(op['standalone_spacer'], selected=True)}
    return inputs, draft


@pytest.mark.parametrize('missing', ['mode', 'dead_vol', 'tank_name', 'limestone_available_lb', 'barite_available_lb'])
def test_r2c_incomplete_configuration_keeps_general_fluid_findings(r2c_spacer_control, missing):
    inputs, draft = spacer_inputs(r2c_spacer_control); draft['standalone_spacer'][missing] = None
    del inputs['fluids']['standalone_spacer']
    s = g.PrivateSession(); p = s.store('synthetic.docx', r2c_spacer_control['bytes'])
    result = s.check(p, inputs, draft=draft)
    assert result['receipt']['standalone_spacer_admission']['status'] == 'INPUT_INCOMPLETE'
    assert result['results']['C05']['status'] == 'PARTIAL_FINDINGS_ONLY' and 'C05' in result['completed_adapters']
    assert not any(f['field'].startswith('spacer.') for f in result['results']['C05']['findings'])
    assert p.read_bytes() == r2c_spacer_control['bytes']


@pytest.mark.parametrize('mutation', ['bool', 'string', 'nan', 'inactive', 'mode', 'tank'])
def test_r2c_schema_and_source_choices_reject_unproved_configuration(r2c_spacer_control, mutation):
    inputs, draft = spacer_inputs(r2c_spacer_control); context = draft['standalone_spacer']
    if mutation in ('bool','string','nan'): context['dead_vol'] = {'bool':True,'string':'0','nan':float('nan')}[mutation]
    elif mutation == 'inactive': inputs['active_fluids'] = ['Pre Flush']
    elif mutation == 'mode': context['mode'] = 'Invented Mode'
    else: context['tank_name'] = 'Unknown Tank'
    config, status = g.standalone_spacer_input(inputs, context, g.catalog())
    assert config is None and status['status'] == 'INPUT_REJECTED'


def test_r2c_zero_receipt_frozen_configuration_and_draft_identity(r2c_spacer_control, monkeypatch):
    inputs, draft = spacer_inputs(r2c_spacer_control)
    s = g.PrivateSession(); p = s.store('synthetic.docx', r2c_spacer_control['bytes'])
    revision = g.submission_revision(p.read_bytes(), 'synthetic.docx', inputs, draft); s.invalidate(revision)
    result = s.check(p, inputs, revision=revision, draft=draft); receipt = result['receipt']
    assert receipt['standalone_spacer_admission']['status'] == 'SOURCE_ADMITTED'
    assert receipt['standalone_spacer_admission']['operator_sha256'] == g.digest(inputs['fluids'])
    assert receipt['inputs_snapshot']['fluids']['standalone_spacer']['dead_vol'] == 0.0
    assert receipt['widget_snapshot'] == draft and result['word_modified'] is False
    assert all(f['result'] == 'MATCH' for f in result['results']['C05']['findings'])
    inputs['fluids']['standalone_spacer']['dead_vol'] = 5.0
    assert receipt['inputs_snapshot']['fluids']['standalone_spacer']['dead_vol'] == 0.0
    assert s.invalidate(g.submission_revision(p.read_bytes(), 'synthetic.docx', inputs, draft)) and s.current() is None
    assert s.volume_preview is s.dv_preview is s.copy_output is None
    def no_source(*a, **k): pytest.fail('Mismatching draft reached source')
    import c05_fluids
    monkeypatch.setattr(c05_fluids, 'request', no_source)
    with pytest.raises(ValueError, match='committed independent draft'): s.check(p, inputs, draft=draft)


@pytest.mark.parametrize('bad', ['density', 'stock'])
def test_r2c_original_source_rejects_invalid_configured_values(r2c_spacer_control, bad):
    inputs, draft = spacer_inputs(r2c_spacer_control)
    if bad == 'density': inputs['fluids']['fluids']['Spacer']['density'] = draft['fluid_inputs']['Spacer']['density'] = 1.0
    else: inputs['fluids']['standalone_spacer']['barite_available_lb'] = draft['standalone_spacer']['barite_available_lb'] = 1.0
    s = g.PrivateSession(); p = s.store('synthetic.docx', r2c_spacer_control['bytes']); result = s.check(p, inputs, draft=draft)
    assert result['receipt']['standalone_spacer_admission']['status'] == 'INPUT_REJECTED'
    assert result['run_outcome'] == 'INPUT_REJECTED' and 'C05' not in result['completed_adapters']
    assert 'No discrepancies detected' not in result['message'] and p.read_bytes() == r2c_spacer_control['bytes']


def test_r2c_ui_configured_inputs_are_optional_typed_and_stale(r2c_spacer_control, monkeypatch):
    from io import BytesIO
    import streamlit as st
    from streamlit import config
    from streamlit.testing.v1 import AppTest
    upload = BytesIO(r2c_spacer_control['bytes']); upload.name = 'synthetic-Spacer.docx'
    monkeypatch.setattr(st, 'file_uploader', lambda *a, **k:upload)
    old = config.get_option('browser.gatherUsageStats'); config.set_option('browser.gatherUsageStats',False)
    try:
        app = AppTest.from_file(str(g.ROOT/'checker_ui.py'), default_timeout=60).run()
        app.selectbox(key='job').select('CSG 20"').run(); app.selectbox(key='mud').select('WBM').run()
        app.multiselect(key='active:CSG 20":WBM').select('Spacer').run(); prefix = 'CSG 20":Spacer:'
        assert not app.checkbox(key=prefix+'standalone:selected').value
        app.number_input(key=prefix+'volume').set_value(20.0); app.number_input(key=prefix+'density').set_value(110.0)
        app.text_input(key=prefix+'rate').set_value('2').run(); app.checkbox(key=prefix+'standalone:selected').check().run()
        assert app.selectbox(key=prefix+'standalone:mode').value is None and app.number_input(key=prefix+'standalone:dead').value is None
        app.button[0].click().run(); assert not app.exception
        assert app.session_state['_private'].result['receipt']['standalone_spacer_admission']['status'] == 'INPUT_INCOMPLETE'
        app.selectbox(key=prefix+'standalone:mode').select('Limestone + Barite').run()
        app.number_input(key=prefix+'standalone:dead').set_value(0.0); app.selectbox(key=prefix+'standalone:tank').select('Mud Reserve Tanks').run()
        assert app.number_input(key=prefix+'standalone:limestone').value is None and app.number_input(key=prefix+'standalone:barite').value is None
        app.number_input(key=prefix+'standalone:limestone').set_value(1500.0); app.number_input(key=prefix+'standalone:barite').set_value(10000.0).run()
        doses={'o_spacer_dose':10.0,'surfactant_dose':2.0,'defoamer_dose':0.5}
        for field,value in doses.items():
            assert app.number_input(key=prefix+field).value is None
            app.number_input(key=prefix+field).set_value(value)
        app.run()
        app.button[0].click().run(); assert not app.exception
        s = app.session_state['_private']; result = s.current(); cfg = result['receipt']['inputs_snapshot']['fluids']['standalone_spacer']
        assert cfg == {'mode':'Limestone + Barite','dead_vol':0.0,'tank_name':'Mud Reserve Tanks','limestone_available_lb':1500.0,'barite_available_lb':10000.0,**doses}
        assert all(type(cfg[k]) is float for k in ('dead_vol','limestone_available_lb','barite_available_lb',*doses))
        assert result['receipt']['standalone_spacer_admission']['status'] == 'SOURCE_ADMITTED'
        assert any(f['field']=='spacer.dose' and f['result']=='MATCH' for f in result['results']['C05']['findings'])
        app.number_input(key=prefix+'standalone:dead').set_value(5.0).run()
        assert s.result is None and s.volume_preview is s.dv_preview is s.copy_output is None
        assert not any(t.key=='engineer_message' for t in app.text_area)
        assert app.number_input(key=prefix+'volume').value == 20.0 and app.number_input(key=prefix+'density').value == 110.0
    finally: config.set_option('browser.gatherUsageStats',old)


@pytest.mark.parametrize('cross', ['configuration', 'numeric-type', 'volume', 'job', 'active-role'])
def test_r2c_forged_draft_binding_never_dispatches(r2c_spacer_control, monkeypatch, cross):
    inputs, draft = spacer_inputs(r2c_spacer_control)
    if cross == 'configuration': inputs['fluids']['standalone_spacer']['dead_vol'] = 5.0
    elif cross == 'numeric-type': inputs['fluids']['standalone_spacer']['dead_vol'] = 0  # differs from actual float 0.0
    elif cross == 'volume': inputs['fluids']['fluids']['Spacer']['volume'] = 21.0
    elif cross == 'job': inputs['fluids']['job_type'] = 'CSG 24"'
    else: inputs['active_fluids'] = ['Spacer', 'Main']
    s = g.PrivateSession(); p = s.store('synthetic.docx', r2c_spacer_control['bytes'])
    import c05_fluids
    def no_source(*a, **k): pytest.fail('Forged UI binding reached source')
    monkeypatch.setattr(c05_fluids, 'request', no_source)
    with pytest.raises(ValueError, match='C05'): s.check(p, inputs, draft=draft)
    assert s.current() is None and s.copy_output is None


def test_r2c_source_receipt_cannot_cross_sessions(r2c_spacer_control):
    inputs, draft = spacer_inputs(r2c_spacer_control); s = g.PrivateSession()
    p = s.store('synthetic.docx', r2c_spacer_control['bytes']); r = s.check(p, inputs, draft=draft)
    other = g.PrivateSession(); other.document = p; other.result = deepcopy(r); other.revision = s.revision
    with pytest.raises(ValueError): other.current()
    assert other.result is None and other.copy_output is None and s.current() is r


@pytest.fixture(scope='module')
def r2d_lab_control():
    from test_c07 import operator
    from engineering_source import request
    op=operator()
    # Model the actual numeric UI types before rendering the synthetic oracle.
    # In particular, the original UCA summary preserves 3000 versus 3000.0.
    op['conditions']={k:float(v) for k,v in op['conditions'].items()}
    slurry=op['cement_operator']['slurries']['Main']
    for key in ('client_volume_bbl','density_pcf','cement_sg'):slurry[key]=float(slurry[key])
    qc=op['measurements']['Main']
    for key in ('free_water','free_water_45','surface_hardened_hours','api_fl','thickening_cell'):qc[key]=float(qc[key])
    for row in qc['compressive'].values():
        for key in row:
            if key!='selected':row[key]=float(row[key])
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp',prefix='r2d-lab-') as folder:
        path=Path(folder)/'synthetic.docx'
        source=request('render_lab',op,docx=str(path))
        yield path.read_bytes(),op,source


def test_r2d_conflicting_lab_recipe_cannot_reach_source(r2d_lab_control, monkeypatch):
    raw,lab,_=r2d_lab_control;inputs=submitted(lab['cement_operator']);inputs['lab']=deepcopy(lab)
    inputs['lab']['cement_operator']['slurries']['Main']['client_volume_bbl']=99.0
    import c07_lab
    monkeypatch.setattr(c07_lab,'compare_document',lambda *a,**k:pytest.fail('Crossed C07 recipe reached transport'))
    s=g.PrivateSession();p=s.store('synthetic.docx',raw);r=s.check(p,inputs)
    assert r['results']['C07']['status']=='INPUT_REJECTED'
    assert 'C02' in r['completed_adapters'] and 'C07' not in r['completed_adapters']
    assert p.read_bytes()==raw


def r2d_inputs(lab):
    inputs=submitted(lab['cement_operator']);inputs['lab']=deepcopy(lab)
    draft={'lab_on':True,'conditions':deepcopy(lab['conditions']),'measurements':deepcopy(lab['measurements']),
        'lab_confirmed':lab['confirmed'],'measured_fluids':list(lab['measurements'])}
    return inputs,draft


@pytest.mark.parametrize('cross',['job','mud','roles','confirmation','observation','spacer'])
def test_r2d_crossed_draft_roles_and_formulations_never_dispatch(r2d_lab_control, monkeypatch, cross):
    raw,lab,_=r2d_lab_control;inputs,draft=r2d_inputs(lab)
    if cross=='job': inputs['lab']['job_type']='CMT PLUG'
    if cross=='mud': inputs['lab']['mud_type']='OBM'
    if cross=='roles': inputs['lab']['active_fluids']=['Tail']
    if cross=='confirmation': draft['lab_confirmed']=False
    if cross=='observation': draft['measurements']['Main']['api_fl']=7.0
    if cross=='spacer': inputs['lab']['spacer_operator']={'job_type':lab['job_type'],'fluids':{}}
    import c07_lab
    monkeypatch.setattr(c07_lab,'compare_document',lambda *a,**k:pytest.fail('Unbound C07 reference reached transport'))
    s=g.PrivateSession();p=s.store('synthetic.docx',raw);r=s.check(p,inputs,draft=draft)
    assert r['results']['C07']['status']=='INPUT_REJECTED' and 'C07' not in r['completed_adapters']
    assert r['receipt']['lab_admission']['payload_admitted_by_fluid']=={}
    assert 'C02' in r['completed_adapters'] and p.read_bytes()==raw


def test_r2d_confirmed_source_snapshot_and_stale_foreign_receipts(r2d_lab_control):
    raw,lab,_=r2d_lab_control;inputs,draft=r2d_inputs(lab);s=g.PrivateSession();p=s.store('synthetic.docx',raw)
    revision=g.submission_revision(raw,'synthetic.docx',inputs,draft);s.invalidate(revision)
    r=s.check(p,inputs,revision=revision,draft=draft)
    assert r['receipt']['cement_admission']['status']=='SOURCE_ADMITTED'
    assert r['receipt']['lab_admission']=={'status':'SOURCE_ADMITTED_PARTIAL_REFERENCE',
        'operator_sha256':g.digest(inputs['lab']),'comparison_status':'QUALIFIED_PARTIAL_FINDINGS','payload_admitted_by_fluid':{'Main':True}}
    assert r['receipt']['inputs_snapshot']['lab']==lab and r['receipt']['widget_snapshot']==draft
    findings=r['results']['C07']['findings'];assert findings and all(f['result']=='MATCH' for f in findings if f['field']!='lab.recipe_lot')
    assert all(f['result']=='NOT_VERIFIABLE' and f['reference_state']=='MISSING_INDEPENDENT_LOT' for f in findings if f['field']=='lab.recipe_lot')
    assert {'INDEPENDENT_MEASUREMENT','AUTOMATIC_SOURCE_FORMULATION','SOURCE_DERIVED_FROM_INDEPENDENT_MEASUREMENTS'}<=set(f['reference_kind'] for f in findings)
    other=g.PrivateSession();other.document=p;other.result=deepcopy(r);other.revision=revision
    with pytest.raises(ValueError):other.current()
    changed=deepcopy(draft);changed['measurements']['Main']['api_fl']=7.0
    assert s.invalidate(g.submission_revision(raw,'synthetic.docx',inputs,changed))
    assert s.current() is None and s.copy_output is s.volume_preview is s.dv_preview is None
    assert p.read_bytes()==raw


@pytest.mark.parametrize('identity',['operator','source','template'])
def test_r2d_source_evidence_identity_is_not_trusted_on_status_alone(r2d_lab_control, monkeypatch, identity):
    raw,lab,_=r2d_lab_control;inputs,draft=r2d_inputs(lab)
    import c07_lab
    real=c07_lab.compare_document
    def swapped(*a,**k):
        result=real(*a,**k);ref=result['reference']
        if identity=='template':ref['reference']['template_sha256']='0'*64
        else:ref['operator_input_sha256' if identity=='operator' else 'source_sha']='0'*64
        return result
    monkeypatch.setattr(c07_lab,'compare_document',swapped)
    s=g.PrivateSession();p=s.store('synthetic.docx',raw)
    with pytest.raises(ValueError,match='C07'):s.check(p,inputs,draft=draft)
    assert s.current() is None and s.copy_output is None and p.read_bytes()==raw


def test_r2d_main_and_lead_independent_observations_and_recipes(r2d_lab_control):
    from engineering_source import request
    _,original,_=r2d_lab_control;lab=deepcopy(original)
    lab['active_fluids']=['Main','Lead'];cop=lab['cement_operator'];cop['active_fluids']=lab['active_fluids']
    cop['slurries']['Lead']=dict(deepcopy(cop['slurries']['Main']),density_pcf=118,client_volume_bbl=20)
    lab['measurements']['Lead']=deepcopy(lab['measurements']['Main'])
    lab['measurements']['Lead']['rheology']['surface_down']=deepcopy(lab['measurements']['Main']['rheology']['bhct_up'])
    lab['measurements']['Lead']['api_fl']=8.0
    inputs,draft=r2d_inputs(lab)
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp',prefix='r2d-two-') as folder:
        path=Path(folder)/'synthetic.docx';request('render_lab',lab,docx=str(path));raw=path.read_bytes()
        s=g.PrivateSession();p=s.store('synthetic.docx',raw);r=s.check(p,inputs,draft=draft)
        assert r['receipt']['lab_admission']['payload_admitted_by_fluid']=={'Main':True,'Lead':True}
        findings=r['results']['C07']['findings'];assert all(f['result']=='MATCH' for f in findings if f['field']!='lab.recipe_lot')
        assert all(f['result']=='NOT_VERIFIABLE' and f['reference_state']=='MISSING_INDEPENDENT_LOT' for f in findings if f['field']=='lab.recipe_lot')
        values={f['slurry']:f for f in findings if f['field']=='lab.filtrate_30min'}
        assert values['Main']['full_precision_expected']==6.2 and values['Lead']['full_precision_expected']==8.0
        assert values['Main']['locator']!=values['Lead']['locator'] and p.read_bytes()==raw


def test_r2d_spacer_sample_requires_current_c05_identity(r2d_lab_control, monkeypatch):
    from engineering_source import request
    _,original,_=r2d_lab_control;lab=deepcopy(original);lab['active_fluids'].append('Spacer')
    # Target-source hydraulic Lab applicability; shallow casing prints no Spacer rheology.
    lab['job_type']=lab['cement_operator']['job_type']='CSG 7"'
    lab['cement_operator']['active_fluids'].append('Spacer')
    lab['measurements']['Spacer']={'rheology':{'bhct_down':deepcopy(lab['measurements']['Main']['rheology']['bhct_down'])}}
    fop={'job_type':lab['job_type'],'mud_type':'WBM','fluids':{'Main':{'volume':50,'density':104,'pump_rate':2},
        'Spacer':{'volume':20,'density':110,'pump_rate':2}},'standalone_spacer':{'mode':'Barite','dead_vol':0.0,'tank_name':'Mud Reserve Tanks'}}
    lab['spacer_operator']=fop;inputs,draft=r2d_inputs(lab);inputs['fluids']=deepcopy(fop)
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp',prefix='r2d-spacer-') as folder:
        path=Path(folder)/'synthetic.docx';request('render_lab',lab,docx=str(path));raw=path.read_bytes()
        s=g.PrivateSession();p=s.store('synthetic.docx',raw);r=s.check(p,inputs,draft=draft)
        assert r['receipt']['standalone_spacer_admission']['status']=='SOURCE_ADMITTED'
        assert r['receipt']['lab_admission']['payload_admitted_by_fluid']=={'Main':True,'Spacer':True}
        findings=[f for f in r['results']['C07']['findings'] if f['slurry']=='Spacer']
        assert findings and all(f['result']=='MATCH' for f in findings if f['field']!='lab.recipe_lot')
        assert all(f['result']=='NOT_VERIFIABLE' and f['reference_state']=='MISSING_INDEPENDENT_LOT' for f in findings if f['field']=='lab.recipe_lot')
        assert {'INDEPENDENT_MEASUREMENT','AUTOMATIC_SOURCE_FORMULATION'}<=set(f['reference_kind'] for f in findings)
        inputs['lab']['spacer_operator']['fluids']['Spacer']['volume']=21
        draft['measurements']=deepcopy(inputs['lab']['measurements'])
        import c07_lab
        monkeypatch.setattr(c07_lab,'compare_document',lambda *a,**k:pytest.fail('Crossed Spacer sample reached C07'))
        rejected=s.check(p,inputs,draft=draft)
        assert rejected['results']['C07']['status']=='INPUT_REJECTED' and p.read_bytes()==raw


def test_r2d_ui_measured_groups_confirmation_and_invalidation(r2d_lab_control, monkeypatch):
    from io import BytesIO
    import streamlit as st
    from streamlit import config
    from streamlit.testing.v1 import AppTest
    raw,lab,_=r2d_lab_control;upload=BytesIO(raw);upload.name='synthetic.docx'
    monkeypatch.setattr(st,'file_uploader',lambda *a,**k:upload)
    previous=config.get_option('browser.gatherUsageStats')
    def box(app,label):return next(w for w in app.checkbox if w.label==label)
    try:
        config.set_option('browser.gatherUsageStats',False)
        app=AppTest.from_file(str(g.ROOT/'checker_ui.py'),default_timeout=60).run()
        app.selectbox(key='job').select(lab['job_type']).run();app.selectbox(key='mud').select('WBM').run()
        app.multiselect(key='active:CSG 20":WBM').select('Main').run();prefix='CSG 20":Main:'
        for key,value in [('volume',50.0),('density',104.0),('sg',3.2)]:app.number_input(key=prefix+key).set_value(value)
        app.selectbox(key=prefix+'base').select('Cement G Delijan');app.checkbox(key=prefix+'neat').check().run()
        box(app,'Check partial laboratory evidence').check().run()
        for key,value in lab['conditions'].items():app.number_input(key='lab:CSG 20":'+key).set_value(float(value))
        app.selectbox(key='lab-fluid:CSG 20"').select('Main').run();p='lab:CSG 20":Main:'
        assert not box(app,'I confirm these independent Lab reference inputs (not Word approval)').value
        for dataset in lab['measurements']['Main']['rheology']:app.checkbox(key=p+dataset+':selected').check().run()
        for group in ['filtrate','thickening','uca','crush']:app.checkbox(key=p+group+':selected').check().run()
        # Selected incomplete groups are transported unchanged and rejected by source.
        next(w for w in app.button if w.label=='Run Check').click().run(timeout=90)
        assert app.session_state['_private'].result['results']['C07']['status']=='REFERENCE_INPUT_ERROR'
        qc=lab['measurements']['Main']
        for key in ['free_water','free_water_45','surface_hardened_hours','api_fl','thickening_cell']:
            app.number_input(key=p+key).set_value(float(qc[key]))
        for key in ['thickening_test_start','thickening_30_bc','thickening_50_bc','thickening_time']:app.text_input(key=p+key).set_value(qc[key])
        for dataset,data in qc['rheology'].items():
            for rpm,value in data['readings'].items():app.number_input(key=p+dataset+':'+rpm).set_value(float(value))
            for key in ['gel_10_sec','gel_10_min']:app.text_input(key=p+dataset+':'+key).set_value(str(data[key]))
        for test,row in qc['compressive'].items():
            for key,value in row.items():
                if key!='selected':app.number_input(key=p+test+':'+key).set_value(float(value))
        app.run();assert app.session_state['_private'].result is None
        box(app,'I confirm these independent Lab reference inputs (not Word approval)').check().run()
        next(w for w in app.button if w.label=='Run Check').click().run(timeout=90)
        assert not app.exception
        r=app.session_state['_private'].current();actual=r['receipt']['inputs_snapshot']['lab']
        assert r['receipt']['lab_admission']['payload_admitted_by_fluid']=={'Main':True}
        assert actual['confirmed'] is True and actual['measurements']['Main']['api_fl']==6.2
        assert type(actual['measurements']['Main']['api_fl']) is float
        assert all(f['result']=='MATCH' for f in r['results']['C07']['findings'] if f['field']!='lab.recipe_lot')
        assert all(f['result']=='NOT_VERIFIABLE' and f['reference_state']=='MISSING_INDEPENDENT_LOT' for f in r['results']['C07']['findings'] if f['field']=='lab.recipe_lot')
        app.number_input(key=p+'api_fl').set_value(7.0).run()
        assert app.session_state['_private'].result is None and not box(app,'I confirm these independent Lab reference inputs (not Word approval)').value
        assert app.session_state['_private'].document.read_bytes()==raw
    finally:config.set_option('browser.gatherUsageStats',previous)


@pytest.fixture(scope='module')
def r2e_well_control():
    from test_c06 import operator
    from engineering_source import request
    op=operator()
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp',prefix='r2e-well-') as folder:
        path=Path(folder)/'synthetic.docx';source=request('render_well',op,docx=str(path))
        yield path.read_bytes(),op,source


def r2e_inputs(op):
    cop={'job_type':op['job_type'],'active_fluids':['Main'],'slurries':{'Main':{'client_volume_bbl':50.0,
        'density_pcf':118.0,'base_cement':'Cement G Delijan','cement_sg':3.2,'additives':[]}}}
    inputs=submitted(cop);inputs['fluids']={'job_type':op['job_type'],'mud_type':'WBM','fluids':deepcopy(op['fluids'])}
    inputs['hardware']=deepcopy(op)
    return inputs


def test_r2e_crossed_C05_volume_never_reaches_C06(r2e_well_control,monkeypatch):
    raw,op,_=r2e_well_control;inputs=r2e_inputs(op);inputs['hardware']['fluids']['Main']['volume']=51
    import c06_well
    monkeypatch.setattr(c06_well,'compare_document',lambda *a,**k:pytest.fail('Crossed C05 volume reached C06'))
    s=g.PrivateSession();p=s.store('synthetic.docx',raw);r=s.check(p,inputs)
    assert r['results']['C06']['status']=='INPUT_REJECTED' and 'C06' not in r['completed_adapters']
    assert 'C05' not in r['completed_adapters'] and 'NOT_VERIFIABLE' in r['availability']['C05']
    assert r['results']['C05']['status']=='PARTIAL_FINDINGS_ONLY' and r['results']['C05']['reference']['operator_input_sha256']==g.digest(inputs['fluids'])
    assert p.read_bytes()==raw


def r2e_draft(op):
    return {'hardware_on':True,'hardware':deepcopy(op['hardware']),'well_context':{
        'geothermal_selected':True,'well_geometry':deepcopy(op['well_geometry']),
        'geothermal_config':deepcopy(op['geothermal_config']),'placement_selected':True,
        'placement_config':deepcopy(op['placement_config']),'fluids_selected':True}}


def test_r2e_frozen_source_receipt_and_informational_capacity(r2e_well_control):
    raw,op,_=r2e_well_control;inputs=r2e_inputs(op);inputs['hardware']['mud_type']='WBM';draft=r2e_draft(op)
    s=g.PrivateSession();p=s.store('synthetic.docx',raw);r=s.check(p,inputs,draft=draft)
    assert r['receipt']['well_admission']=={'status':'SOURCE_ADMITTED_PARTIAL_REFERENCE','operator_sha256':g.digest(inputs['hardware']),'geometry_status':'INFORMATIONAL'}
    ref=r['results']['C06']['reference'];assert ref['operator_input_sha256']==g.digest(inputs['hardware'])
    assert ref['reference']['geometry']['client_requested_volumes_bbl']=={'Main':50}
    assert ref['reference']['geometry']['full_annular_capacity_bbl']>50
    geometry=next(f for f in r['results']['C06']['findings'] if f['field']=='geometry.reference')
    assert geometry['result']=='INFORMATIONAL' and geometry['locator'] is None
    assert r['receipt']['widget_snapshot']==draft and p.read_bytes()==raw
    changed=deepcopy(draft);changed['hardware'][0]['MD (m)']='1001'
    assert s.invalidate(g.digest(changed)) and s.current() is None and s.copy_output is s.volume_preview is s.dv_preview is None


@pytest.mark.parametrize('mutation',['job','rows','volume-type','active','directional','survey','ineligible-chart'])
def test_r2e_crossed_rows_volume_and_excluded_context_never_transport(r2e_well_control,monkeypatch,mutation):
    raw,op,_=r2e_well_control;inputs=r2e_inputs(op);inputs['hardware']['mud_type']='WBM';draft=r2e_draft(op)
    if mutation=='job':inputs['hardware']['job_type']='CMT PLUG'
    if mutation=='rows':inputs['hardware']['hardware'][0]['MD (m)']='1001'
    if mutation=='volume-type':inputs['hardware']['fluids']['Main']['volume']=50.0
    if mutation=='active':inputs['hardware']['fluids']={'Tail':inputs['hardware']['fluids']['Main']}
    if mutation=='directional':inputs['hardware']['well_geometry']['type']='Directional'
    if mutation=='survey':inputs['hardware']['well_geometry']['survey']=[]
    if mutation=='ineligible-chart':
        inputs['job_type']='CMT PLUG';inputs['cement']['job_type']='CMT PLUG';inputs['fluids']['job_type']='CMT PLUG';inputs['hardware']['job_type']='CMT PLUG'
    import c06_well
    monkeypatch.setattr(c06_well,'compare_document',lambda *a,**k:pytest.fail('Unbound C06 operator reached transport'))
    s=g.PrivateSession();p=s.store('synthetic.docx',raw);r=s.check(p,inputs,draft=draft)
    assert r['results']['C06']['status']=='INPUT_REJECTED' and 'C06' not in r['completed_adapters'] and p.read_bytes()==raw


@pytest.mark.parametrize('missing',['type','td_m','source','surface_temp','value'])
def test_r2e_incomplete_optional_profile_keeps_hardware(r2e_well_control,missing):
    _,op,_=r2e_well_control;inputs=r2e_inputs(op);ctx=r2e_draft(op)['well_context'];ctx['placement_selected']=False;ctx['fluids_selected']=False
    ctx['well_geometry' if missing in ('type','td_m') else 'geothermal_config'][missing]=None
    hop,status=g.well_input(inputs,op['hardware'],ctx,g.catalog())
    assert status['geothermal']=='INPUT_INCOMPLETE' and hop=={'job_type':op['job_type'],'hardware':op['hardware']}


def test_r2e_source_choice_receipt_no_stale_forged_or_foreign_reuse(r2e_well_control):
    _,op,_=r2e_well_control;s=g.PrivateSession();proof=s.inspect_hardware_choices(op['job_type'],op['hardware'])
    assert proof['source']['operator_input_sha256']==g.digest({'job_type':op['job_type'],'hardware':op['hardware']})
    assert proof['source']['reference']['source_hardware_choices'] and s.current_hardware_choices(op['job_type'],op['hardware'])==proof
    other=g.PrivateSession();other.well_choices=deepcopy(proof)
    assert other.current_hardware_choices(op['job_type'],op['hardware']) is None
    s.well_choices=deepcopy(proof);s.well_choices['source']['reference']['source_hardware_choices']={}
    assert s.current_hardware_choices(op['job_type'],op['hardware']) is None
    s.well_choices=deepcopy(proof);rows=deepcopy(op['hardware']);rows[0]['MD (m)']='1001'
    assert s.current_hardware_choices(op['job_type'],rows) is None


@pytest.mark.parametrize('mutation',['operator','source','informational'])
def test_r2e_source_response_and_geometry_cannot_be_promoted(r2e_well_control,monkeypatch,mutation):
    raw,op,_=r2e_well_control;inputs=r2e_inputs(op)
    import c06_well
    real=c06_well.compare_document
    def swapped(*a,**k):
        result=real(*a,**k)
        if mutation=='informational':next(f for f in result['findings'] if f['field']=='geometry.reference')['result']='MATCH'
        else:result['reference']['operator_input_sha256' if mutation=='operator' else 'source_sha']='0'*64
        return result
    monkeypatch.setattr(c06_well,'compare_document',swapped)
    s=g.PrivateSession();p=s.store('synthetic.docx',raw)
    with pytest.raises(ValueError,match='C06'):s.check(p,inputs)
    assert s.current() is None and s.copy_output is None and p.read_bytes()==raw


def test_r2e_source_host_tokens_and_nonvertical_scope_are_explicit(r2e_well_control):
    _,op,_=r2e_well_control;s=g.PrivateSession();proof=s.inspect_hardware_choices(op['job_type'],op['hardware']);ctx=r2e_draft(op)['well_context'];inputs=r2e_inputs(op)
    token=next(k for k,v in proof['source']['reference']['source_hardware_choices'].items() if v['description']=='Casing')
    ctx['placement_config']['target_row']=token;hop,status=g.well_input(inputs,op['hardware'],ctx,s.source_catalog,proof)
    assert hop['placement_config']['target_row']==token
    ctx['well_geometry']['type']=None;hop,status=g.well_input(inputs,op['hardware'],ctx,s.source_catalog,proof)
    assert 'placement_config' not in hop and status['placement'].startswith('NOT_VERIFIABLE')


def test_r2e_ui_optional_profile_and_placement_are_typed(r2e_well_control,monkeypatch):
    from io import BytesIO
    import pandas as pd
    import streamlit as st
    from streamlit import config
    from streamlit.testing.v1 import AppTest
    raw,op,_=r2e_well_control;upload=BytesIO(raw);upload.name='synthetic.docx';rows=deepcopy(op['hardware'])
    monkeypatch.setattr(st,'file_uploader',lambda *a,**k:upload);original_editor=st.data_editor;fields=g.catalog()['hardware_fields']
    def editor(frame,*a,**k):return pd.DataFrame(rows,columns=frame.columns) if list(frame.columns)==fields else original_editor(frame,*a,**k)
    monkeypatch.setattr(st,'data_editor',editor);previous=config.get_option('browser.gatherUsageStats')
    def box(app,label):return next(w for w in app.checkbox if w.label==label)
    try:
        config.set_option('browser.gatherUsageStats',False);app=AppTest.from_file(str(g.ROOT/'checker_ui.py'),default_timeout=60).run()
        app.selectbox(key='job').select(op['job_type']).run();app.selectbox(key='mud').select('WBM').run();app.multiselect(key='active:'+op['job_type']+':WBM').select('Spacer').run()
        box(app,'Provide independent equipment and well prerequisites').check().run();prefix='c06:'+op['job_type']+':'
        assert app.selectbox(key=prefix+'type').value is None and app.number_input(key=prefix+'td').value is None
        box(app,'C06 check independent Vertical geothermal / temperature').check().run()
        assert app.number_input(key=prefix+'surface').value is None
        next(w for w in app.button if w.label=='Run Check').click().run(timeout=90)
        r=app.session_state['_private'].current();assert r['results']['C06']['reference']['reference']['well'] is None
        app.selectbox(key=prefix+'type').select('Vertical');app.number_input(key=prefix+'td').set_value(1000.0)
        app.selectbox(key=prefix+'temp-source').select('BHST').run()
        app.number_input(key=prefix+'surface').set_value(80.0);app.number_input(key=prefix+'temp-value').set_value(180.0)
        box(app,'C06 check optional source placement / capacity (informational)').check().run()
        app.selectbox(key=prefix+'target').select('__manual__').run();app.number_input(key=prefix+'target-md').set_value(1000.0)
        app.selectbox(key=prefix+'excess').select('ignore').run()
        next(w for w in app.button if w.label=='Run Check').click().run(timeout=90)
        assert not app.exception;r=app.session_state['_private'].current();hop=r['receipt']['inputs_snapshot']['hardware']
        assert hop['well_geometry']=={'version':1,'type':'Vertical','td_m':1000.0} and 'survey' not in hop['well_geometry']
        assert hop['geothermal_config']['surface_temp']==80.0 and type(hop['geothermal_config']['surface_temp']) is float
        assert r['receipt']['well_admission']['geometry_status']=='INFORMATIONAL'
        assert r['results']['C06']['reference']['reference']['geometry']['client_requested_volumes_bbl']=={}
        app.number_input(key=prefix+'td').set_value(1001.0).run();assert app.session_state['_private'].result is None
        assert app.session_state['_private'].document.read_bytes()==raw
    finally:config.set_option('browser.gatherUsageStats',previous)


@pytest.mark.parametrize('job',['CMT PLUG WITH CT','CMT PLUG','CMT SQUEEZE','LNR 7"','LNR 5"','LNR 4 1/2"','TIE BACK LNR 7"'])
def test_r2f_source_jobs_do_not_borrow_ordinary_C09_intake(procedure_control,procedure_catalog,job):
    _,inputs,_=procedure_control;inputs=deepcopy(inputs);context=procedure_context(inputs['procedure'])
    inputs['job_type']=job
    op,status=g.procedure_input(inputs,context,procedure_catalog)
    assert op is None and 'NOT_VERIFIABLE' in status
    assert job in procedure_catalog['jobs']
    # Historical R2F rejection remains a crossed-job negative. B3 independently proves the new complete paths.
    # B6 admits CT only with its full current measured/source context. This
    # historical crossed-job input still cannot borrow the ordinary reference.
    assert job in procedure_catalog['procedure']['jobs']


@pytest.mark.parametrize('role',['Spacer','Pre Flush','Scavenger','Diesel','Spacer Ahead','Spacer Behind'])
def test_r2f_special_role_intake_requires_its_own_complete_NOTE_context(procedure_control,procedure_catalog,role):
    _,inputs,_=procedure_control;inputs=deepcopy(inputs);context=procedure_context(inputs['procedure']);inputs['active_fluids'].append(role)
    op,status=g.procedure_input(inputs,context,procedure_catalog)
    assert op is None and 'NOT_VERIFIABLE' in status


def test_r2f_unavailable_C09_receipt_has_no_completed_stage_or_copy_claim(procedure_control,monkeypatch):
    import c09_procedure
    from subprocess import TimeoutExpired
    original,inputs,_=procedure_control
    def unavailable(*args):raise TimeoutExpired('/private/secret-worker',90,stderr='PRIVATE-NARRATIVE-PAYLOAD')
    monkeypatch.setattr(c09_procedure,'compare_document',unavailable)
    s=g.PrivateSession();path=s.store('synthetic.docx',original);r=s.check(path,deepcopy(inputs))
    assert r['results']['C09']['status']=='NOT_VERIFIABLE' and 'C09' not in r['completed_adapters']
    assert {'C02','C03','C05'}<=set(r['completed_adapters']) and r['run_outcome']=='PARTIAL_FINDINGS_ONLY'
    assert r['receipt']['well_admission']['status']=='SOURCE_ADMITTED_PARTIAL_REFERENCE' and 'C06' not in r['completed_adapters']
    a=r['receipt']['C09_stage_availability'];assert a==r['results']['C09']['availability']
    assert all(x['state']=='SOURCE_BLOCKED' and not x['sequence_complete'] for x in a['stages'])
    assert a['verified_production_claim_instances']==0 and a['authentic_golden_status']=='NOT_RUN'
    assert 'PRIVATE-NARRATIVE-PAYLOAD' not in json.dumps(r) and '/private/secret-worker' not in json.dumps(r)
    with pytest.raises(ValueError):s.create_selected_copy(['C09:procedure.sequence'],True)
    other=g.PrivateSession();other.result=r;other.document=path
    with pytest.raises(ValueError):other.current()
    s.invalidate('changed-independent-context');assert s.current() is s.copy_output is s.volume_preview is s.dv_preview is None
    assert path.read_bytes()==original


def test_r2g2_grouped_atom_provenance_preserves_whole_and_conflicting_judgments():
    whole={'field':'ordered_notes','section':'geothermal','slurry':None,'locator':{'body_block':9},
        'result':'MATCH','raw_reported_text':'whole literal NOTE','source_wording':'whole literal NOTE',
        'source_function':'original source','source_sha':'source-pin','source_document_sha256':'document-pin'}
    atom=dict(whole,field='ordered_notes.density_conditions.atom',raw_reported_text='literal',source_wording='literal',
        read_only=True,correction_eligible=False,independent_reference_sha256='current-reference',job_type='CSG 7"',
        atom_proof={'character_span':[6,13],'measurement':False})
    conflicting=dict(whole,result='NOT_VERIFIABLE',reason='Unproved overlapping association')
    rows=g.findings_table({'C09':{'status':'PARTIAL_FINDINGS_ONLY','findings':[whole,atom,conflicting]}})
    assert len(rows)==1 and len(rows[0]['Judgments'])==3
    assert [j['finding'] for j in rows[0]['Judgments']]==[whole,atom,conflicting]
    visible=rows[0]['Reason/locator']
    assert all(value in visible for value in ['READ_ONLY_LITERAL_ATOM','WHOLE_PARAGRAPH_OR_SEQUENCE',
        'current-reference','document-pin','source-pin','character_span'])
    assert 'MATCH' in rows[0]['Status'] and 'NOT_VERIFIABLE' in rows[0]['Status']
    blocked=dict(atom,result='NOT_VERIFIABLE',locator=None,atom_proof=None)
    blocked_rows=g.findings_table({'C09':{'status':'NOT_VERIFIABLE','findings':[blocked]}})
    assert any('UNPROVED_LITERAL_ATOM' in row['Reason/locator'] for row in blocked_rows)


@pytest.mark.parametrize('adapter,read_only',[('C08',False),('C09',False),('C09',True)])
def test_r2g2_narrative_evidence_never_suggests_numeric_replacement(adapter,read_only):
    f={'field':'narrative-only','section':'procedure','result':'DISCREPANCY','locator':{'body_block':1},
        'source_rounded_expected':'unproved replacement','unit':'unproved','read_only':read_only}
    rows=g.findings_table({adapter:{'status':'PARTIAL_FINDINGS_ONLY','findings':[f]}})
    rows[0]['Message eligible']=True
    message=g.engineer_message({'rows':rows,'run_outcome':'PARTIAL_FINDINGS_ONLY','completed_adapters':[adapter]})
    assert 'unproved replacement' not in message and 'No exact replacement' in message


def b2_program(job):
    from test_c08 import operator
    p=operator(job)
    if job.startswith('LNR '):
        size,inside={'LNR 7"':('7',6),'LNR 5"':('5',4),'LNR 4 1/2"':('4.5',4)}[job]
        def row(description,md,size,inside):
            return {'Description':description,'MD (m)':md,'Size (in)':size,'ID (in)':inside}
        p['hardware']=[row('Drill Pipes','500',size,inside),row('Liner Lap','500',size,inside),
            row('Liner Shoe','500-1000',size,inside),row('Previous Casing','600','9.625',8.535),
            row('Open Hole Size','600-1000','8.5',8.5)]
    return p


@pytest.mark.parametrize('job',['CSG 7"','CMT PLUG','LNR 7"','LNR 5"','LNR 4 1/2"'])
def test_b2_shared_native_source_summary_and_procedure_physical_controls(job):
    from narrative_source import request
    from test_c08 import summary_paragraph
    p=b2_program(job)
    op={'program':p,'preparation':{'Main':{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':5,
        'surface_hardened_hours':8}},'well_geometry':{'version':1,'type':'Vertical','td_m':1000}}
    inputs=submitted(p['cement_operator'])
    inputs.update(fluids={'job_type':job,'mud_type':'WBM','fluids':p['fluids']},
        hardware={'job_type':job,'hardware':p['hardware']},summary=p,procedure=op)
    session=g.PrivateSession();context=procedure_context(op);context['automatic_summary']=True
    assert g.procedure_input(inputs,context,session.source_catalog)[0]==op
    summary_context=deepcopy(context)
    for key in ('tank_name','dead_volume_bbl','surface_hardened_hours'):summary_context['roles']['Main'].pop(key)
    summary_context.pop('td_m')
    assert g.procedure_input(inputs,summary_context,session.source_catalog,summary_only=True)[0]==p
    assert g.procedure_input(inputs,summary_context,session.source_catalog)[0] is None
    rendered=Path(tempfile.mkdtemp(dir=g.ROOT/'tmp',prefix='b2-'))/'control.docx'
    request(op,'render_procedure',str(rendered));original=rendered.read_bytes()
    document=Document(rendered);para=summary_paragraph(document);assert '50.0 bbl' in para.text
    para.text=para.text.replace('50.0 bbl','51.0 bbl');mutated=session.folder/'changed.docx';document.save(mutated)
    assert original!=mutated.read_bytes()
    for raw,expected in ((original,'MATCH'),(mutated.read_bytes(),'DISCREPANCY')):
        path=session.store('synthetic.docx',raw)
        result=session.check(path,deepcopy(inputs),draft={'procedure':context})
        assert {'C02','C03','C05','C08','C09'}<=set(result['completed_adapters'])
        assert result['receipt']['well_admission']['status']=='SOURCE_ADMITTED_PARTIAL_REFERENCE' and 'C06' not in result['completed_adapters']
        summary=result['results']['C08'];whole=summary['findings'][0]
        assert whole['result']==expected and whole['locator'] and '50.0 bbl' in whole['source_wording']
        blocks=[f for f in summary['findings'] if f.get('block_proof')]
        assert len(blocks)==3
        assert blocks[-1]['result']==expected
        for f in blocks:
            a,b=f['character_span'];assert whole['raw_reported_text'][a:b]==f['raw_reported_text']
            assert f['read_only'] and f['correction_eligible'] is False and f['measurement'] is False
        rows=[r for r in result['rows'] if any(j['adapter']=='C08' for j in r['Judgments'])]
        assert any('READ_ONLY_SOURCE_PARAGRAPH' in r['Reason/locator'] for r in rows)
        assert any('READ_ONLY_SOURCE_PLACEMENT' in r['Reason/locator'] for r in rows)
        assert not any('UNPROVED_LITERAL_ATOM' in r['Reason/locator'] for r in rows)
        assert result['receipt']['C08_mode']=='AUTOMATIC_SOURCE'
        assert result['receipt']['C08_operator_sha256']==g.digest(p)
        assert result['receipt']['C08_status']=='PARTIAL_FINDINGS_ONLY'
        assert session.current()==result and path.read_bytes()==raw
        assert '51.0 bbl' not in result['message'] and 'expected 50' not in result['message']
        assert any(f['field']=='ordered_notes' and f['result']=='MATCH' for f in result['results']['C09']['findings'])
    other=g.PrivateSession();other.result=result;other.document=path
    with pytest.raises(ValueError):other.current()
    assert session.invalidate('changed-input') and session.current() is None
    assert rendered.read_bytes()==original


@pytest.mark.parametrize('crossed',['job','volume','density','rate','hardware','metadata','cement_rejected','fluid_rejected','draft','conflict','unselected','timeout'])
def test_b2_automatic_summary_native_trust_boundary(procedure_control,monkeypatch,crossed):
    import c08_summary
    from subprocess import TimeoutExpired
    original,inputs,_=procedure_control;inputs=deepcopy(inputs);op=inputs.pop('procedure')
    inputs['summary']=deepcopy(op['program']);context=procedure_context(op)
    context.update(selected=False,automatic_summary=True)
    draft={'procedure':context}
    if crossed=='job':inputs['summary']['job_type']='CMT PLUG'
    elif crossed in ('volume','density','rate'):
        key={'volume':'volume','density':'density','rate':'pump_rate'}[crossed]
        inputs['summary']['fluids']['Main'][key]=49 if crossed=='volume' else 118 if crossed=='density' else 3
    elif crossed=='hardware':inputs['summary']['hardware'][0]['MD (m)']='999'
    elif crossed=='metadata':inputs['summary']['executive_summary_config']['job_type']='CMT PLUG'
    elif crossed=='cement_rejected':
        inputs['cement']['slurries']['Main']['cement_sg']=0
        inputs['summary']['cement_operator']=deepcopy(inputs['cement'])
    elif crossed=='fluid_rejected':
        inputs['fluids']['fluids']['Main']['pump_rate']='not a source rate'
        inputs['summary']['fluids']=deepcopy(inputs['fluids']['fluids'])
    elif crossed=='draft':draft['procedure']['target_depth_m']=999
    elif crossed=='conflict':draft['confirmed']=True
    elif crossed=='unselected':draft['procedure']['automatic_summary']=False
    else:
        def unavailable(*args):raise TimeoutExpired('/private/secret-worker',90,stderr='PRIVATE-B2-STDERR')
        monkeypatch.setattr(c08_summary,'compare_document',unavailable)
    session=g.PrivateSession();path=session.store('synthetic.docx',original)
    if crossed in ('draft','conflict','unselected','job','volume','density','rate','hardware','metadata'):
        with pytest.raises(ValueError,match='draft|conflict'):session.check(path,inputs,draft=draft)
    else:
        r=session.check(path,inputs,draft=draft)
        assert 'C08' not in r['completed_adapters']
        assert r['receipt']['C08_status']!='PARTIAL_FINDINGS_ONLY'
        assert r['receipt']['well_admission']['status']=='SOURCE_ADMITTED_PARTIAL_REFERENCE' and 'C06' not in r['completed_adapters']
        assert 'PRIVATE-B2-STDERR' not in json.dumps(r) and '/private/secret-worker' not in json.dumps(r)
    assert path.read_bytes()==original


def test_b2_manual_unproved_summary_does_not_complete_or_claim_no_discrepancies(procedure_control):
    from test_c08 import summary_paragraph
    original,inputs,_=procedure_control
    document=Document(BytesIO(original));para=summary_paragraph(document);text='Synthetic independently approved manual reference; not copied from Word.'
    para._p.getparent().remove(para._p)
    manual={'job_type':inputs['job_type'],'manual_summary':{'text':text,'approval_reference':'Synthetic independent B2 approval',
        'text_sha256':sha256(text.encode()).hexdigest()}}
    inputs={'job_type':inputs['job_type'],'mud_type':'WBM','active_fluids':['Spacer Ahead'],
        'cement':None,'fluids':None,'hardware':None,'lab':None,'summary':manual}
    session=g.PrivateSession();missing=session.folder/'missing.docx';document.save(missing)
    path=session.store('missing.docx',missing.read_bytes());r=session.check(path,inputs)
    assert not r['completed_adapters'] and r['run_outcome']=='CHECK_NOT_RUN'
    assert r['message'].startswith('CHECK_NOT_RUN') and 'No discrepancies' not in r['message']
    path=session.store('original.docx',original);r=session.check(path,inputs)
    assert r['completed_adapters']==['C08'] and r['receipt']['C08_mode']=='INDEPENDENT_APPROVED_MANUAL_TEXT'
    assert r['results']['C08']['findings'][0]['result']=='DISCREPANCY'
    assert not any(f.get('block_proof') for f in r['results']['C08']['findings'])


def test_b2_source_summary_hardware_choice_is_current_and_session_owned(procedure_control):
    original,inputs,_=procedure_control;inputs=deepcopy(inputs)
    inputs['summary']=deepcopy(inputs.pop('procedure')['program'])
    own=g.PrivateSession();choice=own.inspect_hardware_choices(inputs['job_type'],inputs['hardware']['hardware'])
    token=next(k for k,v in choice['source']['reference']['source_hardware_choices'].items() if v['description']=='Casing')
    inputs['summary']['executive_summary_config']['placement_context_rows']=[token]
    path=own.store('synthetic.docx',original);r=own.check(path,inputs)
    assert 'C08' in r['completed_adapters']
    foreign=g.PrivateSession();foreign.well_choices=choice
    path=foreign.store('synthetic.docx',original);r=foreign.check(path,inputs)
    assert 'C08' not in r['completed_adapters'] and r['availability']['C08']=='INPUT_REJECTED'
    changed=deepcopy(inputs);changed['hardware']['hardware'][0]['MD (m)']='999'
    changed['summary']['hardware']=deepcopy(changed['hardware']['hardware'])
    path=own.store('synthetic.docx',original);r=own.check(path,changed)
    assert 'C08' not in r['completed_adapters']
    assert own.current_hardware_choices(changed['job_type'],changed['hardware']['hardware']) is None


def test_b2_ui_explicit_optional_source_mode_and_preparation(ui_boundary):
    app=ready_boundary_page(ui_boundary)
    assert app.checkbox(key='c08:automatic').value is False
    app.checkbox(key='c08:automatic').check().run()
    assert not app.exception
    assert not any(n.key.startswith('c09:') and n.key.endswith(':tank') for n in app.selectbox)
    assert not any(n.key.endswith(':hours') for n in app.number_input)
    app.button[0].click().run()
    r=app.session_state['_private'].current()
    assert 'C08' not in r['completed_adapters'] and {'C02','C03'}<=set(r['completed_adapters'])
    app.checkbox(key='c09:selected').check().run()
    assert_no_boundary_result(app)
    job=app.selectbox(key='job').value
    assert app.selectbox(key=f'{job}:Main:preparation:tank').value is None
    assert app.number_input(key=f'c09:{job}:Main:hours').value is None
    app.checkbox(key=f'approved:{job}').check().run()
    assert not app.exception and app.button[0].disabled
    assert any('mode conflict' in w.value for w in app.warning)


def test_b2_common_context_excess_cannot_override_independent_target(procedure_control,procedure_catalog):
    _,inputs,_=procedure_control;inputs=deepcopy(inputs);context=procedure_context(inputs['procedure'])
    context.update(automatic_summary=True,excess={'manual_depth_m':999})
    assert g.procedure_input(inputs,context,procedure_catalog)[0] is None
    assert g.procedure_input(inputs,context,procedure_catalog,summary_only=True)[0] is None


@pytest.mark.parametrize('job',['CSG 7"','CMT PLUG','LNR 7"','LNR 5"','LNR 4 1/2"'])
def test_b2_admitted_family_rejects_its_own_invalid_source_context(procedure_catalog,job):
    from narrative_source import request
    program=b2_program(job)
    op={'program':program,'preparation':{'Main':{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':5,
        'surface_hardened_hours':8}},'well_geometry':{'version':1,'type':'Vertical','td_m':1000}}
    inputs=submitted(program['cement_operator'])
    inputs.update(fluids={'job_type':job,'mud_type':'WBM','fluids':program['fluids']},
        hardware={'job_type':job,'hardware':program['hardware']})
    context=procedure_context(op);context['automatic_summary']=True
    assert g.procedure_input(inputs,context,procedure_catalog)[0]==op
    context['roles']['Main']['top_mode']='unissued top mode'
    assert g.procedure_input(inputs,context,procedure_catalog)[0] is None
    assert g.procedure_input(inputs,context,procedure_catalog,summary_only=True)[0] is None
    invalid=deepcopy(program);invalid['tops']['Main']['top_mode']='unissued top mode'
    with pytest.raises(ValueError,match='Unproved top mode'):request(invalid)


@pytest.mark.parametrize('crossed',['mud','confirmation'])
def test_b2_common_program_requires_typed_confirmation_and_current_mud(procedure_control,procedure_catalog,crossed):
    _,inputs,_=procedure_control;inputs=deepcopy(inputs);context=procedure_context(inputs['procedure'])
    context['automatic_summary']=True
    assert g.procedure_input(inputs,context,procedure_catalog)[0]==inputs['procedure']
    if crossed=='mud':inputs['fluids']['mud_type']='OBM'
    else:context['no_additional_context']='confirmed'
    assert g.procedure_input(inputs,context,procedure_catalog)[0] is None
    assert g.procedure_input(inputs,context,procedure_catalog,summary_only=True)[0] is None


@pytest.mark.parametrize('dependency',['C05','C06'])
def test_b3_C09_requires_current_dependency_receipt_before_dispatch(procedure_control,monkeypatch,dependency):
    import c05_fluids,c06_well,c09_procedure
    original,inputs,_=procedure_control;module=c05_fluids if dependency=='C05' else c06_well
    compare=module.compare_document
    def stale(*args):
        result=compare(*args);result['status']='NOT_VERIFIABLE'
        return result
    monkeypatch.setattr(module,'compare_document',stale)
    calls=[];procedure_compare=c09_procedure.compare_document
    def tracked(*args):
        calls.append(True)
        return procedure_compare(*args)
    monkeypatch.setattr(c09_procedure,'compare_document',tracked)
    session=g.PrivateSession();path=session.store('synthetic.docx',original);result=session.check(path,deepcopy(inputs))
    assert not calls and 'C09' not in result['completed_adapters']
    assert 'current' in result['availability']['C09'].lower()
    assert 'C02' in result['completed_adapters'] and path.read_bytes()==original


@pytest.mark.parametrize('value',[True,1.0])
def test_b3_typed_hardware_identity_never_aliases_measurements(procedure_control,procedure_catalog,value):
    _,inputs,_=procedure_control;inputs=deepcopy(inputs)
    inputs['hardware']['hardware'][0]['Joint (m)']=1
    p=inputs['procedure']['program'];p['hardware']=deepcopy(inputs['hardware']['hardware'])
    assert g.procedure_identity(inputs,inputs['procedure'],procedure_catalog)
    p['hardware'][0]['Joint (m)']=value
    assert not g.procedure_identity(inputs,inputs['procedure'],procedure_catalog)


@pytest.mark.parametrize('job',['TIE BACK LNR 7"','TIE BACK LNR 5"','CMT SQUEEZE'])
def test_b3_current_job_intake_and_receipt_reject_stale_foreign_tokens(job,procedure_catalog):
    from test_c09 import b3_job_operator
    from narrative_source import request
    op=b3_job_operator(job);p=op['program'];inputs=submitted(p['cement_operator'])
    inputs.update(fluids={'job_type':job,'mud_type':'WBM','fluids':deepcopy(p['fluids'])},
        hardware={'job_type':job,'hardware':deepcopy(p['hardware'])})
    context={'selected':True,'automatic_summary':True,'well_type':'Vertical','td_m':1200,'geo_md':p['geo_md'],
        'target_mode':p['placement_config']['target_row'],'target_depth_m':None,'excess_mode':'ignore','excess':{},
        'no_additional_context':True,'roles':{'Main':{**op['preparation']['Main'],**p['tops']['Main'],
            'volume_basis':'client_request','qualifiers':{k:v for k,v in p['executive_summary_config']['per_slurry']['Main'].items() if k!='volume_basis'}}}}
    if 'TIE BACK' in job:context.update(host_row=p['placement_config']['host_row'],tie_back_origin='Shoe')
    else:context.update(squeeze_scope='Casing Region',squeeze_context_row=p['executive_summary_config']['squeeze_context_row'])
    session=g.PrivateSession();choice=session.inspect_hardware_choices(job,p['hardware'])
    for summary_only in (False,True):
        admitted,status=g.procedure_input(inputs,context,procedure_catalog,summary_only=summary_only,choices=choice)
        assert admitted==(p if summary_only else op) and status.startswith('READY')
        assert g.procedure_input(inputs,context,procedure_catalog,summary_only=summary_only)[0] is None
    inputs.update(summary=deepcopy(p),procedure=deepcopy(op))
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp',prefix='b3-intake-') as folder:
        fixture=Path(folder)/'synthetic.docx';request(op,'render_procedure',str(fixture));original=fixture.read_bytes()
        path=session.store('synthetic.docx',original);result=session.check(path,inputs)
        assert {'C02','C05','C08','C09'}<=set(result['completed_adapters'])
        assert result['receipt']['well_admission']['status']=='SOURCE_ADMITTED_PARTIAL_REFERENCE' and 'C06' not in result['completed_adapters']
        assert result['receipt']['inputs_snapshot']['procedure']==op
        assert path.read_bytes()==original and result['docx_written'] is False
        foreign=g.PrivateSession();other=foreign.store('synthetic.docx',original)
        refused=foreign.check(other,inputs)
        assert 'C08' not in refused['completed_adapters'] and 'C09' not in refused['completed_adapters']
        changed=deepcopy(p['hardware']);changed[0]['MD (m)']='1300'
        assert session.current_hardware_choices(job,changed) is None
        assert session.current_hardware_choices(job,p['hardware']) is None
        result=session.check(path,inputs)
        assert 'C08' not in result['completed_adapters'] and 'C09' not in result['completed_adapters']


@pytest.fixture(scope='session')
def b4_program(tmp_path_factory):
    """One actual source recipe covers dry, wet powder/liquid, salt and neat."""
    from engineering_source import request
    folder=tmp_path_factory.mktemp('b4-program')
    op=json.loads((g.ROOT/'c04/fixtures/operator-main.json').read_text())
    mixed=op['slurries']['Main'];op['active_fluids']=['Scavenger','Lead','Main']
    op['slurries']={'Scavenger':dict(deepcopy(mixed),client_volume_bbl=12,density_pcf=100),
        'Lead':dict(deepcopy(mixed),client_volume_bbl=30,density_pcf=110,additives=[]),'Main':mixed}
    prep={n:{'tank_name':tank,'dead_volume_bbl':dead} for n,tank,dead in (
        ('Scavenger','Mud Reserve Tanks',2),('Lead','Mud Reserve Tanks',0),('Main','Mud Reserve Tanks',5))}
    path=g.ROOT/'tmp'/('b4-'+folder.name+'-'+sha256(str(folder).encode()).hexdigest()[:12]+'.docx')
    source=request('render_cement',{'cement_operator':op,'preparation':prep},docx=str(path))
    return op,prep,path,source


def b4_compare(path,op,prep):
    import cement_program
    baseline=g.c04_runtime.call({'action':'baseline','docx':str(path),'operator':op})
    before=deepcopy(baseline)
    result=cement_program.compare_document(path,op,baseline,prep)
    assert baseline==before
    return result,baseline


def test_b4_all_field_columns_distinct_roles_scavenger_zero_and_missing(b4_program):
    op,prep,path,source=b4_program
    # C04 owns the private DOCX boundary, including the immutable baseline.
    s=g.PrivateSession();stored=s.store('source.docx',path.read_bytes())
    result=s.check(stored,dict(submitted(op),preparation=prep));adapter=result['results']['Cementing Program']
    assert adapter['status']=='PARTIAL_FINDINGS_ONLY'
    assert not [f for f in adapter['findings'] if f['result']!='MATCH']
    assert {'C02','C03','Cementing Program'}<=set(result['completed_adapters'])
    for role in op['slurries']:
        fields={f['field'] for f in adapter['findings'] if f['slurry']==role}
        assert {'cement_program.volume','cement_program.solution','cement_program.total_preparation_water','cement_program.mixing_tank'}<=fields
        assert any(f.endswith('.lbs / sk') for f in fields)
    for header in ('Item','Name','Material Type','(lbs or gal)/sk','(lbs or gal)/bbl','lbs or gal (with dead Vol.)'):
        assert any(f['field'].endswith('.'+header) and f['result']=='MATCH' for f in adapter['findings'])
    assert all(f['correction_eligible'] is False for f in adapter['findings'])
    assert source['reference']['base_invariants_preserved'] is True
    absent=deepcopy(prep);absent['Main']={'tank_name':None,'dead_volume_bbl':None}
    other=s.check(stored,dict(submitted(op),preparation=absent))['results']['Cementing Program']
    main=[f for f in other['findings'] if f['slurry']=='Main']
    assert all(f['result']=='MATCH' for f in main if f['field'] in ('cement_program.volume','cement_program.solution'))
    assert all(f['result']=='NOT_VERIFIABLE' for f in main if f['field'].endswith('with dead Vol.)'))
    assert result['results']['C03']==s.result['results']['C03']
    assert stored.read_bytes()==path.read_bytes()


def test_b4_independently_changed_values_membership_units_and_note(b4_program):
    op,prep,path,_=b4_program;s=g.PrivateSession();stored=s.store('original.docx',path.read_bytes());doc=Document(stored)
    def table(role,suffix):return next(t for t in doc.tables if t.rows[0].cells[0].text==role+' Cement Slurry '+suffix)
    data=table('Main','Data');data.cell(1,1).text='51 bbl';data.cell(4,3).text='999.9 bbl'
    blend=table('Main','Blend Data');blend.cell(2,4).text='109.0';blend.cell(3,2).text='CUSTOM POWDER';blend.cell(3,3).text='999999 lb'
    adds=table('Main','Additives Data')
    adds.rows[2].cells[4].text='99.0';adds.rows[2].cells[5].text='99.0';adds.rows[2].cells[6].text='999999.0'
    # Known liquid row: wrong units withhold arithmetic credit rather than coercion.
    adds.rows[3].cells[4].text='99.0 lb/sk'
    # Missing salt, extra identity and duplicate wet powder are separate claims.
    adds._tbl.remove(adds.rows[4]._tr)
    extra=deepcopy(adds.rows[2]._tr);adds._tbl.append(extra)
    extra=deepcopy(adds.rows[3]._tr);adds._tbl.append(extra)
    adds.rows[-1].cells[1].text='Independent extra material'
    # Keep one unique powder row for dose/gross negatives; duplicate liquid instead.
    adds.rows[-2].cells[1].text='C03 Liquid'
    for p in doc.paragraphs:
        if 'Mix above Additives in' in p.text and 'Mud Reserve Tanks' in p.text and 'Main' not in p.text:
            # Select by independently known Main chain below, never source by Word.
            previous=p._p.getprevious()
            if previous is adds._tbl:p.text=p.text.split('Mix above Additives in',1)[0]+'Mix above Additives in 9999.9 bbl Fresh Water at Wrong Tank.'
    changed=s.folder/'mutations.docx';doc.save(changed)
    a,_=b4_compare(changed,op,prep);fs=a['findings']
    for suffix in ('volume','solution','blend.Cement G Delijan.lbs / sk','blend.C03 Dry.Material Type',
            'additives.C03 Powder.(lbs or gal)/sk','additives.C03 Powder.(lbs or gal)/bbl',
            'additives.C03 Powder.lbs or gal (with dead Vol.)','additives.rows.missing',
            'additives.rows.extra','additives.rows.duplicate','mixing_tank','total_preparation_water'):
        assert any(f['field']=='cement_program.'+suffix and f['slurry']=='Main' and f['result']=='DISCREPANCY' for f in fs),suffix
    assert all(f['result'] not in ('MATCH','DISCREPANCY') for f in fs if f['slurry']=='Main' and 'C03 Liquid.' in f['field'])
    assert any(f['slurry']=='Scavenger' and f['field']=='cement_program.solution' and f['result']=='MATCH' for f in fs)
    assert stored.read_bytes()==path.read_bytes()


@pytest.mark.parametrize('mutation',['hidden','field','tracked','heading','split','duplicate-table','wrong-role','wrong-header','wrong-table','unit'])
def test_b4_physical_binding_never_recovers_by_position(b4_program,mutation):
    op,prep,path,_=b4_program;s=g.PrivateSession();p=s.store('original.docx',path.read_bytes());doc=Document(p)
    t=next(t for t in doc.tables if t.rows[0].cells[0].text=='Main Cement Slurry Additives Data')
    if mutation=='hidden':t.rows[2].cells[4].paragraphs[0].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    elif mutation in ('field','tracked'):
        t.rows[2].cells[4].paragraphs[0]._p.append(OxmlElement('w:fldSimple' if mutation=='field' else 'w:ins'))
    elif mutation=='heading':
        from checker_parser import heading
        p=next(p for p in doc.paragraphs if heading(p.text)=='cement')
        p.runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    elif mutation=='split':t.rows[2].cells[4].add_paragraph('1')
    elif mutation=='duplicate-table':t._tbl.addnext(deepcopy(t._tbl))
    elif mutation=='wrong-role':t.rows[0].cells[0].text='Lead Cement Slurry Additives Data'
    elif mutation=='wrong-header':t.rows[1].cells[5].text='gal/sk'
    elif mutation=='wrong-table':
        b=next(b for b in doc.tables if b.cell(0,0).text=='Main Cement Slurry Blend Data')
        # A wet identity in the dry table cannot inherit another row's numbers.
        t.rows[2].cells[1].text='C03 Dry';b.cell(3,1).text='C03 Powder'
    else:t.rows[2].cells[5].text='1 gal/sk'
    changed=s.folder/'changed.docx';doc.save(changed)
    if mutation=='tracked':
        with pytest.raises(ValueError,match='Unsupported body structure: ins'):b4_compare(changed,op,prep)
        return
    a,_=b4_compare(changed,op,prep)
    fs=[f for f in a['findings'] if f['slurry']=='Main' and f['field'].startswith('cement_program.additives')]
    if mutation=='wrong-table':assert any(f['result']=='DISCREPANCY' and '.rows.' in f['field'] for f in fs)
    elif mutation=='unit':assert any(f['result']=='NOT_VERIFIABLE' and f['field'].endswith('(lbs or gal)/bbl') for f in fs)
    else:assert fs and all(f['result']=='NOT_VERIFIABLE' for f in fs)


def test_b4_projection_identity_optional_input_and_shared_C09_boundary(b4_program,procedure_control,procedure_catalog,monkeypatch):
    import cement_program
    op,prep,path,_=b4_program;s=g.PrivateSession();p=s.store('source.docx',path.read_bytes())
    baseline=g.c04_runtime.call({'action':'baseline','docx':str(p),'operator':op})
    actual=cement_program.request('cement',{'cement_operator':op,'preparation':prep})
    for key in ('operator_input_sha256','source_sha','source_calls','source_module_sha256'):
        bad=deepcopy(actual);bad[key]=None
        monkeypatch.setattr(cement_program,'request',lambda *a,**kw:bad)
        with pytest.raises(ValueError):cement_program.compare_document(p,op,baseline,prep)
    monkeypatch.undo()
    for value in (True,-1,'0',float('inf')):
        bad=deepcopy(prep);bad['Main']['dead_volume_bbl']=value
        with pytest.raises(ValueError):cement_program.request('cement',{'cement_operator':op,'preparation':bad})
    bad=deepcopy(prep);bad['Main']['tank_name']='Unknown tank'
    with pytest.raises(ValueError):cement_program.request('cement',{'cement_operator':op,'preparation':bad})
    _,inputs,_=procedure_control;inputs=deepcopy(inputs);context=procedure_context(inputs['procedure'])
    inputs['preparation']={n:{k:v for k,v in x.items() if k!='surface_hardened_hours'} for n,x in inputs['procedure']['preparation'].items()}
    for item in context['roles'].values():
        item.pop('tank_name');item.pop('dead_volume_bbl')
    new,_=g.procedure_input(inputs,context,procedure_catalog)
    assert new==inputs['procedure']
    new['preparation']['Main']['dead_volume_bbl']+=1
    assert not g.procedure_identity(inputs,new,procedure_catalog)
    context['automatic_summary']=True
    inputs['preparation']['Main']={'tank_name':None,'dead_volume_bbl':None}
    assert g.procedure_input(inputs,context,procedure_catalog,summary_only=True)[0] is not None
    assert g.procedure_input(inputs,context,procedure_catalog)[0] is None


def test_b4_source_admitted_CT_scalar_without_stage_note_credit(controls):
    from engineering_source import request
    op=deepcopy(controls['op']);op['job_type']='CMT PLUG WITH CT'
    p=g.ROOT/'tmp'/('b4-ct-'+next(tempfile._get_candidate_names())+'.docx')
    source=request('render_cement',{'cement_operator':op,'preparation':{}},docx=str(p))
    s=g.PrivateSession();stored=s.store('CT.docx',p.read_bytes());a,_=b4_compare(stored,op,{})
    assert source['reference']['ct_note_blocked'] is True
    assert any(f['field']=='cement_program.solution' and f['result']=='MATCH' for f in a['findings'])
    assert all(f['result']=='NOT_VERIFIABLE' for f in a['findings'] if f['field']=='cement_program.preparation')


def test_b4_ui_shared_optional_preparation_and_independent_partial_run(ui_boundary):
    app=ready_boundary_page(ui_boundary);job=app.selectbox(key='job').value
    tank=f'{job}:Main:preparation:tank';dead=f'{job}:Main:preparation:dead'
    assert app.selectbox(key=tank).value is None and app.number_input(key=dead).value is None
    app.number_input(key=dead).set_value(0).run();app.button[0].click().run()
    r=app.session_state['_private'].current();assert r['receipt']['inputs_snapshot']['preparation']['Main']['dead_volume_bbl']==0
    assert r['receipt']['widget_snapshot']['preparation']==r['receipt']['inputs_snapshot']['preparation']
    app.number_input(key=dead).set_value(1).run();assert_no_boundary_result(app)
    app.multiselect(key=f'active:{job}:WBM').select('Lead').run()
    assert app.button[0].disabled
    # An independently approved manual Summary can run without admitting Lead.
    app.text_area(key=f'summary:{job}').set_value('Independent bounded summary').run()
    app.text_input(key=f'approval:{job}').set_value('B4 independent synthetic control').run()
    app.checkbox(key=f'approved:{job}').check().run()
    assert not app.button[0].disabled
    app.button[0].click().run();r=app.session_state['_private'].current()
    assert r['run_outcome']=='INPUT_INCOMPLETE' and not r['receipt']['cement_source_attempted']
    assert set(r['results'])=={'C08'} and 'No discrepancies detected' not in r['message']


def test_b4_malformed_attributed_preparation_note_preserves_other_findings(b4_program):
    import re
    from c09_procedure import attributed_notes
    op,prep,source_path,source=b4_program
    independent=deepcopy((op,prep));original=source_path.read_bytes()
    session=g.PrivateSession();stored=session.store('original.docx',original);doc=Document(stored)
    pattern=r'^NOTE \d+: Mix above Additives in (.*?) bbl Fresh Water at (.+)\.$'
    notes=attributed_notes(g.parse_docx(stored),op['slurries'],doc,['Scavenger'])
    main=[r for r in notes if r.get('narrative_identity_proved')
        and r.get('narrative_slurry_identity')=='Main' and 'Mix above Additives in' in r['raw_text']]
    assert len(main)==1 and re.fullmatch(pattern,main[0]['raw_text'])
    note=main[0];malformed=note['raw_text'][:-1]
    paragraph=next(p for p in doc.paragraphs if p._p is doc.element.body[note['locator']['body_block']])
    paragraph.text=malformed
    data=next(t for t in doc.tables if t.rows[0].cells[0].text=='Main Cement Slurry Data')
    data.rows[4].cells[3].text='999.9 bbl'
    changed=session.folder/'malformed.docx';doc.save(changed);changed_bytes=changed.read_bytes()
    assert changed_bytes!=original and stored.read_bytes()==source_path.read_bytes()==original
    parsed=g.parse_docx(changed)
    attributed=attributed_notes(parsed,op['slurries'],Document(changed),['Scavenger'])
    actual=[r for r in attributed if r.get('narrative_identity_proved')
        and r.get('narrative_slurry_identity')=='Main' and 'Mix above Additives in' in r['raw_text']]
    assert len(actual)==1 and actual[0]['locator']==note['locator'] and actual[0]['raw_text']==malformed
    assert re.fullmatch(pattern,malformed) is None
    result=session.check(changed,dict(submitted(op),preparation=prep))
    adapter=result['results']['Cementing Program']
    direct,baseline=b4_compare(changed,op,prep)
    assert adapter['status']=='PARTIAL_FINDINGS_ONLY' and adapter['findings']==direct['findings']
    assert result['results']['C03']==baseline
    assert {'C02','C03','Cementing Program'}<=set(result['completed_adapters'])
    projected=source['reference']['slurries']['Main']
    expected=re.fullmatch(r'Mix above Additives in (.*?) bbl Fresh Water at (.+)\.',projected['note_body'])
    assert expected is not None
    for field,index in [('total_preparation_water',1),('mixing_tank',2)]:
        affected=[f for f in adapter['findings'] if f['slurry']=='Main' and f['field']=='cement_program.'+field]
        assert len(affected)==1
        f=affected[0]
        assert f['result']=='NOT_VERIFIABLE' and f['reported_state']=='MALFORMED_PREPARATION_NOTE'
        assert f['source_rounded_expected']==expected[index]
        assert f['full_precision_expected']==(projected['total_water_bbl'] if index==1 else None)
        assert f['locator']==note['locator'] and f['section']==note['section'] and f['raw_reported_text']==malformed
        assert f['source_sha']==source['source_sha'] and f['independent_reference_sha256']==source['operator_input_sha256']
        assert f['source_document_sha256']==sha256(changed_bytes).hexdigest()
        assert f['delta'] is None and 'reported_token' not in f and f['correction_eligible'] is False
        assert 'malformed' in f['reason'].lower()
    fs=adapter['findings']
    assert any(f['slurry']=='Main' and f['field']=='cement_program.volume' and f['result']=='MATCH' for f in fs)
    assert any(f['slurry']=='Main' and f['field']=='cement_program.solution' and f['result']=='DISCREPANCY' for f in fs)
    assert any(f['slurry']=='Main' and '.blend.' in f['field'] and f['result']=='MATCH' for f in fs)
    for role in ('Lead','Scavenger'):
        for field in ('total_preparation_water','mixing_tank'):
            assert any(f['slurry']==role and f['field']=='cement_program.'+field and f['result']=='MATCH' for f in fs)
    assert result['original_records']==parsed['records'] and result['run_outcome']=='PARTIAL_FINDINGS_ONLY'
    assert 'No discrepancies detected' not in result['message']
    assert changed.read_bytes()==changed_bytes and stored.read_bytes()==source_path.read_bytes()==original
    assert (op,prep)==independent and session.current()['receipt']==result['receipt']


def test_b5_lots_draft_all_unverified_completion_and_selective_Lab(r2d_lab_control,monkeypatch):
    raw,lab,_=r2d_lab_control;inputs,draft=r2d_inputs(lab)
    inputs['lab']['lots']={'Main':{'Fresh Water':'ACTUAL-W'}}
    draft['lab_lots']={'Main':{'Fresh Water':'OTHER'}}
    import c07_lab
    original_compare=c07_lab.compare_document
    monkeypatch.setattr(c07_lab,'compare_document',lambda *a,**k:pytest.fail('Crossed lots reached source'))
    s=g.PrivateSession();p=s.store('source.docx',raw);rejected=s.check(p,inputs,draft=draft)
    assert rejected['results']['C07']['status']=='INPUT_REJECTED'
    monkeypatch.undo();inputs,draft=r2d_inputs(lab)
    doc=Document(p);table=next(t for t in doc.tables if t.rows[0].cells[0].text=='Test Basic Data')
    before=doc.add_paragraph('Tail Cement Slurry Results');table._tbl.addprevious(before._p)
    changed=s.folder/'unproved-role.docx';doc.save(changed)
    result=s.check(changed,inputs,draft=draft)
    assert result['results']['C07']['status']=='PARTIAL_FINDINGS_ONLY'
    assert all(f['result']=='NOT_VERIFIABLE' for f in result['results']['C07']['findings'])
    assert 'C07' not in result['completed_adapters']
    assert result['receipt']['lab_admission']['status']=='SOURCE_ADMITTED_PARTIAL_REFERENCE'
    assert result['receipt']['lab_admission']['comparison_status']=='NOT_VERIFIABLE'
    assert 'No discrepancies detected' not in result['message']
    partial=submitted(lab['cement_operator']);partial['cement']=None
    partial['active_fluids']=['Main','Lead'];lop=deepcopy(lab);lop.pop('cement_operator');lop['active_fluids']=['Main','Lead'];lop['confirmed']=False
    partial['lab']=lop
    selected=s.check(p,partial)
    assert selected['run_outcome']=='INPUT_INCOMPLETE' and not selected['receipt']['cement_source_attempted']
    assert 'C07' in selected['completed_adapters'] and 'C03' not in selected['results']
    assert any(f['field']=='lab.rheology.surface_down.pv_cp' and f['result']=='MATCH' for f in selected['results']['C07']['findings'])
    assert p.read_bytes()==raw


def test_b5_shared_lab_hours_reach_C09_once_and_reject_conflicts(procedure_control,procedure_catalog):
    _,base,_=procedure_control;inputs=deepcopy(base);context=procedure_context(inputs['procedure'])
    hours=inputs['procedure']['preparation']['Main']['surface_hardened_hours']
    inputs['lab']={'measurements':{'Main':{'surface_hardened_hours':hours}}}
    context['roles']['Main'].pop('surface_hardened_hours')
    supplied,_=g.procedure_input(inputs,context,procedure_catalog)
    assert supplied==inputs['procedure']
    context['roles']['Main']['surface_hardened_hours']=hours+1
    assert g.procedure_input(inputs,context,procedure_catalog)[0] is None
    wrong=deepcopy(supplied);wrong['preparation']['Main']['surface_hardened_hours']+=1
    assert not g.procedure_identity(inputs,wrong,procedure_catalog)
    malformed=deepcopy(inputs);malformed['lab']['measurements']=None
    assert not g.procedure_identity(malformed,supplied,procedure_catalog)
    assert g.procedure_input(malformed,context,procedure_catalog)[0] is None
    context['automatic_summary']=True
    assert g.procedure_input(malformed,context,procedure_catalog,summary_only=True)[0]==supplied['program']
    inputs.pop('lab');assert g.procedure_identity(inputs,supplied,procedure_catalog)


def test_b6_CT_shared_source_projection_current_receipt_and_stale_choice(monkeypatch):
    from test_c09 import b6_CT_operator
    from narrative_source import request
    import narrative_source
    op=b6_CT_operator(20,2);program=op['program'];job=program['job_type'];session=g.PrivateSession()
    inputs=submitted(program['cement_operator'])
    inputs.update(fluids={k:program[k] for k in ('job_type','mud_type','fluids')},
        hardware={'job_type':job,'hardware':program['hardware'],'well_geometry':op['well_geometry'],'geothermal_config':op['ct_context']['geothermal_config']},
        lab=op['ct_context']['lab'],summary=op,procedure=op,
        preparation={'Main':{k:v for k,v in op['preparation']['Main'].items() if k!='surface_hardened_hours'}})
    choices=session.inspect_hardware_choices(job,program['hardware'],ct_main_volume=20)
    assert choices['ct_stage_choice']['main_volume']=='20' and choices['ct_stage_choice']['counts']==[2,3]
    context=procedure_context(op);context.update(automatic_summary=True,ct_stage_count=2)
    assert g.procedure_input(inputs,context,session.source_catalog,choices=choices)[0]==op
    assert g.procedure_input(inputs,context,session.source_catalog,summary_only=True,choices=choices)[0]==op
    invalid_count=deepcopy(context);invalid_count['ct_stage_count']=2.0
    assert g.procedure_input(inputs,invalid_count,session.source_catalog,choices=choices)[0] is None
    changed=deepcopy(inputs);changed['cement']['slurries']['Main']['client_volume_bbl']=21
    changed['fluids']['fluids']['Main']['volume']=21
    changed['lab']['cement_operator']['slurries']['Main']['client_volume_bbl']=21
    assert g.procedure_input(changed,context,session.source_catalog,choices=choices)[0] is None
    generated=Path(tempfile.mkdtemp(dir=g.ROOT/'tmp',prefix='b6-G07-'))/'source.docx'
    fixture_reference=request(op,'render_procedure',str(generated));raw=generated.read_bytes();path=session.store('source.docx',raw)
    calls=[]
    def tracked(*a,**k):calls.append((a,k));return request(*a,**k)
    monkeypatch.setattr(narrative_source,'request',tracked)
    result=session.check(path,inputs,draft={'procedure':context})
    assert len(calls)==1 and {'C07','C08','C09'}<=set(result['completed_adapters'])
    admission=result['receipt']['ct_operational_admission']
    assert admission['source_state']=='ORIGINAL_SOURCE_GATE_ADMITTED' and admission['comparison_state']=='QUALIFIED_PARTIAL_FINDINGS'
    assert admission['stage_projection']['count']==2
    assert result['receipt']['inputs_snapshot']==inputs and session.current()['receipt']==result['receipt']
    other=g.PrivateSession();other.document=path;other.result=deepcopy(result);other.revision=session.revision
    with pytest.raises(ValueError):other.current()
    forged=deepcopy(fixture_reference);forged['source_sha']='0'*40
    monkeypatch.setattr(narrative_source,'request',lambda *a,**k:forged)
    refused=session.check(path,inputs,draft={'procedure':context})
    assert refused['receipt']['ct_operational_admission']['source_state']=='NOT_VERIFIABLE'
    assert 'C08' not in refused['completed_adapters'] and 'C09' not in refused['completed_adapters']
    assert {'C02','C05','C07'}<=set(refused['completed_adapters'])
    stale=deepcopy(context);stale['ct_stage_count']=3
    session.invalidate(g.digest(stale));assert session.result is None and path.read_bytes()==raw


def test_b6_source_only_C05_does_not_complete_physical_check(procedure_control):
    raw,inputs,_=procedure_control;session=g.PrivateSession();path=session.store('source.docx',raw)
    document=Document(path);table=next(t for t in document.tables if t.rows[0].cells[0].text=='Fluids')
    table.rows[1].cells[3].text='Unproved fluid volume unit'
    changed=session.folder/'unproved-fluids.docx';document.save(changed)
    independent=deepcopy(inputs);independent['procedure']=None;independent['summary']=None
    result=session.check(changed,independent)
    assert result['results']['C05']['status']=='PARTIAL_FINDINGS_ONLY'
    assert all(f['result']=='NOT_VERIFIABLE' for f in result['results']['C05']['findings'])
    assert 'C05' not in result['completed_adapters'] and 'NOT_VERIFIABLE' in result['availability']['C05']
    assert 'C02' in result['completed_adapters'] and path.read_bytes()==raw


def test_sync2_source_only_C06_has_no_hardware_completion_or_fallback(controls):
    session=g.PrivateSession();path=session.store('source.docx',controls['good']);inputs=submitted(controls['op'])
    inputs['hardware']={'job_type':inputs['job_type'],'hardware':[{'Description':'Casing','MD (m)':'1000','Size (in)':'7','ID (in)':6}]}
    result=session.check(path,inputs)
    assert result['receipt']['well_admission']['status']=='SOURCE_ADMITTED_PARTIAL_REFERENCE'
    assert 'C06' not in result['completed_adapters']
    equipment=[r for r in result['original_records'] if r['table_anchor']=='Tubular and Casing Hardware'];assert equipment
    locators={g.digest(r['locator']) for r in equipment}
    assert not any(g.digest(j['finding'].get('locator')) in locators or str(j['finding'].get('field') or '').startswith('hardware.') for row in result['rows'] for j in row['Judgments'])
    # A legacy equipment judgment must not regain eligibility via the presentation helper.
    legacy={'status':'PARTIAL_FINDINGS_ONLY','findings':[dict(equipment[0],field='hardware.MD (m)',result='DISCREPANCY')]}
    rows=g.findings_table({'C06':legacy},equipment);assert rows==[]
    accepted_style={'status':'PARTIAL_FINDINGS_ONLY','findings':[dict(locator=equipment[0]['locator'],field=None,result='NOT_VERIFIABLE')]}
    assert g.findings_table({'C02':accepted_style},equipment)==[]
    adjacent=next(r for r in result['original_records'] if r['section']=='hardware' and r['table_anchor']!='Tubular and Casing Hardware')
    assert g.findings_table({},[adjacent])  # Adjacent Drilling Fluid claims remain eligible, never whole-section suppression.
    assert g.engineer_message({'rows':rows,'run_outcome':'CHECK_NOT_RUN','completed_adapters':[]}).startswith('CHECK_NOT_RUN')


def test_sync2_ui_doses_preserve_missing_and_explicit_zero(ui_boundary):
    make_page,_=ui_boundary;app=make_page().run()
    app.selectbox(key='job').select('CMT PLUG').run();app.selectbox(key='mud').select('WBM').run()
    app.multiselect(key='active:CMT PLUG:WBM').select('Spacer').run()
    next(c for c in app.checkbox if c.label=='Check configured Standalone Spacer').check().run()
    prefix='CMT PLUG:Spacer:'
    assert all(app.number_input(key=prefix+field).value is None for field in ('o_spacer_dose','surfactant_dose','defoamer_dose'))
    for value in (0.0,1.125,None):
        app.number_input(key=prefix+'defoamer_dose').set_value(value).run()
        assert not app.exception
        snapshot=next(json.loads(c.value) for c in app.code if c.value.startswith('{') and '"draft"' in c.value)
        assert snapshot['draft']['standalone_spacer']['defoamer_dose']==value
        assert any(t.value=='Configured Standalone Spacer: INPUT_INCOMPLETE' for t in app.text)
        assert app.session_state['_private'].result is None



def test_b8_system_review_receipt_and_source_only_lab_are_session_bound():
    from test_c05 import mud_system_operator
    from engineering_source import request
    op=mud_system_operator();inputs={'job_type':op['job_type'],'mud_type':'WBM','active_fluids':['Spacer','Displacement Fluid'],
        'cement':None,'fluids':op,'hardware':None,'lab':None,'summary':None}
    draft={'fluid_inputs':deepcopy(op['fluids']),'standalone_spacer':dict(op['spacer_system_config'],selected=True)}
    with tempfile.TemporaryDirectory(dir=g.ROOT/'tmp',prefix='b8-session-') as folder:
        doc=Path(folder)/'source.docx';request('render_fluids',op,docx=str(doc))
        session=g.PrivateSession();path=session.store('source.docx',doc.read_bytes())
        inputs['lab']={'job_type':op['job_type'],'mud_type':'WBM','active_fluids':inputs['active_fluids'],
            'conditions':{},'measurements':{},'confirmed':True,'spacer_operator':deepcopy(op)}
        revision=g.submission_revision(path.read_bytes(),'source.docx',inputs,draft);session.invalidate(revision)
        result=session.check(path,inputs,revision=revision,draft=draft)
        assert result['receipt']['standalone_spacer_admission']['status']=='SOURCE_ADMITTED'
        assert result['results']['C07']['reference']['reference']['mud_system_review']['status']=='ORIGINAL_SOURCE_REVIEW_ADMITTED'
        assert 'C05' in result['completed_adapters'] and 'C07' not in result['completed_adapters']
        assert all(not f.get('locator') for f in result['results']['C07']['findings'])
        other=g.PrivateSession();other.document=path;other.result=deepcopy(result);other.revision=session.revision
        with pytest.raises(ValueError):other.current()
        for change in ('dose','weight','volume','temperature','measurement','system','inactive'):
            changed=deepcopy(inputs)
            if change=='dose':changed['fluids']['spacer_system_config']['thinner_dose']=0
            elif change=='weight':changed['fluids']['fluids']['Displacement Fluid']['density']=150
            elif change=='volume':changed['fluids']['fluids']['Spacer']['volume']=11
            elif change=='temperature':changed['fluids']['mud_system_review']['conditions']['bhct']=101
            elif change=='measurement':changed['fluids']['mud_system_review']['measurements']['rheology']['bhct_down']['readings']['300']=169
            elif change=='inactive':changed['active_fluids']=['Displacement Fluid']
            else:changed['fluids'].pop('spacer_system_config')
            assert session.invalidate(g.submission_revision(path.read_bytes(),'source.docx',changed,draft))
            assert session.result is None and session.copy_output is None


def test_b8_source_only_operational_review_allows_current_ordinary_narratives():
    from test_c05 import mud_system_operator
    from test_c09 import operator as procedure_operator
    from narrative_source import request
    op=procedure_operator();p=op['program'];mud=mud_system_operator();p.update({k:v for k,v in mud.items() if k!='fluids'})
    p['fluids'].update(mud['fluids']);p['cement_operator'].update(job_type=p['job_type'],active_fluids=['Spacer','Main','Displacement Fluid'])
    p['tops']['Main']['top_job_type']=p['job_type'];p['executive_summary_config']['job_type']=p['job_type']
    session=g.PrivateSession();choice=session.inspect_hardware_choices(p['job_type'],p['hardware'])
    p['placement_config']={'job_type':p['job_type'],'target_row':next(iter(choice['source']['reference']['source_hardware_token_scopes']['target'])),'chart_excess_mode':'ignore'}
    fop={k:deepcopy(p[k]) for k in ('job_type','mud_type','fluids','spacer_system_config','mud_system_review')}
    inputs=submitted(p['cement_operator']);inputs.update(fluids=fop,
        hardware={'job_type':p['job_type'],'hardware':p['hardware'],'well_geometry':op['well_geometry'],
            'geothermal_config':{'version':1,'source':'BHST','surface_temp':80,'value':140}},summary=p,procedure=op,
        lab={'job_type':p['job_type'],'mud_type':'WBM','active_fluids':inputs['active_fluids'],
            'conditions':{},'measurements':{},'confirmed':True,'spacer_operator':deepcopy(fop)})
    path=Path(tempfile.mkdtemp(dir=g.ROOT/'tmp',prefix='b8-full-chain-'))/'source.docx';request(op,'render_procedure',str(path));original=path.read_bytes()
    stored=session.store('source.docx',original);result=session.check(stored,inputs)
    assert {'C02','C03','C05','C08','C09'}<=set(result['completed_adapters'])
    assert 'C07' not in result['completed_adapters']
    assert result['results']['C07']['reference']['reference']['mud_system_review']['status']=='ORIGINAL_SOURCE_REVIEW_ADMITTED'
    assert result['receipt']['well_admission']['status']=='SOURCE_ADMITTED_PARTIAL_REFERENCE'
    changed=deepcopy(inputs)
    for payload in (changed['fluids'],changed['lab']['spacer_operator'],changed['summary'],changed['procedure']['program']):payload['mud_system_review']['confirmed']=False
    rejected=session.check(stored,changed)
    assert 'C09' not in rejected['completed_adapters'] and 'C02' in rejected['completed_adapters']
    assert stored.read_bytes()==original


def test_b8_CT_current_independent_reviews_receipt_and_physical_boundaries(monkeypatch):
    from test_c09 import b8_CT_mud_operator
    from narrative_source import request
    import narrative_source
    op=b8_CT_mud_operator();program=op['program'];job=program['job_type'];session=g.PrivateSession()
    inputs=submitted(program['cement_operator'])
    inputs.update(fluids={k:program[k] for k in ('job_type','mud_type','fluids','spacer_system_config','mud_system_review')},
        hardware={'job_type':job,'hardware':program['hardware'],'well_geometry':op['well_geometry'],'geothermal_config':op['ct_context']['geothermal_config']},
        lab=op['ct_context']['lab'],summary=op,procedure=op,
        preparation={'Main':{k:v for k,v in op['preparation']['Main'].items() if k!='surface_hardened_hours'}})
    choices=session.inspect_hardware_choices(job,program['hardware'],ct_main_volume=10)
    assert choices['ct_stage_choice']['main_volume']=='10' and choices['ct_stage_choice']['implicit']
    context=procedure_context(op);context.update(automatic_summary=True,ct_stage_count=None)
    assert g.procedure_input(inputs,context,session.source_catalog,choices=choices)[0]==op
    assert g.procedure_input(inputs,context,session.source_catalog,summary_only=True,choices=choices)[0]==op
    invalid_count=deepcopy(context);invalid_count['ct_stage_count']=2.0
    assert g.procedure_input(inputs,invalid_count,session.source_catalog,choices=choices)[0] is None
    changed=deepcopy(inputs);changed['cement']['slurries']['Main']['client_volume_bbl']=21
    changed['fluids']['fluids']['Main']['volume']=21
    changed['lab']['cement_operator']['slurries']['Main']['client_volume_bbl']=21
    assert g.procedure_input(changed,context,session.source_catalog,choices=choices)[0] is None
    generated=Path(tempfile.mkdtemp(dir=g.ROOT/'tmp',prefix='b6-G07-'))/'source.docx'
    fixture_reference=request(op,'render_procedure',str(generated));raw=generated.read_bytes();path=session.store('source.docx',raw)
    calls=[]
    def tracked(*a,**k):calls.append((a,k));return request(*a,**k)
    monkeypatch.setattr(narrative_source,'request',tracked)
    result=session.check(path,inputs,draft={'procedure':context})
    assert len(calls)==1 and {'C07','C08','C09'}<=set(result['completed_adapters'])
    admission=result['receipt']['ct_operational_admission']
    assert admission['source_state']=='ORIGINAL_SOURCE_GATE_ADMITTED' and admission['comparison_state']=='QUALIFIED_PARTIAL_FINDINGS'
    assert admission['stage_projection']['count']==1
    assert result['receipt']['inputs_snapshot']==inputs and session.current()['receipt']==result['receipt']
    other=g.PrivateSession();other.document=path;other.result=deepcopy(result);other.revision=session.revision
    with pytest.raises(ValueError):other.current()
    forged=deepcopy(fixture_reference);forged['source_sha']='0'*40
    monkeypatch.setattr(narrative_source,'request',lambda *a,**k:forged)
    refused=session.check(path,inputs,draft={'procedure':context})
    assert refused['receipt']['ct_operational_admission']['source_state']=='NOT_VERIFIABLE'
    assert 'C08' not in refused['completed_adapters'] and 'C09' not in refused['completed_adapters']
    assert {'C02','C05','C07'}<=set(refused['completed_adapters'])
    stale=deepcopy(context);stale['ct_stage_count']=3
    session.invalidate(g.digest(stale));assert session.result is None and path.read_bytes()==raw



def test_b9_j16_current_source_receipt_foreign_reference_and_session(monkeypatch):
    from test_c09 import b9_j16_operator
    import narrative_source
    op=b9_j16_operator();program=op['program'];session=g.PrivateSession();inputs=submitted(program['cement_operator'])
    inputs.update(fluids={'job_type':program['job_type'],'mud_type':'WBM','fluids':program['fluids']},hardware={'job_type':program['job_type'],'hardware':program['hardware']},
        summary=program,procedure=op,preparation={'Main':{k:v for k,v in op['preparation']['Main'].items() if k!='surface_hardened_hours'}})
    generated=Path(tempfile.mkdtemp(dir=g.ROOT/'tmp',prefix='b9-j16-g07-'))/'source.docx'
    current=narrative_source.request(op,'render_procedure',str(generated));path=session.store('source.docx',generated.read_bytes())
    context=procedure_context(op);context.update(automatic_summary=True,host_row=program['placement_config']['host_row'],tie_back_origin=program['executive_summary_config']['tie_back_origin']);choices=session.inspect_hardware_choices(program['job_type'],program['hardware'])
    assert g.procedure_input(inputs,context,session.source_catalog,choices=choices)[0]==op
    result=session.check(path,inputs,draft={'procedure':context})
    assert 'C09' in result['completed_adapters'] and result['receipt']['C09_status']=='PARTIAL_FINDINGS_ONLY'
    assert len([f for f in result['results']['C09']['findings'] if f['field']=='procedure' and f['result']=='MATCH' and any(x in (f.get('raw_reported_text') or '') for x in ('Before finished running','After Tie Back assembly reach','When the Tie Back assembly reached'))])==3
    assert any(f['field']=='procedure.sequence' and f['result']=='NOT_VERIFIABLE' for f in result['results']['C09']['findings'])
    other=g.PrivateSession();other.document=path;other.result=deepcopy(result);other.revision=session.revision
    with pytest.raises(ValueError):other.current()
    forged=deepcopy(current);forged['source_sha']='a7f356118ac3e633cf2c891c5423f32e42308ab4';monkeypatch.setattr('c09_procedure.request',lambda *a,**k:forged)
    refused=session.check(path,inputs,draft={'procedure':context});assert 'C09' not in refused['completed_adapters']
    changed=deepcopy(context);changed['roles']['Main']['top_depth']=601;session.invalidate(g.digest(changed));assert session.result is None


def test_operational_lead_title_read_only_binding_keeps_legacy_preview_closed(monkeypatch):
    from docx.oxml.ns import qn
    import c02_compare
    from c10_corrections import Refusal, target
    from engineering_source import request

    op=json.loads((g.ROOT/'c04/fixtures/operator-main.json').read_text())
    main=op['slurries']['Main']
    roles=('Lead #1','Lead #2','Tail')
    op.update(job_type='CSG 9 5/8"',active_fluids=list(roles),
              slurries={role:dict(deepcopy(main),density_pcf=density)
                        for role,density in zip(roles,(110,115,118))})
    prep={role:{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':dv} for role,dv in zip(roles,(2,4,6))}
    with (tempfile.TemporaryDirectory(dir=g.ROOT/'tmp',prefix='operational-render-') as render_dir,
          tempfile.TemporaryDirectory(dir=g.ROOT/'c04/tmp',prefix='operational-binding-') as folder):
        root=Path(folder)
        source=Path(render_dir)/'source.docx'
        request('render_cement',{'cement_operator':op,'preparation':prep},docx=str(source))
        before=source.read_bytes()
        doc=Document(source)
        for t in doc.tables:
            first=t.rows[0].cells[0]
            text=first.text
            if text.startswith(('Lead #1 Cement Slurry ','Lead #2 Cement Slurry ')):
                node=next(first._tc.iter(qn('w:t')))
                assert node.text==text
                node.text=text.replace(' #','#')
        alias=root/'alias.docx'
        doc.save(alias)
        program,base=b4_compare(alias,op,prep)
        assert [x['slurry'] for x in base['water_findings']]==list(roles)
        assert all(w['status']=='INFERRED_AT_DISPLAY_PRECISION' and not w['literal_preview_eligible']
                   for w in base['water_findings'])
        assert all(f['result']=='MATCH' for f in program['findings'])
        density=[f for f in base['c02']['findings'] if f['field']=='density']
        assert [(f['slurry'],f['result']) for f in density]==[(role,'MATCH') for role in roles]
        original=base['c02']['reference']
        monkeypatch.setattr(c02_compare,'engine',lambda independent: original if independent==op else None)
        with pytest.raises(Refusal,match='TABLE_TITLE'):
            target(Document(alias),density[0])
        for mode in ('wrong-value','duplicate','wrong-grid'):
            variant=Document(alias)
            table=next(t for t in variant.tables if t.rows[0].cells[0].text=='Lead#1 Cement Slurry Data')
            if mode=='wrong-value':
                table.rows[1].cells[3].text='999.0 pcf'
            elif mode=='duplicate':
                twin=deepcopy(table._tbl)
                table._tbl.addnext(twin)
                next(twin.iter(qn('w:t'))).text='Lead #1 Cement Slurry Data'
            else:
                table._tbl.tblGrid.append(OxmlElement('w:gridCol'))
            changed=root/(mode+'.docx')
            variant.save(changed)
            findings=c02_compare.compare_document(changed,op)['findings']
            result=[f['result'] for f in findings if f['slurry']=='Lead #1' and f['field']=='density']
            assert result==(['DISCREPANCY'] if mode=='wrong-value' else [])
            assert any(f['slurry']=='Tail' and f['field']=='density' and f['result']=='MATCH' for f in findings)
        assert source.read_bytes()==before


def revision_inputs():
    """Independent synthetic ordinary design; no operational or approval data."""
    return {
        'job_type': 'CSG 20"', 'well_data': {'mud_type': 'WBM'},
        'mud_density': '75', 'bhct': 150,
        'well_geometry': {'version': 1, 'type': 'Vertical', 'td_m': 1000},
        'geothermal_config': {'version': 1, 'source': 'BHST', 'surface_temp': 80, 'value': 180},
        'fluids_config': {'active': ['Main', 'Tail', 'Pre Flush'], 'params': {
            'Main': {'volume': 50, 'density': 104, 'pump_rate': 2},
            'Tail': {'volume': 20, 'density': 118, 'pump_rate': 2},
            'Pre Flush': {'volume': 10, 'density': 62.4, 'pump_rate': 2, 'material_name': 'Fresh Water'}}},
        'preflush_config': {'type': 'Fresh Water Only', 'dead_vol': 1},
        'cement_params': {r: {'auto_calc': True, 'base_cement': 'Cement G Delijan',
            'cmt_sg': 3.2, 'cmt_sg_source': 'manual', 'dead_vol': 2,
            'tank_name': 'Mud Reserve Tanks'} for r in ('Main', 'Tail')},
        'cement_additives_dfs': {r: [] for r in ('Main', 'Tail')},
        'lab_qc_params': {'Tail': {'free_water': 0}},
    }


def test_revision_native_ordinary_dependencies_and_owned_lifecycle(tmp_path):
    import fluid_revision as revision
    from docx import Document
    import subprocess
    import sys

    original = tmp_path/'original.docx'
    Document().save(original)
    raw = original.read_bytes()
    inputs = revision_inputs()
    receipt = {'run': 'SYNTHETIC_OLD_CHECK', 'status': 'INPUT_INCOMPLETE'}
    frozen_inputs, frozen_receipt = deepcopy(inputs), deepcopy(receipt)
    model = revision.Revision(raw, inputs, receipt)
    before = model.current(model.owner, model.head)
    assert before['status'] == 'DRAFT' and not before['word_generated']
    assert before['source']['report_gate']['ready'] is False
    assert 'Phase VII' in before['source']['report_gate']['reason']
    assert before['source']['verified_source_files'] == 176
    assert 'project_state.py:prepare_calculations' in before['source']['source_calls']
    assert 'phase_7_lab.py:build_lab_df_from_phase5' in before['source']['source_calls']

    changed = deepcopy(inputs)
    changed['fluids_config']['params']['Main'].update(volume=55, density=110)
    changed['cement_additives_dfs']['Main'] = [
        {'Name': 'Revision powder', 'Material Type': 'Custom Powder',
         'Physical State': 'Powder', 'Mix Method': 'In Mix Water',
         'User Input': 1.25, 'Density': 1.4}]
    after = model.revise(model.owner, before['revision'], changed)
    assert after['parent'] == before['revision'] and after['input_sha256'] != before['input_sha256']
    b, a = before['source'], after['source']
    assert a['slurries']['Tail'] == b['slurries']['Tail']
    assert a['measurement_drafts'] == b['measurement_drafts'] == inputs['lab_qc_params']
    assert not any(a['review_current'].values()) and after['lab_review'] == 'REVIEW_REQUIRED'
    for field in ('mix_water', 'solution', 'yield', 'total_sacks'):
        assert a['slurries']['Main']['parameters'][field] != b['slurries']['Main']['parameters'][field]
    assert a['slurries']['Main']['additives'] and a['slurries']['Main']['lab_recipe'] != b['slurries']['Main']['lab_recipe']
    assert a['fluid_data']['Main']['duration_min'] != b['fluid_data']['Main']['duration_min']
    assert a['fluid_data']['Tail']['cumul_time_min'] != b['fluid_data']['Tail']['cumul_time_min']
    assert 'Fresh Water' in a['slurries']['Main']['preparation_note']

    # Separate direct native invocation, with the same independent data and
    # native material migration, checks exact recipe/water/solution parity.
    script = """
import sys,json
import pandas as pd
sys.path.insert(0,'snapshot')
import project_state as ps,phase_5_cement as cement,phase_7_lab as lab
p=json.load(sys.stdin)
p['cement_additives_dfs']={k:pd.DataFrame(v,columns=[*cement.REQUIRED_ADDITIVE_COLUMNS,'Density']) for k,v in p['cement_additives_dfs'].items()}
ps.migrate_material_properties(p)
ps.refresh_well_derived(p);ps.refresh_fluids(p)
assert not cement.refresh_cement_calculations(p)
result={}
for role in ('Main','Tail'):
    c=p['cement_params'][role]
    result[role]={'parameters':c,'blend':p['cement_blend_'+role].to_dict('records'),
      'additives':p['cement_calc_'+role].to_dict('records'),'preparation_note':p['cement_note_'+role],
      'lab_recipe':lab.build_lab_df_from_phase5(p['cement_additives_dfs'][role],base_cement=c['base_cement'],
      slurry_weight_pcf=p['fluid_data'][role]['effective_density'],slurry_volume_bbl=p['fluid_data'][role]['volume'],
      cmt_sg=c['cmt_sg'],recalculate_mass=True).to_dict('records')}
print(json.dumps(result,allow_nan=False))
"""
    for independent, observed in ((inputs, b), (changed, a)):
        direct = subprocess.run([sys.executable, '-B', '-c', script],
            input=json.dumps(independent), capture_output=True, text=True, cwd=g.ROOT, check=True)
        assert json.loads(direct.stdout) == observed['slurries']

    dosed = deepcopy(changed)
    dosed['cement_additives_dfs']['Main'][0]['User Input'] = 2.0
    dosage = model.revise(model.owner, after['revision'], dosed)
    assert dosage['source']['slurries']['Main']['additives'] != a['slurries']['Main']['additives']
    assert dosage['source']['slurries']['Tail'] == a['slurries']['Tail']

    # A noncement remove/re-add uses current complete inputs, never a cache.
    without = deepcopy(dosed)
    without['fluids_config']['active'].remove('Pre Flush')
    del without['fluids_config']['params']['Pre Flush']
    del without['preflush_config']
    removed = model.revise(model.owner, dosage['revision'], without)
    assert 'Pre Flush' not in removed['source']['fluid_data'] and removed['source']['preflush'] is None
    again = deepcopy(changed)
    again['fluids_config']['params']['Pre Flush'].update(volume=12, density=64)
    again['cement_additives_dfs']['Main'] = []
    restored = model.revise(model.owner, removed['revision'], again)
    assert restored['source']['preflush']['volume_bbl'] == 12
    assert restored['source']['preflush']['effective_density'] == 64
    assert restored['source']['slurries']['Main']['additives'] == []
    assert inputs == frozen_inputs and receipt == frozen_receipt and original.read_bytes() == raw
    assert before['inputs'] == frozen_inputs and before['source'] == b
    with pytest.raises(ValueError):
        model.current(model.owner, before['revision'])
    with pytest.raises(ValueError):
        model.revise('foreign', restored['revision'], inputs)


def test_revision_refuses_untrusted_inputs_and_preserves_predecessor(tmp_path):
    import fluid_revision as revision
    from docx import Document

    doc = tmp_path/'source.docx'
    Document().save(doc)
    inputs = revision_inputs()
    model = revision.Revision(doc.read_bytes(), inputs, {})
    accepted = model.current(model.owner, model.head)
    cases = []
    for key in ('fluid_data', 'calculations_prepared', 'lab_source_signatures', 'source_results'):
        v = deepcopy(inputs); v[key] = {}; cases.append(v)
    for value in (float('nan'), True, '50', -1):
        v = deepcopy(inputs); v['fluids_config']['params']['Main']['volume'] = value; cases.append(v)
    for mode in ('duplicate', 'inactive', 'unknown', 'review', 'derived', 'missing', 'job', 'bad-dose', 'mud', 'pump'):
        v = deepcopy(inputs)
        if mode == 'duplicate': v['fluids_config']['active'].append('Main')
        elif mode == 'inactive': v['fluids_config']['active'].remove('Tail')
        elif mode == 'unknown': v['fluids_config']['active'].append('Mud')
        elif mode == 'review': v['lab_qc_params']['Tail']['reviewed'] = True
        elif mode == 'derived': v['cement_params']['Main']['yield'] = 1.0
        elif mode == 'missing': del v['cement_params']['Main']['dead_vol']
        elif mode == 'job': v['job_type'] = 'CMT PLUG WITH CT'
        elif mode == 'mud': v['well_data']['mud_type'] = 'unknown'
        elif mode == 'pump': v['fluids_config']['params']['Main']['pump_rate'] = 'bad'
        else:
            v['cement_additives_dfs']['Main'] = [{'Name':'Bad','Material Type':'Custom Powder',
                'Physical State':'Powder','Mix Method':'In Mix Water','User Input':-1,'Density':1.4}]
        cases.append(v)
    for invalid in cases:
        with pytest.raises((ValueError, TypeError)):
            model.revise(model.owner, accepted['revision'], invalid)
        assert model.current(model.owner, accepted['revision']) == accepted
    # Mutating a returned projection cannot reseal or change the owned draft.
    copied = model.current(model.owner, model.head)
    copied['source']['review_current'] = True
    copied['source']['slurries'].clear()
    assert model.current(model.owner, model.head) == accepted
    model._current['source']['review_current'] = True
    with pytest.raises(ValueError, match='drift'):
        model.current(model.owner, accepted['revision'])


def revision_single(job='CSG 20"'):
    """Independent draft with no observed measurements or approval state."""
    p = revision_inputs()
    p['job_type'] = job
    p['fluids_config'] = {'active':['Main'], 'params':{'Main':{'volume':10,'density':104,'pump_rate':2}}}
    p['cement_params'] = {'Main':p['cement_params']['Main']}
    p['cement_params']['Main']['tank_name'] = g.catalog()['standalone_spacer']['tanks'][job][0]
    p['cement_additives_dfs'] = {'Main':[]}
    p.pop('preflush_config');p['lab_qc_params'] = {}
    return p


def revision_open(tmp_path, project):
    from docx import Document
    from fluid_revision import SessionRevision
    doc=tmp_path/'independent-revision-original.docx'
    d=Document();d.add_heading('V. Cementing Program',1)
    d.add_paragraph('Synthetic original. Design inputs supplied independently.');d.save(doc)
    session=g.PrivateSession()
    return session, SessionRevision.open(session,doc.name,doc.read_bytes(),project), doc


def test_revision_b_all_catalog_jobs_current_native_drafts(tmp_path):
    from fluid_revision import digest
    catalog=g.catalog()
    assert len(catalog['jobs']) == 16
    evidence = []
    for job in catalog['jobs']:
        project=revision_single(job)
        session,model,original=revision_open(tmp_path,project)
        try:
            value=model.current(model.owner,model.head);source=value['source']
            assert value['schema']=='fluid-revision.2' and value['status']=='DRAFT'
            assert source['input_sha256']==digest(project) and source['verified_source_files']==176
            assert source['effective_context_sha256']==source['report_gate_context_sha256']
            assert source['fluid_data']['Main']['volume']==10
            assert source['slurries']['Main']['parameters']['cmt_sg']==3.2
            assert source['slurries']['Main']['lab_recipe'] and not any(source['review_current'].values())
            assert not value['word_generated'] and not source['simulation_enabled']
            assert source['report_gate']['ready'] is False
            assert session.current() is None and model._check['check']['status']=='NO_CHECK_RUN'
            assert sha256(original.read_bytes()).hexdigest()==value['original_sha256']
            evidence.append(value)
        finally:
            model.close()
    (tmp_path/'all-job-native-evidence.json').write_text(json.dumps(evidence,allow_nan=False))


def test_revision_b_native_modes_and_current_measurement_transition(tmp_path):
    from fluid_revision import digest
    from test_c07 import operator as lab_operator
    project=revision_single()
    session,model,original=revision_open(tmp_path,project)
    raw=original.read_bytes();base=deepcopy(project)
    try:
        start=model.current(model.owner,model.head)
        qc=deepcopy(lab_operator()['measurements']['Main'])
        # The typed UI may supply UCA without selecting the optional crush
        # test. Native validation fills its internal defaults; raw input stays
        # unchanged and the actual source confirmation keeps its request key.
        qc['compressive'].pop('crush')
        qc['thickening_cell']=2.0
        computed=deepcopy(project);computed['lab_qc_params']={'Main':qc}
        computed['cement_lab_lots']={'Main':[{'Material':r['Material'],'Lot No':'SYNTHETIC-A'}
            for r in start['source']['slurries']['Main']['lab_recipe']]}
        model.revise(model.owner,model.head,computed)
        native_review=model.confirm_measurements(model.owner,model.head,'Main',True)
        assert native_review['source']['review_current']['Main']
        assert native_review['inputs']==computed
        assert 'crush' not in native_review['inputs']['lab_qc_params']['Main']['compressive']
        assert 'lab_grid_dfs' not in native_review['inputs']  # Calculated recipe is not a measurement.
        lot_change=deepcopy(computed);lot_change['cement_lab_lots']['Main'][0]['Lot No']='SYNTHETIC-B'
        changed_lot=model.revise(model.owner,model.head,lot_change)
        assert not changed_lot['source']['review_current']['Main']
        measured=deepcopy(project);measured['lab_qc_params']={'Main':qc}
        measured['lab_grid_dfs']={'Main':[
            {'Material':'CEMENT G DELIJAN','Concentration':'100.0%','Unit':'BWOB','Mass':'582.0','Lot No':'SYNTHETIC'},
            {'Material':'Base Water','Concentration':'1.0','Unit':'BWOW','Mass':'418.3','Lot No':'SYNTHETIC'}]}
        observation=model.revise(model.owner,model.head,measured)
        assert observation['source']['measurement_drafts']=={'Main':qc}
        assert not observation['source']['review_current']['Main']
        with pytest.raises(ValueError):model.confirm_measurements(model.owner,model.head,'Main',False)
        reviewed=model.confirm_measurements(model.owner,model.head,'Main',True)
        assert reviewed['source']['review_current']['Main']
        assert reviewed['source']['review_evidence']['Main']['review_signature']
        assert reviewed['inputs']==measured and reviewed['source']['measurement_drafts']['Main']==qc
        changed=deepcopy(measured);changed['fluids_config']['params']['Main']['density']=110
        stale=model.revise(model.owner,model.head,changed)
        assert not stale['source']['review_current']['Main']
        assert stale['source']['measurement_drafts']['Main']==qc
        assert model.measurement_history(model.owner,model.head)[-1]['observations']['Main']==qc
        with pytest.raises(ValueError):model.confirm_measurements('foreign',model.head,'Main',True)
        with pytest.raises(ValueError):model.current(model.owner,reviewed['revision'])
        incomplete=deepcopy(measured);incomplete['lab_qc_params']['Main'].pop('api_fl')
        pending=model.revise(model.owner,model.head,incomplete)
        with pytest.raises(ValueError):model.confirm_measurements(model.owner,model.head,'Main',True)
        assert model.current(model.owner,model.head)==pending
        assert original.read_bytes()==raw and base==project and session.current() is None
        assert start['input_sha256']==digest(base)
        (tmp_path/'native-review-evidence.json').write_text(json.dumps({'pending':observation,'reviewed':reviewed,'invalidated':stale},allow_nan=False))
    finally:model.close()


def test_revision_b_preflush_spacer_switch_and_ct_source_modes(tmp_path):
    project=revision_single()
    session,model,_=revision_open(tmp_path,project)
    catalog=session.source_catalog
    start_slurry=model.current(model.owner,model.head)['source']['slurries']['Main']
    try:
        for kind in catalog['procedure']['preflush_types']:
            p=deepcopy(project)
            p['fluids_config']['active'].append('Pre Flush')
            p['fluids_config']['params']['Pre Flush']={'volume':10,'density':65,'pump_rate':2,'material_name':'Fresh Water'}
            p['preflush_config']={'type':kind,'dead_vol':2,'nacl_multiplier':126,'wash_multiplier':3}
            value=model.revise(model.owner,model.head,p)['source']
            assert value['preflush']['type']==kind and value['preflush']['volume_bbl']==10
            assert value['preflush']['dead_vol_bbl']==2
            assert value['fluid_data']['Pre Flush']['volume']==10
            assert value['slurries']['Main']==start_slurry
        for mode,density in [('Limestone',90),('Barite',110),('Ferro Bar',140),('Limestone + Barite',110)]:
            p=deepcopy(project)
            p['fluids_config']['active'].append('Spacer')
            p['fluids_config']['params']['Spacer']={'volume':10,'density':density,'pump_rate':2}
            p['standalone_spacer_config']={'mode':mode,'dead_vol':2,'tank_name':p['cement_params']['Main']['tank_name'],
                'limestone_available_lb':1500,'barite_available_lb':10000,
                'o_spacer_dose':10,'surfactant_dose':2,'defoamer_dose':0.5}
            value=model.revise(model.owner,model.head,p)['source']
            assert value['spacer']['system']=='Spacer' and value['spacer']['formulation']['density_pcf']==density
            assert value['spacer']['lab_rows'] and value['fluid_data']['Spacer']['volume']==10
            assert not value['review_current']['Spacer']
        from test_c07 import operator as lab_operator
        rheology = deepcopy(lab_operator()['measurements']['Main']['rheology'])
        p['lab_qc_params']={'Spacer':{'rheology':rheology}}
        p['spacer_lab_lots']={r['Material']:'SYNTHETIC' for r in value['spacer']['lab_rows']}
        model.revise(model.owner,model.head,p)
        conventional_review=model.confirm_measurements(model.owner,model.head,'Spacer',True)
        assert conventional_review['source']['review_current']['Spacer']
        assert conventional_review['source']['review_evidence']['Spacer']['review_signature']
        p=deepcopy(project);p['mud_density']='147'
        p['fluids_config']['active']+=['Spacer','Displacement Fluid']
        p['fluids_config']['params'].update({'Spacer':{'volume':10,'pump_rate':2},'Displacement Fluid':{'volume':20,'pump_rate':2}})
        p['fluids_config']['spacer_system_config']={'system':'Mud System','dead_vol':2,'thinner_dose':35}
        mud=model.revise(model.owner,model.head,p)['source']
        assert model.measurement_history(model.owner,model.head)[-1]['spacer_lots']==conventional_review['inputs']['spacer_lab_lots']
        assert mud['spacer']['system']=='Mud System' and 'lab_recipe' not in mud['spacer']
        assert mud['spacer']['formulation']=={'volume_bbl':10,'density_pcf':147,'required_mud_bbl':12,'required_thinner_lb':420}
        assert mud['fluid_data']['Displacement Fluid']['effective_density']==147
        p['fluids_config']['spacer_system_config']['thinner_dose']=20
        changed=model.revise(model.owner,model.head,p)['source']
        assert changed['spacer']['formulation']['required_thinner_lb']==240
        p['mud_system_spacer_lab_qc']={'rheology':rheology}
        model.revise(model.owner,model.head,p)
        mud_review=model.confirm_measurements(model.owner,model.head,'Spacer',True)
        assert mud_review['source']['review_current']['Spacer']
        assert mud_review['source']['review_evidence']['Spacer']['operational_receipt']
        p['mud_density']='148'
        changed=model.revise(model.owner,model.head,p)
        assert not changed['source']['review_current']['Spacer']
        assert changed['inputs']['mud_system_spacer_lab_qc']=={'rheology':rheology}
        p['lab_qc_params']={'Displacement Fluid':{'rheology':{'bhct_down':deepcopy(rheology['bhct_down'])}}}
        model.revise(model.owner,model.head,p)
        mud_observation=model.confirm_measurements(model.owner,model.head,'Displacement Fluid',True)
        assert mud_observation['source']['review_current']['Displacement Fluid']
        p['bhct']=151
        changed_condition=model.revise(model.owner,model.head,p)
        assert not changed_condition['source']['review_current']['Displacement Fluid']
        for volume,count in [(10,None),(20,2),(30,3)]:
            ct=revision_single('CMT PLUG WITH CT');ct['fluids_config']['params']['Main']['volume']=volume
            if count is not None:ct['ct_stage_config']={'job_type':ct['job_type'],'main_volume':str(volume),'count':count}
            value=model.revise(model.owner,model.head,ct)['source']
            assert value['ct_stages'] and len(value['ct_stages']['cement_bbl'])==(count or 1)
            assert sum(map(float,value['ct_stages']['cement_bbl']))==volume
            if count:
                ct['fluids_config']['params']['Main']['volume']=volume+1
                with pytest.raises(ValueError,match='stale'):model.revise(model.owner,model.head,ct)
    finally:model.close()


def test_revision_b_full_roles_placement_parity_and_authorization(tmp_path):
    import subprocess,sys
    from fluid_revision import SessionRevision
    from test_c09 import b3_job_operator
    project=revision_single()
    session,model,original=revision_open(tmp_path,project)
    immutable=original.read_bytes()
    try:
        full=deepcopy(project);full['well_data']['mud_type']='OBM'
        cement_roles=[r for r in session.source_catalog['cement_roles']
                      if r in session.source_catalog['eligible'][project['job_type']]['OBM']]
        active=[r for r in session.source_catalog['order']
                if r in {*cement_roles,'Diesel','Spacer Ahead','Spacer Behind','Displacement Fluid'}]
        full['fluids_config']={'active':active,'params':{}}
        full['cement_params']={};full['cement_additives_dfs']={}
        for role in active:
            record={'volume':10,'pump_rate':2}
            if role!='Displacement Fluid':record['density']=104 if role in cement_roles else 52 if role=='Diesel' else 75
            if role in ('Spacer Ahead','Spacer Behind'):record['material_name']='Independent test fluid'
            full['fluids_config']['params'][role]=record
            if role in cement_roles:
                full['cement_params'][role]=deepcopy(project['cement_params']['Main'])
                full['cement_additives_dfs'][role]=[]
        full['cement_additives_dfs']['Main']=[
            {'Material Type':'Custom Powder','Name':'Independent powder','Physical State':'Powder',
             'Mix Method':'Dry Blend','User Input':1,'Density':1.4},
            {'Material Type':'Anti Foam','Name':'TA-47','Physical State':'Liquid',
             'Mix Method':'In Mix Water','User Input':0.03},
            {'Material Type':'Nacl','Name':'SALT','Physical State':'Powder',
             'Mix Method':'In Mix Water','User Input':2}]
        value=model.revise(model.owner,model.head,full)['source']
        assert list(value['fluid_data'])==active and set(value['slurries'])==set(cement_roles)
        assert value['slurries']['Main']['blend'] and value['slurries']['Main']['additives']
        assert value['fluid_data']['Diesel']['material_name']=='Diesel'
        assert value['fluid_data']['Displacement Fluid']['effective_density']==75
        # Independent direct source invocation checks the same native field data,
        # automatic formulas and preparation, without this adapter's worker/state.
        direct_script='''
import sys,json,pandas as pd
sys.path.insert(0,'snapshot')
import project_state as ps,phase_5_cement as cement
p=json.load(sys.stdin);p['material_property_schema']=ps.MATERIAL_PROPERTY_SCHEMA
p['cement_additives_dfs']={k:pd.DataFrame(v,columns=[*cement.REQUIRED_ADDITIVE_COLUMNS,'Density']) for k,v in p['cement_additives_dfs'].items()}
ps.restore_canonical_fields(p);ps.migrate_material_properties(p)
ps.refresh_well_derived(p);ps.refresh_fluids(p)
assert not cement.refresh_cement_calculations(p)
print(json.dumps({'fluids':p['fluid_data'],'slurries':{r:{'parameters':p['cement_params'][r],
'blend':p['cement_blend_'+r].to_dict('records'),'additives':p['cement_calc_'+r].to_dict('records'),
'note':p.get('cement_note_'+r)} for r in p['cement_params']}},allow_nan=False))
'''
        direct=json.loads(subprocess.run([sys.executable,'-B','-c',direct_script],input=json.dumps(full),
            capture_output=True,text=True,cwd=g.ROOT,check=True).stdout)
        assert direct['fluids']==value['fluid_data']
        for role,v in direct['slurries'].items():
            assert v['parameters']==value['slurries'][role]['parameters']
            assert v['blend']==value['slurries'][role]['blend']
            assert v['additives']==value['slurries'][role]['additives']
            assert v['note']==value['slurries'][role]['preparation_note']
        prior=deepcopy(value['slurries']['Tail'])
        changed=deepcopy(full);changed['cement_additives_dfs']['Main'][0]['User Input']=2
        after=model.revise(model.owner,model.head,changed)['source']
        assert after['slurries']['Main']!=value['slurries']['Main'] and after['slurries']['Tail']==prior
        without=deepcopy(changed)
        without['fluids_config']['active'].remove('Scavenger');without['fluids_config']['params'].pop('Scavenger')
        without['cement_params'].pop('Scavenger');without['cement_additives_dfs'].pop('Scavenger')
        removed=model.revise(model.owner,model.head,without)['source']
        assert 'Scavenger' not in removed['slurries'] and 'Scavenger' not in removed['fluid_data']
        incomplete=deepcopy(without);incomplete['fluids_config']['active'].append('Scavenger')
        with pytest.raises(ValueError):model.revise(model.owner,model.head,incomplete)
        restored=model.revise(model.owner,model.head,changed)['source']
        assert restored['slurries']['Scavenger']==value['slurries']['Scavenger']
        for job in ['LNR 7"','TIE BACK LNR 7"','CMT PLUG','CMT SQUEEZE']:
            p=revision_single(job)
            if job.startswith('TIE BACK') or job=='CMT SQUEEZE':program=b3_job_operator(job)['program']
            else:program=b2_program(job)
            p.update(hardware_table=deepcopy(program['hardware']),
                placement_config=deepcopy(program['placement_config']),
                executive_summary_config=deepcopy(program['executive_summary_config']))
            p['cement_params']['Main'].update(program['tops']['Main'])
            out=model.revise(model.owner,model.head,p)['source']
            assert out['hardware_choices'] and out['placement']['Main']['bottom_depth'] is not None
            assert not out['placement']['Main'].get('issue')
        accepted=model.current(model.owner,model.head)
        # Failed admission preserves the accepted predecessor, never its currency
        # for a different input. Role/derived/cache/condition injection is refused.
        bad=[]
        for role in ('Diesel','Tail'):
            p=revision_single('CMT PLUG WITH CT') if role=='Tail' else revision_single()
            p['fluids_config']['active'].append(role);p['fluids_config']['params'][role]={'volume':1,'density':75,'pump_rate':2}
            bad.append(p)
        p=deepcopy(accepted['inputs']);p['lab_qc_params']={'Main':{'rheology':{'x':{'review_signature':'forged'}}}};bad.append(p)
        p=deepcopy(accepted['inputs']);p['placement_config']['job_type']='CSG 20"';bad.append(p)
        p=deepcopy(full);p['fluids_config']['params']['Displacement Fluid']['density']=80;bad.append(p)
        for invalid in bad:
            with pytest.raises((ValueError,TypeError)):model.revise(model.owner,model.head,invalid)
            assert model.current(model.owner,model.head)==accepted
        foreign=g.PrivateSession()
        assert foreign.session_id!=session.session_id
        second=SessionRevision.open(session,'replacement.docx',immutable,project)
        with pytest.raises(ValueError):model.current(model.owner,model.head)
        second.close()
        assert original.read_bytes()==immutable and session.current() is None
    finally:model.close()
