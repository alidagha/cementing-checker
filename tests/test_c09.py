"""C09 genuine source projection and independent procedure/NOTE mutations."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from docx import Document
import pytest

from checker_parser import parse_docx
from comparison_records import ROOT
from narrative_source import request
from c09_procedure import compare_document
from test_c08 import operator as program


def operator():
    p=program();p['cement_operator']['slurries']['Main']['additives']=[
        {'Material Type':'Anti Foam','Name':'TA-47','Physical State':'Liquid','Mix Method':'In Mix Water','User Input':0.03},
        {'Material Type':'Custom Powder','Name':'Synthetic Powder','Physical State':'Powder','Mix Method':'In Mix Water','User Input':1,'Density':1.4}]
    return {'program':p,'preparation':{'Main':{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':5,'surface_hardened_hours':8}},
        'well_geometry':{'version':1,'type':'Vertical','td_m':1000}}


def b6_CT_operator(volume=10,count=None):
    from test_c07 import operator as lab_operator
    from engineering_source import request as engineering_request
    job='CMT PLUG WITH CT';op=operator();p=op['program'];p['job_type']=job;p['mud_type']='WBM'
    p['hardware']=[{'Description':'CT','MD (m)':500,'Size (in)':0,'ID (in)':0},
        {'Description':'Casing','MD (m)':'0-1000','Size (in)':'7','ID (in)':6}]
    p['fluids']={'Main':{'volume':volume,'density':104,'pump_rate':2},'Displacement Fluid':{'volume':20,'density':80,'pump_rate':2}}
    p['cement_operator'].update(job_type=job,active_fluids=['Main','Displacement Fluid'])
    p['cement_operator']['slurries']['Main'].update(client_volume_bbl=volume,additives=[])
    p['tops']={'Main':{'top_job_type':job,'top_mode':'Depth (m MD)','top_depth':400}}
    p['executive_summary_config'].update(job_type=job)
    choices=engineering_request('well',{'job_type':job,'hardware':p['hardware']})['reference']['source_hardware_token_scopes']['target']
    assert len(choices)==1
    p['placement_config']={'job_type':job,'target_row':next(iter(choices)),'chart_excess_mode':'ignore'}
    op['preparation']['Main']={'tank_name':'Cement Unit Tanks','dead_volume_bbl':1,'surface_hardened_hours':8}
    lab=lab_operator();lab.update(job_type=job,mud_type='WBM',active_fluids=['Main','Displacement Fluid'],cement_operator=deepcopy(p['cement_operator']))
    lab['conditions']={'bhct':100,'bhst':140,'bhsp':1000,'mud_density':80}
    op['ct_context']={'lab':lab,'geothermal_config':{'version':1,'source':'BHST','surface_temp':80,'value':140}}
    if count is not None:op['ct_context']['ct_stage_config']={'job_type':job,'main_volume':str(volume),'count':count}
    return op


@pytest.mark.parametrize('volume,count,wording',[(10,1,'one stage'),(20,2,'a minimum of two stages'),(24.1,3,'three stages')])
def test_b6_CT_real_review_gate_original_report_and_physical_branches(volume,count,wording):
    op=b6_CT_operator(volume,None if count==1 else count)
    if count==2:
        p=op['program'];p['fluids']['Pre Flush']={'volume':10,'density':70,'pump_rate':2}
        p['preflush_config']={'type':'Combined (Water + NaCl + Wash)','nacl_multiplier':126,'wash_multiplier':3}
        p['cement_operator']['active_fluids']=['Pre Flush','Main','Displacement Fluid']
        op['ct_context']['lab']['active_fluids']=deepcopy(p['cement_operator']['active_fluids'])
        op['ct_context']['lab']['cement_operator']=deepcopy(p['cement_operator'])
    path=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b6-CT-'))/'source.docx';original=deepcopy(op)
    source=request(op,'render_procedure',str(path));ref=source['reference'];admission=ref['ct_admission']
    assert admission['state']=='ORIGINAL_SOURCE_GATE_ADMITTED' and admission['review_signature'] and admission['source_signature']
    assert admission['stage_projection']['count']==count and admission['setting_depth_m']==500
    assert {'phase_7_lab.py:render','project_state.py:require_ct_report_implementation','project_state.py:prepare_calculations','phase_10_procedure.py:build_master_context'}<=set(ref['source_calls'])
    assert wording in ref['summary_text'] and 'Important:' in ref['summary_text']
    assert 'planned; confirm final volume at rig site' in ref['official_generated_text']
    assert len(admission['stage_projection']['cement_bbl'])==count
    from decimal import Decimal
    stages=admission['stage_projection']
    cement=[Decimal(v) for v in stages['cement_bbl']];water=[Decimal(v) for v in stages['water_bbl']]
    assert cement=={1:[Decimal('10')],2:[Decimal('10'),Decimal('10')],3:[Decimal('8'),Decimal('8'),Decimal('8.1')]}[count]
    assert sum(cement)==Decimal(str(volume))==Decimal(stages['source_main_bbl'])
    assert sum(water)==Decimal(stages['display_water_bbl']) and all(v>0 and v*10==(v*10).to_integral_value() for v in water)
    result=compare_document(path,op,_current_reference=source)
    assert result['status']=='PARTIAL_FINDINGS_ONLY' and any(f['field']=='procedure' and f['result']=='MATCH' for f in result['findings'])
    assert all(f['result']=='MATCH' for f in result['findings'] if f['field'].startswith('placement.'))
    assert all(f['result']=='MATCH' for f in result['findings'] if f['field']=='ordered_notes')
    assert any(f['field']=='procedure.ct_main_stages' and f['result']=='MATCH' and f['atom_proof'] for f in result['findings'])
    from c08_summary import compare_document as compare_summary
    summary=compare_summary(path,op,_current_reference=source)
    assert any(f.get('source_expression')=='important' and f['result']=='MATCH' for f in summary['findings']),summary['findings']
    raw=path.read_bytes();doc=Document(path)
    paragraph=next(p for p in doc.paragraphs if p.text.startswith('Enclosed are'))
    paragraph.text=paragraph.text.replace(wording,'wrong independent stage count')
    setting=next(p for p in doc.paragraphs if 'RIH Coiled Tubing to 500.0' in p.text);setting.text=setting.text.replace('500.0','501.0')
    pump=next(p for p in doc.paragraphs if 'Mix and pump' in p.text and 'Main cement slurry' in p.text)
    prefix,clause=pump.text.rsplit('(',1);pump.text=prefix+'(Wrong independent stage quantities.)'
    data=next(t for t in doc.tables if t.rows[0].cells[0].text=='Main Cement Slurry Data')
    bottom=next(r for r in data.rows if len(r.cells)==4 and r.cells[0].text=='Bottom');bottom.cells[1].text='501.0 m MD'
    note=next(p for p in doc.paragraphs if 'Mix above Additives in' in p.text);note.text=note.text.replace('8.0','99.0') if count==1 else note.text.replace('bbl. fresh water','999 bbl. fresh water',1)
    altered=path.with_name('altered.docx');doc.save(altered)
    assert any(f.get('source_expression')=='important' and f['result']=='DISCREPANCY' for f in compare_summary(altered,op,_current_reference=source)['findings'])
    changed=compare_document(altered,op,_current_reference=source)
    for field in ('ordered_notes','procedure.ct_main_stages','placement.bottom'):
        assert any(f['field']==field and f['result']=='DISCREPANCY' for f in changed['findings']),field
    if count==2:
        from engineering_source import request as engineering_request
        from c05_fluids import compare_document as compare_fluids
        fluid_op={k:op['program'][k] for k in ('job_type','mud_type','fluids','preflush_config')}
        projected=engineering_request('fluids',fluid_op)['reference']['preflush']
        assert projected==ref['section_vi_reference']['preflush']
        compared=compare_fluids(path,fluid_op)
        assert all(f['result']=='MATCH' for f in compared['findings'] if f['field'].startswith('preflush.'))
    assert path.read_bytes()==raw and op==original


def test_b6_CT_rejects_missing_stale_and_forged_prerequisites():
    base=b6_CT_operator(20,2);original=deepcopy(base)
    for mode in ('confirmation','measurement','well','surface-temperature','setting','stale-stage','invalid-stage','fake-review','fake-prepared','wrong-role'):
        op=deepcopy(base)
        if mode=='confirmation':op['ct_context']['lab']['confirmed']=False
        elif mode=='measurement':op['ct_context']['lab']['measurements']['Main'].pop('free_water_45')
        elif mode=='well':op['ct_context']['geothermal_config']['value']=141
        elif mode=='surface-temperature':op['ct_context']['geothermal_config'].pop('surface_temp')
        elif mode=='setting':op['program']['hardware']=[r for r in op['program']['hardware'] if r['Description']!='CT']
        elif mode=='stale-stage':op['ct_context']['ct_stage_config']['main_volume']='19'
        elif mode=='invalid-stage':op['ct_context']['ct_stage_config']['count']=1
        elif mode=='fake-review':op['ct_context']['lab']['measurements']['Main']['reviewed']=True
        elif mode=='fake-prepared':op['ct_context']['calculations_prepared']=True
        else:op['program']['cement_operator']['active_fluids']=['Tail']
        with pytest.raises(ValueError):request(op)
    assert base==original


@pytest.fixture(scope='module')
def case():
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='c09-') as folder:
        p=Path(folder)/'synthetic.docx';op=operator();source=request(op,'render_procedure',str(p))
        yield p,op,source


def test_actual_source_state_signature_and_independent_wording_oracles(case):
    p,op,source=case;ref=source['reference'];text=ref['official_generated_text']
    assert ref['approval_flags_supplied'] is False and ref['session_state_implementation']=='streamlit.runtime.state.session_state_proxy'
    assert ref['procedure_source_signature']
    assert {'phase_10_procedure.py:generate_official_procedure','phase_10_procedure.py:build_ordered_notes',
        'phase_10_procedure.py:synchronize_report_texts','phase_5_cement.py:refresh_cement_calculations'}<=set(ref['source_calls'])
    assert '1. Clean up Mud Reserve Tanks and preparing chemicals for mixing fluid.' in text
    assert 'Mix and pump 50.0 bbl Main cement slurry (104 pcf).' in text
    assert 'Add TA-47 to Fresh Water and allow mixing for 10 min.' in text
    assert 'Add Synthetic Powder and allow mixing until the cement operation will finish.' in text
    assert 'NOTE 1: The Calculated Temperature is based on True Vertical Depth.' in ref['all_source_notes']
    assert any('The Surface Sample Exhibited Hardening After 8 Hours' in n for n in ref['all_source_notes'])
    result=compare_document(p,op)
    assert result['status']=='PARTIAL_FINDINGS_ONLY' and result['findings']
    assert any(f['result']=='MATCH' and f['field']=='procedure' for f in result['findings'])
    assert all(f['result']!='DISCREPANCY' for f in result['findings'])
    assert any(f['field']=='procedure' and f['result']=='NOT_VERIFIABLE' and 'rig-site' in f['reason'] for f in result['findings'])
    assert all(f['result']=='MATCH' for f in result['findings'] if f['field']=='ordered_notes')
    assert any(f['slurry']=='Main' and 'Mix above' in str(f['source_wording']) for f in result['findings'])
    assert result['records']==parse_docx(p)['records'] and result['unverified_record_orders']


@pytest.mark.parametrize('job,bottom',[('CSG 7"','950.0 m MD'),('CMT PLUG','1000.0 m MD')])
def test_b6_original_placement_overrides_named_notes_and_local_visibility(job,bottom,monkeypatch):
    op=operator();op['program']=program(job);op['program']['tops']['Main']['report_bottom_depth']=950
    path=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b6-placement-'))/'source.docx';source=request(op,'render_procedure',str(path));raw=path.read_bytes()
    assert source['reference']['printed_placement']['Main']['bottom']==bottom
    monkeypatch.setattr('c09_procedure.request',lambda *a,**k:source)
    result=compare_document(path,op)
    assert all(f['result']=='MATCH' for f in result['findings'] if f['field'].startswith('placement.'))
    scalars=[f for f in result['findings'] if f['field'] in ('ordered_notes.max_pumping_time','ordered_notes.surface_hardened_hours','ordered_notes.preparation_water','ordered_notes.mixing_tank')]
    assert {f['field'] for f in scalars}=={'ordered_notes.max_pumping_time','ordered_notes.surface_hardened_hours','ordered_notes.preparation_water','ordered_notes.mixing_tank'}
    assert all(f['result']=='MATCH' and f['atom_proof'] and f['correction_eligible'] is False for f in scalars)
    assert next(f for f in scalars if f['field']=='ordered_notes.max_pumping_time')['source_rounded_expected']=='31'
    for mode in ('values','hidden-note'):
        doc=Document(path)
        note=next(p for p in doc.paragraphs if 'Max Pumping Time' in p.text)
        if mode=='values':
            note.text=note.text.replace('31 min','99 min')
            hours=next(p for p in doc.paragraphs if 'Exhibited Hardening' in p.text);hours.text=hours.text.replace('8 Hours','80 Hours')
            data=next(t for t in doc.tables if t.rows[0].cells[0].text=='Main Cement Slurry Data')
            row=next(r for r in data.rows if len(r.cells)==4 and r.cells[0].text=='Bottom');row.cells[1].text='999.0 m TVD'
        else:
            from docx.oxml import OxmlElement
            note.runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
        altered=path.with_name(mode+'.docx');doc.save(altered);changed=compare_document(altered,op)
        if mode=='values':
            for name in ('placement.bottom','ordered_notes.max_pumping_time','ordered_notes.surface_hardened_hours'):
                assert any(f['field']==name and f['result']=='DISCREPANCY' for f in changed['findings']),name
        else:
            assert any(f['field']=='ordered_notes' and f['result']=='NOT_VERIFIABLE' and 'Max Pumping Time' in str(f.get('raw_reported_text')) for f in changed['findings'])
            assert any(f['field']=='ordered_notes' and f['result']=='MATCH' and 'Exhibited Hardening' in str(f.get('raw_reported_text')) for f in changed['findings'])
    assert path.read_bytes()==raw


@pytest.mark.parametrize('mutation',['wording','numbering','reorder','omit','duplicate','tank','water','mix-time','cross-fluid','cross-section','unknown-heading'])
def test_untrusted_procedure_mutations_never_false_match(case,monkeypatch,mutation):
    p,op,source=case;monkeypatch.setattr('c09_procedure.request',lambda *a:source)
    d=Document(p);start=next(i for i,x in enumerate(d.paragraphs) if x.text.strip()=='X. Cementing Procedure' or x.text.strip()=='IX. Cementing Procedure')
    paragraphs=[x for x in d.paragraphs[start+1:] if x.text.strip()]
    first=next(x for x in paragraphs if x.text.startswith('1. '))
    if mutation=='wording':first.text=first.text.replace('Clean up','Do not clean')
    elif mutation=='numbering':first.text=first.text.replace('1. ','99. ',1)
    elif mutation=='reorder':first._p.addprevious(deepcopy(paragraphs[1]._p));paragraphs[1]._p.getparent().remove(paragraphs[1]._p)
    elif mutation=='omit':first._p.getparent().remove(first._p)
    elif mutation=='duplicate':first._p.addnext(deepcopy(first._p))
    elif mutation in ('tank','water'):
        para=next(x for x in paragraphs if 'Fill up' in x.text)
        para.text=para.text.replace('Mud Reserve Tanks','Cement Unit Tanks') if mutation=='tank' else para.text.replace(' bbl','0 bbl',1)
    elif mutation=='mix-time':
        para=next(x for x in paragraphs if '10 min.' in x.text);para.text=para.text.replace('10 min.','100 min.')
    elif mutation=='cross-fluid':
        para=next(x for x in paragraphs if 'Mix and pump' in x.text);para.text=para.text.replace('Main','Tail')
    elif mutation=='cross-section':d.paragraphs[start].text='Executive Summary'
    else:first._p.get_or_add_pPr().get_or_add_pStyle().val='Heading2';first.text='Unproved subsection'
    target=p.parent/(mutation+'.docx');d.save(target)
    r=compare_document(target,op)
    assert any(f['result'] in ('DISCREPANCY','NOT_VERIFIABLE') for f in r['findings'])
    assert not any(f['field']=='procedure.sequence' and f['result']=='MATCH' for f in r['findings'])


@pytest.mark.parametrize('mutation',['duplicate','omit','renumber','tank','water','hours','cross-section','break-group'])
def test_note_identity_order_and_source_group_negatives(case,monkeypatch,mutation):
    p,op,source=case;monkeypatch.setattr('c09_procedure.request',lambda *a:source)
    original=p.read_bytes();inputs=deepcopy(op);d=Document(p);before=d._element.xml
    matches=[q for q in d.paragraphs if 'Mix above Additives in' in q.text]
    assert len(matches)==1;para=matches[0]
    if mutation=='duplicate':para._p.addnext(deepcopy(para._p))
    elif mutation=='omit':para._p.getparent().remove(para._p)
    elif mutation=='renumber':
        label,body=para.text.split(':',1);assert label.startswith('NOTE ')
        para.text='NOTE '+str(int(label.removeprefix('NOTE '))+50)+':'+body
    elif mutation=='tank':para.text=para.text.replace('Mud Reserve Tanks','Cement Unit Tanks')
    elif mutation=='water':para.text=para.text.replace(' bbl','0 bbl',1)
    elif mutation=='hours':
        wording='The Surface Sample Exhibited Hardening After 8 Hours'
        matches=[q for q in d.paragraphs if q.text.startswith('NOTE ') and q.text.endswith(wording)]
        assert len(matches)==1;para=matches[0];expected_note=para.text
        assert op['preparation']['Main']['surface_hardened_hours']==8
        assert sum(r['raw_text']==expected_note for r in source['reference']['expected_note_records'])==1
        para.text=expected_note.removesuffix(wording)+wording.replace('8 Hours','80 Hours')
        changed_note=para.text;assert changed_note!=expected_note and changed_note.endswith('After 80 Hours')
    elif mutation=='cross-section':
        proc=next(p for p in d.paragraphs if p.text.endswith('Cementing Procedure'));proc._p.addnext(deepcopy(para._p));para._p.getparent().remove(para._p)
    else:
        para.insert_paragraph_before('Unrelated unproved paragraph')
    assert d._element.xml!=before
    target=p.parent/('note-'+mutation+'.docx');d.save(target);r=compare_document(target,op)
    assert not any(f['field']=='ordered_notes.sequence' and f['result']=='MATCH' for f in r['findings'])
    assert any(f['result'] in ('DISCREPANCY','NOT_VERIFIABLE') for f in r['findings'])
    if mutation=='hours':
        actual=[x for x in r['records'] if x['raw_text']==changed_note and x['note'] is not None]
        wrong=[f for f in r['findings'] if f['field']=='ordered_notes' and f['raw_reported_text']==changed_note and f['source_wording']==expected_note]
        assert len(actual)==len(wrong)==1
        assert wrong[0]['result']=='DISCREPANCY' and wrong[0]['locator']==actual[0]['locator']
    assert p.read_bytes()==original and op==inputs


@pytest.mark.parametrize('bad',['missing','duplicate-role','negative','nan','tank','lab','ct','squeeze-incomplete','preflush','spacer'])
def test_incomplete_independent_context_and_unsupported_paths(case,bad):
    p,op,_=case;op=deepcopy(op)
    if bad=='missing':del op['preparation']
    elif bad=='duplicate-role':op['preparation']['Tail']=op['preparation']['Main']
    elif bad=='negative':op['preparation']['Main']['dead_volume_bbl']=-1
    elif bad=='nan':op['preparation']['Main']['dead_volume_bbl']=float('nan')
    elif bad=='tank':op['preparation']['Main']['tank_name']='Invented Tank'
    elif bad=='lab':del op['preparation']['Main']['surface_hardened_hours']
    elif bad=='ct':op['program']['job_type']='CMT PLUG WITH CT'
    elif bad=='squeeze-incomplete':op['program']['job_type']='CMT SQUEEZE'
    else:
        fluid='Pre Flush' if bad=='preflush' else 'Spacer'
        op['program']['fluids'][fluid]={'volume':10,'density':65,'pump_rate':2}
    result=compare_document(p,op)
    assert all(f['result']=='NOT_VERIFIABLE' for f in result['findings'])
    assert set(result['unverified_record_orders'])=={x['source_order'] for x in result['records'] if x['table_anchor']!='Tubular and Casing Hardware' and not str(x.get('field','')).startswith('hardware.')}


def test_two_slurries_distinct_tanks_and_operational_spacer_source_projection():
    op=operator();p=op['program'];p['job_type']='CSG 7"';job=p['job_type']
    p['placement_config']['job_type']=job;p['executive_summary_config']['job_type']=job
    original=p['cement_operator']['slurries']['Main']
    p['fluids']={'Lead':{'volume':40,'density':104,'pump_rate':2},
        'Tail':{'volume':10,'density':118,'pump_rate':2},
        'Spacer Behind':{'volume':5,'density':70,'pump_rate':2,'material_name':'Synthetic operational spacer'}}
    p['cement_operator']={'job_type':job,'active_fluids':['Lead','Tail','Spacer Behind'],
        'slurries':{'Lead':{**original,'client_volume_bbl':40},'Tail':{**original,'client_volume_bbl':10,'density_pcf':118}}}
    p['tops']={n:{'top_job_type':job,'top_mode':'Depth (m MD)','top_depth':900} for n in ('Lead','Tail')}
    p['executive_summary_config']['per_slurry']={n:{'volume_basis':'client_request'} for n in ('Lead','Tail')}
    op['preparation']={'Lead':{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':5,'surface_hardened_hours':8},
        'Tail':{'tank_name':'Batch Mixer Tanks','dead_volume_bbl':2,'surface_hardened_hours':10}}
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as folder:
        path=Path(folder)/'two-slurry.docx';source=request(op,'render_procedure',str(path));r=compare_document(path,op)
        assert not any(f['result']=='DISCREPANCY' for f in r['findings'])
        notes=[f for f in r['findings'] if f['field']=='ordered_notes' and 'Mix above' in str(f['source_wording'])]
        assert {f['slurry'] for f in notes}=={'Lead','Tail'} and all(f['result']=='MATCH' for f in notes)
        assert 'Spacer Behind' in source['reference']['official_generated_text']
        # The aggregate preparation instruction is verified as exact source text,
        # never apportioned/inverted to infer individual allowance/tank proof.
        fill=[f for f in r['findings'] if f['field']=='procedure' and 'Fill up Mud Reserve Tanks with ' in str(f.get('source_wording'))]
        assert len(fill)==1 and fill[0]['result']=='MATCH' and fill[0]['locator']
        wording=fill[0]['source_wording']
        assert 'Fresh Water (Lead) and Batch Mixer Tanks with ' in wording and wording.endswith('Fresh Water (Tail).')
        assert wording.count('Fresh Water (Lead)')==wording.count('Fresh Water (Tail)')==1
        assert wording in source['reference']['official_generated_text']


def test_manual_procedure_independent_approval_and_no_source_gate_override(case):
    p,op,_=case;op=deepcopy(op);text='1. Independent reviewed synthetic instruction.\n2. Confirm the independently reviewed plan.'
    op['manual_procedure']={'text':text,'approval_reference':'SYNTHETIC independent approval record','text_sha256':hashlib.sha256(text.encode()).hexdigest()}
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as folder:
        target=Path(folder)/'manual.docx';source=request(op,'render_procedure',str(target));r=compare_document(target,op)
        assert all(f['result']=='MATCH' for f in r['findings'] if f['field']=='procedure')
        assert source['reference']['kind']=='INDEPENDENT_APPROVED_MANUAL_TEXT' and source['reference']['approval_flags_supplied'] is False
        op['manual_procedure']['approval_reference']=''
        assert all(f['result']=='NOT_VERIFIABLE' for f in compare_document(target,op)['findings'])


def test_cli_determinism_preserves_document_operator_and_raw_records(case):
    p,op,_=case;operator_path=p.parent/'operator.json';operator_path.write_text(json.dumps(op));before=(p.read_bytes(),operator_path.read_bytes())
    cmd=[sys.executable,'-B',str(ROOT/'c09_procedure.py'),str(p),str(operator_path)]
    a=subprocess.run(cmd,text=True,capture_output=True,check=True);b=subprocess.run(cmd,text=True,capture_output=True,check=True)
    assert a.stdout==b.stdout
    result=json.loads(a.stdout);assert result['status']=='PARTIAL_FINDINGS_ONLY' and result['records']==parse_docx(p)['records']
    assert before==(p.read_bytes(),operator_path.read_bytes())


@pytest.mark.parametrize('location',['procedure','note','summary'])
@pytest.mark.parametrize('mechanism',['numbering','field','hidden'])
def test_automatic_word_numbering_fails_closed(case,monkeypatch,location,mechanism):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from c08_summary import compare_document as compare_summary
    p,op,source=case;monkeypatch.setattr('c09_procedure.request',lambda *a:source)
    d=Document(p)
    if location=='procedure':para=next(p for p in d.paragraphs if p.text.startswith('1. '))
    elif location=='note':para=next(p for p in d.paragraphs if 'Mix above Additives in' in p.text)
    else:para=next(p for p in d.paragraphs if p.text.startswith('Enclosed'))
    if mechanism=='numbering':
        numbering=OxmlElement('w:numPr');identifier=OxmlElement('w:numId');identifier.set(qn('w:val'),'987654')
        numbering.append(identifier);para._p.get_or_add_pPr().append(numbering)
    elif mechanism=='field':para._p.append(OxmlElement('w:fldSimple'))
    else:para.runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    target=p.parent/(mechanism+'-'+location+'.docx');d.save(target)
    r=compare_summary(target,op['program']) if location=='summary' else compare_document(target,op)
    if location=='summary':
        assert all(f['result']=='NOT_VERIFIABLE' for f in r['findings'] if f['field'].startswith('executive_summary'))
    elif location=='procedure':
        assert all(f['result']=='NOT_VERIFIABLE' for f in r['findings'] if f['field'].startswith('procedure'))
        assert any(f['field']=='ordered_notes' and f['result']=='MATCH' for f in r['findings'])
    else:
        assert all(f['result']=='NOT_VERIFIABLE' for f in r['findings'] if f['field']=='ordered_notes' and 'Mix above Additives in' in str(f.get('raw_reported_text')))
        assert any(f['field']=='ordered_notes' and f['result']=='MATCH' and 'Exhibited Hardening' in str(f.get('raw_reported_text')) for f in r['findings'])


def test_r2f_source_placeholders_never_complete_an_ordered_sequence(case,monkeypatch):
    p,op,source=case;monkeypatch.setattr('c09_procedure.request',lambda *a:source)
    r=compare_document(p,op)
    unresolved=[f for f in r['findings'] if f['field']=='procedure' and 'rig-site' in f['reason']]
    assert unresolved and all(f['result']=='NOT_VERIFIABLE' for f in unresolved)
    sequence=next(f for f in r['findings'] if f['field']=='procedure.sequence')
    assert sequence['result']=='NOT_VERIFIABLE', 'An unresolved source placeholder received complete-sequence MATCH'


def test_r2f_CT_source_block_cannot_complete_C09(case):
    p,op,_=case;op=deepcopy(op);op['program']['job_type']='CMT PLUG WITH CT'
    r=compare_document(p,op)
    assert r['status']=='NOT_VERIFIABLE', 'Unadmitted CT narrative reported a completed partial adapter'
    assert r['records']==parse_docx(p)['records'] and set(r['unverified_record_orders'])=={x['source_order'] for x in r['records'] if x['table_anchor']!='Tubular and Casing Hardware' and not str(x.get('field','')).startswith('hardware.')}
    assert all(f['result']=='NOT_VERIFIABLE' for f in r['findings'])


@pytest.mark.parametrize('fluid',['Spacer','Scavenger','Pre Flush','Diesel'])
def test_r2f_special_fluid_blocks_all_unadmitted_stage_credit(case,fluid):
    p,op,_=case;op=deepcopy(op);op['program']['fluids'][fluid]={'volume':5,'density':70,'pump_rate':2}
    r=compare_document(p,op);a=r['availability']
    assert r['status']=='NOT_VERIFIABLE' and not a['source_reference_admitted']
    assert a['source_sha']=='52f94bebaf1e37571db075784e53ffc8845a8f93'
    assert {s['stage'] for s in a['stages']}=={'procedure','ordered_notes'}
    assert all(s['state']=='SOURCE_BLOCKED' and not s['sequence_complete'] and s['physical_findings']==0 for s in a['stages'])
    assert {(s['stage'],s['fluid']) for s in a['role_stages']}=={(stage,role) for stage in ('procedure','ordered_notes') for role in op['program']['fluids']}
    assert all(s['state']=='SOURCE_BLOCKED' and s['physical_findings']==0 and s['reason'] for s in a['role_stages'])
    assert a['verified_production_claim_instances']==0 and a['authentic_golden_status']=='NOT_RUN'
    assert set(r['unverified_record_orders'])=={x['source_order'] for x in r['records'] if x['table_anchor']!='Tubular and Casing Hardware' and not str(x.get('field','')).startswith('hardware.')}
    actual=[x for x in r['records'] if x['section']!='excluded' and (x['section']=='procedure' or x['note'] is not None)]
    assert [(f['original_source_order'],f['raw_reported_text'],f['locator']) for f in r['findings']]==[(x['source_order'],x['raw_text'],x['locator']) for x in actual]


@pytest.mark.parametrize('mutation',['operator','source'])
def test_r2f_forged_reference_never_admits_physical_or_role_credit(case,monkeypatch,mutation):
    p,op,source=case;swapped=deepcopy(source);swapped['operator_input_sha256' if mutation=='operator' else 'source_sha']='0'*64
    monkeypatch.setattr('c09_procedure.request',lambda *a:swapped);r=compare_document(p,op)
    assert r['status']=='NOT_VERIFIABLE' and r['reference']=={}
    assert all(s['state']=='SOURCE_BLOCKED' and s['physical_findings']==0 for s in r['availability']['role_stages'])


def test_r2f_physical_visibility_failure_is_distinct_from_source_admission(case,monkeypatch):
    from docx.oxml import OxmlElement
    p,op,source=case;monkeypatch.setattr('c09_procedure.request',lambda *a:source);d=Document(p)
    para=next(x for x in d.paragraphs if x.text.startswith('1. '));para.runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    target=p.parent/'r2f-hidden.docx';d.save(target);r=compare_document(target,op)
    assert r['status']=='PARTIAL_FINDINGS_ONLY' and r['availability']['source_reference_admitted']
    assert all(f['result']=='NOT_VERIFIABLE' for f in r['findings'] if f['field'].startswith('procedure'))
    stages={s['stage']:s for s in r['availability']['stages']}
    assert stages['procedure']['state']=='PHYSICAL_ASSOCIATION_UNPROVEN' and not stages['procedure']['sequence_complete']
    assert stages['ordered_notes']['state']=='SOURCE_PROVEN' and stages['ordered_notes']['sequence_complete']
    assert r['records']==parse_docx(target)['records'] and r['unverified_record_orders']


def test_r2f_manual_text_cannot_bypass_special_source_or_forge_approval(case):
    p,op,_=case;op=deepcopy(op);text='1. Synthetic independently supplied text.'
    op['manual_procedure']={'text':text,'approval_reference':'SYNTHETIC reference only','text_sha256':'0'*64}
    assert compare_document(p,op)['status']=='NOT_VERIFIABLE'
    op['manual_procedure']['text_sha256']=hashlib.sha256(text.encode()).hexdigest();op['program']['job_type']='CMT PLUG WITH CT'
    r=compare_document(p,op)
    assert r['status']=='NOT_VERIFIABLE' and not r['availability']['source_reference_admitted']


@pytest.mark.parametrize('role',['Spacer Ahead','Spacer Behind'])
def test_r2f_operational_spacer_identity_is_not_standalone_recipe(role):
    op=operator();p=op['program'];p['fluids'][role]={'volume':5,'density':70,'pump_rate':2,'material_name':'Synthetic operational spacer'}
    p['cement_operator']['active_fluids']=['Spacer Ahead','Main'] if role=='Spacer Ahead' else ['Main','Spacer Behind']
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as folder:
        target=Path(folder)/'operational.docx';source=request(op,'render_procedure',str(target));r=compare_document(target,op)
        assert role in source['reference']['official_generated_text'] and 'Spacer' not in source['reference']['preparation']
        assert r['status']=='PARTIAL_FINDINGS_ONLY' and r['availability']['source_reference_admitted']
        assert r['availability']['verified_production_claim_instances']==0
        own=[s for s in r['availability']['role_stages'] if s['fluid']==role and s['stage']=='ordered_notes']
        assert len(own)==1 and own[0]['state']=='PHYSICAL_ASSOCIATION_UNPROVEN' and own[0]['physical_findings']==0


def test_r2f_original_CT_stage_authority_is_available_but_not_C09_admission():
    from narrative_source import SNAPSHOT
    from c02_engine import verify_source
    verify_source()
    code='''
import copy,json
from ct_stages import ct_stage_projection,stage_note,allocate_stages
from materials_db import CT_JOB,get_available_tanks
assert 'Mud Reserve Tanks' in get_available_tanks(CT_JOB)
s={'job_type':CT_JOB,'fluids_config':{'active':['Main'],'params':{'Main':{'volume':20}}},
   'ct_stage_config':{'job_type':CT_JOB,'main_volume':'20','count':2},
   'cement_params':{'Main':{'mix_water':9,'dead_vol':1,'tank_name':'Mud Reserve Tanks'}}}
p=ct_stage_projection(s)
assert tuple(map(str,p['cement_bbl']))==('10','10') and p['count']==2
assert 'Main cement stages (bbl): 10 + 10.' in stage_note(p)
bad=[]
for change in ('missing','stale','boolean','capacity','wrong-job'):
 t=copy.deepcopy(s)
 if change=='missing':t.pop('ct_stage_config')
 elif change=='stale':t['ct_stage_config']['main_volume']='19'
 elif change=='boolean':t['ct_stage_config']['count']=True
 elif change=='capacity':t['fluids_config']['params']['Main']['volume']=37;t['ct_stage_config']['main_volume']='37'
 else:t['ct_stage_config']['job_type']='CSG 7"'
 try:ct_stage_projection(t)
 except ValueError:bad.append(change)
assert len(bad)==5
assert tuple(map(str,allocate_stages(12)))==('12',)
print(json.dumps({'scope':'SYNTHETIC SOURCE STAGE UNIT CONTROL ONLY; NOT CT PROJECT/C09/WORD ADMISSION','negative_controls':bad}))
'''
    result=subprocess.run([sys.executable,'-B','-c',code],cwd=SNAPSHOT,text=True,capture_output=True,check=True)
    assert json.loads(result.stdout)['negative_controls']==['missing','stale','boolean','capacity','wrong-job']
    verify_source()


def test_r2f_factorized_matrix_covers_original_jobs_roles_and_stage_boundaries():
    import ast
    from narrative_source import SNAPSHOT
    text=(ROOT/'docs/coverage/R2F-ct-special-stage.md').read_text();d=json.loads(text.split('```json\n',1)[1].split('\n```',1)[0])
    tree=ast.parse((SNAPSHOT/'materials_db.py').read_text());values={}
    for n in tree.body:
        if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name):
            name=n.targets[0].id
            if name=='CT_JOB':values[name]=ast.literal_eval(n.value)
            if name=='JOB_TYPES':values[name]=[v.value if isinstance(v,ast.Constant) else values[v.id] for v in n.value.elts]
    # This immutable R2F matrix describes the old pin; current J16 coverage is
    # explicitly tracked without inherited credit in the migrated ledger.
    assert [j['job_type'] for j in d['jobs']]==values['JOB_TYPES'][:15] and [j['id'] for j in d['jobs']]==[f'J{i:02}' for i in range(1,16)]
    assert values['JOB_TYPES'][15:]==['TIE BACK LNR 4 1/2"']
    assert [r['fluid'] for r in d['roles']]==['Diesel','Pre Flush','Spacer','Spacer Ahead','Scavenger','Main','Lead','Lead #1','Lead #2','Tail','Spacer Behind','Displacement Fluid']
    assert {s['stage'] for s in d['stages']}=={'summary','procedure','ordered_notes'}
    assert len({(j['job_type'],r['fluid'],s['stage']) for j in d['jobs'] for r in d['roles'] for s in d['stages']})==540
    ct=next(j for j in d['jobs'] if j['job_type']==values['CT_JOB']);assert ct['current_C09_reference']==ct['current_g07_procedure']=='SOURCE_BLOCKED' and ct['reason']
    assert {r['fluid'] for r in d['roles'] if r['C09_reference']=='SOURCE_BLOCKED'}=={'Diesel','Pre Flush','Spacer','Scavenger'}
    assert all(j['reason'] for j in d['jobs']) and all(r['reason'] for r in d['roles'])
    assert d['source_commit']=='60dffefb8c941ad90cb7caba0992126a35803717' and d['template_sha256']=='a1128b0e9352e1dd7c8768eecc9335c50858356cee80ed33c0ec275e26c4d08b'
    assert d['physical_default']=='PHYSICAL_ASSOCIATION_UNPROVEN' and d['production_claim_credit']==0 and d['authentic_golden']=='NOT_RUN'
    assert set(d['excluded'])=={'cover/document control','Survey','Centralizer','pore/fracture pressure','IOD','figures/schematics','attachments/TOC'}


def test_r2f_squeeze_scope_is_not_inferred_from_candidate_Word():
    op=operator();p=op['program'];job='CMT SQUEEZE';p['job_type']=job;p['cement_operator']['job_type']=job
    p['placement_config']['job_type']=job;p['executive_summary_config']['job_type']=job
    p['tops']['Main']['top_job_type']=job
    assert 'squeeze_scope' not in p['executive_summary_config']
    with pytest.raises(ValueError,match='Independent squeeze scope required'):
        request(op,'procedure')


def test_r2g2_source_density_expression_has_physical_atomic_attribution(case):
    import ast
    from docx.oxml.ns import qn
    from narrative_source import SNAPSHOT
    p,op,source=case
    tree=ast.parse((SNAPSHOT/'phase_10_procedure.py').read_text())
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='build_ordered_notes')
    assignment=next(n for n in function.body if isinstance(n,ast.Assign) and
        isinstance(n.targets[0],ast.Subscript) and isinstance(n.targets[0].slice,ast.Constant) and
        n.targets[0].slice.value=='note_densities')
    expression=ast.literal_eval(assignment.value.args[0])
    full=source['reference']['all_source_notes'][1]
    assert full.endswith(expression) and full.count(expression)==1
    result=compare_document(p,op)
    parent=next(f for f in result['findings'] if f['field']=='ordered_notes' and (f['source_wording'] or '').endswith(full))
    assert parent['result']=='MATCH' and parent['slurry'] is None
    paragraph=Document(p).element.body[parent['locator']['body_block']]
    texts=list(paragraph.iter(qn('w:t')))
    assert len(texts)==1 and texts[0].text==full
    from checker_parser import text_of
    templates=[node for node in Document(SNAPSHOT/'master_template.docx').element.body.iter(qn('w:p'))
        if '{{ note_densities }}' in text_of(node)]
    assert len(templates)==1
    prefix,suffix=text_of(templates[0]).split('{{ note_densities }}')
    assert suffix=='' and parent['raw_reported_text']==prefix+full
    assert texts[0].getparent().find(qn('w:br')) is not None
    assert text_of(texts[0].getparent())==prefix+full
    proof={'source_line':assignment.lineno,'source_expression_sha256':hashlib.sha256(expression.encode()).hexdigest(),
        'source_document_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'locator':parent['locator'],
        'character_start':len(prefix+full)-len(expression),'character_end':len(prefix+full),'text_nodes':1}
    (ROOT/'evidence'/('r2g2-expression-proof-'+proof['source_document_sha256']+'.json')).write_text(json.dumps(proof,indent=2))
    atom=next((f for f in result['findings'] if f['field']=='ordered_notes.density_conditions.atom'),None)
    assert atom is not None, 'MISSING_ATOMIC_ATTRIBUTION_FOR_PROVED_SOURCE_EXPRESSION'
    assert atom['result']=='MATCH' and atom['raw_reported_text']==expression
    assert atom['atom_proof']['character_span']==[proof['character_start'],proof['character_end']]
    assert atom['read_only'] and atom['correction_eligible'] is False
    assert atom['unit'] is atom['full_precision_expected'] is None


@pytest.mark.parametrize('mutation',['duplicate-text','duplicate-paragraph','missing','reorder','split-paragraph',
    'split-runs','merged-runs','wrapped-run','unit','case','punctuation','line-break','numbering','hidden','field','excluded','cross-role'])
def test_r2g2_uncertain_physical_atom_never_receives_credit(case,monkeypatch,mutation):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    p,op,source=case;monkeypatch.setattr('c09_procedure.request',lambda *a:source)
    d=Document(p);full=source['reference']['all_source_notes'][1]
    para=next(x for x in d.paragraphs if x.text.endswith(full));raw=para.text
    if mutation=='duplicate-text':para.text=raw+raw
    elif mutation=='duplicate-paragraph':para._p.addnext(deepcopy(para._p))
    elif mutation=='missing':para._p.getparent().remove(para._p)
    elif mutation=='reorder':
        other=para._p.getnext();other.addnext(para._p)
    elif mutation=='split-paragraph':
        para.text=raw[:20];para.insert_paragraph_before(raw[20:])
    elif mutation=='split-runs':
        para.clear();para.add_run(raw[:20]);para.add_run(raw[20:])
    elif mutation=='merged-runs':
        para.clear();para.add_run('Unproved merged instruction. '+raw)
        assert para.text!=raw and len(para.runs)==1
    elif mutation=='wrapped-run':
        run=next(r for r in para.runs if r.text.endswith(full));wrapper=OxmlElement('w:hyperlink');run._r.addprevious(wrapper);wrapper.append(run._r)
    elif mutation=='unit':para.text=raw.replace('degF','degC')
    elif mutation=='case':para.text=raw.lower()
    elif mutation=='punctuation':para.text=raw.replace('atmosphere','atmosphere;')
    elif mutation=='line-break':para.text=raw.replace(' and ','\n and ')
    elif mutation=='numbering':para._p.get_or_add_pPr().append(OxmlElement('w:numPr'))
    elif mutation=='hidden':para.runs[-1]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    elif mutation=='field':para._p.append(OxmlElement('w:fldSimple'))
    elif mutation=='excluded':para.insert_paragraph_before('Document Control')
    else:
        other=next(x for x in d.paragraphs if 'Mix above Additives' in x.text);other._p.addnext(deepcopy(para._p))
    target=p.parent/('atom-'+mutation+'.docx');d.save(target);before=target.read_bytes()
    result=compare_document(target,op)
    atoms=[f for f in result.get('findings',[]) if f['field']=='ordered_notes.density_conditions.atom']
    assert not atoms or all(f['result']=='NOT_VERIFIABLE' and f['atom_proof'] is None for f in atoms)
    assert target.read_bytes()==before


@pytest.mark.parametrize('mutation',['operator','source','module','format','placeholder','document'])
def test_r2g2_crossed_source_receipts_and_formatting_have_no_atom(case,monkeypatch,mutation):
    p,op,source=case;bad=deepcopy(source)
    if mutation=='operator':bad['operator_input_sha256']='0'*64
    elif mutation=='source':bad['source_sha']='0'*40
    elif mutation=='module':bad['source_module_sha256']['phase_10_procedure.py']='0'*64
    elif mutation=='format':bad['reference']['all_source_notes'][1]=bad['reference']['all_source_notes'][1].replace('70','70.000')
    elif mutation=='placeholder':bad['reference']['all_source_notes'][1]='NOTE ....: rig-site value unknown'
    else:
        import c09_procedure
        original=c09_procedure.parse_docx
        def crossed(path):
            result=original(path);result['source_document_sha256']='0'*64;return result
        monkeypatch.setattr(c09_procedure,'parse_docx',crossed)
    monkeypatch.setattr('c09_procedure.request',lambda *a:bad)
    result=compare_document(p,op)
    atoms=[f for f in result['findings'] if f['field']=='ordered_notes.density_conditions.atom']
    if not result['reference']:
        assert not atoms  # Preserve the original one-to-one source-blocked raw findings.
    else:
        assert len(atoms)==1 and atoms[0]['result']=='NOT_VERIFIABLE' and atoms[0]['atom_proof'] is None


def test_r2g2_global_literal_does_not_promote_embedded_numbers_or_slurry_fields(case,monkeypatch):
    p,op,source=case;monkeypatch.setattr('c09_procedure.request',lambda *a:source)
    result=compare_document(p,op);atoms=[f for f in result['findings'] if f.get('atom_proof') and f['field']=='ordered_notes.density_conditions.atom']
    assert len(atoms)==1 and atoms[0]['slurry'] is None
    assert atoms[0]['association_scope']=='GLOBAL_DENSITY_DISPLAY_CONVENTION_NOT_A_SLURRY'
    assert atoms[0]['unit'] is atoms[0]['full_precision_expected'] is None
    assert atoms[0]['atom_proof']['measurement'] is False
    assert next(f for f in result['findings'] if f['field']=='procedure.sequence')['result']=='NOT_VERIFIABLE'


def test_r2g2_expression_ast_must_be_the_exact_hashed_source_bytes(case,monkeypatch):
    import ast
    from narrative_source import SNAPSHOT
    p,op,source=case;monkeypatch.setattr('c09_procedure.request',lambda *a:source)
    target=SNAPSHOT/'phase_10_procedure.py';original=Path.read_text;tree=ast.parse(original(target))
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='build_ordered_notes')
    assignment=next(n for n in function.body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Subscript)
        and isinstance(n.targets[0].slice,ast.Constant) and n.targets[0].slice.value=='note_densities')
    expected=assignment.value.args[0].value
    assignment.value.args[0]=ast.Constant(expected[-5:])
    forged=ast.unparse(tree)
    # Simulate different contents on a second source read; never mutate the snapshot.
    monkeypatch.setattr(Path,'read_text',lambda self,*a,**k:forged if self==target else original(self,*a,**k))
    result=compare_document(p,op)
    atom=next(f for f in result['findings'] if f['field']=='ordered_notes.density_conditions.atom')
    assert atom['result']=='NOT_VERIFIABLE' or atom['source_wording']==expected


@pytest.mark.parametrize('crossed',['producer','module','template','mode','calls'])
def test_b3_source_authority_is_verified_before_comparison(case,monkeypatch,crossed):
    p,op,source=case;receipt=deepcopy(source)
    if crossed=='producer':receipt['reference']['function']='foreign.py:generator'
    elif crossed=='module':receipt['source_module_sha256']['phase_10_procedure.py']='0'*64
    elif crossed=='template':receipt['template_sha256']='0'*64
    elif crossed=='mode':receipt['reference']['kind']='FOREIGN_AUTHORITY'
    else:receipt['reference']['source_calls']=[]
    monkeypatch.setattr('c09_procedure.request',lambda *args:receipt)
    result=compare_document(p,op)
    assert not any(f['result']=='MATCH' for f in result['findings'])
    assert result['status']=='NOT_VERIFIABLE'


def b3_j16_operator():
    from engineering_source import request as engineering_request
    job='TIE BACK LNR 4 1/2"';p=program(job)
    p['hardware']=[{'Description':d,'MD (m)':md,'Size (in)':sz,'ID (in)':inside} for d,md,sz,inside in [
        ('Previous Casing','1200','7',6.276),('Tie Back Liner Shoe','200-700','4.5',4),
        ('Tie Back Liner Lap','200','4.5',4),('Previous Liner Shoe','700-1200','4.5',4),('Drill Pipes','200','3.5',2.764)]]
    choices=engineering_request('well',{'job_type':job,'hardware':p['hardware']})['reference']['source_hardware_choices']
    host=next(k for k,v in choices.items() if v['description']=='Previous Casing')
    p['placement_config'].update(manual_depth_m=700,host_row=host);p['tops']['Main']['top_depth']=600
    p['executive_summary_config']['tie_back_origin']='Target depth'
    return {'program':p,'preparation':{'Main':{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':5,'surface_hardened_hours':8}},
        'well_geometry':{'version':1,'type':'Vertical','td_m':1200}}


def test_b9_j16_corrected_source_procedure_current_identity():
    op=b3_j16_operator()
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='b9-j16-') as folder:
        p=Path(folder)/'synthetic.docx';source=request(op,'render_procedure',str(p))
        steps=[x for x in source['reference']['official_generated_text'].splitlines() if 'Before finished running' in x or 'After Tie Back assembly reach' in x or 'When the Tie Back assembly reached' in x]
        assert len(steps)==3 and all('4 1/2"' in x for x in steps)
        before=p.read_bytes();result=compare_document(p,op,_current_reference=source)
        findings=[f for f in result['findings'] if f['field'].startswith('procedure')]
        affected=[f for f in findings if f['field']=='procedure' and any(x in (f.get('raw_reported_text') or '') for x in ('Before finished running','After Tie Back assembly reach','When the Tie Back assembly reached'))]
        assert len(affected)==3 and all(f['result']=='MATCH' for f in affected)
        placeholders=[f for f in findings if 'Source retains rig-site/unfinished placeholders' in f.get('reason','')]
        assert placeholders and all(f['result']=='NOT_VERIFIABLE' for f in placeholders)
        assert next(f for f in findings if f['field']=='procedure.sequence')['result']=='NOT_VERIFIABLE'
        assert not any(f.get('source_defect') for f in findings)
        assert all(f['result']=='MATCH' for f in result['findings'] if f['field']=='ordered_notes')
        from c08_summary import compare_document as summary_compare
        summary=summary_compare(p,op['program'])
        assert summary['findings'][0]['result']=='MATCH' and '4 1/2" Tie Back' in summary['findings'][0]['source_wording']
        forged=deepcopy(source);forged['source_sha']='a7f356118ac3e633cf2c891c5423f32e42308ab4'
        refused=compare_document(p,op,_current_reference=forged)
        assert not any(f['result']=='MATCH' for f in refused['findings'] if f['field'].startswith('procedure'))
        assert p.read_bytes()==before



def b3_special_operator():
    p=program('CSG 7"');p['mud_type']='OBM'
    p['fluids']={name:{'volume':5,'density':70,'pump_rate':2,'material_name':'Independent '+name}
        for name in ('Diesel','Pre Flush','Spacer','Spacer Ahead','Scavenger')}
    p['fluids']['Main']={'volume':50,'density':104,'pump_rate':2}
    p['fluids']['Diesel']['density']=52
    p['fluids']['Scavenger']['density']=104
    p['fluids']['Spacer']['density']=100
    p['fluids']['Spacer Behind']={'volume':5,'density':75,'pump_rate':'1-2','material_name':'Independent Behind'}
    p['cement_operator']['active_fluids']=list(p['fluids'])
    p['cement_operator']['slurries']['Scavenger']=dict(deepcopy(p['cement_operator']['slurries']['Main']),client_volume_bbl=5)
    p['preflush_config']={'type':'Combined (Water + NaCl + Wash)','nacl_multiplier':126,'wash_multiplier':3}
    p['standalone_spacer']={'mode':'Limestone','dead_vol':1,'tank_name':'Mud Reserve Tanks'}
    return {'program':p,'preparation':{'Main':{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':5,'surface_hardened_hours':8},
        'Scavenger':{'tank_name':'Batch Mixer Tanks','dead_volume_bbl':1}},
        'well_geometry':{'version':1,'type':'Vertical','td_m':1000}}


@pytest.fixture(scope='module')
def b3_special_case():
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='b3-special-') as folder:
        path=Path(folder)/'synthetic.docx';op=b3_special_operator();source=request(op,'render_procedure',str(path))
        yield path,op,source


def test_b3_complete_special_train_uses_current_source_and_separate_roles(b3_special_case):
    path,op,source=b3_special_case;ref=source['reference'];text=ref['official_generated_text']
    assert list(ref['preparation'])==['Main','Scavenger'] and set(op['program']['tops'])=={'Main'}
    assert '15 gal chemical wash' in text and 'Independent Spacer Ahead' in text and 'Independent Behind' in text
    pump=[text.index(s) for s in ('Diesel as pre flush','salt saturated water','as Spacer (','as Spacer Ahead','Scavenger cement slurry','Main cement slurry','as Spacer Behind')]
    assert pump==sorted(pump)
    assert {'project_state.py:refresh_preflush','phase_6_spacer.py:compute_preflush_payload',
        'standalone_spacer.py:formulation_from_state','phase_10_procedure.py:build_ordered_notes'}<=set(ref['source_calls'])
    before=path.read_bytes();result=compare_document(path,op)
    assert result['status']=='PARTIAL_FINDINGS_ONLY'
    for role in op['program']['fluids']:
        assert any(f['field']=='procedure' and f['slurry']==role and f['result']=='MATCH' for f in result['findings']),role
    assert all(f['result']=='MATCH' for f in result['findings'] if f['field']=='ordered_notes'), {'expected':ref['expected_note_records'],'actual':[f for f in result['findings'] if f['field']=='ordered_notes']}
    for role in ('Spacer','Scavenger'):
        own=[f for f in result['findings'] if f['field']=='ordered_notes' and f['slurry']==role]
        assert len(own)==1 and own[0]['result']=='MATCH' and own[0]['locator']
    assert path.read_bytes()==before


@pytest.mark.parametrize('missing',['preflush_config','standalone_spacer','Scavenger','mud_type'])
def test_b3_special_context_cannot_borrow_ordinary_defaults(b3_special_case,missing):
    path,op,_=b3_special_case;op=deepcopy(op)
    if missing=='Scavenger':op['preparation']['Scavenger']['surface_hardened_hours']=8
    else:op['program'].pop(missing)
    result=compare_document(path,op)
    assert result['status']=='NOT_VERIFIABLE' and not result['reference']


def b3_job_operator(job):
    from engineering_source import request as engineering_request
    p=program(job)
    if 'TIE BACK' in job:
        size,inside=('7',6.094) if job.endswith('7"') else ('5',4.276)
        p['hardware']=[{'Description':d,'MD (m)':md,'Size (in)':sz,'ID (in)':inner} for d,md,sz,inner in [
            ('Previous Casing','1200','9.625',8.535),('Tie Back Liner Shoe','200-700',size,inside),
            ('Tie Back Liner Lap','200',size,inside),('Previous Liner Shoe','700-1200',size,inside),('Drill Pipes','200','3.5',2.764)]]
    choices=engineering_request('well',{'job_type':job,'hardware':p['hardware']})['reference']['source_hardware_token_scopes']
    target=next(iter(choices['target']));host=next(k for k,v in choices['host'].items() if v['description']=='Previous Casing')
    p['placement_config']={'job_type':job,'target_row':target,'chart_excess_mode':'ignore'}
    if 'TIE BACK' in job:
        p['placement_config']['host_row']=host
        p['executive_summary_config']['tie_back_origin']='Shoe'
        p['executive_summary_config']['per_slurry']['Main'].update(wet_stands=0,wet_inside_host_row=host)
    else:
        p['executive_summary_config'].update(squeeze_scope='Casing Region',squeeze_context_row=target)
    p['tops']['Main']['top_depth']=600
    return {'program':p,'preparation':{'Main':{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':5,'surface_hardened_hours':8}},
        'well_geometry':{'version':1,'type':'Vertical','td_m':1200}}


@pytest.mark.parametrize('job',['TIE BACK LNR 7"','TIE BACK LNR 5"','CMT SQUEEZE'])
def test_b3_special_jobs_have_real_summary_procedure_notes_and_discrepancy(job,monkeypatch):
    from c08_summary import compare_document as summary_compare
    op=b3_job_operator(job)
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='b3-job-') as folder:
        path=Path(folder)/'synthetic.docx';source=request(op,'render_procedure',str(path));before=path.read_bytes()
        monkeypatch.setattr('c09_procedure.request',lambda *a:source)
        result=compare_document(path,op)
        assert source['reference']['procedure_source_signature']
        assert any(f['field']=='procedure' and f['result']=='MATCH' for f in result['findings'])
        assert all(f['result']=='MATCH' for f in result['findings'] if f['field']=='ordered_notes')
        summary=summary_compare(path,op['program'])
        assert summary['findings'][0]['result']=='MATCH'
        if job.startswith('TIE BACK'):
            assert job.removeprefix('TIE BACK LNR ')+' Tie Back' in summary['findings'][0]['source_wording']
        else:assert 'Casing Region' in summary['findings'][0]['source_wording']
        document=Document(path);paragraph=next(p for p in document.paragraphs if p.text.startswith('1. '))
        paragraph.text=paragraph.text.replace('Clean up','Do not clean up')
        target=path.parent/'changed.docx';document.save(target)
        changed=compare_document(target,op)
        assert any(f['field']=='procedure' and f['result']=='DISCREPANCY' for f in changed['findings'])
        assert path.read_bytes()==before


@pytest.mark.parametrize('kind,fields,wording',[
    ('Fresh Water Only',{},'fresh water as pre flush'),
    ('Brine (Water + NaCl)',{'nacl_multiplier':126},'Salt Saturated water as pre flush'),
    ('Water + Chemical Wash',{'wash_multiplier':3},'15 gal chemical wash as preflush'),
    ('Combined (Water + NaCl + Wash)',{'nacl_multiplier':126,'wash_multiplier':3},'salt saturated water mix 15 gal')])
def test_b3_preflush_current_original_types_and_quantities(kind,fields,wording):
    op=operator();p=op['program'];p['fluids']={'Pre Flush':{'volume':5,'density':75,'pump_rate':2},**p['fluids']}
    p['cement_operator']['active_fluids']=['Pre Flush','Main'];p['preflush_config']={'type':kind,**fields}
    source=request(op,'procedure')
    assert wording in source['reference']['official_generated_text']
    assert 'phase_6_spacer.py:compute_preflush_payload' in source['reference']['source_calls']
    if fields:
        p['preflush_config'].pop(next(iter(fields)))
        with pytest.raises(ValueError,match='Exact independent Pre Flush chemistry'):request(op,'procedure')


def test_b3_CT_actual_readiness_gate_is_not_stage_or_confirmation_admission():
    from c02_engine import verify_source
    from narrative_source import SNAPSHOT
    verify_source()
    code='''
import json,sys
from pathlib import Path
from streamlit.testing.v1 import AppTest
from engineering_source import install_audit
from narrative_source import SNAPSHOT
install_audit()
script="""
import json,sys
import pandas as pd
import streamlit as st
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/'snapshot'))
import materials_db as db,project_state as ps,phase_5_cement as cement
from ct_stages import ct_stage_projection
state=st.session_state
state['job_type']=db.CT_JOB
state['mud_type']='WBM'
state['hardware_table']=pd.DataFrame([{'Description':'CT','MD (m)':500,'Size (in)':0,'ID (in)':0},
    {'Description':'Casing','MD (m)':'0-1000','Size (in)':'7','ID (in)':6}])
state['well_geometry']={'version':1,'type':'Vertical','td_m':1000}
state['geothermal_config']={'version':1,'source':'BHST','surface_temp':80,'value':140}
state['geo_md']=1000
state['mud_density']=80
state['placement_config']={'job_type':db.CT_JOB,'target_row':'__manual__','manual_depth_m':500,'chart_excess_mode':'ignore'}
state['cement_additives_dfs']={'Main':pd.DataFrame(columns=[*cement.REQUIRED_ADDITIVE_COLUMNS,'Density'])}
state['cement_params']={'Main':{'top_job_type':db.CT_JOB,'top_mode':'Depth (m MD)','top_depth':400,
    'auto_calc':True,'dead_vol':1,'tank_name':'Cement Unit Tanks','base_cement':'Cement G Delijan','cmt_sg':3.2,'cmt_sg_source':'manual'}}
state['fluids_config']={'active':['Main','Displacement Fluid'],'params':{'Main':{'volume':VOLUME,'density':104,'pump_rate':2},
    'Displacement Fluid':{'volume':20,'density':80,'pump_rate':2}}}
if COUNT>1:state['ct_stage_config']={'job_type':db.CT_JOB,'main_volume':str(VOLUME),'count':COUNT}
ps.refresh_fluids(state)
assert not cement.refresh_cement_calculations(state)
projection=ct_stage_projection(state)
assert projection['count']==COUNT and sum(projection['cement_bbl'])==VOLUME
assert len(projection['water_bbl'])==COUNT
try:ps.require_ct_report_implementation(state)
except ValueError as error:state['gate_result']={'admitted':False,'reason':str(error),'count':projection['count']}
else:state['gate_result']={'admitted':True}
"""
results=[]
for volume,count in ((10,1),(20,2),(30,3)):
    app=AppTest.from_string('VOLUME='+repr(volume)+'\\nCOUNT='+repr(count)+'\\n'+script,default_timeout=60).run()
    assert not app.exception,[e.message for e in app.exception]
    result=app.session_state['gate_result']
    assert not result['admitted'] and ('Phase VII' in result['reason'] or 'Phase 7' in result['reason'])
    results.append(result)
print(json.dumps({'classification':'SYNTHETIC READINESS REFUSAL; NOT CT NARRATIVE/WORD ACCEPTANCE','results':results}))
'''
    result=subprocess.run([sys.executable,'-B','-c',code],cwd=ROOT,text=True,capture_output=True,check=True)
    observed=json.loads(result.stdout)
    assert [r['count'] for r in observed['results']]==[1,2,3]
    source=(SNAPSHOT/'phase_7_lab.py').read_text()
    assert 'elif st.button("Confirm Measured Lab Results"' in source
    assert 'qc["reviewed"] = True' in source and 'qc["review_signature"] = lab_review_signature' in source
    verify_source()


@pytest.mark.parametrize('mutation',['missing','duplicate','wrong-role','break-group','hidden-heading','reordered','wrong-tank'])
def test_b3_special_NOTE_group_is_never_borrowed_or_reordered(b3_special_case,monkeypatch,mutation):
    from docx.oxml import OxmlElement
    path,op,source=b3_special_case;monkeypatch.setattr('c09_procedure.request',lambda *a:source)
    document=Document(path)
    table=next(t for t in document.tables if t.cell(0,0).text=='Spacer Additives Data')
    note=next(p for p in document.paragraphs if p.text==next(r['raw_text'] for r in source['reference']['expected_note_records'] if r.get('narrative_slurry_identity')=='Spacer'))
    if mutation=='missing':table._tbl.getparent().remove(table._tbl)
    elif mutation=='duplicate':table._tbl.addnext(deepcopy(table._tbl))
    elif mutation=='wrong-role':table.cell(0,0).text='Scavenger Cement Slurry Additives Data'
    elif mutation=='break-group':note.insert_paragraph_before('Unrelated independent content')
    elif mutation=='hidden-heading':table.cell(0,0).paragraphs[0].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    elif mutation=='reordered':
        other=next(p for p in document.paragraphs if p.text==next(r['raw_text'] for r in source['reference']['expected_note_records'] if r.get('narrative_slurry_identity')=='Scavenger'))
        note.text,other.text=other.text,note.text
    else:note.text=note.text.replace('Mud Reserve Tanks','Batch Mixer Tanks')
    target=path.parent/('b3-note-'+mutation+'.docx');document.save(target);before=target.read_bytes()
    result=compare_document(target,op)
    assert not any(f['field']=='ordered_notes.sequence' and f['result']=='MATCH' for f in result['findings'])
    assert not any(f['field']=='ordered_notes' and f['slurry']=='Spacer' and f['result']=='MATCH' for f in result['findings'])
    assert target.read_bytes()==before


@pytest.mark.parametrize('bad',['host-is-target','target-is-host','ambiguous','quantity-without-host','wrong-qualifier','stale'])
def test_b3_source_qualifiers_use_unique_current_purpose_tokens(bad):
    op=b3_job_operator('TIE BACK LNR 7"');p=op['program'];config=p['placement_config']
    if bad=='host-is-target':config['host_row']=config['target_row']
    elif bad=='target-is-host':config['target_row']=config['host_row']
    elif bad=='ambiguous':p['hardware'].append(deepcopy(p['hardware'][0]))
    elif bad=='quantity-without-host':p['executive_summary_config']['per_slurry']['Main'].pop('wet_inside_host_row')
    elif bad=='wrong-qualifier':p['executive_summary_config']['per_slurry']['Main']['liner_lap_m']=0
    else:p['hardware'][0]['MD (m)']='1300'
    with pytest.raises(ValueError):request(op,'procedure')



def test_b8_ordinary_narratives_keep_current_system_and_no_conventional_note():
    from test_c05 import mud_system_operator
    op=operator();p=op['program'];mud=mud_system_operator();p.update({k:v for k,v in mud.items() if k!='fluids'})
    p['fluids'].update(mud['fluids']);p['cement_operator']['job_type']=p['job_type']
    p['cement_operator']['active_fluids']=['Spacer','Main','Displacement Fluid']
    p['tops']['Main']['top_job_type']=p['job_type'];p['executive_summary_config']['job_type']=p['job_type'];p['placement_config']['job_type']=p['job_type']
    doc=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b8-narrative-'))/'source.docx'
    source=request(op,'render_procedure',str(doc));ref=source['reference']
    word=Document(doc);tables={t.cell(0,0).text:t for t in word.tables}
    assert 'Spacer Data' in tables and 'Spacer Additives Data' not in tables
    assert tables['Spacer Data'].cell(1,4).text=='147 pcf'
    assert not any('fresh water' in note.lower() and 'spacer' in note.lower() for note in ref['all_source_notes'])
    assert 'standalone_spacer.py:calculate_spacer' not in ref['source_calls']
    assert 'project_state.py:confirm_operational_lab_review' in ref['source_calls']
    result=compare_document(doc,op)
    assert any(f.get('locator') and f['result']=='MATCH' for f in result['findings']),result
    stale=deepcopy(op);stale['program']['mud_system_review']['confirmed']=False
    with pytest.raises(ValueError):request(stale,'procedure')



def b8_CT_mud_operator():
    from test_c05 import mud_system_operator
    op=b6_CT_operator();p=op['program'];mud=mud_system_operator()
    p['fluids']['Spacer']=deepcopy(mud['fluids']['Spacer']);p['fluids']['Displacement Fluid']['density']=147
    p.update({k:deepcopy(mud[k]) for k in ('spacer_system_config','mud_system_review')})
    p['cement_operator']['active_fluids']=['Spacer','Main','Displacement Fluid']
    lab=op['ct_context']['lab'];lab['active_fluids']=deepcopy(p['cement_operator']['active_fluids']);lab['cement_operator']=deepcopy(p['cement_operator']);lab['conditions']['mud_density']=147
    lab['spacer_operator']={k:deepcopy(p[k]) for k in ('job_type','mud_type','fluids','spacer_system_config','mud_system_review')}
    return op


def test_b8_CT_genuine_reviews_current_stage_and_no_conventional_projection():
    op=b8_CT_mud_operator();path=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b8-CT-'))/'source.docx'
    source=request(op,'render_procedure',str(path));ref=source['reference'];admission=ref['ct_admission']
    assert admission['state']=='ORIGINAL_SOURCE_GATE_ADMITTED' and admission['mud_system_review_digest']
    assert admission['stage_projection']['cement_bbl']==['10'] and admission['setting_depth_m']==500
    assert ref['section_vi_reference']['mud_system_spacer']['rows'][1]['amount']=='420.0 lb'
    assert 'standalone_spacer.py:calculate_spacer' not in ref['source_calls'] and 'standalone_spacer.py:lab_sample' not in ref['source_calls']
    result=compare_document(path,op,_current_reference=source)
    assert any(f['field']=='procedure.ct_main_stages' and f['result']=='MATCH' for f in result['findings'])
    assert all(f['result']=='MATCH' for f in result['findings'] if f['field'].startswith('placement.'))
    assert not any('fresh water' in n.lower() and 'spacer' in n.lower() for n in ref['all_source_notes'])
    assert all(f['result']=='MATCH' for f in result['findings'] if f['field']=='ordered_notes')
    from c08_summary import compare_document as compare_summary
    summary=compare_summary(path,op,_current_reference=source)
    assert any(f.get('source_expression')=='important' and f['result']=='MATCH' for f in summary['findings'])



def test_b8_CT_separate_reviews_and_current_assembly_fail_closed():
    op=b8_CT_mud_operator()
    for change in ('main-unconfirmed','mud-unconfirmed','crossed-temperature','mixed-system','forged-review','wrong-target','null-weight','crossed-assembly'):
        bad=deepcopy(op)
        if change=='main-unconfirmed':bad['ct_context']['lab']['confirmed']=False
        elif change=='mud-unconfirmed':bad['program']['mud_system_review']['confirmed']=False
        elif change=='crossed-temperature':bad['program']['mud_system_review']['conditions']['bhct']=101
        elif change=='mixed-system':bad['program']['standalone_spacer']={}
        elif change=='forged-review':bad['program']['mud_system_review']['receipt']='f'*64
        elif change=='wrong-target':bad['program']['placement_config']['target_row']='__manual__'
        elif change=='null-weight':bad['ct_context']['lab']['conditions']['mud_density']=None
        else:bad['ct_context']['lab']['spacer_operator']['spacer_system_config']['thinner_dose']=0
        if change not in ('crossed-assembly','main-unconfirmed','null-weight'):
            bad['ct_context']['lab']['spacer_operator']={k:deepcopy(bad['program'][k]) for k in ('job_type','mud_type','fluids','spacer_system_config','mud_density','mud_system_review') if k in bad['program']}
        with pytest.raises(ValueError):request(bad,'procedure')



def test_b8_CT_current_projection_physical_negatives_and_precision(monkeypatch):
    from c05_fluids import compare_document as fluids_compare
    from engineering_source import request as fluids_request
    from docx.oxml import OxmlElement
    op=b8_CT_mud_operator();p=op['program'];p['spacer_system_config']['thinner_dose']=12.345
    op['ct_context']['lab']['spacer_operator']['spacer_system_config']['thinner_dose']=12.345
    path=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b8-CT-physical-'))/'current.docx'
    current=request(op,'render_procedure',str(path))
    fop={k:deepcopy(p[k]) for k in ('job_type','mud_type','fluids','spacer_system_config','mud_system_review')}
    source=fluids_request('fluids',fop);formula=source['reference']['mud_system_spacer']['recipe']
    assert formula['required_thinner_lb']==pytest.approx(148.140,abs=1e-12)
    assert source['reference']['mud_system_spacer']['rows'][1]['amount']=='148.1 lb'
    assert source['reference']['mud_system_spacer']['rows'][1]['ratio']=='12.3'
    monkeypatch.setattr('c05_fluids.request',lambda *a,**k:source)
    good=fluids_compare(path,fop)
    assert any(f['field'].startswith('mud_system_spacer.') and f['result']=='MATCH' for f in good['findings'])
    raw=path.read_bytes()
    for change in ('wrong-dose','duplicate','hidden','missing-heading','wrong-stage','wrong-setting','wrong-fluid-sequence'):
        doc=Document(path);table=next(t for t in doc.tables if t.cell(0,0).text=='Spacer Data')
        if change=='wrong-dose':table.cell(4,3).text='149.0 lb'
        elif change=='duplicate':table._tbl.addnext(deepcopy(table._tbl))
        elif change=='hidden':table.cell(3,1).paragraphs[0].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
        elif change=='missing-heading':next(x for x in doc.paragraphs if x.text.startswith('VI.')).text='Unsupported section'
        elif change=='wrong-stage':
            target=next(x for x in doc.paragraphs if 'Mix and pump' in x.text and 'Main cement slurry' in x.text);target.text=target.text.replace('One stage: 10.0','One stage: 11.0')
        elif change=='wrong-setting':
            target=next(x for x in doc.paragraphs if 'CT Setting Depth (500.0 m MD)' in x.text);target.text=target.text.replace('500.0','501.0')
        else:
            seq=next(t for t in doc.tables if t.cell(0,0).text=='Fluids');seq.cell(2,1).text='Wrong fluid'
        altered=path.with_name(change+'.docx');doc.save(altered)
        fluid=fluids_compare(altered,fop);narrative=compare_document(altered,op,_current_reference=current)
        if change in ('duplicate','hidden','missing-heading'):assert not any(f['field'].startswith('mud_system_spacer.') and f['result']=='MATCH' for f in fluid['findings'])
        if change=='wrong-dose':assert any(f['field'].startswith('mud_system_spacer.') and f['result']=='DISCREPANCY' for f in fluid['findings'])
        if change=='wrong-fluid-sequence':assert any(f['field']=='fluid.material_name' and f.get('fluid')=='Spacer' and f['result']!='MATCH' for f in fluid['findings'])
        if change=='wrong-stage':assert any(f['field']=='procedure.ct_main_stages' and f['result']=='DISCREPANCY' for f in narrative['findings'])
        if change in ('wrong-stage','wrong-setting'):assert any(f['result']!='MATCH' for f in narrative['findings'] if f['field'].startswith(('procedure','placement.')))
        assert any(f['field']=='fluid.volume' and f.get('fluid')=='Displacement Fluid' and f['result']=='MATCH' for f in fluid['findings'])
    assert path.read_bytes()==raw



def b9_j16_operator():
    from engineering_source import request as engine_request
    op=b3_j16_operator();p=op['program'];p['geo_md']=1200
    choices=engine_request('well',{'job_type':p['job_type'],'hardware':p['hardware']})['reference']['source_hardware_token_scopes']
    p['placement_config']={'job_type':p['job_type'],'target_row':next(k for k,v in choices['target'].items() if v['description']=='Tie Back Liner Shoe'),
        'host_row':next(k for k,v in choices['host'].items() if v['description']=='Previous Casing'),'chart_excess_mode':'ignore'}
    p['executive_summary_config']['tie_back_origin']='Shoe'
    # Preserve the original eight-key Main-only B3 J16 program schema.
    return op


def test_b9_j16_current_source_physical_negative_controls():
    from docx.oxml import OxmlElement
    prefixes=('Before finished running','After Tie Back assembly reach','When the Tie Back assembly reached')
    op=b9_j16_operator();path=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b9-j16-physical-'))/'source.docx'
    source=request(op,'render_procedure',str(path));raw=path.read_bytes()
    baseline=compare_document(path,op,_current_reference=source)
    affected=[f for f in baseline['findings'] if f['field']=='procedure' and any(x in (f.get('raw_reported_text') or '') for x in prefixes)]
    assert len(affected)==3 and len({f['sequence_index'] for f in affected})==3
    assert all(f['result']=='MATCH' and f['locator'] and '4 1/2"' in f['raw_reported_text'] and f['raw_reported_text']==f['source_wording'] for f in affected)
    expected=[f['source_wording'] for f in affected]
    sequence=next(f for f in baseline['findings'] if f['field']=='procedure.sequence')
    assert sequence['result']=='NOT_VERIFIABLE' and sequence['expected_count']==sequence['reported_count']
    assert any(f['field']=='procedure' and f['result']=='NOT_VERIFIABLE' and 'placeholder' in f['reason'] for f in baseline['findings'])
    notes=[f for f in baseline['findings'] if f['field']=='ordered_notes']
    assert notes and all(f['result']=='MATCH' and f['locator'] for f in notes)
    mixing=next(f for f in notes if f['slurry']=='Main' and 'Mix above Additives' in f['source_wording'])
    proof={'source_sha':source['source_sha'],'original_sha256':hashlib.sha256(raw).hexdigest(),'baseline':affected,'baseline_sequence':sequence,'mutations':{}}
    for change in ('old-five-inch','missing','reorder','duplicate','hidden'):
        doc=Document(path);steps=[x for x in doc.paragraphs if any(prefix in x.text for prefix in prefixes)]
        assert [x.text for x in steps]==expected
        if change=='old-five-inch':steps[0].text=steps[0].text.replace('4 1/2"','5"')
        elif change=='missing':steps[1]._p.getparent().remove(steps[1]._p)
        elif change=='reorder':steps[0].text,steps[1].text=steps[1].text,steps[0].text
        elif change=='duplicate':steps[1]._p.addnext(deepcopy(steps[1]._p))
        else:steps[1].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
        altered=path.with_name(change+'.docx');doc.save(altered)
        physical=Document(altered);actual=[x for x in physical.paragraphs if any(prefix in x.text for prefix in prefixes)]
        actual_text=[x.text for x in actual]
        if change=='old-five-inch':assert actual_text==[expected[0].replace('4 1/2"','5"'),*expected[1:]]
        elif change=='missing':assert actual_text==[expected[0],expected[2]]
        elif change=='reorder':assert actual_text==[expected[1],expected[0],expected[2]]
        elif change=='duplicate':assert actual_text==[expected[0],expected[1],expected[1],expected[2]]
        else:assert actual_text==expected and actual[1]._p.xpath('.//w:vanish')
        assert altered.read_bytes()!=raw
        result=compare_document(altered,op,_current_reference=source)
        findings=[f for f in result['findings'] if f['field']=='procedure']
        current=[next(f for f in findings if f['source_wording']==text) for text in expected]
        changed_sequence=next(f for f in result['findings'] if f['field']=='procedure.sequence')
        assert changed_sequence['expected_count']==sequence['expected_count']
        if change=='old-five-inch':
            target=current[0]
            assert target['sequence_index']==affected[0]['sequence_index'] and target['locator']==affected[0]['locator']
            assert target['result']=='DISCREPANCY' and target['raw_reported_text']==actual_text[0] and target['source_wording']==expected[0]
            assert '5"' in target['raw_reported_text'] and '4 1/2"' in target['source_wording']
            assert changed_sequence['result']=='DISCREPANCY'
        elif change in ('missing','duplicate'):
            delta=-1 if change=='missing' else 1
            assert changed_sequence['reported_count']==sequence['reported_count']+delta and changed_sequence['result']=='DISCREPANCY'
            assert all(f['result']=='NOT_VERIFIABLE' for f in current)
        elif change=='reorder':
            assert changed_sequence['reported_count']==sequence['reported_count'] and changed_sequence['result']=='DISCREPANCY'
            assert [f['result'] for f in current[:2]]==['DISCREPANCY','DISCREPANCY']
            assert [f['raw_reported_text'] for f in current[:2]]==actual_text[:2]
        else:
            assert changed_sequence['result']=='NOT_VERIFIABLE' and 'physical envelope is unproved' in changed_sequence['reason']
            assert current[1]['result']=='NOT_VERIFIABLE' and current[1]['source_wording']==expected[1]
            assert all(f['result']=='NOT_VERIFIABLE' and 'physical envelope is unproved' in f['reason'] for f in current)
        independent=[f for f in result['findings'] if f['field']=='ordered_notes']
        assert independent and len(independent)==len(notes) and all(f['result']=='MATCH' and f['locator'] for f in independent)
        assert any(f['slurry']=='Main' and f['source_wording']==mixing['source_wording'] and f['result']=='MATCH' for f in independent)
        proof['mutations'][change]={'physical_text':actual_text,'affected_findings':current,'sequence':changed_sequence,'independent_notes':len(independent)}
    assert path.read_bytes()==raw
    (ROOT/'evidence'/('r2-final-j16-'+proof['original_sha256']+'.json')).write_text(json.dumps(proof,indent=2))


def test_operational_lead_title_preserves_read_only_placement_and_note_boundaries():
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    op=operator();program=op['program'];roles=('Lead #1','Lead #2','Tail');job='CSG 9 5/8"'
    program['job_type']=job
    program['placement_config']['job_type']=program['executive_summary_config']['job_type']=job
    recipe=program['cement_operator']['slurries']['Main']
    volumes=(20,15,10);densities=(110,115,118)
    program['fluids']={role:{'volume':vol,'density':rho,'pump_rate':2}
                       for role,vol,rho in zip(roles,volumes,densities)}
    program['cement_operator'].update(job_type=job,active_fluids=list(roles),slurries={
        role:dict(deepcopy(recipe),client_volume_bbl=vol,density_pcf=rho)
        for role,vol,rho in zip(roles,volumes,densities)})
    program['tops']={role:{'top_job_type':job,'top_mode':'Depth (m MD)','top_depth':850+40*i}
                     for i,role in enumerate(roles)}
    program['executive_summary_config']['per_slurry']={role:{'volume_basis':'client_request'} for role in roles}
    op['preparation']={role:{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':i+1,'surface_hardened_hours':8}
                       for i,role in enumerate(roles)}
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='operational-narrative-') as name:
        root=Path(name);path=root/'source.docx'
        source=request(op,'render_procedure',str(path));before=path.read_bytes()
        baseline=compare_document(path,op,_current_reference=source)
        key=lambda f:(f['field'],f.get('slurry'),f['result'])
        scoped=lambda x:[f for f in x['findings'] if f['field']=='ordered_notes' or f['field'].startswith('placement.')]
        canonical=scoped(baseline)
        assert len([f for f in canonical if f['field']=='placement.top'])==3
        assert all(f['result']=='MATCH' for f in canonical)
        for mode in ('alias','wrong-value','duplicate','hidden'):
            d=Document(path)
            for node in d.element.body.iter(qn('w:t')):
                if (node.text or '').startswith(('Lead #1 Cement Slurry ','Lead #2 Cement Slurry ')):
                    node.text=node.text.replace(' #','#')
            table=next(t for t in d.tables if t.rows[0].cells[0].text=='Lead#1 Cement Slurry Data')
            if mode=='wrong-value':
                next(row for row in table.rows if row.cells[0].text=='Bottom').cells[1].text='99999.0 m MD'
            elif mode=='duplicate':
                twin=deepcopy(table._tbl)
                table._tbl.addnext(twin)
                next(twin.iter(qn('w:t'))).text='Lead #1 Cement Slurry Data'
            elif mode=='hidden':
                note=next(p for p in d.paragraphs if 'Mix above Additives in' in p.text)
                note.runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
            dest=root/(mode+'.docx');d.save(dest)
            changed=scoped(compare_document(dest,op,_current_reference=source))
            if mode=='alias':
                assert list(map(key,changed))==list(map(key,canonical))
            elif mode=='wrong-value':
                assert ('placement.bottom','Lead #1','DISCREPANCY') in list(map(key,changed))
                assert ('placement.bottom','Tail','MATCH') in list(map(key,changed))
            elif mode=='duplicate':
                assert ('placement.bottom','Lead #1','NOT_VERIFIABLE') in list(map(key,changed))
                assert ('placement.bottom','Tail','MATCH') in list(map(key,changed))
            else:
                assert any(f['field']=='ordered_notes' and f['result']=='NOT_VERIFIABLE' for f in changed)
        assert path.read_bytes()==before
