"""Private synthetic correction controls, never authentic App/Golden UAT."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import zipfile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import pytest

import c10_corrections as c10
from test_c02 import fixture, operator


@pytest.fixture
def case():
    with tempfile.TemporaryDirectory(dir=c10.ROOT/'tmp',prefix='c10-') as folder:
        root=Path(folder); path=fixture(root/'original.docx',{'yield':'9.900','sacks':'999.9'})
        document=Document(path)
        document.sections[0].header.paragraphs[0].text='Synthetic retained header'
        document.sections[0].footer.paragraphs[0].text='Synthetic retained footer'
        document.tables[0].cell(1,1).paragraphs[0].runs[0].bold=True
        document.save(path)
        yield path, root/'copy.docx', operator()


def selection(preview,field='yield'):
    return {'schema':c10.SCHEMA,'bindings':preview['bindings'],
        'selected':[p for p in preview['proposals'] if p['field']==field]}


def findings(comparison):
    return {f['field']:f for f in comparison['findings'] if f['field'] in ('yield','sacks')}


def test_selected_copy_independent_red_green_and_unselected_discrepancy(case):
    path,out,op=case; original=path.read_bytes(); preview=c10.propose(path,op)
    old=findings(preview['comparison_before'])
    assert old['yield']['result']==old['sacks']['result']=='DISCREPANCY'
    # Independent accepted source invariant, not expected=actual from the candidate.
    assert old['yield']['source_rounded_expected']=='1.818'
    assert old['sacks']['source_rounded_expected']=='154.4'
    result=c10.apply(path,op,selection(preview),out)
    assert result['status']=='PARTIAL_FINDINGS_ONLY' and result['transaction_status']=='COPY_CREATED'
    now=findings(result['comparison_after'])
    assert now['yield']['raw_reported_text']=='1.818 cuft/sk' and now['yield']['result']=='MATCH'
    assert now['sacks']['raw_reported_text']=='999.9 sks' and now['sacks']['result']=='DISCREPANCY'
    assert result['dependency_group_complete'] is False
    assert path.read_bytes()==original and result['original_document_sha256']==hashlib.sha256(original).hexdigest()
    assert result['new_document_sha256']==hashlib.sha256(out.read_bytes()).hexdigest()
    with zipfile.ZipFile(path) as before,zipfile.ZipFile(out) as after:
        assert before.namelist()==after.namelist() and before.comment==after.comment
        changed=[n for n in before.namelist() if before.read(n)!=after.read(n)]
        assert changed==['word/document.xml']
        assert before.read('word/document.xml').replace(b'9.900 cuft/sk',b'1.818 cuft/sk',1)==after.read('word/document.xml')
        for a,b in zip(before.infolist(),after.infolist()):
            assert (a.filename,a.date_time,a.extra,a.comment,a.external_attr,a.flag_bits)==(b.filename,b.date_time,b.extra,b.comment,b.external_attr,b.flag_bits)
    assert not list(out.parent.glob('.c10-*'))


def test_multiple_explicit_cells_and_repeat_determinism(case):
    path,out,op=case; p=c10.propose(path,op)
    assert c10.propose(path,op)==p
    s={'schema':c10.SCHEMA,'bindings':p['bindings'],'selected':p['proposals']}
    a=c10.apply(path,op,s,out); b=c10.apply(path,op,s,out.with_name('second.docx'))
    assert a['transaction_status']==b['transaction_status']=='COPY_CREATED'
    assert out.read_bytes()==out.with_name('second.docx').read_bytes()
    assert all(f['result']=='MATCH' for f in findings(a['comparison_after']).values())
    assert a['status']=='PARTIAL_FINDINGS_ONLY'


@pytest.mark.parametrize('mutation',['document','operator','source','template','finding','locator','slurry','replacement','empty','duplicate'])
def test_stale_forged_or_implicit_selection_never_writes(case,mutation):
    path,out,op=case; p=c10.propose(path,op); s=selection(p)
    if mutation=='document':
        d=Document(path); d.add_paragraph('Untrusted subsequent change');d.save(path)
    elif mutation=='operator':op['slurries']['Main']['client_volume_bbl']=60
    elif mutation=='source':s['bindings']['source_sha']='0'*40
    elif mutation=='template':s['bindings']['template_sha256']='0'*64
    elif mutation=='finding':s['selected'][0]['finding_id']='0'*64
    elif mutation=='locator':s['selected'][0]['locator']['row']=2
    elif mutation=='slurry':s['selected'][0]['slurry']='Tail'
    elif mutation=='replacement':s['selected'][0]['replacement']='1.818 bbl'
    elif mutation=='empty':s['selected']=[]
    elif mutation=='duplicate':s['selected']*=2
    original=path.read_bytes(); result=c10.apply(path,op,s,out)
    assert result['status']=='INPUT_REJECTED' and result['transaction_status']=='NO_COPY_CREATED'
    assert not out.exists() and not list(out.parent.glob('.c10-*')) and path.read_bytes()==original


@pytest.mark.parametrize('mutation',['split','multi-paragraph','field','hidden','numbering','inherited-numbering',
    'hyperlink','control','merged','duplicate','excluded','unknown-style'])
def test_unsafe_physical_targets_require_manual_correction(case,mutation):
    path,out,op=case; d=Document(path); cell=d.tables[0].cell(1,1); p=cell.paragraphs[0]
    if mutation=='split':
        p.runs[0].text='9.';p.add_run('900 cuft/sk').bold=True
    elif mutation=='multi-paragraph':cell.add_paragraph('Unproved extra claim')
    elif mutation=='field':p._p.append(OxmlElement('w:fldSimple'))
    elif mutation=='hidden':p.runs[0]._r.get_or_add_rPr().append(OxmlElement('w:vanish'))
    elif mutation=='numbering':p._p.get_or_add_pPr().append(OxmlElement('w:numPr'))
    elif mutation=='inherited-numbering':
        from docx.enum.style import WD_STYLE_TYPE
        style=d.styles.add_style('C10Numbered',WD_STYLE_TYPE.PARAGRAPH)
        style.element.get_or_add_pPr().append(OxmlElement('w:numPr'));p.style=style
    elif mutation=='hyperlink':
        link=OxmlElement('w:hyperlink');p._p.append(link)
    elif mutation=='control':p._p.append(OxmlElement('w:sdt'))
    elif mutation=='merged':cell._tc.get_or_add_tcPr().append(OxmlElement('w:vMerge'))
    elif mutation=='duplicate':
        row=deepcopy(d.tables[0].rows[1]._tr);d.tables[0]._tbl.append(row)
    elif mutation=='excluded':d.paragraphs[2].text='Document Control'
    elif mutation=='unknown-style':
        style=OxmlElement('w:rStyle');style.set(qn('w:val'),'UnresolvedC10Style');p.runs[0]._r.get_or_add_rPr().append(style)
    d.save(path); original=path.read_bytes(); preview=c10.propose(path,op)
    if preview['status']=='PARTIAL_FINDINGS_ONLY':
        offers=[x for x in preview['proposals'] if x['field']=='yield']
        assert not any(x['action']=='SELECTABLE' for x in offers)
        result=c10.apply(path,op,selection(preview),out)
        assert result['status']=='INPUT_REJECTED'
    else:assert preview['status']=='INPUT_REJECTED'
    assert path.read_bytes()==original and not out.exists()


@pytest.mark.parametrize('destination',['original','existing','symlink','escape','symlink-parent'])
def test_output_path_safety_and_no_partial_files(case,destination):
    path,out,op=case;p=c10.propose(path,op)
    if destination=='original':out=path
    elif destination=='existing':out.write_bytes(b'keep existing')
    elif destination=='symlink':out.symlink_to(path)
    elif destination=='escape':out=c10.ROOT/'outside-output.docx'
    elif destination=='symlink-parent':
        alias=path.parent/'alias';alias.symlink_to(path.parent,target_is_directory=True);out=alias/'copy.docx'
    initial=out.read_bytes() if out.exists() else None
    result=c10.apply(path,op,selection(p),out)
    assert result['status']=='INPUT_REJECTED'
    assert (out.read_bytes() if out.exists() else None)==initial and not list(path.parent.glob('.c10-*'))


def test_damaged_docx_and_original_symlink_reject(case):
    path,out,op=case; alias=path.parent/'alias.docx';alias.symlink_to(path)
    assert c10.propose(alias,op)['status']=='INPUT_REJECTED'
    path.write_bytes(b'not a Word package')
    assert c10.propose(path,op)['status']=='INPUT_REJECTED'
    assert not out.exists()


def test_recheck_failure_cleans_staged_copy(case,monkeypatch):
    path,out,op=case
    preview=c10.propose(path,op)
    def unavailable(*args):raise c10.Refusal('RECHECK_UNAVAILABLE_NOT_VERIFIABLE')
    monkeypatch.setattr(c10,'recheck',unavailable)
    with pytest.raises(c10.Refusal,match='RECHECK_UNAVAILABLE'):
        c10.execute(path,op,selection(preview),out)
    assert not out.exists() and not list(path.parent.glob('.c10-*'))


def test_unpreservable_zip_compression_metadata_refuses_copy(case):
    path,out,op=case
    from copy import copy
    with zipfile.ZipFile(path) as z:
        members=[(copy(i),z.read(i)) for i in z.infolist()]
    with zipfile.ZipFile(path,'w') as z:
        for info,raw in members:z.writestr(info,raw,compresslevel=0)
    original=path.read_bytes();p=c10.propose(path,op)
    result=c10.apply(path,op,selection(p),out)
    assert result['status']=='INPUT_REJECTED' and not out.exists()
    assert result['reason']=='UNSELECTED_ZIP_METADATA_CANNOT_BE_PRESERVED'
    assert path.read_bytes()==original and not list(path.parent.glob('.c10-*'))


def test_cli_exact_selection_json_binding_and_source_rendered_template(case):
    path,out,op=case
    from c03.c03_source import request,HERE
    with tempfile.TemporaryDirectory(dir=HERE/'tmp',prefix='c10-source-') as folder:
        rendered=Path(folder)/'synthetic.docx'
        source=request({'action':'render_fixture','operator':op,'docx':str(rendered),
            'fixture':{'Main':{'dead':0,'tank':'Mud Reserve Tanks'}}})
        assert source['source_sha']==c10.SOURCE_SHA
        d=Document(rendered)
        for table in d.tables:
            if table.rows and table.cell(0,0).text=='Main Cement Slurry Data':
                for row in table.rows:
                    for i,cell in enumerate(row.cells[:-1]):
                        if cell.text=='Yield':row.cells[i+1].text='9.900 cuft/sk'
        d.save(path)
    original=path.read_bytes();opfile=path.parent/'operator.json';opfile.write_text(json.dumps(op))
    cmd=[sys.executable,'-B',str(c10.ROOT/'c10_corrections.py'),str(opfile),str(path)]
    p=subprocess.run(cmd,capture_output=True,text=True);assert p.returncode==0,p.stderr
    preview=json.loads(p.stdout);s=selection(preview)
    assert len(s['selected'])==1 and s['selected'][0]['action']=='SELECTABLE'
    sf=path.parent/'selection.json';sf.write_text(json.dumps(s))
    run=subprocess.run(cmd+['--selection',str(sf),'--output',str(out)],capture_output=True,text=True)
    assert run.returncode==0,run.stdout+run.stderr
    result=json.loads(run.stdout);assert result['transaction_status']=='COPY_CREATED'
    assert result['comparison_after']['parser_schema']=='c01.1' and path.read_bytes()==original


def test_runtime_write_network_and_source_boundaries(case):
    path,out,op=case
    script='''
import socket
from engineering_source import install_audit
from comparison_records import ROOT
install_audit()
denied=0
for f in (lambda:socket.getaddrinfo('example.com',443),lambda:(ROOT/'forbidden.txt').write_text('no')):
    try:f()
    except RuntimeError:denied+=1
assert denied==2
'''
    p=subprocess.run([sys.executable,'-B','-c',script],cwd=c10.ROOT,capture_output=True,text=True)
    assert p.returncode==0,p.stderr
    assert not (c10.ROOT/'forbidden.txt').exists()
    preview=c10.propose(path,op)
    assert preview['bindings']['template_sha256']==c10.TEMPLATE_SHA
    assert preview['bindings']['source_sha']==c10.SOURCE_SHA
    assert len(preview['comparison_before']['reference']['source_module_sha256'])>5


def test_two_slurries_select_lead_keeps_tail_and_notes(case):
    path,out,op=case
    from c03.c03_source import request,HERE
    recipe=op['slurries'].pop('Main');op['active_fluids']=['Lead','Tail']
    op['slurries']={'Lead':deepcopy(recipe),'Tail':deepcopy(recipe)}
    op['slurries']['Tail']['density_pcf']=118
    with tempfile.TemporaryDirectory(dir=HERE/'tmp',prefix='c10-two-') as folder:
        rendered=Path(folder)/'synthetic.docx'
        request({'action':'render_fixture','operator':op,'docx':str(rendered),
            'fixture':{'Lead':{'dead':0,'tank':'Mud Reserve Tanks'},'Tail':{'dead':0,'tank':'Cement Unit Tanks'}}})
        d=Document(rendered)
        for table in d.tables:
            if table.rows and table.cell(0,0).text in ('Lead Cement Slurry Data','Tail Cement Slurry Data'):
                for row in table.rows:
                    for i,cell in enumerate(row.cells[:-1]):
                        if cell.text=='Yield':row.cells[i+1].text='9.900 cuft/sk'
        d.save(path)
    before=path.read_bytes();p=c10.propose(path,op)
    offers=[f for f in p['proposals'] if f['field']=='yield']
    assert len(offers)==2 and {f['replacement'] for f in offers}=={'1.818 cuft/sk','1.360 cuft/sk'}
    s={'schema':c10.SCHEMA,'bindings':p['bindings'],'selected':[f for f in offers if f['slurry']=='Lead']}
    r=c10.apply(path,op,s,out);assert r['transaction_status']=='COPY_CREATED'
    found={f['slurry']:f for f in r['comparison_after']['findings'] if f['field']=='yield'}
    assert found['Lead']['result']=='MATCH' and found['Tail']['result']=='DISCREPANCY'
    assert found['Tail']['raw_reported_text']=='9.900 cuft/sk' and path.read_bytes()==before


@pytest.mark.parametrize('job,fluid',[('CMT PLUG WITH CT','Main'),('CMT SQUEEZE','Main'),('CSG 20"','Scavenger')])
def test_special_roles_are_not_selectable(case,job,fluid):
    path,out,op=case;op['job_type']=job
    if fluid!='Main':
        op['active_fluids']=[fluid];op['slurries']={fluid:op['slurries']['Main']};fixture(path,{'yield':'9.900'},fluid=fluid)
    p=c10.propose(path,op)
    assert p['status']=='INPUT_REJECTED' or not any(x['action']=='SELECTABLE' for x in p['proposals'])
    assert not out.exists()


@pytest.mark.parametrize('failure',['none','collision','changed-stage','recheck-error'])
def test_w2_standard_windows_copy_no_clobber_and_error_cleanup(case,monkeypatch,failure):
    """Actual stdlib filesystem operations on Linux; not native Windows UAT."""
    import os
    from types import SimpleNamespace
    path,out,op=case;original=path.read_bytes();p=c10.propose(path,op)
    native_link=os.link;actual_recheck=c10.recheck
    def link(source,destination):
        if failure=='collision':out.write_bytes(b'keep existing output')
        return native_link(source,destination)
    # Select the Windows branch without changing pathlib's host OS implementation.
    monkeypatch.setattr(c10,'os',SimpleNamespace(**dict(vars(os),name='nt',link=link)))
    def recheck(stage,*args):
        if failure=='recheck-error':raise c10.Refusal('CONTROLLED_RECHECK_FAILURE')
        result=actual_recheck(stage,*args)
        if failure=='changed-stage':
            changed=Document(stage);changed.add_paragraph('Controlled candidate mutation');changed.save(stage)
        return result
    monkeypatch.setattr(c10,'recheck',recheck)
    if failure=='none':
        result=c10.execute(path,op,selection(p),out)
        assert result['transaction_status']=='COPY_CREATED'
        assert findings(result['comparison_after'])['yield']['result']=='MATCH'
        assert findings(result['comparison_after'])['sacks']['result']=='DISCREPANCY'
        assert hashlib.sha256(out.read_bytes()).hexdigest()==result['new_document_sha256']
    else:
        with pytest.raises((ValueError,OSError)):c10.execute(path,op,selection(p),out)
        if failure=='collision':assert out.read_bytes()==b'keep existing output'
        else:assert not out.exists()
    assert path.read_bytes()==original and not list(out.parent.glob('.c10-*'))


@pytest.fixture(scope='module')
def r3_source_control():
    """Original pinned render, with only literal quantity text deliberately wrong."""
    from c03.c03_source import request, HERE
    op=operator(additives=[
        {'Name':'R3 Dry','Material Type':'Custom Powder','Physical State':'Powder','Mix Method':'Dry Blend','User Input':2,'Density':2.5},
        {'Name':'R3 Powder','Material Type':'Custom Powder','Physical State':'Powder','Mix Method':'In Mix Water','User Input':1,'Density':1.4},
        {'Name':'R3 Liquid','Material Type':'Custom Liquid','Physical State':'Liquid','Mix Method':'In Mix Water','User Input':0.1,'Density':1.2}])
    with tempfile.TemporaryDirectory(dir=HERE/'tmp',prefix='r3-source-') as src, tempfile.TemporaryDirectory(dir=c10.ROOT/'tmp',prefix='r3-copy-') as dst:
        source=Path(src)/'original.docx';request({'action':'render_fixture','operator':op,'docx':str(source),'fixture':{'Main':{'dead':5,'tank':'Mud Reserve Tanks'}}})
        original=source.read_bytes();doc=Document(source)
        for table in doc.tables:
            title=table.cell(0,0).text
            for row in table.rows:
                targets=[]
                if title=='Main Cement Slurry Data':
                    for i,cell in enumerate(row.cells[:-1]):
                        if cell.text=='Slurry Weight':targets.append((row.cells[i+1],'999.0 pcf'))
                elif title in ('Main Cement Slurry Blend Data','Main Cement Slurry Additives Data') and row.cells[1].text in ('R3 Dry','R3 Powder','R3 Liquid'):
                    targets.append((row.cells[3],'99999 lb' if row.cells[1].text=='R3 Dry' else '99999 gal' if row.cells[1].text=='R3 Liquid' else '99999'))
                for cell,text in targets:
                    nodes=list(cell._tc.iter(qn('w:t')));assert len(nodes)==1
                    before=cell._tc.xml;old=nodes[0].text;nodes[0].text=text
                    assert cell._tc.xml==before.replace(old,text)  # original runs/styles retained
        path=Path(dst)/'mutated.docx';doc.save(path)
        yield path,op,source,original


def test_r3_source_density_blend_selective_and_atomic_preservation(r3_source_control):
    path,op,source,original=r3_source_control;raw=path.read_bytes();operator_sha=c10.digest(op)
    preview=c10.propose(path,op);offers=[p for p in preview['proposals'] if p['action']=='SELECTABLE']
    assert {(p['field'],p['replacement']) for p in offers}=={('density','104.0 pcf'),('field_additive','331.8 lb'),('field_additive','165.9'),('field_additive','15.08 gal')}
    # R3-B: the original 8-grid/7-cell trailing omission preserves column 3.
    additives=[p for p in offers if p['replacement'] in ('165.9','15.08 gal')]
    assert len(additives)==2 and all(p['locator']['column']==3 and p['locator']['column_span']==1 for p in additives)
    legacy=[p for p in offers if p not in additives]
    for chosen,name in (([p for p in legacy if p['field']=='density'],'density'),(legacy,'both'),(additives[:1],'powder'),(additives,'additives')):
        out=path.with_name(name+'.docx')
        result=c10.apply(path,op,{'schema':c10.SCHEMA,'bindings':preview['bindings'],'selected':chosen},out)
        assert result['transaction_status']=='COPY_CREATED' and result['dependency_group_complete'] is False
        assert all(f['result']=='MATCH' for f in result['comparison_after']['findings'] if c10.key(f) in [c10.key(p) for p in chosen])
        if name=='density':assert any(f['field']=='field_additive' and f['raw_reported_text']=='99999 lb' and f['result']=='DISCREPANCY' for f in result['comparison_after']['findings'])
        with zipfile.ZipFile(path) as old,zipfile.ZipFile(out) as new:
            assert old.namelist()==new.namelist();xml=old.read('word/document.xml');doc=Document(path)
            edits=[]
            for p in chosen:
                finding=next(f for f in preview['comparison_before']['findings'] if c10.key(f)==c10.key(p))
                begin,end=c10.spans(xml)[c10.target(doc,finding)];edits.append((begin,end,p['replacement'].encode()))
            for begin,end,text in sorted(edits,reverse=True):xml=xml[:begin]+text+xml[end:]
            assert new.read('word/document.xml')==xml
            assert all(old.read(n)==new.read(n) for n in old.namelist() if n!='word/document.xml')
        assert any('dependencies are not automatically corrected or reverified' in x for x in result['limitations'])
    assert source.read_bytes()==original and path.read_bytes()==raw and c10.digest(op)==operator_sha


def test_r3_literal_additive_exact_implicit_and_liquid_units_and_forgeries(r3_source_control):
    path,op,_,_=r3_source_control;ref=c10.propose(path,op)['comparison_before']['reference']['slurries']['Main']
    rows=[[str(r[k]) for k in ('Item','Name','Material Type','lbs or gal','(lbs or gal)/sk','(lbs or gal)/bbl','lbs or gal (with dead Vol.)')] for r in ref['additives']]
    for row in rows:row[3]='99999 gal' if row[1]=='R3 Liquid' else '99999'
    literal=fixture(path.with_name('literal.docx'),addrows=rows);raw=literal.read_bytes();p=c10.propose(literal,op);chosen=[x for x in p['proposals'] if x['field']=='field_additive' and x['action']=='SELECTABLE'];assert {x['replacement'] for x in chosen}=={'165.9','15.08 gal'}
    result=c10.apply(literal,op,{'schema':c10.SCHEMA,'bindings':p['bindings'],'selected':chosen},path.with_name('literal-copy.docx'));assert result['transaction_status']=='COPY_CREATED'
    assert all(f['result']=='MATCH' for f in result['comparison_after']['findings'] if f['field']=='field_additive')
    assert any(f['field']=='yield' and f['result']=='DISCREPANCY' for f in result['comparison_after']['findings'])
    for field,value in (('slurry','Tail'),('replacement','165.9 lb'),('locator',{**chosen[0]['locator'],'column':6})):
        bad=deepcopy(chosen[0]);bad[field]=value;out=path.with_name('forged-'+field+'.docx')
        refusal=c10.apply(literal,op,{'schema':c10.SCHEMA,'bindings':p['bindings'],'selected':[bad]},out)
        assert refusal['transaction_status']=='NO_COPY_CREATED' and not out.exists()
    assert literal.read_bytes()==raw


def test_r3_two_ordinary_roles_bind_distinct_density_and_material_cells(r3_source_control):
    from c03.c03_source import request,HERE
    _,base,_,_=r3_source_control;op=deepcopy(base);recipe=op['slurries'].pop('Main');op['job_type']='CSG 9 5/8"';op['active_fluids']=['Lead','Tail'];op['slurries']={name:deepcopy(recipe) for name in op['active_fluids']}
    op['slurries']['Lead'].update(client_volume_bbl=40,density_pcf=104);op['slurries']['Tail'].update(client_volume_bbl=10,density_pcf=118)
    with tempfile.TemporaryDirectory(dir=HERE/'tmp',prefix='r3-two-source-') as src,tempfile.TemporaryDirectory(dir=c10.ROOT/'tmp',prefix='r3-two-copy-') as dst:
        source=Path(src)/'original.docx';request({'action':'render_fixture','operator':op,'docx':str(source),'fixture':{'Lead':{'dead':5,'tank':'Mud Reserve Tanks'},'Tail':{'dead':2,'tank':'Cement Unit Tanks'}}});original=source.read_bytes();doc=Document(source)
        for table in doc.tables:
            title=table.cell(0,0).text
            for row in table.rows:
                for i,cell in enumerate(row.cells[:-1]):
                    if title in (n+' Cement Slurry Data' for n in ('Lead','Tail')) and cell.text=='Slurry Weight':next(row.cells[i+1]._tc.iter(qn('w:t'))).text='999.0 pcf'
                if title in (n+' Cement Slurry Blend Data' for n in ('Lead','Tail')) and row.cells[1].text=='R3 Dry':next(row.cells[3]._tc.iter(qn('w:t'))).text='99999 lb'
        path=Path(dst)/'input.docx';doc.save(path);raw=path.read_bytes();preview=c10.propose(path,op);offers=[x for x in preview['proposals'] if x['action']=='SELECTABLE'];assert len(offers)==4
        assert {x['replacement'] for x in offers if x['field']=='density'}=={'104.0 pcf','118.0 pcf'}
        assert len({x['replacement'] for x in offers if x['field']=='field_additive'})==2
        chosen=[x for x in offers if x['slurry']=='Lead'];result=c10.apply(path,op,{'schema':c10.SCHEMA,'bindings':preview['bindings'],'selected':chosen},Path(dst)/'copy.docx');assert result['transaction_status']=='COPY_CREATED'
        for role,state in (('Lead','MATCH'),('Tail','DISCREPANCY')):
            found=[f for f in result['comparison_after']['findings'] if f['slurry']==role and f['field'] in ('density','field_additive') and c10.key(f) in [c10.key(x) for x in offers]]
            assert len(found)==2 and all(f['result']==state for f in found)
        assert source.read_bytes()==original and path.read_bytes()==raw


@pytest.mark.parametrize('change',['material','type','quantity-header','duplicate','wrong-unit','missing','zero'])
def test_r3_material_quantity_physical_and_zero_boundaries(r3_source_control,change):
    path,op,_,_=r3_source_control;d=Document(path);table=next(t for t in d.tables if t.cell(0,0).text=='Main Cement Slurry Blend Data');row=next(r for r in table.rows if r.cells[1].text=='R3 Dry')
    if change=='material':row.cells[1].paragraphs[0].runs[0].text='R3 Powder'
    elif change=='type':row.cells[2].paragraphs[0].runs[0].text='Cement'
    elif change=='quantity-header':table.rows[1].cells[3].paragraphs[0].runs[0].text='lbs or gal'
    elif change=='duplicate':row._tr.addnext(deepcopy(row._tr))
    else:next(row.cells[3]._tc.iter(qn('w:t'))).text={'wrong-unit':'99999 gal','missing':'','zero':'0 lb'}[change]
    altered=path.with_name(change+'.docx');d.save(altered);raw=altered.read_bytes();preview=c10.propose(altered,op);assert preview['status']=='PARTIAL_FINDINGS_ONLY';targets=[x for x in preview['proposals'] if x['field']=='field_additive' and x['locator']['body_block']==next(f['locator']['body_block'] for f in preview['comparison_before']['findings'] if f['raw_reported_text']=='Main Cement Slurry Blend Data')]
    if change=='zero':assert len(targets)==1 and targets[0]['action']=='SELECTABLE' and targets[0]['original_raw_text']=='0 lb' and targets[0]['replacement']=='331.8 lb'
    else:assert not any(x['action']=='SELECTABLE' for x in targets)
    assert any(x['field']=='density' and x['action']=='SELECTABLE' for x in preview['proposals'])
    assert altered.read_bytes()==raw


def test_r3b_original_additives_grid_refuses_structural_mutations(r3_source_control):
    """Use actual source geometry and its independently mapped physical finding."""
    path,op,_,_=r3_source_control;preview=c10.propose(path,op)
    finding=next(f for f in preview['comparison_before']['findings'] if f.get('field')=='field_additive' and f['raw_reported_text']=='99999')
    loc=finding['locator'];original=path.read_bytes()
    changes=('missing','wrong','duplicate-marker','leading','explicit-zero-leading','width','header-span','data-span','vmerge','hmerge','shifted-header','mixed','title-span','title-text','nested','misplaced-marker')
    for change in changes:
        d=Document(path);t=d.element.body[loc['body_block']];rows=t.findall(qn('w:tr'));row=rows[loc['row']];props=row.find(qn('w:trPr'));marker=props.find(qn('w:gridAfter'))
        if change=='missing':props.remove(marker)
        elif change=='wrong':marker.set(qn('w:val'),'2')
        elif change=='duplicate-marker':props.append(deepcopy(marker))
        elif change in ('leading','explicit-zero-leading'):
            n=OxmlElement('w:gridBefore');n.set(qn('w:val'),'1' if change=='leading' else '0');props.append(n)
        elif change=='width':t.find(qn('w:tblGrid')).remove(t.find(qn('w:tblGrid'))[-1])
        elif change in ('header-span','data-span','vmerge','hmerge'):
            cell=(rows[1] if change=='header-span' else row).findall(qn('w:tc'))[3];pr=cell.find(qn('w:tcPr'))
            n=OxmlElement('w:'+{'header-span':'gridSpan','data-span':'gridSpan','vmerge':'vMerge','hmerge':'hMerge'}[change]);n.set(qn('w:val'),'2' if 'span' in change else 'restart');pr.append(n)
        elif change=='shifted-header':next(rows[1].findall(qn('w:tc'))[3].iter(qn('w:t'))).text='sks or lbs'
        elif change=='mixed':rows[-1].find(qn('w:trPr')).remove(rows[-1].find(qn('w:trPr')).find(qn('w:gridAfter')))
        elif change=='title-span':rows[0].find('.//'+qn('w:gridSpan')).set(qn('w:val'),'7')
        elif change=='title-text':next(rows[0].iter(qn('w:t'))).text='Scavenger Cement Slurry Additives Data'
        elif change=='nested':row.findall(qn('w:tc'))[1].append(OxmlElement('w:tbl'))
        else:props.remove(marker);row.findall(qn('w:tc'))[3].find(qn('w:tcPr')).append(marker)
        with pytest.raises(c10.Refusal):c10.target(d,finding)
    # A real source-comparison negative: wrong exact header cannot borrow the route.
    d=Document(path);t=d.element.body[loc['body_block']];next(t.findall(qn('w:tr'))[1].findall(qn('w:tc'))[3].iter(qn('w:t'))).text='sks or lbs'
    wrong=path.with_name('r3b-wrong-header.docx');d.save(wrong);bad=c10.propose(wrong,op)
    assert not any(p['action']=='SELECTABLE' and p['locator']['body_block']==loc['body_block'] for p in bad['proposals'])
    assert any(p['field']=='density' and p['action']=='SELECTABLE' for p in bad['proposals'])
    forged=deepcopy(finding);forged['slurry']='Scavenger'
    with pytest.raises(c10.Refusal):c10.target(Document(path),forged)
    assert path.read_bytes()==original


def test_r3b_original_additives_material_unit_and_role_boundaries(r3_source_control):
    path,op,_,_=r3_source_control;raw=path.read_bytes()
    for change in ('wrong-unit','missing','zero','duplicate-material','duplicate-table','wrong-material'):
        d=Document(path);t=next(t for t in d.element.body if t.tag==qn('w:tbl') and c10.text_of(t.findall(qn('w:tr'))[0])=='Main Cement Slurry Additives Data');rows=t.findall(qn('w:tr'));row=rows[2];cell=row.findall(qn('w:tc'))[3]
        if change in ('wrong-unit','missing','zero'):next(cell.iter(qn('w:t'))).text={'wrong-unit':'99999 lb','missing':'','zero':'0'}[change]
        elif change=='duplicate-material':row.addnext(deepcopy(row))
        elif change=='duplicate-table':t.addnext(deepcopy(t))
        else:next(row.findall(qn('w:tc'))[1].iter(qn('w:t'))).text='Foreign material'
        changed=path.with_name('r3b-'+change+'.docx');d.save(changed);preview=c10.propose(changed,op)
        candidates=[p for p in preview['proposals'] if p['field']=='field_additive' and p['replacement']=='165.9' and p['action']=='SELECTABLE']
        if change=='zero':assert len(candidates)==1 and candidates[0]['original_raw_text']=='0'
        else:assert not candidates
        assert any(p['field']=='density' and p['action']=='SELECTABLE' for p in preview['proposals'])
    assert path.read_bytes()==raw


@pytest.fixture(scope='module')
def r3c_group_control():
    import g07_report as g
    from engineering_source import request
    from test_g07 import submitted
    op=operator(additives=[
        {'Name':'Group Powder','Material Type':'Custom Powder','Physical State':'Powder','Mix Method':'In Mix Water','User Input':1,'Density':1.4},
        {'Name':'Group Liquid','Material Type':'Custom Liquid','Physical State':'Liquid','Mix Method':'In Mix Water','User Input':0.1,'Density':1.2}])
    prep={'Main':{'tank_name':'Mud Reserve Tanks','dead_volume_bbl':5}}
    s=g.PrivateSession();source=c10.ROOT/'tmp'/('r3c-source-'+s.session_id+'.docx')
    reference=request('render_cement',{'cement_operator':op,'preparation':prep},docx=str(source))
    original=source.read_bytes();doc=Document(source)
    t=next(t for t in doc.element.body if t.tag==qn('w:tbl') and c10.text_of(t.findall(qn('w:tr'))[0])=='Main Cement Slurry Additives Data')
    for row in t.findall(qn('w:tr'))[2:]:
        cells=row.findall(qn('w:tc'));liquid=c10.text_of(cells[1])=='Group Liquid'
        for col,text in {3:'9999 gal' if liquid else '9999',4:'99 gal/sk' if liquid else '99',6:'9999 gal' if liquid else '9999'}.items():
            nodes=list(cells[col].iter(qn('w:t')));assert len(nodes)==1;nodes[0].text=text
    from io import BytesIO
    stream=BytesIO();doc.save(stream);path=s.store('original-grid.docx',stream.getvalue());inputs=submitted(op);inputs['preparation']=prep;before=deepcopy(s.check(path,inputs))
    assert before['results']['Cementing Program']['status']=='PARTIAL_FINDINGS_ONLY'
    yield s,path,op,prep,source,original,reference,before


def test_r3c_explicit_group_source_recheck_and_exact_package(r3c_group_control):
    from io import BytesIO
    s,path,op,prep,source,original,reference,before=r3c_group_control;raw=path.read_bytes();input_sha=c10.digest([op,prep]);preview=s.inspect_copy_proposals()['proposal']
    assert preview['schema']=='c10.2' and len(preview['row_groups'])==2
    legacy=c10.ROOT/'tmp'/('legacy-'+s.session_id+'.docx');legacy.write_bytes(raw)
    old=c10.propose(legacy,op);assert old['schema']=='c10.1' and not any(p.get('authority')=='B4' for p in old['proposals'])
    groups=preview['row_groups'];powder=next(g for g in groups if g['material_identity'][1]=='Group Powder');liquid=next(g for g in groups if g['material_identity'][1]=='Group Liquid')
    assert len(powder['required_ids'])==len(liquid['required_ids'])==3
    assert powder['members'][2]['finding']['result']=='MATCH'  # col5 untouched
    one=next(p['finding_id'] for p in preview['proposals'] if p.get('authority')=='B4' and p.get('row_group_id')==powder['group_id'])
    with pytest.raises(ValueError):s.create_selected_copy([one],True)
    assert s.copy_output is None
    for ids in (powder['required_ids'],powder['required_ids']+liquid['required_ids']):
        created=s.create_selected_copy(ids,True);tx=created['transaction'];assert tx['dependency_group_complete'] is False
        assert len(tx['completed_additives_rows'])==(1 if len(ids)==3 else 2)
        wanted={p['finding_id']:p for p in tx['selected']};assert not any(p['locator']['column']==5 for p in wanted.values())
        with zipfile.ZipFile(path) as a,zipfile.ZipFile(BytesIO(created['bytes'])) as b:
            assert a.namelist()==b.namelist();xml=a.read('word/document.xml');doc=Document(path);edits=[]
            for p in wanted.values():
                f=next(m['finding'] for g in groups for m in g['members'] if c10.key(m['finding'])==c10.key(p));begin,end=c10.spans(xml)[c10.target(doc,f)];edits.append((begin,end,p['replacement'].encode()))
            for begin,end,text in sorted(edits,reverse=True):xml=xml[:begin]+text+xml[end:]
            assert b.read('word/document.xml')==xml and all(a.read(n)==b.read(n) for n in a.namelist() if n!='word/document.xml')
        if len(ids)==3:assert any(f['slurry']=='Main' and 'Group Liquid' in str(f['field']) and f['result']=='DISCREPANCY' for f in tx['program_after']['findings'])
        assert s.current()==before
    # Integration evidence: preserve the original MATCH/no-edit control above,
    # then independently make per-barrel dosage a real discrepant selected cell.
    import g07_report as g
    from test_g07 import submitted
    doc=Document(path);table=doc.element.body[powder['members'][2]['finding']['locator']['body_block']]
    row=table.findall(qn('w:tr'))[powder['members'][2]['finding']['locator']['row']]
    texts=list(row.findall(qn('w:tc'))[5].iter(qn('w:t')));assert len(texts)==1
    expected=powder['members'][2]['replacement'];assert texts[0].text==expected and expected!='77777'
    texts[0].text='77777';stream=BytesIO();doc.save(stream)
    other=g.PrivateSession();changed=other.store('per-barrel.docx',stream.getvalue());changed_raw=changed.read_bytes()
    inputs=submitted(op);inputs['preparation']=deepcopy(prep);baseline=deepcopy(other.check(changed,inputs))
    inspected=other.inspect_copy_proposals()['proposal'];group=next(x for x in inspected['row_groups'] if x['material_identity'][1]=='Group Powder')
    offers=[x for x in inspected['proposals'] if x['finding_id'] in group['required_ids']]
    assert len(offers)==4 and {x['locator']['column'] for x in offers}=={3,4,5,6}
    per_barrel=next(x for x in offers if x['locator']['column']==5)
    assert per_barrel['original_raw_text']=='77777' and per_barrel['replacement']==expected and per_barrel['authority']=='B4'
    result=other.create_selected_copy(group['required_ids'],True);tx=result['transaction']
    assert tx['completed_additives_rows']==[group['group_id']] and tx['dependency_group_complete'] is False
    physical=per_barrel['locator'];old=next(f for f in tx['program_before']['findings'] if f['locator']==physical)
    new=next(f for f in tx['program_after']['findings'] if f['locator']==physical)
    assert old['result']=='DISCREPANCY' and new['result']=='MATCH' and new['raw_reported_text']==expected
    c02_old=next(f for f in tx['comparison_before']['findings'] if f['locator']==physical)
    c02_new=next(f for f in tx['comparison_after']['findings'] if f['locator']==physical)
    assert c02_old['mapping_state']==c02_new['mapping_state']=='UNIMPLEMENTED' and c02_old['result']==c02_new['result']=='UNIMPLEMENTED'
    assert c02_old['raw_reported_text']=='77777' and c02_new['raw_reported_text']==expected
    with zipfile.ZipFile(changed) as a,zipfile.ZipFile(BytesIO(result['bytes'])) as b:
        assert a.namelist()==b.namelist() and a.comment==b.comment;xml=a.read('word/document.xml');edits=[]
        for item in offers:
            f=next(m['finding'] for m in group['members'] if c10.key(m['finding'])==c10.key(item));begin,end=c10.spans(xml)[c10.target(Document(changed),f)]
            assert xml[begin:end]==item['original_raw_text'].encode();edits.append((begin,end,item['replacement'].encode()))
        for begin,end,text in sorted(edits,reverse=True):xml=xml[:begin]+text+xml[end:]
        assert b.read('word/document.xml')==xml and all(a.read(n)==b.read(n) for n in a.namelist() if n!='word/document.xml')
        for x,y in zip(a.infolist(),b.infolist()):
            attrs=('filename','date_time','compress_type','comment','extra','create_system','create_version','extract_version','flag_bits','volume','internal_attr','external_attr')
            assert all(getattr(x,k)==getattr(y,k) for k in attrs)
    assert any('Group Liquid' in str(f['field']) and f['result']=='DISCREPANCY' for f in tx['program_after']['findings'])
    assert other.current()==baseline and changed.read_bytes()==changed_raw
    assert path.read_bytes()==raw and source.read_bytes()==original and c10.digest([op,prep])==input_sha


def test_r3c_preparation_and_forged_group_fail_closed(r3c_group_control):
    s,path,op,prep,_,_,_,_=r3c_group_control;private=c10.ROOT/'tmp'/('negative-'+s.session_id+'.docx');private.write_bytes(path.read_bytes());path=private;inspection=s.inspect_copy_proposals();before,request=s._copy_context();context=s._copy_group_context(before,request)
    for value in (None,-1,True,'5'):
        bad=deepcopy(context);bad['preparation']['Main']['dead_volume_bbl']=value;bad['request']['preparation_sha256']=c10.digest(bad['preparation'])
        result=c10._session_propose(path,op,bad)
        assert not any(p.get('authority')=='B4' and p['action']=='SELECTABLE' for p in result.get('proposals',[]))
    for prep in ({},{'Main':{'dead_volume_bbl':None}},{'Main':{'dead_volume_bbl':0}}):
        ctx=deepcopy(context);ctx['preparation']=prep;ctx['request']['preparation_sha256']=c10.digest(prep);p=c10._session_propose(path,op,ctx)
        assert bool(p.get('row_groups')) is (prep=={'Main':{'dead_volume_bbl':0}})
    selected=[p for p in inspection['proposal']['proposals'] if p['finding_id'] in inspection['proposal']['row_groups'][0]['required_ids']]
    for change in ('replacement','role','locator','duplicate','context'):
        chosen=deepcopy(selected);ctx=deepcopy(context)
        if change=='replacement':chosen[-1]['replacement']='0'
        elif change=='role':chosen[-1]['slurry']='Tail'
        elif change=='locator':chosen[-1]['locator']['row']+=1
        elif change=='duplicate':chosen.append(chosen[0])
        else:ctx['preparation']['Main']['dead_volume_bbl']=9
        out=path.with_name('forged-group-'+change+'.docx');result=c10._session_apply(path,op,{'schema':'c10.2','bindings':inspection['proposal']['bindings'],'selected':chosen},out,ctx)
        assert result['transaction_status']=='NO_COPY_CREATED' and not out.exists()
