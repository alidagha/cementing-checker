"""C05 partial fluid-train and configured Standalone Spacer comparisons."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from checker_parser import parse_docx, norm, FLUIDS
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
PREFLUSH_HEADERS = ['Item','Name','Material Type','lbs or gal','(lbs or gal) / bbl']


def visible_table(parsed,anchor,section,document):
    """Existing unique-table binding plus the B4 literal section/grid proof."""
    table=unique_table(parsed,anchor,section)
    if not table:return None
    loc=table[0]['locator'];body=document.element.body
    if loc['table_path'] or len({(r['locator']['row'],r['locator']['column']) for r in table})!=len(table):return None
    boundaries=[b for b in list(body)[:loc['body_block']] if b.tag==qn('w:p') and heading(text_of(b)) is not None]
    try:
        if not boundaries or heading(text_of(boundaries[-1]))!=section:return None
        if sum(b.tag==qn('w:p') and heading(text_of(b))==section for b in body)!=1:return None
        literal(boundaries[-1],document);literal(body[loc['body_block']],document)
    except ValueError:return None
    return table


def material_membership(findings,actual,expected,field,identity_column,role,proved):
    """Membership is proved separately; ambiguous rows never supply values."""
    if not proved:return
    counts=Counter(r[identity_column]['raw_text'] for r in actual);wanted=Counter(expected)
    for name in sorted(set(counts)|set(wanted)):
        if counts[name]==wanted[name]==1:continue
        matches=[r[identity_column] for r in actual if r[identity_column]['raw_text']==name]
        f=finding(matches[0] if matches else None,field,wanted[name],wanted[name],'',
            'Original source active/material row identities',numeric=False)
        f.update(fluid=role,material=name,result='DISCREPANCY',expected_count=wanted[name],reported_count=counts[name],
            reason='Missing/extra/duplicate independent source identity; no occurrence-order matching',read_only=True,correction_eligible=False)
        findings.append(f)


def compare_document(docx, operator):
    parsed = parse_docx(docx)
    if parsed['status'] == 'REJECTED':
        return {'status': 'INPUT_REJECTED', 'reason': parsed['error'], 'findings': []}
    try:
        source = request('fluids', operator)
    except (ValueError, TypeError) as error:
        return {'status': 'REFERENCE_INPUT_ERROR', 'reason': str(error), 'findings': [], 'records': parsed['records']}
    ref = source['reference']
    findings = [];document=Document(docx)
    table = visible_table(parsed, 'Fluids', 'fluids',document)
    candidates = [r for r in rows(table) if regular_columns(r)] if table else []
    headers = [r for r in candidates if [norm(c['raw_text']) for c in r] == [norm(x) for x in FLUID_HEADERS]]
    valid = candidates if len(headers) == 1 else []
    seen = []
    for name, values in ref['word_fluids'].items():
        matches = [r for r in valid if len(r) == 7 and r[0]['raw_text'] == name]
        row = matches[0] if len(matches) == 1 and all(c['association'] == name and c['association_state'] == 'EXPLICIT' for c in matches[0]) else None
        if row:
            seen.append((row[0]['locator']['row'], name))
        for col, key in ((1, 'material_name'), (2, 'density'), (3, 'volume'), (4, 'pump_rate'), (5, 'duration_str'), (6, 'cumul_time_str')):
            numeric = key == 'volume' and not (name=='Displacement Fluid' and str(values[key]).endswith('*'))
            record = row[col] if row and norm(row[col]['column_label'] or '') == norm(FLUID_HEADERS[col]) else None
            f = finding(record, 'fluid.' + key, values[key], ref['fluids'][name][key], '',
                'project_state.refresh_fluids / phase_10_procedure._word_quantity_context', numeric=numeric)
            f.update(fluid=name, unit={'density': 'lb/ft3', 'volume': 'bbl', 'pump_rate': 'bbl/min', 'duration_str': 'hr:mn', 'cumul_time_str': 'hr:mn'}.get(key, 'text'))
            findings.append(f)
    actual=[r for r in valid if len(r)==7 and r[0]['locator']['row']>headers[0][0]['locator']['row']] if valid else []
    material_membership(findings,actual,ref['order'],'fluid.row_membership',0,None,bool(valid))
    for name in ref['order']:
        matches=[r for r in actual if r[0]['raw_text']==name]
        f=finding(matches[0][0] if len(matches)==1 else None,'fluid.type',name,name,'',
            'project_state.refresh_fluids',numeric=False);f.update(fluid=name,read_only=True,correction_eligible=False);findings.append(f)
    printed = [r[0]['raw_text'] for r in actual]
    for name in set(printed) - set(ref['order']):
        record = next(r[0] for r in valid if r[0]['raw_text'] == name)
        f = finding(record, 'fluid.active_selection', 'inactive', 'inactive', 'identity', 'project_state.refresh_fluids', numeric=False)
        f.update(fluid=name, result='DISCREPANCY', reason='Printed canonical fluid is independently inactive')
        findings.append(f)
    order = [name for _, name in sorted(seen)]
    findings.append({'field': 'fluid.execution_order', 'locator': table[0]['locator'] if table else None,
        'section': 'fluids', 'slurry': None, 'raw_reported_text': printed,
        'source_rounded_expected': ref['order'], 'full_precision_expected': ref['order'], 'unit': 'ordered identities',
        'source_function': 'materials_db.HYDRAULIC_EXECUTION_ORDER / project_state.refresh_fluids',
        'result': ('MATCH' if printed==ref['order'] else 'DISCREPANCY') if valid and len(printed)==len(set(printed)) and set(printed)==set(ref['order']) else 'NOT_VERIFIABLE',
        'reason': 'Complete unique active-fluid rows required; not a program PASS', 'association_proof': 'One labeled Fluids table', 'delta': None, 'tolerance': None})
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
    from comparison_records import mud_system_spacer_document
    if mud_system_spacer_document(parsed):
        for f in findings:
            if f.get('field','').startswith('spacer.') or f.get('slurry')=='Spacer':
                f.update(result='NOT_VERIFIABLE',reason='Mud System Spacer comparison deferred to B8; no conventional substitution',read_only=True,correction_eligible=False)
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
