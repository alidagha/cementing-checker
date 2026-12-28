"""Independent identity/evidence invariants; inventory is never Golden admission."""
import ast
import copy
import hashlib
import json
import re
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JOBS = ['CSG 30"', 'CSG 24"', 'CSG 20"', 'CSG 18 5/8"', 'CSG 13 3/8"', 'CSG 9 5/8"', 'CSG 7"', 'LNR 7"', 'LNR 5"', 'LNR 4 1/2"', 'CMT PLUG', 'CMT PLUG WITH CT', 'CMT SQUEEZE', 'TIE BACK LNR 7"', 'TIE BACK LNR 5"', 'TIE BACK LNR 4 1/2"']
JIDS = [f'J{i:02}' for i in range(1, 17)]
XIDS = [f'X{i:02}' for i in range(1, 23)]
PIN = 'a7f356118ac3e633cf2c891c5423f32e42308ab4'
TEMPLATE = 'e0f45b26f4dcb416b8e32c3c4d49bcb6b0c85f7449c4110ca47ebd09c269fd71'


def ledger():
    return json.loads((ROOT / 'docs/coverage/claim-coverage-ledger.v1.json').read_text())


def unique(values):
    assert len(values) == len(set(values)), 'duplicate identity'


def validate(d, check_files=False):
    assert [j['case_id'] for j in d['jobs']] == JIDS
    assert [j['job_type'] for j in d['jobs']] == JOBS
    assert [x['case_id'] for x in d['cross_cases']] == XIDS
    b = d['baseline']
    assert b['source_commit'] == PIN and b['template_sha256'] == TEMPLATE
    assert b['template_blob'] == '038e5891bfe0cc1e6664e8e015cbd0c512073675'
    assert (b['source_files'], b['accepted_files'], b['dependency_pins']) == (176, 11, 51)
    cs = d['claims']; ids = [c['claim_id'] for c in cs]; unique(ids); ids = set(ids)
    for j in d['jobs']:
        assert j['golden_status'] == 'NOT_RUN'
        assert set(j['acceptance_A_H']) == set('ABCDEFGH')
        assert set(j['acceptance_A_H'].values()) == {'NOT_RUN'}
        assert set(j['claim_ids']) == ids
    for x in d['cross_cases']:
        assert x['authentic_golden_status'] == 'NOT_RUN'
        assert set(x['claim_ids']) <= ids and x['claim_ids']
    cells = d['job_cross_case_matrix']
    pairs = [(c['job_id'], c['case_id']) for c in cells]; unique(pairs)
    assert set(pairs) == {(j, x) for j in JIDS for x in XIDS}
    families = {x['case_id']: set(x['claim_ids']) for x in d['cross_cases']}
    for c in cells:
        assert c['applicability'] in ('APPLICABLE', 'EXCLUDED', 'UNKNOWN_WITH_REASON')
        assert c['reason'] and c['owner'] and c['next_proof']
        assert c['golden_status'] == 'NOT_RUN' and c['verified_claim_credit'] == 0
        assert set(c['claim_ids']) <= ids
        # Applicability inventory retains its own family, never another case's proof.
        assert set(c['claim_ids']) == families[c['case_id']]
        if c['applicability'] == 'UNKNOWN_WITH_REASON':
            assert c['evidence_maturity'] == 'BLOCKED'
        if c['applicability'] == 'EXCLUDED':
            assert c['evidence_maturity'] == 'NOT_RUN'
        if c['case_id'] == 'X20':
            assert c['applicability'] == 'EXCLUDED'
    for c in cs:
        if c['claim_id'].startswith('C06.hardware.') or c['correction']['eligibility']=='EXCLUDED_BY_OWNER_SCOPE':
            assert c['applicability']['state']=='EXCLUDED'
            assert 'EXCLUDED_BY_OWNER_SCOPE' in c['ambiguity_or_exclusion_reason']
            assert c['evidence_maturity']=='NOT_RUN' and c['checker'] is None and not c['component_tests']
        assert c['claim_evaluation'] == 'NOT_RUN' and c['golden_status'] == 'NOT_RUN'
        assert c['verified_claim_credit'] == 0 and c['word']['instance_physical_proof'] is False
        assert c['ambiguity_or_exclusion_reason'] and all(c['blocker'].values())
        assert c['applicability']['jobs'] == JIDS and c['applicability']['reason']
        assert c['cross_cases'] and set(c['cross_cases']) <= set(XIDS)
        assert set(c['dependencies']) <= ids and c['claim_id'] not in c['dependencies']
        assert c['evidence_maturity'] in ('COMPONENT_VERIFIED', 'PARTIAL', 'BLOCKED', 'NOT_RUN')
        if c['source'] and c['checker']:
            assert c['source']['origin'] == 'pinned_source'
            assert c['checker']['origin'] == 'checker'
            assert c['source']['field'] == c['checker']['field']
        if c['evidence_maturity'] == 'COMPONENT_VERIFIED':
            assert c['source'] and c['checker'] and c['component_tests']
            assert c['kind'] == 'SEMANTIC_PATTERN'
        if c['kind'] in ('TEMPLATE_SLOT', 'STATIC_TEMPLATE_CANDIDATE'):
            assert c['evidence_maturity'] == 'NOT_RUN' and c['source'] is None
        if check_files:
            for ref in [c['source'], c['checker'], c['ui_report']['route']]:
                if not ref:
                    continue
                base = ROOT / 'snapshot' if ref['origin'] == 'pinned_source' else ROOT
                p = base / ref['path']; assert p.is_file() and not p.is_symlink()
                assert p.resolve().is_relative_to(base.resolve())
                assert hashlib.sha256(p.read_bytes()).hexdigest() == ref['sha256']
                nodes = ast.parse(p.read_text()).body
                for name in ref['symbol'].split('.'):
                    node = next(n for n in nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == name)
                    nodes = node.body
                assert node.lineno == ref['line']
            for ref in c['component_tests']:
                path, name = ref.split('::'); tree = ast.parse((ROOT / path).read_text())
                assert any(isinstance(n, ast.FunctionDef) and n.name == name for n in tree.body)
    a = d['accounting']
    assert a['patterns'] == len(cs)
    assert a['component_mapped_patterns'] == sum(c['evidence_maturity'] == 'COMPONENT_VERIFIED' for c in cs)
    assert a['template_slots'] == sum(c['kind'] == 'TEMPLATE_SLOT' for c in cs)
    assert a['verified_claim_instances'] == a['golden_jobs_passed'] == a['physical_instance_locators_proved'] == 0
    assert a['inventory_exhaustiveness'] == 'UNVERIFIED'


def test_inventory_identities_references_and_credit():
    d = ledger()
    validate(d, check_files=True)
    template = ROOT / 'snapshot/master_template.docx'
    assert hashlib.sha256(template.read_bytes()).hexdigest() == TEMPLATE
    with ZipFile(template) as package:
        xml = ET.fromstring(package.read('word/document.xml'))
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    expressions = []
    for paragraph in xml.findall('.//w:p', ns):
        text = ''.join(paragraph.itertext())
        expressions.extend(re.findall(r'{{(.*?)}}', text))
    # Compare the inventory to immutable template presence, never to a rendered value.
    actual = [hashlib.sha256(x.strip().encode()).hexdigest() for x in expressions]
    recorded = [c['word']['template_expression_sha256'] for c in d['claims'] if c['kind'] == 'TEMPLATE_SLOT']
    assert actual == recorded
    canonical = json.loads((ROOT / 'docs/uat/job-manifest.json').read_text())
    assert [j['job_type'] for j in canonical['jobs']] == JOBS
    source = ast.parse((ROOT / 'snapshot/materials_db.py').read_text())
    assignment = next(n for n in source.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'JOB_TYPES' for t in n.targets))
    assert len(assignment.value.elts) == 16


@pytest.mark.parametrize('mutation', ['missing_job', 'duplicate_job', 'missing_case', 'duplicate_case', 'missing_cell', 'duplicate_claim', 'bad_reference', 'bad_crosscase', 'bad_pin', 'bad_template', 'unproved_verified', 'golden', 'no_reason', 'no_exclusion_reason', 'false_numerator', 'physical', 'stale_count'])
def test_inventory_rejects_false_evidence(mutation):
    d = copy.deepcopy(ledger())
    if mutation == 'missing_job': d['jobs'].pop()
    elif mutation == 'duplicate_job': d['jobs'][1] = copy.deepcopy(d['jobs'][0])
    elif mutation == 'missing_case': d['cross_cases'].pop()
    elif mutation == 'duplicate_case': d['cross_cases'][1] = copy.deepcopy(d['cross_cases'][0])
    elif mutation == 'missing_cell': d['job_cross_case_matrix'].pop()
    elif mutation == 'duplicate_claim': d['claims'].append(copy.deepcopy(d['claims'][0]))
    elif mutation == 'bad_reference': d['claims'][0]['dependencies'] = ['NONEXISTENT']
    elif mutation == 'bad_crosscase': d['claims'][0]['cross_cases'] = ['X23']
    elif mutation == 'bad_pin': d['baseline']['source_commit'] = '0' * 40
    elif mutation == 'bad_template': d['baseline']['template_sha256'] = '0' * 64
    elif mutation == 'unproved_verified': next(c for c in d['claims'] if c['kind'] == 'TEMPLATE_SLOT')['evidence_maturity'] = 'COMPONENT_VERIFIED'
    elif mutation == 'golden': d['jobs'][0]['golden_status'] = 'PASS'
    elif mutation == 'no_reason': d['job_cross_case_matrix'][0]['reason'] = ''
    elif mutation == 'no_exclusion_reason': d['claims'][0]['ambiguity_or_exclusion_reason'] = ''
    elif mutation == 'false_numerator': d['accounting']['verified_claim_instances'] = 1
    elif mutation == 'physical': d['claims'][0]['word']['instance_physical_proof'] = True
    elif mutation == 'stale_count': d['accounting']['patterns'] += 1
    with pytest.raises(AssertionError): validate(d)


@pytest.mark.parametrize('mutation', ['cross_case_borrowing', 'omitted_family', 'unknown_credit', 'excluded_credit', 'exclusion_reclassified', 'hardware_reclassified'])
def test_r2g_matrix_cannot_borrow_or_promote_unproved_evidence(mutation):
    d = copy.deepcopy(ledger())
    unknown = next(c for c in d['job_cross_case_matrix'] if c['applicability'] == 'UNKNOWN_WITH_REASON')
    excluded = next(c for c in d['job_cross_case_matrix'] if c['case_id'] == 'X20')
    if mutation == 'cross_case_borrowing':
        unknown['claim_ids'] = next(x['claim_ids'] for x in d['cross_cases'] if x['case_id'] != unknown['case_id'] and set(x['claim_ids']) != set(unknown['claim_ids']))
    elif mutation == 'omitted_family':
        unknown['claim_ids'] = []
    elif mutation == 'unknown_credit':
        unknown['evidence_maturity'] = 'COMPONENT_VERIFIED'
    elif mutation == 'excluded_credit':
        excluded['evidence_maturity'] = 'COMPONENT_VERIFIED'
    elif mutation == 'exclusion_reclassified':
        excluded['applicability'] = 'APPLICABLE'
    elif mutation == 'hardware_reclassified':
        next(c for c in d['claims'] if c['claim_id'].startswith('C06.hardware.'))['applicability']['state']='APPLICABLE'
    with pytest.raises(AssertionError):
        validate(d)


@pytest.mark.parametrize('mutation', ['source_hash', 'checker_line', 'crossed_job', 'crossed_source_field'])
def test_r2g_rejects_obsolete_or_crossed_bindings(mutation):
    d = copy.deepcopy(ledger())
    claim = d['claims'][0]
    if mutation == 'source_hash':
        claim['source']['sha256'] = '0' * 64
    elif mutation == 'checker_line':
        claim['checker']['line'] += 1
    elif mutation == 'crossed_job':
        d['job_cross_case_matrix'][0]['job_id'] = 'J02'
    elif mutation == 'crossed_source_field':
        claim['source']['field'] = 'sacks'
    with pytest.raises(AssertionError):
        validate(d, check_files=True)
