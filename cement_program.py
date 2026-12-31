"""Gap-only Phase V findings; accepted C02/C03 results remain immutable."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import re

from docx import Document
from docx.oxml.ns import qn
from checker_parser import parse_docx, norm, heading, text_of
from c02_compare import program_bindings, program_title
from comparison_records import tables, rows, regular_columns, finding, finish, SOURCE_SHA
from c10_corrections import literal
from c09_procedure import attributed_notes
from engineering_source import request, SNAPSHOT

BLEND=('Item','Name','Material Type','sks or lbs','lbs / sk')
ADDITIVES=('Item','Name','Material Type','lbs or gal','(lbs or gal)/sk',
    '(lbs or gal)/bbl','lbs or gal (with dead Vol.)')
FUNCTION='phase_5_cement.build_cement_tables / phase_10_procedure._word_program_quantities; build_ordered_notes'


def identity(value):
    return sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def compare_document(path, operator, baseline, preparation=None):
    """Consume a current admitted baseline, never a calculation supplied by Word."""
    parsed=parse_docx(path);original=deepcopy(baseline)
    accepted=baseline['c02'];base=accepted['reference']
    if (parsed['status']!='EXTRACTED_UNVERIFIED' or base.get('source_sha')!=SOURCE_SHA
            or baseline['source_document_sha256']!=parsed['source_document_sha256']
            or accepted['source_document_sha256']!=parsed['source_document_sha256']
            or base.get('operator_input_sha256')!=identity(operator)):
        raise ValueError('Current admitted cement/source/document identity required')
    independent={'cement_operator':operator,'preparation':{} if preparation is None else preparation}
    source=request('cement',independent);ref=source.get('reference',{})
    if (source.get('source_sha')!=SOURCE_SHA or source.get('operator_input_sha256')!=identity(independent)
            or not source.get('source_calls') or not source.get('source_module_sha256')
            or ref.get('base_invariants_preserved') is not True
            or identity(ref.get('cement_reference',{}).get('slurries'))!=identity(base['slurries'])
            or ref.get('cement_reference',{}).get('operator_input_sha256')!=identity(operator)
            or set(ref.get('slurries',{}))!=set(base['slurries'])):
        raise ValueError('Unverified or crossed Phase V source projection')
    locked=dict(line.split('  ',1)[::-1] for line in (SNAPSHOT.parent/'evidence/snapshot.sha256').read_text().splitlines())
    modules=('phase_5_cement.py','phase_10_procedure.py','engineering_tools.py','materials_db.py')
    if (any(source['source_module_sha256'].get(name)!=locked['snapshot/'+name] for name in modules)
            or not {'phase_5_cement.py:build_cement_tables','phase_10_procedure.py:_word_program_quantities'}<=set(source['source_calls'])):
        raise ValueError('Phase V producer trace/identity unproved')
    document=Document(path);findings=[]
    bindings=program_bindings(path,parsed)
    qualified={identity(f['locator']) for f in accepted['findings']
        if f.get('locator') is not None and f['result'] in ('MATCH','DISCREPANCY')}
    def add(record,field,expected,raw=None,unit='',numeric=True,tolerance=0,role=None,reason=None):
        f=finding(record if expected is not None else None,'cement_program.'+field,expected,raw,unit,FUNCTION,tolerance,numeric)
        if record is not None and expected is None:
            f.update(locator=record['locator'],section=record['section'],raw_reported_text=record['raw_text'],reported_state='UNVERIFIED_REFERENCE')
        f.update(slurry=role,correction_eligible=False,independent_reference_sha256=source['operator_input_sha256'])
        if reason:f.update(reason=reason)
        findings.append(f);return f
    def table_for(role,suffix,section):
        matches=[t for t in tables(parsed) if t[0]['section']==section
            and bindings.get(t[0]['locator']['table'],t[0]['table_anchor'])==role+' Cement Slurry '+suffix]
        if len(matches)!=1:return None
        t=matches[0]
        if not all(r['association']==role and r['association_state']=='EXPLICIT' for r in t):return None
        # All scalar paragraphs and the actual title/grid must be visible. Split
        # cells cannot disappear from row coverage and become a false missing row.
        if len({(r['locator']['row'],r['locator']['column']) for r in t})!=len(t):return None
        loc=t[0]['locator']
        if loc['table_path']:return None
        element=document.element.body[loc['body_block']]
        try:
            literal(element,document)
            boundaries=[b for b in list(document.element.body)[:loc['body_block']]
                if b.tag==qn('w:p') and heading(text_of(b)) is not None]
            if not boundaries or heading(text_of(boundaries[-1]))!=section:return None
            if sum(b.tag==qn('w:p') and heading(text_of(b))==section for b in document.element.body)!=1:return None
            literal(boundaries[-1],document)
        except ValueError:return None
        rr=rows(t)
        if not rr or len(rr[0])!=1 or rr[0][0]['locator']['column_span'] not in ({4} if suffix=='Data' else {5} if suffix=='Blend Data' else {7,8}):return None
        if program_title(rr[0][0]['raw_text'])!=role+' Cement Slurry '+suffix:return None
        return rr
    for role,base_role in base['slurries'].items():
        projected=ref['slurries'][role];word=projected['word'];section=base_role['program_section']
        data=table_for(role,'Data',section)
        fields=[('Volume','volume_bbl','bbl',0,operator['slurries'][role]['client_volume_bbl']),
            ('Solution','solution','bbl',0,base_role['calc']['field_solution_bbl'])]
        if role=='Scavenger':fields += [('Slurry Weight','density_pcf','pcf',0,float(base_role['density'])),
            ('Yield','yield_cuft_sk','cuft/sk',.001,base_role['calc']['yield_ft3_per_sk'])]
        for label,key,unit,tol,raw in fields:
            candidates=[]
            if data:
                for row in data[1:]:
                    if len(row)==4 and regular_columns(row):
                        for n in (0,2):
                            if row[n]['raw_text']==label:candidates.append(row[n+1])
            record=candidates[0] if len(candidates)==1 else None
            add(record,label.lower().replace(' ','_'),word[key],raw,unit,tolerance=tol,role=role)
        for suffix,headers,key in [('Blend Data',BLEND,'blend'),('Additives Data',ADDITIVES,'additives')]:
            expected=projected[key];rr=table_for(role,suffix,section)
            valid=(rr is not None and len(rr)>=2 and regular_columns(rr[1])
                and tuple(norm(r['raw_text']) for r in rr[1])==tuple(norm(h) for h in headers)
                and all(len(row)==len(headers) and regular_columns(row) for row in rr[2:]))
            if not valid:
                add(None,key+'.binding',None,role=role,reason='Missing, repeated, split, hidden or unproved role/title/grid/header');continue
            actual=rr[2:];expected_names=Counter(row['Name'] for row in expected)
            actual_names=Counter(row[1]['raw_text'] for row in actual)
            anchor=rr[1][1]
            for name in sorted(set(expected_names)|set(actual_names)):
                count=actual_names[name];wanted=expected_names[name]
                members=[row for row in actual if row[1]['raw_text']==name]
                if count!=wanted or count>1 or wanted>1:
                    kind='extra' if not wanted else 'missing' if not count else 'duplicate'
                    f=add(members[0][1] if members else anchor,key+'.rows.'+kind,wanted,count,numeric=False,role=role,
                        reason='Exact source material membership/count; no quantity assigned by row position')
                    f.update(result='DISCREPANCY' if wanted<=1 else 'NOT_VERIFIABLE',
                        material=name,expected_count=wanted,reported_count=count)
            for expected_row in expected:
                name=expected_row['Name'];matches=[row for row in actual if row[1]['raw_text']==name]
                if len(matches)!=1 or expected_names[name]!=1:continue
                row=matches[0]
                for index,header in enumerate(headers):
                    record=row[index];value=expected_row[header]
                    if header=='lbs or gal (with dead Vol.)' and not projected['gross_available']:
                        add(record,key+'.'+name+'.'+header,None,role=role,
                            reason='Independent baseline Dead Volume absent; C02 bookkeeping zero is not an actual allowance');continue
                    if identity(record['locator']) in qualified and index>=3:continue
                    numeric=header not in ('Name','Material Type');unit='';expected_value=value;tol=0
                    if numeric:
                        match=re.fullmatch(r'([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?:\s+(.+))?',str(value))
                        if not match:raise ValueError('Unproved source numeric display')
                        expected_value=match[1];unit=match[2] or ''
                    if header=='sks or lbs' and expected_row['Material Type']=='Cement':tol=1
                    f=add(record,key+'.'+name+'.'+header,expected_value,None,unit,numeric,tol,role)
                    if header in ('Name','Material Type') and f['result'] in ('MATCH','DISCREPANCY'):
                        f.update(result='MATCH' if record['raw_text']==str(value) else 'DISCREPANCY',
                            reason='Exact original-source printed material identity; no aliases')
            if not expected and not actual:
                f=add(anchor,key+'.rows',0,0,numeric=False,role=role,reason='Source and unique physical header-only table both have no material rows')
                f.update(result='MATCH')
        # Reuse B3/C03 ownership and literal proof, never infer an exact DV.
        if projected['note_body'] is not None:
            try:
                notes=attributed_notes(parsed,base['slurries'],document,
                    ['Scavenger'] if 'Scavenger' in base['slurries'] else [])
            except ValueError:notes=[]
            notes=[r for r in notes if r.get('narrative_identity_proved')
                and r.get('narrative_slurry_identity')==role and 'Mix above Additives in' in r['raw_text']]
            record=notes[0] if len(notes)==1 else None
            if record is None and bindings:
                candidates=[w for w in baseline['water_findings'] if w['slurry']==role
                    and w.get('literal_preview_eligible') is False and w.get('locator')]
                if len(candidates)==1:
                    candidate=candidates[0]
                    matches=[r for r in parsed['records'] if r['locator']==candidate['locator']
                        and r['section']==section and r['raw_text']==candidate['raw_text']]
                    if len(matches)==1:
                        record=matches[0]
            pattern=r'^NOTE \d+: Mix above Additives in (.*?) bbl Fresh Water at (.+)\.$'
            expected_match=re.fullmatch(r'Mix above Additives in (.*?) bbl Fresh Water at (.+)\.',projected['note_body'])
            if expected_match is None:raise ValueError('Unproved source preparation NOTE pattern')
            reported=re.fullmatch(pattern,record['raw_text']) if record else None
            for name,index in [('total_preparation_water',1),('mixing_tank',2)]:
                token=dict(record,raw_text=reported[index]+(' bbl' if index==1 else '')) if reported else None
                f=add(token,name,expected_match[index],projected['total_water_bbl'] if index==1 else None,
                    'bbl' if index==1 else '',numeric=index==1,role=role)
                if reported:f.update(raw_reported_text=record['raw_text'],reported_token=reported[index])
                elif record:
                    f.update(locator=record['locator'],section=record['section'],raw_reported_text=record['raw_text'],
                        reported_state='MALFORMED_PREPARATION_NOTE',
                        association_proof='Unique role/table-chain and literal NOTE attribution; wording not parsed',
                        reason='Malformed preparation NOTE wording; water and tank tokens are unproved')
        else:
            add(None,'preparation',None,role=role,reason='Independent tank/DV absent or incomplete; CT stage NOTE authority unavailable' if ref['ct_note_blocked'] else 'Independent tank/DV absent or incomplete; base formulation remains available')
    if baseline!=original:raise ValueError('Accepted baseline mutated')
    return finish(parsed,source,findings,[
        'PARTIAL_FINDINGS_ONLY; automatic source mode only; dosage suitability is not certified.',
        'Pure Mix Water, physical state, raw input dosage, density/SG are source/input-only unless explicitly printed.',
        'C03 inferred intervals and G06 proposed allowances are unchanged and are not baseline preparation.',
        'CT scalar formulation only; no CT stage/NOTE/readiness credit. Lab B5 and remaining placement/noncement claims B6.',
        'New B4 findings are read-only and correction-ineligible.'])
