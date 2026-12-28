"""C06 source-backed well/geometry controls, not fifteen-job golden certification."""
from pathlib import Path
import tempfile
from copy import deepcopy
import hashlib
import json
import subprocess
import sys

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import pytest

from comparison_records import ROOT
from engineering_source import request
from c06_well import compare_document


def hardware(description, md, size, inner):
    return dict(zip(('Description','MD (m)','Size (in)','ID (in)'),(description,md,size,inner)),
        **{'Joint (m)':12.2,'Weight (ppf)':50,'Grade':'K-55','Collapse (psi)':1000,'Burst (psi)':2000})


def operator():
    job='CSG 9 5/8"'
    return {'job_type':job, 'hardware':[hardware('Casing','1000','9.625',8.535),
        hardware('Previous Casing','500','13.375',12.25), hardware('Open Hole Size','500-1000','12.25',12.25)],
        'placement_config':{'job_type':job,'target_row':'__manual__','manual_depth_m':1000,'chart_excess_mode':'ignore'},
        'well_geometry':{'version':1,'type':'Vertical','td_m':1000},
        'geothermal_config':{'version':1,'source':'BHST','surface_temp':80,'value':180},
        'fluids':{'Main':{'volume':50,'density':118,'pump_rate':2}}}


@pytest.fixture(scope='module')
def case():
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='c06-') as folder:
        p=Path(folder)/'synthetic.docx';op=operator()
        source=request('render_well',op,docx=str(p))
        yield p,op,source


def test_well_hardware_and_independent_geometry_oracles(case):
    p,op,source=case
    result=compare_document(p,op);ref=result['reference']['reference']
    assert result['status']=='PARTIAL_FINDINGS_ONLY'
    direct=[f for f in result['findings'] if f['field'].startswith(('hardware.','well.')) and f['full_precision_expected'] is not None and f['source_rounded_expected']!='-']
    assert len(direct)==4 and all(f['result']=='MATCH' for f in direct)
    assert ref['well']['full_precision']['geo_tvd']==1000  # independent vertical TD
    assert ref['well']['full_precision']['bhst']==180     # independent measured source
    assert ref['well']['display']['geo_gradient']=='3.05'
    assert ref['geometry']['model']['shoe_md']==1000
    assert ref['geometry']['client_requested_volumes_bbl']=={'Main':50}
    assert ref['geometry']['full_annular_capacity_bbl']>50
    assert next(f for f in result['findings'] if f['field']=='geometry.reference')['result']=='INFORMATIONAL'
    assert 'cement_chart_model.py:resolve_cement_placement' in source['source_calls']
    assert 'well_profile.py:resolve_well_profile' in source['source_calls']


def test_b6_temperature_visibility_and_split_cells_preserve_hardware(case,monkeypatch):
    p,op,source=case;monkeypatch.setattr('c06_well.request',lambda *a,**k:source)
    original=p.read_bytes()
    for mode in ('hidden','split','header'):
        doc=Document(p);table=next(t for t in doc.tables if t.rows[0].cells[0].text=='Temperature')
        if mode=='hidden':table.rows[2].cells[2].paragraphs[0].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
        elif mode=='split':table.rows[2].cells[2].add_paragraph('180')
        else:table.rows[1].cells[2].text='BHST (degC)'
        changed=p.parent/('b6-temperature-'+mode+'.docx');doc.save(changed);result=compare_document(changed,op)
        assert all(f['result']=='NOT_VERIFIABLE' for f in result['findings'] if f['field'].startswith('well.'))
        assert_hardware_excluded(result)
    assert p.read_bytes()==original


def test_source_matrix_has_all_fifteen_jobs_without_golden_claim(case):
    _,_,source=case;matrix=source['reference']['job_support_matrix']
    assert len(matrix)==16
    assert {j for j,s in matrix.items() if s['chart_geometry']=='NOT_VERIFIABLE'}=={'CMT PLUG','CMT SQUEEZE','CMT PLUG WITH CT'}
    assert all(s['golden_parity']=='NOT_RUN' for s in matrix.values())
    assert all(s['hardware']=='EXCLUDED_BY_OWNER_SCOPE' for s in matrix.values())
    assert {s['chart_geometry'] for s in matrix.values()}=={'casing','liner','tieback','NOT_VERIFIABLE'}


def test_client_volume_is_not_geometry_and_two_slurries_remain_distinct(case):
    _,op,source=case;op=deepcopy(op)
    op['fluids']={'Lead':{'volume':40,'density':100,'pump_rate':2},'Tail':{'volume':60,'density':118,'pump_rate':2}}
    ref=request('well',op)['reference']['geometry']
    assert ref['status']=='INFORMATIONAL'
    assert ref['client_requested_volumes_bbl']=={'Lead':40,'Tail':60}
    assert ref['full_annular_capacity_bbl']==source['reference']['geometry']['full_annular_capacity_bbl']
    assert {r['entered_bbl'] for r in ref['placement']}=={40,60}


def test_apply_excess_changes_capacity_without_replacing_client_input(case):
    _,op,source=case;op=deepcopy(op)
    op['placement_config'].update(chart_excess_mode='apply',excess_csg_oh_pct=10,excess_csg_csg_pct=10)
    ref=request('well',op)['reference']['geometry']
    assert ref['full_annular_capacity_bbl']==pytest.approx(1.1*source['reference']['geometry']['full_annular_capacity_bbl'])
    assert ref['client_requested_volumes_bbl']=={'Main':50}


@pytest.mark.parametrize('kind',['liner','tieback'])
def test_source_exceptional_installed_paths(kind):
    op=operator();op.pop('well_geometry');op.pop('geothermal_config')
    if kind=='liner':
        op['job_type']='LNR 5"'
        op['hardware']=[hardware('Drill Pipes','500','5',4),hardware('Liner Lap','500','5',4),
            hardware('Liner Shoe','500-1000','5',4),hardware('Previous Casing','600','9.625',8.535),hardware('Open Hole Size','600-1000','8.5',8.5)]
        op['placement_config'].update(job_type=op['job_type'])
    else:
        op['job_type']='TIE BACK LNR 7"'
        op['hardware']=[hardware('Tie Back Liner Shoe','0-700','7',6),hardware('Previous Casing','800','9.625',8.535),
            hardware('Previous Liner Shoe','700-1200','7',6),hardware('Open Hole Size','800-1200','8.5',8.5)]
        op.pop('placement_config')
        choices=request('well',op)['reference']['source_hardware_choices']
        host=next(k for k,v in choices.items() if v['description']=='Previous Casing')
        op['placement_config']={'job_type':op['job_type'],'target_row':'__manual__','manual_depth_m':700,'chart_excess_mode':'ignore','host_row':host}
    ref=request('well',op)['reference']['geometry']
    assert ref['status']=='INFORMATIONAL' and ref['model']['kind']==kind


@pytest.mark.parametrize('job',['CMT PLUG','CMT SQUEEZE','CMT PLUG WITH CT'])
def test_unsupported_chart_jobs_do_not_borrow_casing_engine(job):
    op=operator();op['job_type']=job;op['placement_config']['job_type']=job
    if job.endswith('WITH CT'):op['hardware']=[hardware('CT',500,'0',0)]
    ref=request('well',op)['reference']
    assert ref['geometry']['status']=='NOT_VERIFIABLE'
    if job.endswith('WITH CT'):assert ref['ct_setting_depth_m']==500


@pytest.mark.parametrize('bad',['target','gap','diameter','mode','volume'])
def test_invalid_geometry_is_unverified_not_guessed(case,bad):
    _,op,_=case;op=deepcopy(op)
    if bad=='target':op['placement_config']['manual_depth_m']=None
    if bad=='gap':op['hardware'][2]['MD (m)']='600-1000'
    if bad=='diameter':op['hardware'][0]['ID (in)']=20
    if bad=='mode':op['placement_config']['chart_excess_mode']=None
    if bad=='volume':op['fluids']['Main']['volume']=0
    assert request('well',op)['reference']['geometry']['status']=='NOT_VERIFIABLE'


@pytest.mark.parametrize('mutation',['md','unit','duplicate','crossed','temperature','split','missing','hidden','malformed'])
def test_untrusted_word_boundaries(case,monkeypatch,mutation,tmp_path):
    p,op,source=case
    # Mapping controls reuse this fixture's actual source calculation; no new physics.
    monkeypatch.setattr('c06_well.request',lambda *a,**k: source)
    d=Document(p);hw=next(t for t in d.tables if t.cell(0,0).text=='Tubular and Casing Hardware')
    casing=next(r for r in hw.rows if r.cells[0].text=='Casing')
    if mutation=='md':casing.cells[1].text='999.0'
    if mutation=='unit':next(r for r in hw.rows if r.cells[1].text=='m' and r.cells[2].text=='in').cells[1].text='ft'
    if mutation=='duplicate':hw._tbl.addnext(deepcopy(hw._tbl))
    if mutation=='crossed':casing.cells[0].text='Previous Casing'
    if mutation=='temperature':
        t=next(t for t in d.tables if t.cell(0,0).text=='Temperature');t._tbl.addnext(deepcopy(t._tbl))
    if mutation=='split':casing.cells[1].add_paragraph('1000.0')
    if mutation=='missing':hw._tbl.getparent().remove(hw._tbl)
    if mutation=='hidden':casing.cells[1].paragraphs[0].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    if mutation=='malformed':casing.cells[1].text='not a measured depth'
    target=p.parent/(tmp_path.name+'.docx');d.save(target)
    result=compare_document(target,op)
    if mutation=='temperature':
        assert all(f['result']=='NOT_VERIFIABLE' for f in result['findings'] if f['field'].startswith('well.'))
    else:
        if mutation=='missing':
            assert result['excluded_records']==[]
            assert not any(r['table_anchor']=='Tubular and Casing Hardware' for r in result['records'])
            assert not any(f['field'].startswith('hardware.') for f in result['findings'])
        else:assert_hardware_excluded(result)
        baseline=compare_document(p,op)
        assert comparable_findings(result)==comparable_findings(baseline)
        if mutation in ('duplicate','missing'):
            shift=1 if mutation=='duplicate' else -1
            for current,original in zip(result['findings'],baseline['findings'],strict=True):
                if current['locator'] is not None:
                    assert current['locator']==dict(original['locator'],body_block=original['locator']['body_block']+shift,table=original['locator']['table']+shift)
        if mutation in ('missing','hidden','malformed'):
            inputs=target.with_suffix('.json');inputs.write_text(json.dumps(op))
            cli=json.loads(subprocess.check_output([sys.executable,'-B',str(ROOT/'c06_well.py'),str(inputs),str(target)],text=True))
            assert comparable_findings(cli)==comparable_findings(result)
            assert cli['records']==result['records'] and cli['excluded_records']==result['excluded_records']
    if mutation in ('unit','duplicate'):
        assert_hardware_excluded(result)


def test_directional_source_temperature_and_missing_reference_fail_closed(case):
    _,op,_=case;op=deepcopy(op)
    op['well_geometry']={'version':1,'type':'Directional','td_m':None,'survey':[
        {'MD':0,'Deviation':0,'Azimuth':0},{'MD':1000,'Deviation':30,'Azimuth':0}]}
    ref=request('well',op)['reference']['well']['full_precision']
    assert 0<ref['geo_tvd']<ref['geo_md']==1000
    op['well_geometry']['survey'][1]['MD']=0
    with pytest.raises(ValueError):request('well',op)
    op=operator();op.pop('geothermal_config')
    with pytest.raises(ValueError):request('well',op)


def test_cli_determinism_and_input_source_parent_preservation(case):
    p,op,_=case;digest=hashlib.sha256(p.read_bytes()).hexdigest()
    inputs=p.parent/'operator.json';inputs.write_text(json.dumps(op))
    outputs=[subprocess.check_output([sys.executable,'-B',str(ROOT/'c06_well.py'),str(inputs),str(p)],text=True) for _ in range(2)]
    assert outputs[0]==outputs[1] and json.loads(outputs[0])['status']=='PARTIAL_FINDINGS_ONLY'
    assert hashlib.sha256(p.read_bytes()).hexdigest()==digest
    from tools.provision import verify_candidate
    from tools.ci import source_proof
    verify_candidate(ROOT);assert source_proof()['verified_files']==176


@pytest.mark.parametrize('raw,state',[('', 'MISSING'),('0','ZERO'),('-','DASH'),('N/A','NA_PRINTED'),('bad','TEXT')])
def test_observed_hardware_states_are_distinct(case,monkeypatch,tmp_path,raw,state):
    p,op,source=case;monkeypatch.setattr('c06_well.request',lambda *a,**k:source)
    d=Document(p);hw=next(t for t in d.tables if t.cell(0,0).text=='Tubular and Casing Hardware')
    next(r for r in hw.rows if r.cells[0].text=='Casing').cells[3].text=raw
    target=p.parent/(tmp_path.name+'.docx');d.save(target)
    result=compare_document(target,op)
    assert_hardware_excluded(result)
    assert any(r['raw_text']==raw and r['value_state']==state for r in result['excluded_records'])


@pytest.mark.parametrize('raw',['bad',0])
def test_invalid_independent_numeric_reference_cannot_match_itself(case,raw):
    p,op,_=case;op=deepcopy(op);op['hardware'][0]['ID (in)']=raw
    target=p.parent/('invalid-reference-'+str(raw)+'.docx')
    source=request('render_well',op,docx=str(target))
    assert source['reference']['geometry']['status']=='NOT_VERIFIABLE'
    result=compare_document(target,op)
    assert_hardware_excluded(result)


def test_geometry_does_not_invent_an_active_cement_fluid(case):
    _,op,_=case;op=deepcopy(op)
    op['fluids']={'Spacer':{'volume':20,'density':110,'pump_rate':2}}
    ref=request('well',op)['reference']['geometry']
    assert ref['status']=='INFORMATIONAL' and ref['placement']==[]
    assert ref['client_requested_volumes_bbl']=={} and ref['client_volume_comparison']=='NOT_VERIFIABLE'


@pytest.mark.parametrize('depth,display',[(1000.05,'1000.0'),(1000.06,'1000.1')])
def test_original_scalar_md_display_boundary(case,depth,display):
    p,op,_=case;op=deepcopy(op);op['hardware'][0]['MD (m)']=depth
    target=p.parent/('md-'+str(depth)+'.docx');request('render_well',op,docx=str(target))
    result=compare_document(target,op);assert_hardware_excluded(result)
    assert result['reference']['reference']['hardware'][0]['MD (m)']==depth
    assert result['reference']['reference']['hardware_display'][0]['MD (m)']==display


def test_ct_zero_dimensions_remain_explicitly_unmeasured(case):
    p,_,_=case
    row=hardware('CT',500,'0',0)
    for k in ('Joint (m)','Weight (ppf)','Collapse (psi)','Burst (psi)'):row[k]=0
    op={'job_type':'CMT PLUG WITH CT','hardware':[row]}
    target=p.parent/'ct-zero.docx';request('render_well',op,docx=str(target))
    result=compare_document(target,op)
    assert_hardware_excluded(result)
    assert result['reference']['reference']['ct_setting_depth_m']==500
    assert any(r['value_state']=='ZERO' for r in result['excluded_records'])


def test_sync_j16_measured_tieback_and_conflicting_lap():
    op={'job_type':'TIE BACK LNR 4 1/2"','hardware':[
        hardware('Previous Casing','1200','7',6.276),
        hardware('Tie Back Liner Shoe','200-700','4.5',4),
        hardware('Tie Back Liner Lap','200','4.5',4),
        hardware('Previous Liner Shoe','700-1200','4.5',4),
        hardware('Drill Pipes','200','3.5',2.764)]}
    choices=request('well',op)['reference']['source_hardware_choices']
    host=next(k for k,v in choices.items() if v['description']=='Previous Casing')
    op['placement_config']={'job_type':op['job_type'],'target_row':'__manual__',
        'manual_depth_m':700,'chart_excess_mode':'ignore','host_row':host}
    before=deepcopy(op);reference=request('well',op)['reference']
    assert reference['geometry']['status']=='INFORMATIONAL'
    assert reference['geometry']['model']['kind']=='tieback'
    assert op==before
    bad=deepcopy(op);bad['hardware'][2]['MD (m)']='250'
    refused=request('well',bad)['reference']['geometry']
    assert refused['status']=='NOT_VERIFIABLE' and refused['source_input_error']


@pytest.mark.parametrize('label',['Tie Back Liner Lap','Previous Tie Back Liner Lap'])
@pytest.mark.parametrize('depth',[0,200])
def test_sync_measured_lap_point_depth_and_printed_identity(tmp_path,label,depth):
    op={'job_type':'TIE BACK LNR 4 1/2"','hardware':[hardware(label,str(depth),'4.5',4)]}
    original=deepcopy(op);target=tmp_path/'measured-lap.docx'
    request('render_well',op,docx=str(target))
    result=compare_document(target,op)
    assert_hardware_excluded(result)
    assert result['reference']['reference']['hardware'][0]['Description']==label
    assert result['reference']['reference']['hardware'][0]['MD (m)']==str(depth)
    assert op==original
    bad=deepcopy(op);bad['hardware'][0]['MD (m)']='-1'
    with pytest.raises(ValueError):request('well',bad)


@pytest.mark.parametrize('previous_top',[0,100])
def test_sync_previous_tieback_measured_body_and_host_refusals(previous_top):
    # Independent measured inputs aligned with target r18b_previous_state;
    # original installed_geometry owns the receiving-string interpretation.
    op={'job_type':'TIE BACK LNR 5"','hardware':[
        hardware('Previous Casing','500','9.625',8.535),
        hardware('Previous Liner Shoe','300-1000','7',6.094),
        hardware('Previous Liner Shoe','700-1200','5',4.276),
        hardware('Previous Tie Back Liner Lap',str(previous_top),'7',6.094),
        hardware('Previous Tie Back Liner Shoe','300','7',6.094),
        hardware('Tie Back Liner Lap','400','5',4.276),
        hardware('Drill Pipes','400','3.5',2.764),
        hardware('Tie Back Liner Shoe','700','5',4.276),
        hardware('Open Hole Size','1000-1200','6',6)]}
    choices=request('well',op)['reference']['source_hardware_choices']
    host=next(k for k,v in choices.items() if v['description']=='Previous Liner Shoe')
    op['placement_config']={'job_type':op['job_type'],'target_row':'__manual__',
        'manual_depth_m':700,'chart_excess_mode':'ignore','host_row':host}
    before=deepcopy(op);source=request('well',op);geometry=source['reference']['geometry']
    assert geometry['status']=='INFORMATIONAL'
    expected=([(0,previous_top,8.535)] if previous_top else [])+[(previous_top,300,6.094),(300,700,6.094)]
    assert [(r['top_md'],r['bottom_md'],r['id_in']) for r in geometry['model']['enclosing_string']]==expected
    assert 'installed_geometry.py:previous_tieback' in source['source_calls'] and op==before
    for fault in ('missing-lap','crossed-lap','foreign-host'):
        bad=deepcopy(op)
        if fault=='missing-lap':bad['hardware'].pop(3)
        elif fault=='crossed-lap':bad['hardware'][3]['MD (m)']='350'
        else:bad['placement_config']['host_row']='fabricated'
        refused=request('well',bad)['reference']['geometry']
        assert refused['status']=='NOT_VERIFIABLE' and refused['source_input_error']


def test_scalar_column_grid_must_be_proven():
    # An altered gridSpan shifts physical columns without changing printed text.
    # C01R preserves the span; consumers must not assume header indices prove units.
    from c05_fluids import compare_document
    from tests.test_c05 import operator
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='c06-grid-') as folder:
        p=Path(folder)/'synthetic.docx'
        request('render_fluids',operator(),docx=str(p))
        d=Document(p);table=next(t for t in d.tables if t.cell(0,0).text=='Fluids')
        span=OxmlElement('w:gridSpan');span.set(qn('w:val'),'2')
        table.rows[2]._tr.tc_lst[0].get_or_add_tcPr().append(span)
        p2=Path(folder)/'changed-grid.docx';d.save(p2)
        result=compare_document(p2,operator())
        assert all(f['result']=='NOT_VERIFIABLE' for f in result['findings']
                   if f.get('fluid')=='Spacer' and f['field'].startswith('fluid.'))
        assert all(f['result']=='MATCH' for f in result['findings'] if f['field'] in ('spacer.volume','spacer.density'))


def test_r2e_hardware_above_unit_grid_cannot_be_bound(case, monkeypatch):
    p,op,source=case;monkeypatch.setattr('c06_well.request',lambda *a,**k:source)
    document=Document(p);table=next(t for t in document.tables if t.cell(0,0).text=='Tubular and Casing Hardware')
    row=next(r for r in table.rows if r.cells[0].text=='Casing')
    header=next(r for r in table.rows if r.cells[0].text=='Description');header._tr.addprevious(row._tr)
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='r2e-grid-') as folder:
        target=Path(folder)/'moved.docx';document.save(target);result=compare_document(target,op)
        assert_hardware_excluded(result)
        assert comparable_findings(result)==comparable_findings(compare_document(p,op))


@pytest.mark.parametrize('mutation',['merged','masked-open-hole','wrong-temperature-header'])
def test_r2e_physical_masks_and_grid_remain_unverified(case,monkeypatch,mutation):
    p,op,source=case;monkeypatch.setattr('c06_well.request',lambda *a,**k:source)
    document=Document(p);table=next(t for t in document.tables if t.cell(0,0).text=='Tubular and Casing Hardware')
    if mutation=='merged':
        row=next(r for r in table.rows if r.cells[0].text=='Casing');row.cells[1].merge(row.cells[2])
    if mutation=='masked-open-hole':
        row=next(r for r in table.rows if r.cells[0].text=='Open Hole Size');row.cells[4].text='12.2'
    if mutation=='wrong-temperature-header':
        table=next(t for t in document.tables if t.cell(0,0).text=='Temperature')
        next(r for r in table.rows if r.cells[0].text=='MD (m)').cells[0].text='MD (ft)'
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='r2e-physical-') as folder:
        target=Path(folder)/'mutant.docx';document.save(target);r=compare_document(target,op)
        assert_hardware_excluded(r)
        if mutation=='wrong-temperature-header':
            selected=[f for f in r['findings'] if f['field'].startswith('well.')]
            assert len(selected)==4 and all(f['result']=='NOT_VERIFIABLE' for f in selected)
        else:assert comparable_findings(r)==comparable_findings(compare_document(p,op))


@pytest.mark.parametrize('field,value',[('host_row','fabricated'),('manual_depth_m',None),('chart_excess_mode','invented'),('tie_back_liner_lap_m',-1)])
def test_r2e_original_target_host_and_lap_rejections(case,field,value):
    _,original,_=case;op=deepcopy(original)
    if field in ('host_row','tie_back_liner_lap_m'):
        op['job_type']='TIE BACK LNR 7"';op['hardware']=[hardware('Tie Back Liner Shoe','0-700','7',6),hardware('Previous Casing','800','9.625',8.535),hardware('Previous Liner Shoe','700-1200','7',6),hardware('Open Hole Size','800-1200','8.5',8.5)]
        op.pop('placement_config');choices=request('well',{'job_type':op['job_type'],'hardware':op['hardware']})['reference']['source_hardware_choices']
        host=next(k for k,v in choices.items() if v['description']=='Previous Casing')
        op['placement_config']={'job_type':op['job_type'],'target_row':'__manual__','manual_depth_m':700,'chart_excess_mode':'ignore','host_row':host}
    op['placement_config'][field]=value
    assert request('well',op)['reference']['geometry']['status']=='NOT_VERIFIABLE'


def test_b3_hardware_tokens_are_purpose_scoped_unique_and_legacy_compatible():
    op={'job_type':'TIE BACK LNR 7"','hardware':[
        hardware('Tie Back Liner Shoe','0-700','7',6),hardware('Previous Casing','800','9.625',8.535),
        hardware('Open Hole Size','800-1200','8.5',8.5)]}
    ref=request('well',op)['reference'];scopes=ref['source_hardware_token_scopes']
    assert scopes['host']==ref['source_hardware_choices']
    assert {v['description'] for v in scopes['target'].values()}=={'Tie Back Liner Shoe'}
    assert {v['description'] for v in scopes['summary_context'].values()}=={'Previous Casing','Tie Back Liner Shoe','Open Hole Size'}
    assert not(set(scopes['host']) & set(scopes['target']))
    op['hardware'].append(dict(op['hardware'][1],**{'ID (in)':8.0}))
    duplicated=request('well',op)['reference']
    assert duplicated['source_hardware_choices']==ref['source_hardware_choices']
    assert not duplicated['source_hardware_token_scopes']['host']
    assert duplicated['source_hardware_ambiguous_tokens']['host']==list(scopes['host'])


def assert_hardware_excluded(result):
    assert not any(f['field'].startswith('hardware.') for f in result['findings'])
    raw=[r for r in result['records'] if r['table_anchor']=='Tubular and Casing Hardware']
    assert raw
    assert [r['source_order'] for r in result['excluded_records']]==[r['source_order'] for r in raw]
    assert [{k:v for k,v in r.items() if k not in ('scope_classification','scope_reason')} for r in result['excluded_records']]==raw
    assert all(r['scope_classification']=='EXCLUDED_BY_OWNER_SCOPE' for r in result['excluded_records'])
    assert not set(r['source_order'] for r in raw)&set(result['unverified_record_orders'])


@pytest.mark.parametrize('depth,display',[(1000.05,'1000.0'),(1000.06,'1000.1')])
def test_sync2_terminal_TVD_display_keeps_canonical_precision(tmp_path,depth,display):
    op=operator();op['well_geometry']['td_m']=depth
    p=tmp_path/'terminal-tvd.docx';source=request('render_well',op,docx=str(p))
    ref=source['reference']['well'];assert ref['full_precision']['geo_tvd']==depth
    assert ref['display']['geo_tvd']==display
    result=compare_document(p,op);f=next(f for f in result['findings'] if f['field']=='well.geo_tvd')
    assert f['result']=='MATCH' and f['source_rounded_expected']==display
    assert f['full_precision_expected']==depth


def comparable_findings(result):
    # A duplicate table moves later claims. Prove each new physical locator before
    # comparing its semantic judgment, rather than borrowing a baseline position.
    for f in result['findings']:
        if f['locator'] is not None:
            records=[r for r in result['records'] if r['locator']==f['locator']]
            assert len(records)==1 and records[0]['raw_text']==f['raw_reported_text']
    return [{k:v for k,v in f.items() if k not in ('source_document_sha256','locator')} for f in result['findings']]
