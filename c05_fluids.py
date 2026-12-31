"""C05 partial fluid-train and configured Standalone Spacer comparisons."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from checker_parser import parse_docx, norm, FLUIDS, identity
from comparison_records import ROOT, unique_table, rows, regular_columns, finding, finish
from engineering_source import request
from c02_engine import read_json
from docx import Document
from docx.oxml.ns import qn
from checker_parser import heading, text_of
from c10_corrections import literal

FLUID_HEADERS = ['Type', 'Name', 'Density (lb/ft3)', 'Volume (bbl)', 'Pump Rate (bbl/min)',
                 'Duration (hr:mn)', 'Cumulated Time (hr:mn)']
SPACER_HEADERS = ['Item', 'Name', 'Material Type', 'lbs or gal', 'lbs / bbl or gal / bbl', 'lbs or gal (with dead Vol.)']
MUD_SPACER_HEADERS = ['Item','Name','Material Type','Lbs or gal or bbl','(lbs or gal) / bbl']
PREFLUSH_HEADERS = ['Item','Name','Material Type','lbs or gal','(lbs or gal) / bbl']


def visible_table(parsed,anchor,section,document):
    """Existing unique-table binding plus the B4 literal section/grid proof."""
    table=unique_table(parsed,anchor,section)
    if anchor == 'Pre Flush Data' and section == 'preflush':
        from comparison_records import tables
        matches = [t for t in tables(parsed) if t[0]['section'] == section
                   and t[0]['table_anchor'] in ('Pre Flush Data', 'Preflush Data', 'preflush Data')]
        table = matches[0] if len(matches) == 1 else None
    spacer_section=anchor in ('Spacer Data','Spacer Additives Data') and section=='preflush'
    if not table and spacer_section:
        from comparison_records import tables
        candidates=[t for t in tables(parsed) if t[0]['table_anchor']==anchor
            and t[0]['section']=='unknown' and norm(t[0].get('heading') or '')==norm('VI. Spacer Program')]
        if len(candidates)!=1:return None
        table=candidates[0]
    if not table:return None
    loc=table[0]['locator'];body=document.element.body
    if loc['table_path'] or len({(r['locator']['row'],r['locator']['column']) for r in table})!=len(table):return None
    def boundary(element, *, strict=False):
        text=text_of(element)
        if spacer_section and norm(text)==norm('VI. Spacer Program'):return 'preflush'
        return heading(text) or ('unknown' if strict and re.match(r'^\s*[IVX]+\.',text,re.I) else None)
    preceding=[b for b in list(body)[:loc['body_block']] if b.tag==qn('w:p')]
    boundaries=[b for b in preceding if boundary(b) is not None]
    source_title=spacer_section and bool(boundaries) and norm(text_of(boundaries[-1]))==norm('VI. Spacer Program')
    if table[0]['section']!=section and not source_title:return None
    if source_title:
        boundaries=[b for b in preceding if boundary(b,strict=True) is not None]
    try:
        if not boundaries or boundary(boundaries[-1])!=section:return None
        if sum(b.tag==qn('w:p') and boundary(b)==section for b in body)!=1:return None
        element=body[loc['body_block']]
        literal(boundaries[-1],document);literal(element,document)
        if anchor=='Pre Flush Data' and table[0]['table_anchor']!='Pre Flush Data':
            grid=element.find(qn('w:tblGrid')); rr=rows(table)
            if (grid is None or len(grid)!=5 or not rr or len(rr[0])!=1 or rr[0][0]['locator']['column_span']!=5
                    or sum(regular_columns(row) and [norm(c['raw_text']) for c in row]==[norm(v) for v in PREFLUSH_HEADERS]
                           for row in rr)!=1):
                return None
        if source_title:
            ends=[b for b in list(body)[loc['body_block']+1:] if b.tag==qn('w:p') and boundary(b,strict=True) is not None]
            if not ends or norm(text_of(ends[0]))!=norm('VII. Laboratory Report'):return None
            if sum(b.tag==qn('w:p') and heading(text_of(b))=='lab' for b in body)!=1:return None
            literal(ends[0],document)
    except ValueError:return None
    return table


def material_membership(findings,actual,expected,field,identity_column,role,proved, row_identity=None, *, complete=True):
    """Membership is proved separately; ambiguous rows never supply values."""
    if not proved:return
    label = row_identity or (lambda row: row[identity_column]['raw_text'])
    counts=Counter(label(r) for r in actual);wanted=Counter(expected)
    for name in sorted(set(counts)|set(wanted)):
        if counts[name]==wanted[name]==1 or (not complete and counts[name]==0):continue
        matches=[r[identity_column] for r in actual if label(r)==name]
        f=finding(matches[0] if matches else None,field,wanted[name],wanted[name],'',
            'Original source active/material row identities',numeric=False)
        f.update(fluid=role,material=name,result='DISCREPANCY',expected_count=wanted[name],reported_count=counts[name],
            reason='Missing/extra/duplicate independent source identity; no occurrence-order matching',read_only=True,correction_eligible=False)
        findings.append(f)


def compare_document(docx, operator):
    parsed = parse_docx(docx)
    if parsed['status'] == 'REJECTED':
        return {'status': 'INPUT_REJECTED', 'reason': parsed['error'], 'findings': []}
    from comparison_records import spacer_claim_route
    document=Document(docx);blocked=spacer_claim_route(parsed,operator,document)
    try:
        source = request('fluids', operator, **({'exclude_spacer':True} if blocked else {}))
    except (ValueError, TypeError) as error:
        return {'status': 'REFERENCE_INPUT_ERROR', 'reason': str(error), 'findings': [], 'records': parsed['records']}
    ref = source['reference']
    findings = [];document=Document(docx)
    table = visible_table(parsed, 'Fluids', 'fluids',document)
    candidates = [r for r in rows(table) if regular_columns(r)] if table else []
    headers = [r for r in candidates if [norm(c['raw_text']) for c in r] == [norm(x) for x in FLUID_HEADERS]]
    valid = candidates if len(headers) == 1 else []
    def fluid_identity(row):
        raw = row[0]['raw_text']
        if raw == 'Preflush' and all(c['association'] is None
                and c['association_state']=='NOT_VERIFIABLE' for c in row):
            return 'Pre Flush'
        names = [raw] if raw in FLUIDS else identity(raw, fluid_row=True) if raw.endswith(' Slurry') else []
        if len(names)==1 and all(c['association']==names[0] and c['association_state']=='EXPLICIT' for c in row):
            return names[0]
        return None

    physical_rows = [r for r in valid if len(r) == 7
                     and r[0]['locator']['row'] > headers[0][0]['locator']['row']]
    table_element=document.element.body[table[0]['locator']['body_block']] if valid else None
    xml_rows=table_element.findall(qn('w:tr')) if valid else []
    grid=table_element.find(qn('w:tblGrid')) if valid else None
    unsupported={qn('w:'+k) for k in ('gridBefore','gridAfter','vMerge','hMerge','gridSpan')}
    by_row={}
    for row in physical_rows:
        index=row[0]['locator']['row']
        by_row[index]=(fluid_identity(row) if grid is not None and len(grid)==7
                       and not any(n.tag in unsupported for n in xml_rows[index].iter()) else None)

    def proved_type(row):
        return by_row[row[0]['locator']['row']]

    # The XML row count catches malformed rows omitted by structural grouping.
    complete=bool(valid) and all(by_row.get(n) is not None
                                for n in range(headers[0][0]['locator']['row']+1,len(xml_rows)))
    for name, values in ref['word_fluids'].items():
        matches = [r for r in physical_rows if proved_type(r) == name]
        row = matches[0] if len(matches) == 1 else None
        for col, key in ((1, 'material_name'), (2, 'density'), (3, 'volume'), (4, 'pump_rate'), (5, 'duration_str'), (6, 'cumul_time_str')):
            if blocked and key in ('duration_str','cumul_time_str'):continue
            numeric = key == 'volume' and not (name=='Displacement Fluid' and str(values[key]).endswith('*'))
            record = row[col] if row and norm(row[col]['column_label'] or '') == norm(FLUID_HEADERS[col]) else None
            train_unproved = key == 'cumul_time_str' and not complete
            f = finding(None if train_unproved else record, 'fluid.' + key,
                None if train_unproved else values[key], None if train_unproved else ref['fluids'][name][key], '',
                'project_state.refresh_fluids / phase_10_procedure._word_quantity_context', numeric=numeric)
            if train_unproved:
                f.update(reason='Cumulative time requires a proved printed fluid train',
                         source_rounded_expected=None)
                if record:
                    f.update(locator=record['locator'],section=record['section'],
                             raw_reported_text=record['raw_text'],reported_state=record['value_state'])
            f.update(fluid=name, unit={'density': 'lb/ft3', 'volume': 'bbl', 'pump_rate': 'bbl/min', 'duration_str': 'hr:mn', 'cumul_time_str': 'hr:mn'}.get(key, 'text'))
            findings.append(f)
    resolved = [r for r in physical_rows if proved_type(r) is not None]
    actual = [r for r in resolved if not (blocked and proved_type(r) == 'Spacer')]
    material_membership(findings,actual,ref['order'],'fluid.row_membership',0,None,bool(valid),
        proved_type,complete=complete)
    for row in physical_rows:
        if proved_type(row) is None:
            f=finding(row[0],'fluid.row_membership','',None,'identity',
                'Original source active fluid identities',numeric=False)
            f.update(result='NOT_VERIFIABLE',reason='Printed fluid role is unknown or not physically proved',
                     read_only=True,correction_eligible=False)
            findings.append(f)
    for name in ref['order']:
        matches=[r for r in actual if proved_type(r)==name]
        f=finding(matches[0][0] if len(matches)==1 else None,'fluid.type',name,name,'',
            'project_state.refresh_fluids',numeric=False)
        if len(matches)==1 and matches[0][0]['raw_text']!=name:
            f.update(result='MATCH', reason='Exact supported printed fluid type; partial finding only')
        f.update(fluid=name,read_only=True,correction_eligible=False);findings.append(f)
    printed = [r[0]['raw_text'] for r in physical_rows if not (blocked and proved_type(r)=='Spacer')]
    semantic_order = [proved_type(r) for r in actual]
    for name in {proved_type(r) for r in resolved} - set(operator['fluids']):
        record = next(r[0] for r in resolved if proved_type(r) == name)
        f = finding(record, 'fluid.active_selection', 'inactive', 'inactive', 'identity', 'project_state.refresh_fluids', numeric=False)
        f.update(fluid=name, result='DISCREPANCY', reason='Proved printed fluid is independently inactive')
        findings.append(f)
    findings.append({'field': 'fluid.execution_order', 'locator': table[0]['locator'] if table else None,
        'section': 'fluids', 'slurry': None, 'raw_reported_text': printed,
        'source_rounded_expected': ref['order'], 'full_precision_expected': ref['order'], 'unit': 'ordered identities',
        'source_function': 'materials_db.HYDRAULIC_EXECUTION_ORDER / project_state.refresh_fluids',
        'result': ('MATCH' if semantic_order==ref['order'] else 'DISCREPANCY') if complete and len(semantic_order)==len(set(semantic_order)) and set(semantic_order)==set(ref['order']) else 'NOT_VERIFIABLE',
        'reason': 'Complete unique active-fluid rows required; not a program PASS', 'association_proof': 'One labeled Fluids table', 'delta': None, 'tolerance': None})
    if blocked:
        findings[-1].update(result='NOT_VERIFIABLE',source_rounded_expected=None,full_precision_expected=None,reason='Complete train order withheld at Spacer system boundary')
    if ref['spacer']:
        s = ref['spacer']
        table = visible_table(parsed, 'Spacer Additives Data', 'preflush',document)
        candidates = [r for r in rows(table) if regular_columns(r)] if table else []
        headers = [r for r in candidates if [norm(c['raw_text']) for c in r] == [norm(x) for x in SPACER_HEADERS]]
        valid = candidates if len(headers) == 1 else []
        material_rows=[r for r in valid if len(r)==6 and r[0]['locator']['row']>headers[0][0]['locator']['row']] if valid else []
        material_membership(findings,material_rows,[m['name'] for m in s['recipe']['materials']],
            'spacer.row_membership',1,'Spacer',bool(valid))
        for material,display in zip(s['recipe']['materials'],s['rows']):
            matches=[r for r in material_rows if r[1]['raw_text']==material['name']]
            row=matches[0] if len(matches)==1 else None
            for col,key in ((0,'Item'),(1,'Name'),(2,'Material Type')):
                f=finding(row[col] if row else None,'spacer.'+key.lower().replace(' ','_'),display[key],display[key],'',
                    'standalone_spacer.field_rows',numeric=False);f.update(material=material['name'],read_only=True,correction_eligible=False);findings.append(f)
        for material, display in zip(s['recipe']['materials'], s['rows']):
            matches = [r for r in valid if len(r) == 6 and r[1]['raw_text'] == material['name'] and r[2]['raw_text'] == material['material_type']]
            row = matches[0] if len(matches) == 1 and all(c['association'] == 'Spacer' and c['association_state'] == 'EXPLICIT' for c in matches[0]) else None
            for col, key in ((3, 'base'), (5, 'gross')):
                expected = display[SPACER_HEADERS[col] if col == 3 else 'lbs or gal\n(with dead Vol.)']
                record = row[col] if row and norm(row[col]['column_label'] or '') == norm(SPACER_HEADERS[col]) else None
                f = finding(record, 'spacer.' + key, expected.removesuffix(' ' + material['unit']), material[key], material['unit'],
                    'standalone_spacer.formulation_from_state / calculate_spacer / field_rows')
                f['material'] = material['name']
                findings.append(f)
            # The original Word builder omits lb/bbl in powder cells, while
            # retaining gal/bbl for liquids. The wrapper returns that projection.
            dose_display = display.get(SPACER_HEADERS[4])
            dose_unit = material['unit'] + '/bbl'
            suffix = ' gal/bbl' if material['unit'] == 'gal' else ''
            proven = material['unit'] in ('lb', 'gal') and isinstance(dose_display, str) and re.fullmatch(
                r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)' + re.escape(suffix), dose_display)
            record = row[4] if proven and row and norm(row[4]['column_label'] or '') == norm(SPACER_HEADERS[4]) else None
            expected_dose = dose_display.removesuffix(suffix) if proven and suffix else dose_display if proven else ''
            f = finding(record, 'spacer.dose', expected_dose, material['dose'], suffix.strip(),
                'standalone_spacer.field_rows / phase_10_procedure.build_master_context')
            f.update(material=material['name'], unit=dose_unit, source_display=dose_display)
            if not proven:
                f['reason'] = 'Source dosage display grammar or unit is unproved'
            findings.append(f)
        # Only a directly adjacent, unique source-pattern NOTE belongs to this table.
        notes = []
        if table and len(headers) == 1:
            end = max(r['source_order'] for r in table)
            following = [r for r in parsed['records'] if r['source_order'] > end and r['raw_text'].strip()]
            for r in following:
                if r['locator'].get('table') is not None:
                    break
                if re.fullmatch(r'NOTE \d+: Mix above Additives in .+ bbl Fresh Water at .+\.', r['raw_text']):
                    notes.append(r)
                else:
                    break
        note = notes[0] if len(notes) == 1 and notes[0]['section'] == 'preflush' else None
        match = re.fullmatch(r'NOTE \d+: Mix above Additives in (.+) bbl Fresh Water at (.+)\.', note['raw_text']) if note else None
        expected = re.fullmatch(r'Mix above Additives in (.+) bbl Fresh Water at (.+)\.', s['recipe']['note'])
        for field, raw, value, full, unit, numeric in (
            ('spacer.preparation_water', match[1] if match else None, expected[1], s['recipe']['water_total_bbl'], 'bbl', True),
            ('spacer.tank', match[2] if match else None, s['tank'], s['tank'], 'text', False)):
            record = dict(note, raw_text=raw) if match else None
            f = finding(record, field, value, full, '', 'standalone_spacer.formulation_from_state / phase_10_procedure.build_ordered_notes',
                tolerance=1 if numeric else 0, numeric=numeric, reason='Unique immediately following Spacer NOTE; independent source-validated tank')
            f.update(unit=unit, raw_reported_text=note['raw_text'] if note else None)
            findings.append(f)
    for role,anchor,values in [('Spacer','Spacer Additives Data',ref['spacer']),('Pre Flush','Pre Flush Data',ref.get('preflush'))]:
        if not values:continue
        table=visible_table(parsed,anchor,'preflush',document);rr=rows(table) if table else []
        labels=[r for r in rr if len(r)==4 and [c['raw_text'] for c in (r[0],r[2])]==['Volume','Weight']
            and [c['locator']['column'] for c in r]==[0,2,3,4]]
        pair=labels[0] if len(labels)==1 else None
        for col,key,value,unit in ((1,'volume',values['volume_display'] if role=='Spacer' else values['volume'],'bbl'),
                (3,'density',values['density_display'] if role=='Spacer' else values['weight'],'pcf')):
            f=finding(pair[col] if pair else None,('spacer.' if role=='Spacer' else 'preflush.')+key,value,value,unit,
                'Original source Section VI Word projection');f.update(fluid=role,read_only=True,correction_eligible=False);findings.append(f)
        if role!='Pre Flush':continue
        headers=[r for r in rr if regular_columns(r) and [norm(c['raw_text']) for c in r]==[norm(h) for h in PREFLUSH_HEADERS]]
        actual=[r for r in rr if len(r)==5 and regular_columns(r) and r[0]['locator']['row']>headers[0][0]['locator']['row']] if len(headers)==1 else []
        material_membership(findings,actual,[r['Name'] for r in values['rows']],'preflush.row_membership',1,role,len(headers)==1)
        for expected in values['rows']:
            # C01R retains no slurry association for this dedicated five-column
            # title. Its unique visible source title/header prove this role here.
            matches=[r for r in actual if r[1]['raw_text']==expected['Name'] and all(c['association'] in (None,'Pre Flush') for c in r)]
            row=matches[0] if len(matches)==1 else None
            for col,key in enumerate(('Item','Name','Material Type','amount','ratio')):
                value=str(expected[key]);f=finding(row[col] if row else None,'preflush.'+key.lower().replace(' ','_'),value,value,'',
                    'project_state.refresh_preflush / phase_10_procedure.build_master_context',numeric=False)
                f.update(fluid=role,material=expected['Name'],read_only=True,correction_eligible=False,
                    association_proof='Unique visible Pre Flush Data title, source five-column header and unique material row');findings.append(f)
                if key=='ratio' and value=='-' and row and row[col]['value_state']=='DASH':
                    f.update(result='MATCH',reason='Source-defined absent ratio literal; not a measured zero',reference_kind='SOURCE_NOT_APPLICABLE_LITERAL')
    if 'Pre Flush' in ref['order'] and not ref.get('preflush'):
        f=finding(None,'preflush.reference',None,None,'','project_state.refresh_preflush',numeric=False)
        f.update(fluid='Pre Flush',reference_state='MISSING_INDEPENDENT_CONFIGURATION',read_only=True,correction_eligible=False,
            reason='Independent Pre Flush type and applicable multipliers absent; fluid-train claims remain independently available')
        findings.append(f)
    if blocked:
        findings.append(dict(field='spacer.system_boundary',locator=None,result='NOT_VERIFIABLE',
            reason=blocked,source_rounded_expected=None,full_precision_expected=None,delta=None,
            read_only=True,correction_eligible=False))
    if ref.get('mud_system_spacer'):
        values=ref['mud_system_spacer'];table=visible_table(parsed,'Spacer Data','preflush',document)
        rr=rows(table) if table else []
        labels=[r for r in rr if len(r)==4 and [c['raw_text'] for c in (r[0],r[2])]==['Volume','Weight']
            and [c['locator']['column'] for c in r]==[0,2,3,4]]
        pair=labels[0] if len(labels)==1 else None
        for col,key,value,unit in ((1,'volume',values['volume'],'bbl'),(3,'density',values['weight'],'pcf')):
            f=finding(pair[col] if pair else None,'mud_system_spacer.'+key,value,values['recipe']['volume_bbl' if key=='volume' else 'density_pcf'],unit,'Original source Mud System report projection')
            f.update(fluid='Spacer',read_only=True,correction_eligible=False);findings.append(f)
        headers=[row for row in rr if regular_columns(row) and [norm(c['raw_text']) for c in row]==[norm(h) for h in MUD_SPACER_HEADERS]]
        actual=[row for row in rr if len(row)==5 and regular_columns(row) and row[0]['locator']['row']>headers[0][0]['locator']['row']] if len(headers)==1 else []
        material_membership(findings,actual,[row['Name'] for row in values['rows']],'mud_system_spacer.row_membership',1,'Spacer',bool(headers))
        for item,expected in enumerate(values['rows'],1):
            matches=[row for row in actual if row[1]['raw_text']==expected['Name'] and all(c['association'] in (None,'Spacer') for c in row)]
            row=matches[0] if len(matches)==1 else None
            for col,key in enumerate(('Item','Name','Material Type','amount','ratio')):
                value=str(item) if key=='Item' else expected[key]
                f=finding(row[col] if row else None,'mud_system_spacer.'+key.lower().replace(' ','_'),value,value,'',
                    'standalone_spacer.mud_system_formulation / original report display',numeric=False)
                f.update(fluid='Spacer',material=expected['Name'],read_only=True,correction_eligible=False)
                if key=='amount':f['full_precision_expected']=values['recipe']['required_mud_bbl' if expected['Name']=='Mud' else 'required_thinner_lb']
                if key=='ratio' and expected['Name']=='Magneset Thinner':f['full_precision_expected']=operator['spacer_system_config']['thinner_dose']
                if key=='ratio' and value=='-' and row and row[col]['value_state']=='DASH':
                    f.update(result='MATCH',reason='Source-defined nonapplicability literal; never zero',reference_kind='SOURCE_NOT_APPLICABLE_LITERAL')
                findings.append(f)
    if ref.get('mud_system_spacer'):
        for f in findings:
            if f.get('fluid')=='Spacer' or f.get('slurry')=='Spacer':f.update(read_only=True,correction_eligible=False)
    return finish(parsed, source, findings, [
        'PARTIAL only: optional fluids follow source applicability; no mandatory Pre Flush/Spacer/Diesel',
        'Operational Spacer Ahead/Behind have no independent chemical recipe; no unprinted total-time slot is invented',
        'Only source-proved Spacer dosage columns are compared; measured Lab remains unverified; no inverse solve or Word editing'])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('operator_json'); ap.add_argument('docx')
    args = ap.parse_args()
    try:
        path = Path(args.operator_json).resolve(strict=True)
        if not path.is_relative_to(ROOT):
            raise ValueError('Operator input outside runtime')
        result = compare_document(args.docx, read_json(path.read_text()))
    except (ValueError, OSError, TypeError) as error:
        result = {'status': 'REFERENCE_INPUT_ERROR', 'reason': str(error), 'findings': []}
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0 if result['status'] == 'PARTIAL_FINDINGS_ONLY' else 2


if __name__ == '__main__':
    raise SystemExit(main())
