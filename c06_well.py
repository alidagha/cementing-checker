"""C06 Temperature claims and independent source equipment/geometry prerequisites."""
import argparse
from collections import Counter
import json
from pathlib import Path

from checker_parser import parse_docx, norm
from comparison_records import ROOT, unique_table, rows, regular_columns, number, finding, finish
from engineering_source import request, HARDWARE_FIELDS
from c02_engine import read_json

HW_HEADERS = ['Description', 'MD', 'Size', 'ID', 'Joint', 'Weight', 'Grade', 'Collapse', 'Burst']
HW_UNITS = ['', 'm', 'in', 'in', 'm', 'lb/ft', '-', 'psi', 'psi']
TEMP_HEADERS = ['MD (m)', 'TVD (m)', 'BHST (degF)', 'Gradient (degF/100ft)']


def compare_document(docx, operator):
    parsed = parse_docx(docx)
    if parsed['status'] == 'REJECTED':
        return {'status': 'INPUT_REJECTED', 'reason': parsed['error'], 'findings': []}
    try:
        source = request('well', operator)
    except (ValueError, TypeError) as error:
        return {'status': 'REFERENCE_INPUT_ERROR', 'reason': str(error), 'findings': [], 'records': parsed['records']}
    ref = source['reference']; findings = []
    # Equipment is an independent source prerequisite, never a Word comparison target.
    if ref['well']:
        from c05_fluids import visible_table
        from docx import Document
        table = visible_table(parsed, 'Temperature', 'geothermal',Document(docx))
        candidates = [r for r in rows(table) if regular_columns(r)] if table else []
        headers = [r for r in candidates if [norm(c['raw_text']) for c in r] == [norm(x) for x in TEMP_HEADERS]]
        data = [r for r in candidates if len(r) == 4 and len(headers) == 1 and r[0]['locator']['row'] > headers[0][0]['locator']['row']]
        row = data[0] if len(data) == 1 else None
        for col, key in enumerate(('geo_md', 'geo_tvd', 'bhst', 'geo_gradient')):
            f = finding(row[col] if row else None, 'well.' + key, ref['well']['display'][key], ref['well']['full_precision'][key], '',
                'well_profile.resolve_well_profile; phase_10_procedure.build_master_context temperature projection')
            f['unit'] = ('m', 'm', 'degF', 'degF/100ft')[col]
            findings.append(f)
    geometry = ref['geometry']
    findings.append({'field': 'geometry.reference', 'locator': None, 'section': 'hardware', 'slurry': None,
        'raw_reported_text': None, 'reported_state': 'NO_DIRECT_WORD_MAPPING', 'unit': 'source model units',
        'source_function': 'cement_chart_model.resolve_chart_geometry / interval_volume / resolve_cement_placement',
        'source_rounded_expected': None, 'full_precision_expected': geometry, 'delta': None, 'tolerance': None,
        'result': geometry['status'], 'association_proof': 'Independent job, explicit Hardware/target/excess and client volume only',
        'reason': geometry.get('reason', 'Full annular capacity is informational, not required client volume; client volumes control source placement, never geometry-based automatic FAIL')})
    findings.append({'field': 'job.word_identity', 'locator': None, 'section': None, 'slurry': None,
        'raw_reported_text': None, 'reported_state': 'EXCLUDED_COVER', 'unit': 'canonical job identity',
        'source_function': 'materials_db.JOB_TYPES / cement_chart_model.CHART_JOBS',
        'source_rounded_expected': operator['job_type'], 'full_precision_expected': operator['job_type'],
        'delta': None, 'tolerance': None, 'result': 'NOT_VERIFIABLE', 'association_proof': 'Independent job only',
        'reason': 'C01R excludes the cover job label; support matrix is not a Word job-match or fifteen-job UAT'})
    return finish(parsed, source, findings, [
        'Tubular and Casing Hardware Word claims are EXCLUDED_BY_OWNER_SCOPE; raw records retained',
        'Geometry, capacity and placement are independent informational projections; no client-volume replacement or inverse formulation',
        'Plug/Squeeze/CT chart paths unsupported; CT setting depth uses its separate source authority',
        'Placement prose/overrides, running instructions, excluded surveys/centralizers/charts and full 15-job goldens remain unverified'])


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('operator_json');ap.add_argument('docx');args=ap.parse_args()
    try:
        p=Path(args.operator_json).resolve(strict=True)
        if not p.is_relative_to(ROOT):raise ValueError('Operator input outside runtime')
        result=compare_document(args.docx,read_json(p.read_text()))
    except (ValueError, OSError, TypeError) as error:
        result={'status':'REFERENCE_INPUT_ERROR','reason':str(error),'findings':[]}
    print(json.dumps(result,indent=2,sort_keys=True,allow_nan=False))
    return 0 if result['status']=='PARTIAL_FINDINGS_ONLY' else 2


if __name__=='__main__':raise SystemExit(main())
