"""Small shared structural helpers; raw C01R records are always retained."""
from collections import Counter, defaultdict
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'c02'))
from c02_compare import assess, number
from checker_parser import parse_docx, norm
from c02_engine import SOURCE_SHA


def tables(parsed):
    groups = defaultdict(list)
    for record in parsed['records']:
        loc = record['locator']
        if loc.get('table') is not None:
            groups[(loc['body_block'], loc['table'], tuple(loc['table_path']))].append(record)
    return list(groups.values())


def rows(table):
    grouped = defaultdict(lambda: defaultdict(list))
    for record in table:
        grouped[record['locator']['row']][record['locator']['column']].append(record)
    # A multi-paragraph cell is ambiguous, never silently concatenated to a scalar.
    return [list(v[0] for _, v in sorted(cells.items()))
            for _, cells in sorted(grouped.items()) if all(len(v) == 1 for v in cells.values())]


def regular_columns(row):
    """A scalar header proves units only on the same unmerged physical grid."""
    return all(c['locator']['column'] == i and c['locator']['column_span'] == 1 for i, c in enumerate(row))


def unique_table(parsed, anchor, section):
    found = [t for t in tables(parsed) if t[0]['table_anchor'] == anchor and t[0]['section'] == section]
    return found[0] if len(found) == 1 else None


def finding(record, field, expected, raw_expected, unit, function, tolerance=0, numeric=True, reason='Exact semantic table/header/row identity'):
    result = {'field': field, 'locator': record['locator'] if record else None,
        'section': record['section'] if record else None, 'slurry': record['association'] if record else None,
        'association_proof': reason, 'raw_reported_text': record['raw_text'] if record else None,
        'unit': unit, 'source_rounded_expected': str(expected), 'full_precision_expected': raw_expected,
        'source_function': function, 'source_sha': SOURCE_SHA, 'tolerance': str(tolerance),
        'result': 'NOT_VERIFIABLE', 'reported_state': 'MISSING', 'delta': None,
        'reason': 'Missing, duplicate, split-cell or ambiguous identity/header'}
    if record is not None:
        if numeric:
            result.update(assess(record['raw_text'], unit, expected, tolerance))
        else:
            raw = record['raw_text']
            _, state = number(raw, '')
            if not raw.strip() or state in ('DASH', 'NA_PRINTED'):
                result.update(reported_state=state)
            else:
                result.update(result='MATCH' if norm(raw) == norm(str(expected)) else 'DISCREPANCY',
                    reported_state=record['value_state'], reason='Source display equivalence; partial finding only')
    return result


def spacer_claim_route(parsed, operator, document):
    """Word is an untrusted claim; independent selection alone chooses a system."""
    from c05_fluids import visible_table, SPACER_HEADERS, MUD_SPACER_HEADERS
    op=operator if isinstance(operator,dict) else {};fluids=op.get('fluids',{})
    mud='spacer_system_config' in op
    # A title is grounds to withhold an ambiguous claim, not evidence of its system.
    alternative=any(r.get('raw_text')=='Spacer Data' for r in parsed['records'])
    conventional=any(r.get('raw_text')=='Spacer Additives Data' for r in parsed['records'])
    if 'Spacer' not in fluids:
        return 'Independent Spacer inactive' if alternative or conventional else None
    if mud and 'standalone_spacer' in op:return 'Conflicting independent Spacer systems'

    def proves(title, headers):
        table=visible_table(parsed,title,'preflush',document)
        if table is None:
            return False
        from docx.oxml.ns import qn
        element=document.element.body[table[0]['locator']['body_block']]
        grid=element.find(qn('w:tblGrid'))
        physical=element.findall(qn('w:tr'))
        width=len(headers); rr=rows(table)
        if (grid is None or len(grid)!=width or any(c.tag!=qn('w:gridCol') for c in grid)
                or not rr or len(rr[0])!=1 or rr[0][0]['locator']['column_span']!=width
                or rr[0][0]['raw_text']!=title):
            return False
        matches=[row for row in rr if regular_columns(row)
                 and [norm(c['raw_text']) for c in row]==[norm(h) for h in headers]]
        forbidden={qn('w:'+n) for n in ('gridBefore','gridAfter','vMerge','hMerge','gridSpan')}
        return len(matches)==1 and not any(
            n.tag in forbidden for n in physical[matches[0][0]['locator']['row']].iter())

    if alternative and not mud:
        if proves('Spacer Data',MUD_SPACER_HEADERS):
            return 'Mud System Word claim conflicts with independent conventional selection'
        return 'Spacer Word layout or system unproved; dependent claims withheld'
    if mud and conventional:
        if proves('Spacer Additives Data',SPACER_HEADERS):
            return 'Conventional or mixed Word claim conflicts with independent Mud System'
        return 'Spacer Word layout or system unproved; dependent claims withheld'
    if not mud and 'standalone_spacer' not in op:return None
    anchor='Spacer Data' if mud else 'Spacer Additives Data'
    if not proves(anchor,MUD_SPACER_HEADERS if mud else SPACER_HEADERS):
        return 'Missing, duplicate, hidden or ambiguous physical Spacer title/header/grid'
    return None


def owner_excluded_hardware(record):
    """Owner scope applies to equipment claims, never the whole well section."""
    return (record.get('table_anchor') == 'Tubular and Casing Hardware'
            or str(record.get('field', '')).startswith('hardware.'))


def finish(parsed, source, findings, limitations):
    findings = [f for f in findings if not owner_excluded_hardware(f)]
    excluded = [dict(record, scope_classification='EXCLUDED_BY_OWNER_SCOPE',
        scope_reason='Tubular and Casing Hardware Word claims are outside Checker scope')
        for record in parsed['records'] if owner_excluded_hardware(record)]
    mapped = {str(f['locator']) for f in findings if f['locator'] is not None and f['result'] in ('MATCH', 'DISCREPANCY')}
    for f in findings:
        f.update(source_document_sha256=parsed['source_document_sha256'], parser_schema=parsed['schema_version'], source_sha=SOURCE_SHA)
    return {'status': 'PARTIAL_FINDINGS_ONLY', 'source_document_sha256': parsed['source_document_sha256'],
        'parser_schema': parsed['schema_version'], 'reference': source, 'findings': findings,
        'summary': dict(Counter(f['result'] for f in findings)), 'records': parsed['records'],
        'excluded_records': excluded,
        'unverified_record_orders': [r['source_order'] for r in parsed['records'] if not owner_excluded_hardware(r) and str(r['locator']) not in mapped],
        'limitations': limitations}
