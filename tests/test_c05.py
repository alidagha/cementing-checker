"""C05 source-rendered structural controls, not App goldens or full-product UAT."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from docx import Document
import pytest

from c05_fluids import compare_document
from comparison_records import ROOT
from engineering_source import request


def operator(mode='Barite'):
    return {'job_type': 'CMT PLUG', 'fluids': {
        'Main': {'volume': 20, 'density': 118, 'pump_rate': '2-4'},
        'Spacer': {'volume': 20, 'density': 110, 'pump_rate': '2'}},
        'standalone_spacer': {'mode': mode, 'dead_vol': 5, 'tank_name': 'Mud Reserve Tanks',
            'limestone_available_lb': 1500, 'barite_available_lb': 10000}}


@pytest.mark.parametrize('config',[
    {'type':'Fresh Water Only'},
    {'type':'Brine (Water + NaCl)','nacl_multiplier':126},
    {'type':'Water + Chemical Wash','wash_multiplier':3},
    {'type':'Combined (Water + NaCl + Wash)','nacl_multiplier':126,'wash_multiplier':3},
    {'type':'Combined (Water + NaCl + Wash)','nacl_multiplier':0,'wash_multiplier':0}])
def test_b6_source_Pre_Flush_branches_and_physical_rows(config,monkeypatch,tmp_path):
    op=operator();op['fluids']['Pre Flush']={'volume':10,'density':70,'pump_rate':2};op['preflush_config']=config
    path=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b6-preflush-'))/'source.docx';source=request('render_fluids',op,docx=str(path))
    monkeypatch.setattr('c05_fluids.request',lambda *a,**k:source)
    result=compare_document(path,op);ref=source['reference']['preflush'];actual=[r['Name'] for r in ref['rows']]
    assert actual==['Fresh Water']+(['Salt'] if config.get('nacl_multiplier',0)>0 else [])+(['Chemical Wash'] if config.get('wash_multiplier',0)>0 else [])
    assert ref['rows'][0]['amount']=='10.0 bbl' and ref['volume']==10 and float(ref['weight'])==70
    assert all(f['result']=='MATCH' for f in result['findings']),[(f['field'],f['result']) for f in result['findings'] if f['result']!='MATCH']
    original=path.read_bytes()
    for mode in ('values','membership','hidden'):
        doc=Document(path);table=next(t for t in doc.tables if t.rows[0].cells[0].text=='Pre Flush Data')
        row=table.rows[3]
        if mode=='values':row.cells[3].text='999.0 gal';row.cells[4].text='99.0';row.cells[2].text='Wrong type'
        elif mode=='membership':
            table._tbl.append(deepcopy(row._tr));table.rows[-1].cells[1].text='Extra independent material'
        else:
            from docx.oxml import OxmlElement
            row.cells[1].paragraphs[0].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
        altered=path.with_name(path.stem+'-'+mode+'.docx');doc.save(altered);changed=compare_document(altered,op)
        assert any(f['field'].startswith('preflush.') and f['result']==('NOT_VERIFIABLE' if mode=='hidden' else 'DISCREPANCY') for f in changed['findings'])
        assert all(f['result']=='MATCH' for f in changed['findings'] if f['field'].startswith('fluid.'))
    assert path.read_bytes()==original


@pytest.fixture(scope='module')
def case():
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp', prefix='c05-') as folder:
        path = Path(folder)/'synthetic.docx'
        op = operator()
        source = request('render_fluids', op, docx=str(path))
        yield path, op, source


def mutate(case, tmp_path, change):
    path, op, source = case
    # Inputs must stay under provisioned runtime, independent of pytest defaults.
    target = path.parent / (tmp_path.name + '.docx')
    document = Document(path)
    change(document)
    document.save(target)
    return compare_document(target, op)


def select(result, field, **identity):
    return [f for f in result['findings'] if f['field'] == field and all(f.get(k) == v for k, v in identity.items())]


def test_source_parity_order_and_independent_time_oracle(case):
    path, op, source = case
    ref = source['reference']
    # Independent, hand-specified schedule: two 20-bbl fluids at 2 bbl/min.
    assert ref['order'] == ['Spacer', 'Main']
    assert ref['total_pump_time_min'] == 20
    assert ref['fluids']['Main']['duration_str'] == '00:10'
    assert ref['fluids']['Main']['cumul_time_str'] == '00:20'
    assert 'project_state.py:refresh_fluids' in source['source_calls']
    assert 'standalone_spacer.py:calculate_spacer' in source['source_calls']
    result = compare_document(path, op)
    assert result['status'] == 'PARTIAL_FINDINGS_ONLY'
    assert result['findings'] and all(f['result'] == 'MATCH' for f in result['findings'])
    assert result['unverified_record_orders']  # unsupported prose/Lab never disappears


def test_b6_fluid_identity_membership_order_and_visibility(case,monkeypatch):
    p,op,source=case;monkeypatch.setattr('c05_fluids.request',lambda *a,**k:source);raw=p.read_bytes()
    for mode in ('reorder','missing','extra','duplicate','hidden'):
        doc=Document(p);table=next(t for t in doc.tables if t.rows[0].cells[0].text=='Fluids')
        if mode=='reorder':table.rows[2]._tr.addprevious(table.rows[3]._tr)
        elif mode=='missing':row=table.rows[2]._tr;row.getparent().remove(row)
        elif mode=='extra':
            table._tbl.append(deepcopy(table.rows[2]._tr));table.rows[-1].cells[0].text='Diesel'
        elif mode=='duplicate':table._tbl.append(deepcopy(table.rows[2]._tr))
        else:
            from docx.oxml import OxmlElement
            table.rows[2].cells[3].paragraphs[0].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
        altered=p.parent/('b6-fluid-'+mode+'.docx');doc.save(altered);result=compare_document(altered,op)
        if mode=='reorder':assert select(result,'fluid.execution_order')[0]['result']=='DISCREPANCY'
        elif mode=='hidden':assert all(f['result']=='NOT_VERIFIABLE' for f in result['findings'] if f['field'].startswith('fluid.'))
        else:assert any(f['field']=='fluid.row_membership' and f['result']=='DISCREPANCY' for f in result['findings'])
        assert all(f['result']=='MATCH' for f in result['findings'] if f['field'].startswith('spacer.'))
    assert p.read_bytes()==raw


@pytest.mark.parametrize('mode,density', [('Limestone',90), ('Barite',110), ('Ferro Bar',140), ('Limestone + Barite',110)])
def test_all_configured_spacer_modes_and_display(case, mode, density):
    path, _, _ = case
    op = operator(mode); op['fluids']['Spacer']['density'] = density
    op['standalone_spacer'].update(o_spacer_dose=12.345,surfactant_dose=0,defoamer_dose=1.125)
    target = path.parent / (mode.replace(' ', '_')+'.docx')
    source = request('render_fluids', op, docx=str(target))
    findings = compare_document(target, op)['findings']
    assert all(f['result'] == 'MATCH' for f in findings)
    for f in findings:
        if f['field'] in ('spacer.base', 'spacer.gross'):
            assert f['locator'] and f['source_document_sha256'] and f['full_precision_expected'] is not None
    material=next(m for m in source['reference']['spacer']['recipe']['materials'] if m['name']=='Defoamer')
    assert material['unit']=='lb' and material['dose']==1.125
    if mode == 'Limestone + Barite':
        assert source['reference']['spacer']['recipe']['inventory']['Limestone']['remaining_lb'] >= 0


def test_no_mandatory_inactive_fluids_and_range_time(case):
    path, _, _ = case
    op = {'job_type':'CSG 20"', 'fluids': {'Main':{'volume':20,'density':118,'pump_rate':'2-4'}}}
    target = path.parent/'only-main.docx'
    request('render_fluids', op, docx=str(target))
    result = compare_document(target, op)
    assert all(f['result'] == 'MATCH' for f in result['findings'])
    assert set(result['reference']['reference']['fluids']) == {'Main'}


@pytest.mark.parametrize('name', ['Pre Flush', 'Spacer Ahead', 'Spacer Behind', 'Displacement Fluid', 'Diesel'])
def test_optional_source_fluids(case, name):
    path, _, _ = case
    op = {'job_type':'CSG 20"','mud_type':'OBM', 'fluids': {name:{'volume':20,'density':52 if name=='Diesel' else 70,'pump_rate':2,
        'material_name':'Salt Saturated Water' if name=='Pre Flush' else 'Operator Fluid'}}}
    target = path.parent/(name.replace(' ','_')+'.docx')
    request('render_fluids', op, docx=str(target))
    findings=compare_document(target,op)['findings']
    assert all(f['result']=='MATCH' for f in findings if f['field']!='preflush.reference')
    if name=='Pre Flush':assert all(f['result']=='NOT_VERIFIABLE' and f['reference_state']=='MISSING_INDEPENDENT_CONFIGURATION' for f in findings if f['field']=='preflush.reference')


@pytest.mark.parametrize('mutation', ['volume', 'time', 'gross', 'tank', 'duplicate', 'wrong-header', 'split-paragraph', 'cross-fluid'])
def test_negative_mutations_fail_closed(case, tmp_path, mutation):
    def change(d):
        fluid = next(t for t in d.tables if t.cell(0,0).text == 'Fluids')
        spacer = next(t for t in d.tables if t.cell(0,0).text == 'Spacer Additives Data')
        if mutation == 'volume': fluid.cell(2,3).text = '999'
        if mutation == 'time': fluid.cell(2,5).text = '99:59'
        if mutation == 'gross': spacer.cell(3,5).text = '999999 lb'
        if mutation == 'tank':
            next(p for p in d.paragraphs if 'Mix above Additives' in p.text).text = 'NOTE 5: Mix above Additives in 20.0 bbl Fresh Water at Wrong Tank.'
        if mutation == 'duplicate': spacer._tbl.addnext(deepcopy(spacer._tbl))
        if mutation == 'wrong-header': spacer.cell(2,5).text = 'lbs or gal'
        if mutation == 'split-paragraph': fluid.cell(2,3).add_paragraph('20')
        if mutation == 'cross-fluid': fluid.cell(2,0).text = 'Main'
    result = mutate(case, tmp_path, change)
    assert any(f['result'] != 'MATCH' for f in result['findings'])
    if mutation in ('duplicate','wrong-header'):
        assert all(f['result'] == 'NOT_VERIFIABLE' for f in result['findings'] if f['field'].startswith('spacer.') and
            (mutation=='duplicate' or f['field'] not in ('spacer.volume','spacer.density')))
        if mutation=='wrong-header':assert all(f['result']=='MATCH' for f in result['findings'] if f['field'] in ('spacer.volume','spacer.density'))


@pytest.mark.parametrize('raw,state', [('', 'MISSING'), ('0','ZERO'), ('-','DASH'), ('N/A','NA_PRINTED'), ('bad','MALFORMED_OR_UNIT_UNPROVEN')])
def test_missing_zero_na_and_malformed_remain_distinct(case, tmp_path, raw, state):
    def change(d):
        next(t for t in d.tables if t.cell(0,0).text=='Fluids').cell(2,3).text=raw
    result = mutate(case,tmp_path,change)
    f = select(result,'fluid.volume',fluid='Spacer')[0]
    assert f['reported_state'] == state
    assert f['result'] != 'MATCH'


@pytest.mark.parametrize('bad', ['density','pump_rate','volume','tank','inventory','diesel','ct','inactive'])
def test_original_source_validation_rejects_invalid_reference(bad):
    op = operator()
    if bad in ('density','pump_rate','volume'): op['fluids']['Spacer'][bad] = 0
    if bad == 'tank': op['standalone_spacer']['tank_name'] = 'Unknown'
    if bad == 'inventory': op['standalone_spacer'].update(mode='Limestone + Barite',barite_available_lb=1)
    if bad == 'diesel': op['fluids']['Diesel']={'volume':1,'density':52,'pump_rate':1};op['mud_type']='WBM'
    if bad == 'ct': op['job_type']='CMT PLUG WITH CT';op['fluids']['Lead']=op['fluids'].pop('Main')
    if bad == 'inactive': op['fluids'].pop('Spacer')
    with pytest.raises(ValueError): request('fluids',op)


def test_cli_determinism_original_bytes_and_source_drift(case):
    path, op, _ = case
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert compare_document(path,op) == compare_document(path,op)
    inputs = path.parent/'operator.json';inputs.write_text(json.dumps(op))
    process = subprocess.run([sys.executable,'-B',str(ROOT/'c05_fluids.py'),str(inputs),str(path)],capture_output=True,text=True,check=True)
    assert json.loads(process.stdout)['status'] == 'PARTIAL_FINDINGS_ONLY'
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    # No source mutation: a copied inventory mismatch is covered by existing lock controls.
    from c02_engine import verify_source
    verify_source()


def test_symlink_escape_and_no_network_calculations(case):
    path, op, _ = case
    with pytest.raises(ValueError,match='without symlinks'):
        request('render_fluids',op,docx=str(path.parent/'../escape.docx'))
    from tools.ci import source_proof
    assert source_proof()['verified_files'] == 176


def test_sync_strict_short_duration_never_creates_a_document(tmp_path):
    op={'job_type':'CMT PLUG','fluids':{'Main':{'volume':.01,'density':118,'pump_rate':2}}}
    before=deepcopy(op);destination=tmp_path/'refused.docx'
    with pytest.raises(ValueError,match='state-isolation violation'):
        request('render_fluids',op,docx=str(destination))
    assert op==before and not destination.exists()


def test_source_child_network_and_write_guards():
    script = """import engineering_source as s, socket, subprocess
s.install_audit()
# Trusted imports may query host metadata in a read-only system subprocess.
# A blanket Popen prohibition broke real hosted imports; required guards remain.
subprocess.run(['/usr/bin/uname', '-p'], check=True, capture_output=True)
for action in (lambda: socket.socket().connect(('127.0.0.1',9)),
               lambda: open(s.SNAPSHOT/'forbidden-write', 'w'),
               lambda: open(s.ROOT.parent/'forbidden-write', 'w')):
    try: action()
    except RuntimeError: pass
    else: raise AssertionError('Boundary bypass')
"""
    subprocess.run([sys.executable,'-B','-c',script],cwd=ROOT,check=True,capture_output=True,text=True)


def test_r2c_printed_dose_uses_source_display_and_physical_column(case):
    path, op, source = case
    result = compare_document(path, op)
    doses = select(result, 'spacer.dose')
    assert len(doses) == len(source['reference']['spacer']['recipe']['materials'])
    for f, material, display in zip(doses, source['reference']['spacer']['recipe']['materials'], source['reference']['spacer']['rows']):
        assert f['result'] == 'MATCH' and f['locator']['column'] == 4
        assert f['material'] == material['name'] and f['full_precision_expected'] == material['dose']
        assert f['raw_reported_text'] == display['lbs / bbl or gal / bbl']
        assert f['unit'] == material['unit'] + '/bbl'


@pytest.mark.parametrize('mutation', ['dose', 'powder-unit', 'liquid-unit', 'header', 'duplicate-row', 'split-dose', 'merged-dose', 'material-type', 'missing-note', 'duplicate-note', 'tank'])
def test_r2c_dose_and_note_ambiguities_keep_independent_boundaries(case, tmp_path, mutation):
    path, _, source = case
    name = source['reference']['spacer']['recipe']['materials'][0]['name']
    def change(d):
        t = next(t for t in d.tables if t.cell(0, 0).text == 'Spacer Additives Data')
        row = next(r for r in t.rows if r.cells[1].text == name)
        if mutation == 'dose': row.cells[4].text = '999999.0'
        elif mutation == 'powder-unit': row.cells[4].text += ' gal/bbl'
        elif mutation == 'liquid-unit': next(r for r in t.rows if r.cells[1].text == 'Surfactant').cells[4].text = '2.0'
        elif mutation == 'header': t.cell(2, 4).text = 'lb/gal'
        elif mutation == 'duplicate-row': row._tr.addnext(deepcopy(row._tr))
        elif mutation == 'split-dose': row.cells[4].add_paragraph('126.0')
        elif mutation == 'merged-dose': row.cells[4].merge(row.cells[5])
        elif mutation == 'material-type': row.cells[2].text = 'Cement'
        else:
            note = next(p for p in d.paragraphs if 'Mix above Additives' in p.text)
            if mutation == 'missing-note': note.text = ''
            elif mutation == 'duplicate-note': note._p.addnext(deepcopy(note._p))
            else: note.text = note.text.replace('Mud Reserve Tanks', 'Cement Unit Tanks')
    result = mutate(case, tmp_path, change)
    target = select(result, 'spacer.dose', material='Surfactant' if mutation == 'liquid-unit' else name)
    if mutation in ('header','split-dose','merged-dose'):
        assert not target and result['reference']['reference']['spacer_scope']=='WITHHELD_BEFORE_CHEMISTRY'
        assert not result['reference']['reference']['spacer']
        assert any(f['field']=='spacer.system_boundary' and f['result']=='NOT_VERIFIABLE' for f in result['findings'])
        assert any(f.get('fluid')=='Main' and f['field']=='fluid.volume' and f['result']=='MATCH' for f in result['findings'])
    else: assert len(target) == 1
    if mutation in ('header','split-dose','merged-dose'): assert not select(result,'spacer.dose')
    elif mutation == 'dose': assert target[0]['result'] == 'DISCREPANCY' and target[0]['delta'] is not None
    elif mutation in ('missing-note', 'duplicate-note'):
        assert target[0]['result'] == 'MATCH'  # dose row owns its association; NOTE owns water/tank only
        assert all(f['result'] == 'NOT_VERIFIABLE' for f in result['findings'] if f['field'] in ('spacer.tank', 'spacer.preparation_water'))
    elif mutation == 'tank':
        assert target[0]['result'] == 'MATCH' and select(result, 'spacer.tank')[0]['result'] == 'DISCREPANCY'
    else: assert target[0]['result'] == 'NOT_VERIFIABLE'
    assert result['records'] and result['unverified_record_orders']


def test_r2c_inactive_Spacer_has_no_dose_credit(case):
    path, _, _ = case
    result = compare_document(path, {'job_type':'CMT PLUG', 'fluids':{'Main':{'volume':20,'density':118,'pump_rate':'2-4'}}})
    assert not select(result, 'spacer.dose')
    assert any(f['result'] == 'DISCREPANCY' for f in select(result, 'fluid.active_selection', fluid='Spacer'))


def test_sync2_independent_preflush_DV_gross_water_and_old_annotation(tmp_path,monkeypatch):
    op={'job_type':'CMT PLUG','fluids':{'Pre Flush':{'volume':10,'density':70,'pump_rate':2}},
        'preflush_config':{'type':'Fresh Water Only','dead_vol':3}}
    p=tmp_path/'preflush-dv.docx';source=request('render_fluids',op,docx=str(p))
    monkeypatch.setattr('c05_fluids.request',lambda *a,**k:source)
    assert source['reference']['preflush']['water_bbl']==13
    assert source['reference']['preflush']['rows'][0]['Name']=='Fresh Water'
    assert all(f['result']=='MATCH' for f in compare_document(p,op)['findings'])
    doc=Document(p);table=next(t for t in doc.tables if t.cell(0,0).text=='Pre Flush Data')
    table.cell(3,1).text='Fresh Water (with Dead Volume)';changed=tmp_path/'old-label.docx';doc.save(changed)
    assert any(f['result']=='DISCREPANCY' for f in compare_document(changed,op)['findings'] if f['field'].startswith('preflush.'))


@pytest.mark.parametrize('bad',[None,True,'0',-1,0.0001])
def test_sync2_spacer_dose_native_source_rejection(bad):
    op=operator();op['standalone_spacer']['defoamer_dose']=bad
    with pytest.raises(ValueError):request('fluids',op)


def test_sync2_mud_system_marker_withholds_conventional_claims(case,monkeypatch,tmp_path):
    p,op,source=case
    doc=Document(p);table=doc.add_table(rows=1,cols=1);table.cell(0,0).text='Spacer Data'
    # Use an in-scope section so the parser retains the raw alternative-system marker.
    existing=next(t for t in doc.tables if t.cell(0,0).text=='Spacer Additives Data')
    existing._tbl.addnext(table._tbl)
    target=tmp_path/'mud-system.docx';doc.save(target)
    result=compare_document(target,op)
    affected=[f for f in result['findings'] if f['field'].startswith('spacer.')]
    assert affected and all(f['result']=='NOT_VERIFIABLE' and f.get('source_rounded_expected') is None for f in affected)
    assert all(f['result']=='MATCH' for f in result['findings'] if f['field'].startswith('fluid.') and f.get('fluid')!='Spacer' and f['field']!='fluid.execution_order')
    assert result['reference']['reference']['spacer'] is None
    assert 'standalone_spacer.py:calculate_spacer' not in result['reference']['source_calls']
    assert not any(f.get('slurry')=='Spacer' and f.get('source_rounded_expected') is not None for f in result['findings'])


def mud_system_operator():
    return {'job_type':'CSG 7"','mud_type':'WBM','fluids':{
        'Spacer':{'volume':10,'pump_rate':2},
        'Displacement Fluid':{'volume':20,'density':147,'pump_rate':2}},
        'spacer_system_config':{'system':'Mud System','dead_vol':2,'thinner_dose':35.0},
        'mud_system_review':{'conditions':{'bhct':100,'bhst':140},'confirmed':True,
            'measurements':{'rheology':{'bhct_down':{'selected':True,
                'readings':dict(zip(map(str,(300,200,100,60,30,6,3)),(168,116,64,41,24,8,6))),
                'gel_10_sec':8,'gel_10_min':10}}}}}


@pytest.mark.parametrize('job',['CSG 7\"','CMT PLUG WITH CT'])
def test_b8_exclusive_source_physical_and_wrong_system_boundary(tmp_path,job):
    op=mud_system_operator();op['job_type']=job;path=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b8-physical-'))/'source.docx'
    source=request('render_fluids',op,docx=str(path));ref=source['reference']
    assert ref['spacer'] is None and ref['mud_system_spacer']['recipe']=={
        'volume_bbl':10,'density_pcf':147,'required_mud_bbl':12,'required_thinner_lb':420}
    assert 'standalone_spacer.py:calculate_spacer' not in source['source_calls']
    assert {'project_state.py:confirm_operational_lab_review','project_state.py:require_measured_lab_review'}<=set(source['source_calls'])
    result=compare_document(path,op)
    fields=[f for f in result['findings'] if f['field'].startswith('mud_system_spacer.')]
    assert fields and all(f['result']=='MATCH' and f['read_only'] and not f['correction_eligible'] for f in fields),fields
    conventional=operator();conventional['job_type']=op['job_type']
    blocked=compare_document(path,conventional)
    assert blocked['reference']['reference']['spacer'] is None
    assert 'standalone_spacer.py:calculate_spacer' not in blocked['reference']['source_calls']
    assert not any(f['field'].startswith('spacer.') and f.get('source_rounded_expected') is not None for f in blocked['findings'])
    assert any(f['field']=='fluid.volume' and f['fluid']=='Main' for f in blocked['findings'])
    for mode in ('duplicate','wrong-units','missing','hidden'):
        doc=Document(path);table=next(t for t in doc.tables if t.cell(0,0).text=='Spacer Data')
        if mode=='duplicate':table._tbl.addnext(deepcopy(table._tbl))
        elif mode=='wrong-units':table.cell(2,3).text='kg'
        elif mode=='missing':table._tbl.getparent().remove(table._tbl)
        else:
            from docx.oxml import OxmlElement
            table.cell(3,1).paragraphs[0].runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
        altered=path.with_name(path.stem+'-'+mode+'.docx');doc.save(altered)
        withheld=compare_document(altered,op)
        assert withheld['reference']['reference']['spacer_scope']=='WITHHELD_BEFORE_CHEMISTRY'
        assert not withheld['reference']['reference'].get('mud_system_spacer')
        assert any(f['field']=='fluid.volume' and f['fluid']=='Displacement Fluid' and f['result']=='MATCH' for f in withheld['findings'])


@pytest.mark.parametrize('change', ['null-dose','null-dv','negative','precision','second-density','both-systems','no-Spacer','unconfirmed','missing-BHCT','missing-RPM','no-BHCT-down','foreign-receipt','string-volume','conflicting-weight','missing-weight'])
def test_b8_independent_source_rejects_incomplete_conflicting_or_unreviewed(change):
    op=mud_system_operator()
    if change=='null-dose':op['spacer_system_config']['thinner_dose']=None
    elif change=='null-dv':op['spacer_system_config']['dead_vol']=None
    elif change=='negative':op['spacer_system_config']['thinner_dose']=-1
    elif change=='precision':op['spacer_system_config']['thinner_dose']=12.3456
    elif change=='second-density':op['fluids']['Spacer']['density']=147
    elif change=='both-systems':op['standalone_spacer']=operator()['standalone_spacer']
    elif change=='no-Spacer':op['fluids'].pop('Spacer')
    elif change=='unconfirmed':op['mud_system_review']['confirmed']=False
    elif change=='missing-BHCT':op['mud_system_review']['conditions'].pop('bhct')
    elif change=='missing-RPM':op['mud_system_review']['measurements']['rheology']['bhct_down']['readings'].pop('3')
    elif change=='no-BHCT-down':op['mud_system_review']['measurements']['rheology']['bhct_down']['selected']=False
    elif change=='string-volume':op['fluids']['Spacer']['volume']='10'
    elif change=='conflicting-weight':op['mud_density']=150
    elif change=='missing-weight':op['fluids'].pop('Displacement Fluid')
    else:op['mud_system_review']['receipt']='f'*64
    with pytest.raises(ValueError):request('fluids',op)


def test_b8_source_precision_zero_range_and_current_review_digest():
    op=mud_system_operator();initial=request('fluids',op)['reference']['mud_system_spacer']
    for field,value in [('thinner_dose',12.345),('dead_vol',0)]:
        changed=deepcopy(op);changed['spacer_system_config'][field]=value
        ref=request('fluids',changed)['reference']['mud_system_spacer']
        assert ref['review_digest']!=initial['review_digest']
        if field=='thinner_dose':
            assert abs(ref['recipe']['required_thinner_lb']-148.14)<1e-12
            assert ref['rows'][1]['amount']=='148.1 lb' and ref['rows'][1]['ratio']=='12.3'
    zero=deepcopy(op);zero['spacer_system_config'].update(dead_vol=0,thinner_dose=0)
    ref=request('fluids',zero)['reference']['mud_system_spacer'];assert ref['recipe']['required_thinner_lb']==0 and ref['recipe']['volume_bbl']==10
    ranged=deepcopy(op);ranged['fluids']['Displacement Fluid']['density']='147-150'
    ref=request('fluids',ranged)['reference']['mud_system_spacer'];assert ref['recipe']['density_pcf']==148.5 and ref['recipe']['volume_bbl']==10
    ranged['mud_density']=148.5
    assert request('fluids',ranged)['reference']['mud_system_spacer']['recipe']['density_pcf']==148.5



def test_b8_original_terminal_title_has_local_binding_without_parser_promotion():
    op=mud_system_operator();op['fluids']['Spacer']['volume']=10.125
    path=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b8-title-'))/'source.docx'
    request('render_fluids',op,docx=str(path));doc=Document(path)
    title=next(p for p in doc.paragraphs if p.text=='VI. Pre-flush Program');title.text='VI. Spacer Program';doc.save(path)
    from checker_parser import parse_docx
    parsed=parse_docx(path);record=next(r for r in parsed['records'] if r['raw_text']=='Spacer Data')
    assert (record['section'],record['heading'],record['table_anchor'])==('preflush','VI. Spacer Program','Spacer Data')
    table=next(t for t in doc.tables if t.cell(0,0).text=='Spacer Data')
    assert doc.element.body[record['locator']['body_block']]==table._tbl
    before=hashlib.sha256(path.read_bytes()).hexdigest()
    result=compare_document(path,op)
    assert result['reference']['reference']['mud_system_spacer']['recipe']['volume_bbl']==10.125
    found=[f for f in result['findings'] if f['field']=='mud_system_spacer.volume'];assert len(found)==1 and found[0]['result']=='MATCH'
    assert found[0]['source_rounded_expected']=='10.1' and found[0]['full_precision_expected']==10.125
    for mode in ('duplicate-title','wrong-title','hidden-title','unknown-boundary','missing-lab-end','unknown-before-lab'):
        altered=Document(path);title=next(p for p in altered.paragraphs if p.text=='VI. Spacer Program')
        if mode=='duplicate-title':title._p.addnext(deepcopy(title._p))
        elif mode=='wrong-title':title.text='VI. Unproved Spacer Program'
        elif mode=='hidden-title':
            from docx.oxml import OxmlElement
            title.runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
        elif mode=='unknown-boundary':
            extra=altered.add_paragraph('VI. Unproved Boundary');title._p.addnext(extra._p)
        elif mode=='unknown-before-lab':
            lab=next(p for p in altered.paragraphs if p.text=='VII. Laboratory Report')
            extra=altered.add_paragraph('VI. Unproved Boundary');lab._p.addprevious(extra._p)
        else:next(p for p in altered.paragraphs if p.text=='VII. Laboratory Report').text='Unproved end'
        destination=path.with_name(mode+'.docx');altered.save(destination);blocked=compare_document(destination,op)
        assert blocked['reference']['reference'].get('spacer_scope')=='WITHHELD_BEFORE_CHEMISTRY'
        assert not blocked['reference']['reference'].get('mud_system_spacer')
    assert hashlib.sha256(path.read_bytes()).hexdigest()==before



def test_b8_conventional_source_owned_section_title_keeps_original_route():
    op=operator();path=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='b8-conventional-title-'))/'source.docx'
    request('render_fluids',op,docx=str(path))
    script="""from pathlib import Path
import sys
from docx import Document
from well_report import _section_vi_presentation
path=Path(sys.stdin.read());doc=Document(path)
_section_vi_presentation(doc,{'has_preflush':False,'has_spacer':True,'has_scavenger':False})
doc.save(path)
"""
    subprocess.run([sys.executable,'-B','-c',script],input=str(path),text=True,cwd=ROOT/'snapshot',check=True)
    assert any(p.text=='VI. Spacer Program' for p in Document(path).paragraphs)
    result=compare_document(path,op)
    assert result['reference']['reference']['spacer'] and 'standalone_spacer.py:calculate_spacer' in result['reference']['source_calls']
    assert any(f['field']=='spacer.dose' and f['result']=='MATCH' for f in result['findings'])
    doc=Document(path)
    lab=next(p for p in doc.paragraphs if p.text=='VII. Laboratory Report')
    extra=doc.add_paragraph('VI. Unproved Boundary');lab._p.addprevious(extra._p)
    altered=path.with_name('unproved-boundary.docx');doc.save(altered)
    blocked=compare_document(altered,op)
    assert blocked['reference']['reference']['spacer'] is None
    assert 'standalone_spacer.py:calculate_spacer' not in blocked['reference']['source_calls']



def test_b8_CT_witnessed_exclusive_field_reference():
    op=mud_system_operator();op['job_type']='CMT PLUG WITH CT';ref=request('fluids',op)
    assert ref['reference']['spacer'] is None and ref['reference']['mud_system_spacer']['recipe']['required_thinner_lb']==420
    assert 'standalone_spacer.py:calculate_spacer' not in ref['source_calls']
    op['mud_system_review']['confirmed']=False
    with pytest.raises(ValueError):request('fluids',op)


def test_operational_fluid_titles_preserve_source_membership_order_and_values():
    from docx.oxml.ns import qn

    op=operator()
    op['fluids']['Pre Flush']={'volume':10,'density':70,'pump_rate':2}
    op['preflush_config']={'type':'Fresh Water Only'}
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='operational-c05-') as folder:
        source=Path(folder)/'source.docx'
        request('render_fluids',op,docx=str(source))
        before=source.read_bytes()
        original=compare_document(source,op)
        assert all(f['result']=='MATCH' for f in original['findings'])
        for mode in ('alias', 'wrong-volume', 'duplicate'):
            doc=Document(source)
            words={'Main':'Main Slurry','Pre Flush':'Preflush','Pre Flush Data':'Preflush Data'}
            for node in doc.element.body.iter(qn('w:t')):
                if node.text in words:
                    node.text=words[node.text]
            table=next(t for t in doc.tables if t.rows[0].cells[0].text=='Fluids')
            main=next(r for r in table.rows if r.cells[0].text=='Main Slurry')
            if mode=='wrong-volume':
                main.cells[3].text='999'
            if mode=='duplicate':
                duplicate=deepcopy(main._tr)
                main._tr.addnext(duplicate)
                next(duplicate.iter(qn('w:t'))).text='Main'
            path=Path(folder)/(mode+'.docx')
            doc.save(path)
            findings=compare_document(path,op)['findings']
            volume=next(f for f in findings if f['field']=='fluid.volume' and f['fluid']=='Main')
            order=next(f for f in findings if f['field']=='fluid.execution_order')
            if mode=='alias':
                key=lambda f:(f['field'],f.get('fluid'),f.get('material'),f['result'])
                assert [key(f) for f in findings]==[key(f) for f in original['findings']]
                assert 'Main Slurry' in order['raw_reported_text']
            elif mode=='wrong-volume':
                assert volume['result']=='DISCREPANCY' and order['result']=='MATCH'
            else:
                assert volume['result']=='NOT_VERIFIABLE' and order['result']=='NOT_VERIFIABLE'
                assert any(f['field']=='fluid.row_membership' and f.get('material')=='Main' and
                           f['reported_count']==2 for f in findings)
        assert source.read_bytes()==before


def test_operational_lowercase_preflush_and_unproved_fluid_roles(monkeypatch):
    from docx.oxml.ns import qn
    from comparison_records import spacer_claim_route
    from checker_parser import parse_docx

    op=operator()
    op['fluids']['Pre Flush']={'volume':10,'density':70,'pump_rate':2}
    op['preflush_config']={'type':'Fresh Water Only'}
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp',prefix='operational-fluid-residual-') as name:
        folder=Path(name);source=folder/'source.docx'
        projected=request('render_fluids',op,docx=str(source))
        before=source.read_bytes()
        monkeypatch.setattr('c05_fluids.request',lambda action,inputs:projected)
        for mode in ('alias','wrong-unit','duplicate','generic','old-spacer'):
            document=Document(source)
            preflush=next(t for t in document.tables if t.rows[0].cells[0].text=='Pre Flush Data')
            preflush.rows[0].cells[0].text='preflush Data'
            if mode=='wrong-unit':
                preflush.rows[2].cells[3].text='lbs or gal or bbl'
            elif mode=='duplicate':
                twin=deepcopy(preflush._tbl)
                preflush._tbl.addnext(twin)
                next(twin.iter(qn('w:t'))).text='Pre Flush Data'
            elif mode=='generic':
                table=next(t for t in document.tables if t.rows[0].cells[0].text=='Fluids')
                for row in table.rows:
                    if row.cells[0].text in ('Main','Pre Flush'):
                        row.cells[0].text={'Main':'Cement Slurry','Pre Flush':'Mud'}[row.cells[0].text]
            elif mode=='old-spacer':
                table=next(t for t in document.tables if t.rows[0].cells[0].text=='Spacer Additives Data')
                table.rows[0].cells[0].text='Spacer Data'
            path=folder/(mode+'.docx');document.save(path)
            if mode=='old-spacer':
                reason=spacer_claim_route(parse_docx(path),op,Document(path))
                assert reason=='Spacer Word layout or system unproved; dependent claims withheld'
                continue
            result=compare_document(path,op)
            found=[f for f in result['findings'] if f['field'].startswith('preflush.')]
            assert found
            if mode in ('wrong-unit','duplicate'):
                assert all(f['result']=='NOT_VERIFIABLE' for f in found)
            else:
                assert all(f['result']=='MATCH' for f in found)
            if mode=='generic':
                roles=[f for f in result['findings'] if f['field']=='fluid.row_membership']
                assert len(roles)==2 and all(f['result']=='NOT_VERIFIABLE' for f in roles)
                assert {f['raw_reported_text'] for f in roles}=={'Cement Slurry','Mud'}
                assert not select(result,'fluid.active_selection')
                assert select(result,'fluid.execution_order')[0]['result']=='NOT_VERIFIABLE'
                assert select(result,'fluid.volume',fluid='Spacer')[0]['result']=='MATCH'
                assert select(result,'fluid.duration_str',fluid='Spacer')[0]['result']=='MATCH'
                assert select(result,'fluid.cumul_time_str',fluid='Spacer')[0]['result']=='NOT_VERIFIABLE'
        assert source.read_bytes()==before
