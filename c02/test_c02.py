"""Synthetic partial comparisons, never App UAT/golden certification."""
from copy import deepcopy
from decimal import Decimal
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from docx import Document
from docx.table import Table
import pytest
import c02_compare as cc


def operator(volume=50, density=104, additives=None):
    return {'job_type':'CSG 20"','active_fluids':['Main'],'slurries':{'Main':{
        'client_volume_bbl':volume,'density_pcf':density,'base_cement':'Cement G Delijan',
        'cement_sg':3.2,'additives':[] if additives is None else additives}}}


@lru_cache(maxsize=32)
def cached_engine(text):
    return cc.engine(json.loads(text))


def original_ref(op):
    return deepcopy(cached_engine(json.dumps(op,sort_keys=True)))


@pytest.fixture(autouse=True)
def reuse_only_actual_source_results(monkeypatch):
    # Avoid repeated source imports for identical operator inputs; every cached
    # entry is from a real isolated original-source call, never a fabricated result.
    original = cc.engine
    @lru_cache(maxsize=32)
    def call(text): return original(json.loads(text))
    monkeypatch.setattr(cc, 'engine', lambda op: deepcopy(call(json.dumps(op,sort_keys=True))))


def table(doc, title, headers, rows):
    t=doc.add_table(rows=1,cols=len(headers));t.cell(0,0).merge(t.cell(0,len(headers)-1)).text=title
    for values in [headers,*rows]:
        cells=t.add_row().cells
        for c,v in zip(cells,values):c.text=str(v)
    return t


def fixture(path, values=None, fluid='Main', duplicate=False, labrows=None, addrows=None):
    v={'yield':'1.818','sacks':'154.4','water':'999','density':'104'}
    v.update(values or {})
    d=Document();d.add_paragraph('Executive Summary');d.add_paragraph('Geometric volume 9999 bbl is INFO only.')
    d.add_paragraph('V. Cementing Program')
    for _ in range(2 if duplicate else 1):
        # Program data has paired labels; no invented pure-water alias.
        t=d.add_table(rows=1,cols=4);t.cell(0,0).merge(t.cell(0,3)).text=fluid+' Cement Slurry Data'
        for row in [('Yield',v['yield']+' cuft/sk','Slurry Weight',v['density']+' pcf'),
                    ('Solution',v['water']+' bbl','Volume','50 bbl')]:
            for c,x in zip(t.add_row().cells,row):c.text=x
        table(d,fluid+' Cement Slurry Blend Data',['Item','Name','Material Type','sks or lbs','lbs / sk'],
              [['1','Cement G Delijan','Cement',v['sacks']+' sks','110.0']])
    if addrows:
        table(d,fluid+' Cement Slurry Additives Data',['Item','Name','Material Type','lbs or gal','(lbs or gal)/sk','(lbs or gal)/bbl','lbs or gal (with dead Vol.)'],addrows)
    d.add_paragraph('NOTE 7: Mix above Additives in 999 bbl Fresh Water at Mud Reserve Tanks.')
    d.add_paragraph('VII. Laboratory Report');d.add_paragraph(fluid+' Cement Slurry Results')
    table(d,'Conventional',['Material Type','Code','Lot Number','Concentration','Design Unit','Mass (g/600 mL)'],
          labrows if labrows is not None else [['Cement','CEMENT G DELIJAN','-','100.0%','BWOB','582.0'],['Water','Fresh Water','-','1.0','BWOW','418.3']])
    d.save(path);return path


def mapped(result, field):return [x for x in result['findings'] if x['field']==field]


def test_negative_controls_wrong_numbers_not_pass(tmp_path):
    p=fixture(tmp_path/'wrong.docx',{'yield':'9.9','sacks':'999','water':'999'})
    r=cc.compare_document(p,operator())
    assert {x['result'] for f in ('yield','sacks') for x in mapped(r,f)}=={'DISCREPANCY'}
    assert not any(x['result']=='MATCH' for x in r['findings'] if '999 bbl' in x['raw_reported_text'])
    assert r['status']=='PARTIAL_FINDINGS_ONLY'


def test_negative_controls_cross_slurry_duplicates_and_invalid_inputs(tmp_path):
    for p in (fixture(tmp_path/'cross.docx',fluid='Tail'),fixture(tmp_path/'dup.docx',duplicate=True)):
        r=cc.compare_document(p,operator())
        assert not any(x['result']=='MATCH' for x in r['findings'] if x['field'] in ('yield','sacks') or x['slurry']=='Tail')
    bad=operator();bad['slurries']['Main']['density_pcf']=0
    assert cc.compare_document(fixture(tmp_path/'bad.docx'),bad)['status']=='REFERENCE_INPUT_ERROR'


def test_independently_pinned_neat_reference_and_source_calls():
    r=original_ref(operator());s=r['slurries']['Main']
    # Existing source guardrail invariants: 104 pcf / SG3.2 neat → 1.818 and 582.0g.
    assert s['display']['yield_cuft_sk']=='1.818'
    assert s['lab'][0]['Mass']=='582.0'
    assert abs(s['calc']['yield_ft3_per_sk']-1.8179086538461537)<1e-12
    assert {'phase_5_cement.py:build_components','phase_5_cement.py:calculate_base_results',
            'phase_5_cement.py:build_cement_tables','phase_7_lab.py:build_lab_df_from_phase5',
            'engineering_tools.py:calculate_slurry_from_components','phase_10_procedure.py:_word_program_quantities'} <= set(r['source_calls'])
    assert not any('session_state' in c for c in r['source_calls'])


def test_correct_document_and_cli_preserve_original(tmp_path):
    p=fixture(tmp_path/'correct.docx');before=p.read_bytes()
    r=cc.compare_document(p,operator())
    assert [x['result'] for x in mapped(r,'yield')+mapped(r,'sacks')+mapped(r,'density')]==['MATCH']*3
    assert len(mapped(r,'lab_mass'))==2 and all(x['result']=='MATCH' for x in mapped(r,'lab_mass'))
    assert any(x['result']=='UNIMPLEMENTED' for x in r['findings'])
    op=tmp_path/'operator.json';op.write_text(json.dumps(operator()))
    proc=subprocess.run([sys.executable,'-B',str(cc.HERE/'c02_compare.py'),str(op),str(p)],capture_output=True,text=True)
    assert proc.returncode==0,proc.stderr
    assert json.loads(proc.stdout)['status']=='PARTIAL_FINDINGS_ONLY'
    assert p.read_bytes()==before and r['source_document_sha256']==hashlib.sha256(before).hexdigest()


@pytest.mark.parametrize('field,expected,tolerance,unit',[('yield','1.818','.001','cuft/sk'),('sacks','154.4','1','sks'),('pure_water','34.8','1','bbl'),('lab','582.0','1','')])
def test_numeric_policy_inclusive_boundaries(field,expected,tolerance,unit):
    e,t=Decimal(expected),Decimal(tolerance)
    for sign in (-1,1):
        raw=str(e+sign*t)+(' '+unit if unit else '')
        assert cc.assess(raw,unit,expected,tolerance)['result']=='MATCH'
        raw=str(e+sign*(t+Decimal('.00001')))+(' '+unit if unit else '')
        assert cc.assess(raw,unit,expected,tolerance)['result']=='DISCREPANCY'
    if field=='pure_water':
        for difference in ('.5','.75','1'):
            result=cc.assess(str(e+Decimal(difference))+' bbl',unit,expected,tolerance)
            assert result['result']=='MATCH' and Decimal(result['delta'])==Decimal(difference)


def test_wrong_density_exact_and_no_unit_coercion(tmp_path):
    r=cc.compare_document(fixture(tmp_path/'density.docx',{'density':'104.01'}),operator())
    assert mapped(r,'density')[0]['result']=='DISCREPANCY'
    assert cc.assess('1.818 bbl','cuft/sk','1.818','.001')['result']=='NOT_VERIFIABLE'


@pytest.mark.parametrize('raw,state',[('', 'MISSING'),('0','ZERO'),('-','DASH'),('N/A','NA_PRINTED'),('abc','MALFORMED_OR_UNIT_UNPROVEN')])
def test_states_are_distinct(raw,state):
    r=cc.assess(raw,'','1','0')
    assert r['reported_state']==state
    assert r['result']!='MATCH'
    if state in ('MISSING','DASH','NA_PRINTED'):
        assert cc.assess(raw+' pcf','pcf','104','0')['reported_state']==state


def custom(dose,state='Powder'):
    return {'Material Type':'Custom '+state,'Name':'Explicit Custom '+state,'Physical State':state,
            'Mix Method':'Dry Blend' if state=='Liquid' else 'In Mix Water','User Input':dose,'Density':1.4}


@pytest.mark.parametrize('dose,state,tol',[(.009,'Powder','0'),(.01,'Powder','.3'),(1,'Powder','.3'),(1.001,'Powder','1'),(.2,'Liquid','.3')])
def test_lab_additive_policy_mapping_edges(tmp_path,dose,state,tol):
    a=custom(dose,state);op=operator(additives=[a]);ref=original_ref(op)['slurries']['Main']
    source=next(x for x in ref['lab'] if x['Code']==a['Name'])
    expected=Decimal(source['Mass']);t=Decimal(tol)
    for delta,verdict in [(t,'MATCH'),(t+Decimal('.001'),'DISCREPANCY')]:
        row=[source['Material Type'],source['Code'],'-',source['Concentration'],source['Design Unit'],str(expected+delta)]
        p=fixture(tmp_path/('add'+str(delta)+'.docx'),labrows=[row])
        r=cc.compare_document(p,op);finding=mapped(r,'lab_mass')[0]
        assert finding['tolerance']==tol and finding['result']==verdict
        assert finding['full_precision_expected']==ref['raw_lab'][a['Name'].casefold()]


def test_volume_only_change_and_full_precision_lab():
    a=original_ref(operator(50))['slurries']['Main'];b=original_ref(operator(100))['slurries']['Main']
    assert b['calc']['field_sacks']==2*a['calc']['field_sacks']
    assert b['calc']['field_water_bbl']==2*a['calc']['field_water_bbl']
    assert b['calc']['yield_ft3_per_sk']==a['calc']['yield_ft3_per_sk']
    assert b['calc']['lab_cmt_gr']==a['calc']['lab_cmt_gr'] and b['calc']['lab_water_gr']==a['calc']['lab_water_gr']
    assert a['calc']['lab_cmt_gr']!=1058/float(a['display']['yield_cuft_sk'])


def test_source_additive_classification_and_invalid_identity(tmp_path):
    a=custom(.1,'Liquid');r=original_ref(operator(additives=[a]))['slurries']['Main']
    assert r['calc']['field_liquids'] and not r['calc']['field_powders']
    for change in ({'Name':'Other (Custom)'},{'Density':None},{'User Input':-1}):
        row=custom(.1);row.update(change)
        got=cc.compare_document(fixture(tmp_path/('bad'+str(len(str(change)))+'.docx')),operator(additives=[row]))
        assert got['status']=='REFERENCE_INPUT_ERROR'


def test_two_positive_slurry_identities(tmp_path):
    op=operator();op['active_fluids']=['Lead','Tail'];main=op['slurries'].pop('Main')
    op['slurries']={'Lead':main,'Tail':dict(main,density_pcf=118)}
    for fluid,yield_text in [('Lead','1.818'),('Tail','1.360')]:
        r=cc.compare_document(fixture(tmp_path/(fluid+'.docx'),{'yield':yield_text},fluid=fluid),op)
        assert mapped(r,'yield')[0]['slurry']==fluid and mapped(r,'yield')[0]['result']=='MATCH'


def test_no_required_optional_fluids_or_original_dead_volume(tmp_path):
    p=fixture(tmp_path/'note.docx')
    r=cc.compare_document(p,operator())
    assert 'Spacer' not in r['reference']['slurries']
    assert all(x['result']!='MATCH' for x in r['findings'] if 'Mix above' in x['raw_reported_text'])
    assert not any(x['field']=='pure_water' for x in r['findings'])


def test_field_additive_source_display_exact_and_duplicate_fail_closed(tmp_path):
    a=custom(.1);op=operator(additives=[a]);s=original_ref(op)['slurries']['Main'];row=s['additives'][0]
    data=[[str(row[k]) for k in ['Item','Name','Material Type','lbs or gal','(lbs or gal)/sk','(lbs or gal)/bbl','lbs or gal (with dead Vol.)']]]
    p=fixture(tmp_path/'field.docx',addrows=data)
    assert mapped(cc.compare_document(p,op),'field_additive')[0]['result']=='MATCH'
    wrong=deepcopy(data);wrong[0][3]=str(Decimal(wrong[0][3])+Decimal('.1'))
    assert mapped(cc.compare_document(fixture(tmp_path/'wrongfield.docx',addrows=wrong),op),'field_additive')[0]['result']=='DISCREPANCY'
    dup=cc.compare_document(fixture(tmp_path/'dupfield.docx',addrows=data+data),op)
    assert all(r['result']=='NOT_VERIFIABLE' for r in mapped(dup,'field_additive'))
    assert all(r['mapping_state']=='AMBIGUOUS' and r['association_state']=='EXPLICIT' for r in mapped(dup,'field_additive'))


def test_operator_volume_not_docx_or_geometry_controls_sacks(tmp_path):
    r=cc.compare_document(fixture(tmp_path/'volume.docx'),operator(100))
    f=mapped(r,'sacks')[0]
    assert f['source_rounded_expected']=='308.8' and f['result']=='DISCREPANCY'
    assert mapped(r,'yield')[0]['result']=='MATCH'


def test_duplicate_json_and_missing_explicit_sg_rejected(tmp_path):
    from c02_engine import read_json
    with pytest.raises(ValueError):read_json('{"job_type":"a","job_type":"b"}')
    op=operator();del op['slurries']['Main']['cement_sg']
    assert cc.compare_document(fixture(tmp_path/'missing-sg.docx'),op)['status']=='REFERENCE_INPUT_ERROR'


def test_scavenger_does_not_invent_placed_or_independent_lab_report(tmp_path):
    op=operator();op['active_fluids']=['Scavenger'];op['slurries']={'Scavenger':op['slurries']['Main']}
    r=cc.compare_document(fixture(tmp_path/'scavenger.docx',fluid='Scavenger'),op)
    assert not mapped(r,'lab_mass')
    assert not any(x['result']=='MATCH' for x in r['findings'])


def test_two_slurries_in_one_docx_and_crossed_values(tmp_path):
    op=operator();main=op['slurries'].pop('Main');op['active_fluids']=['Lead','Tail']
    op['slurries']={'Lead':main,'Tail':dict(main,density_pcf=118)}
    for crossed in (False,True):
        doc=Document();doc.add_paragraph('V. Cementing Program')
        for fluid,value in [('Lead','1.360' if crossed else '1.818'),('Tail','1.818' if crossed else '1.360')]:
            t=doc.add_table(rows=1,cols=2);t.cell(0,0).merge(t.cell(0,1)).text=fluid+' Cement Slurry Data'
            for c,text in zip(t.add_row().cells,['Yield',value+' cuft/sk']):c.text=text
        path=tmp_path/('two-crossed.docx' if crossed else 'two-correct.docx');doc.save(path)
        findings=mapped(cc.compare_document(path,op),'yield')
        assert [x['slurry'] for x in findings]==['Lead','Tail']
        assert [x['result'] for x in findings]==['DISCREPANCY' if crossed else 'MATCH']*2


@pytest.fixture(scope='module')
def current_source_lab(tmp_path_factory):
    from engineering_source import request
    from tests.test_c07 import operator as measured_operator
    op=measured_operator();path=tmp_path_factory.mktemp('v5-source-lab')/'current.docx'
    source=request('render_lab',op,docx=str(path))
    records=cc.parse_docx(path)['records']
    water=[r for r in records if r['section']=='lab' and r['association']=='Main'
           and r['table_anchor']=='Conventional' and r['column_label']=='Code' and r['raw_text']=='Fresh Water']
    assert len(water)==1
    return path,op,source,water[0]['locator']


def test_current_source_cup_water_printed_and_canonical_identities(current_source_lab):
    path,op,source,loc=current_source_lab;before=path.read_bytes();inputs=deepcopy(op)
    reference=source['reference']['cement_reference']['slurries']['Main']
    water=next(r for r in reference['lab'] if r['Name']=='Base Water')
    assert (water['Material Type'],water['Code'],water['Name'],water['Mass'])==('Water','Fresh Water','Base Water','418.3')
    result=cc.compare_document(path,op['cement_operator']);masses=mapped(result,'lab_mass')
    assert len(masses)==2 and all(f['result']=='MATCH' for f in masses)
    finding=next(f for f in masses if f['full_precision_expected']==418.3034710743802)
    assert finding['source_rounded_expected']=='418.3' and finding['tolerance']=='1'
    assert finding['locator']==dict(loc,column=5) and finding['raw_reported_text']=='418.3'
    assert result['source_document_sha256']==hashlib.sha256(before).hexdigest()
    assert path.read_bytes()==before and op==inputs


@pytest.mark.parametrize('mutation',['mass','duplicate-row','duplicate-table','cross-slurry','ambiguous-slurry',
                                   'material-type','legacy-labels','code-header','mass-unit','spacer-table','section'])
def test_current_source_cup_water_physical_mutations_fail_closed(current_source_lab,tmp_path,mutation):
    path,op,_,loc=current_source_lab;original=path.read_bytes();inputs=deepcopy(op)
    d=Document(path);before=d._element.xml;table_=Table(d.element.body[loc['body_block']],d._body)
    row=table_.rows[loc['row']]
    headers=[r for r in table_.rows[:loc['row']] if r.cells[0].text=='Material Type']
    assert headers;header=headers[-1]  # Actual owning header, including repeated subgroups.
    if mutation=='mass':row.cells[5].text='419.4'
    elif mutation=='duplicate-row':row._tr.addnext(deepcopy(row._tr))
    elif mutation=='duplicate-table':table_._tbl.addnext(deepcopy(table_._tbl))
    elif mutation in ('cross-slurry','ambiguous-slurry'):
        headings=[p for p in d.paragraphs if p.text.strip()=='Main Cement Slurry Results'];assert len(headings)==1
        headings[0].text='Tail Cement Slurry Results' if mutation=='cross-slurry' else 'Main Cement Slurry Results / Tail Cement Slurry Results'
    elif mutation=='material-type':row.cells[0].text='Base Water'
    elif mutation=='legacy-labels':row.cells[0].text=row.cells[1].text='Base Water'
    elif mutation=='code-header':header.cells[1].text='Unproved Code'
    elif mutation=='mass-unit':header.cells[5].text='Mass (lb/600 mL)'
    elif mutation=='spacer-table':table_.rows[0].cells[0].text='Spacer Lab Results'
    else:
        headings=[p for p in d.paragraphs if p.text.strip().endswith('Laboratory Report')];assert len(headings)==1
        headings[0].text='V. Cementing Program'
    assert d._element.xml!=before
    changed=tmp_path/(mutation+'.docx');d.save(changed)
    result=cc.compare_document(changed,op['cement_operator'])
    water=[f for f in mapped(result,'lab_mass') if f['full_precision_expected']==418.3034710743802]
    if mutation=='mass':assert len(water)==1 and water[0]['result']=='DISCREPANCY' and water[0]['raw_reported_text']=='419.4'
    elif mutation.startswith('duplicate'):
        assert len(water)==2 and all(f['result']=='NOT_VERIFIABLE' and f['mapping_state']=='AMBIGUOUS' for f in water)
    else:assert not any(f['result']=='MATCH' for f in water)
    records=cc.parse_docx(changed)['records']
    assert [(f['locator'],f['raw_reported_text']) for f in result['findings']]==[(r['locator'],r['raw_text']) for r in records]
    assert path.read_bytes()==original and op==inputs


def test_cup_water_keeps_original_inclusive_mass_tolerance(current_source_lab,tmp_path):
    path,op,_,loc=current_source_lab
    for delta,verdict in [(Decimal('-1'),'MATCH'),(Decimal('1'),'MATCH'),(Decimal('1.001'),'DISCREPANCY')]:
        d=Document(path);Table(d.element.body[loc['body_block']],d._body).cell(loc['row'],5).text=str(Decimal('418.3')+delta)
        assert d._element.xml!=Document(path)._element.xml
        target=tmp_path/('edge-'+str(delta)+'.docx');d.save(target)
        finding=next(f for f in mapped(cc.compare_document(target,op['cement_operator']),'lab_mass') if f['full_precision_expected']==418.3034710743802)
        assert finding['tolerance']=='1' and finding['result']==verdict


def test_fresh_water_additive_is_not_a_global_cup_water_alias(tmp_path):
    a=custom(.009);a['Name']='Fresh Water';op=operator(additives=[a]);ref=original_ref(op)['slurries']['Main']
    columns=('Material Type','Code','Lot Number','Concentration','Design Unit','Mass')
    labrows=[[r[k] for k in columns] for r in ref['lab'] if r['Code']]
    path=fixture(tmp_path/'distinct-identities.docx',labrows=labrows)
    masses=mapped(cc.compare_document(path,op),'lab_mass')
    assert len(masses)==3 and all(f['result']=='MATCH' for f in masses)
    water=next(f for f in masses if f['full_precision_expected']==ref['raw_lab']['base water'])
    additive=next(f for f in masses if f['full_precision_expected']==ref['raw_lab']['fresh water'])
    assert water['tolerance']=='1' and additive['tolerance']=='0' and water['locator']!=additive['locator']
    d=Document(path);loc=additive['locator'];Table(d.element.body[loc['body_block']],d._body).cell(loc['row'],5).text=str(Decimal(additive['source_rounded_expected'])+Decimal('.001'))
    assert d._element.xml!=Document(path)._element.xml
    target=tmp_path/'wrong-additive.docx';d.save(target)
    changed=mapped(cc.compare_document(target,op),'lab_mass')
    assert next(f for f in changed if f['locator']==additive['locator'])['result']=='DISCREPANCY'
    assert next(f for f in changed if f['locator']==water['locator'])['result']=='MATCH'


def test_repeated_conventional_tables_keep_independent_slurry_water(current_source_lab,tmp_path):
    from engineering_source import request
    _,original,_,_=current_source_lab;op=deepcopy(original)
    op['active_fluids']=['Lead','Tail'];op['measurements']={'Lead':op['measurements']['Main'],'Tail':deepcopy(op['measurements']['Main'])}
    cop=op['cement_operator'];cop['active_fluids']=op['active_fluids'];main=cop['slurries'].pop('Main')
    cop['slurries']={'Lead':main,'Tail':dict(main,density_pcf=118,client_volume_bbl=20)}
    target=tmp_path/'two-cups.docx';request('render_lab',op,docx=str(target));before=target.read_bytes()
    result=cc.compare_document(target,cop);masses=mapped(result,'lab_mass')
    assert len(masses)==4 and all(f['result']=='MATCH' for f in masses)
    water={f['slurry']:f for f in masses if f['source_rounded_expected']!='582.0' and f['full_precision_expected']==result['reference']['slurries'][f['slurry']]['raw_lab']['base water']}
    assert set(water)=={'Lead','Tail'} and water['Lead']['locator']['table']!=water['Tail']['locator']['table']
    assert water['Lead']['source_rounded_expected']!=water['Tail']['source_rounded_expected']
    d=Document(target)
    for fluid,other in [('Lead','Tail'),('Tail','Lead')]:
        loc=water[fluid]['locator'];Table(d.element.body[loc['body_block']],d._body).cell(loc['row'],5).text=water[other]['source_rounded_expected']
    assert d._element.xml!=Document(target)._element.xml
    crossed=tmp_path/'crossed-cups.docx';d.save(crossed)
    findings=mapped(cc.compare_document(crossed,cop),'lab_mass')
    assert all(next(f for f in findings if f['locator']==w['locator'])['result']=='DISCREPANCY' for w in water.values())
    assert target.read_bytes()==before
