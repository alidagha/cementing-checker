"""Explicit, source-proved ordinary cement edits to a new private DOCX; never approval."""
import argparse
from copy import copy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import xml.parsers.expat
import zipfile

from docx import Document
from docx.oxml.ns import qn
from c08_summary import literal_paragraph
from checker_parser import safe_input, text_of, heading
from comparison_records import ROOT
from c02_engine import SOURCE_SHA, read_json
from tools.ci import source_proof
from tools.provision import verify_candidate

TEMPLATE_SHA = 'e0f45b26f4dcb416b8e32c3c4d49bcb6b0c85f7449c4110ca47ebd09c269fd71'
SCHEMA = 'c10.1'
ORDINARY = {'Main', 'Lead', 'Lead #1', 'Lead #2', 'Tail'}
EDITABLE_FIELDS = frozenset(('yield','sacks','density','field_additive'))


class Refusal(ValueError):
    """A rejected transaction publishes no corrected file."""


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def private_path(value, existing=True):
    p = Path(value).absolute()
    if p.suffix != '.docx' or p.resolve(strict=existing) != p or not p.is_relative_to(ROOT/'tmp'):
        raise Refusal('PRIVATE_DOCX_PATH_REQUIRED')
    if any((parent/'.git').exists() for parent in (p.parent, *p.parents)):
        raise Refusal('GIT_WORKTREE_PROHIBITED')
    if existing and (not p.is_file() or p.is_symlink()):
        raise Refusal('REGULAR_ORIGINAL_REQUIRED')
    if not existing and (p.exists() or p.is_symlink() or not p.parent.is_dir()):
        raise Refusal('NEW_OUTPUT_WITH_EXISTING_PRIVATE_PARENT_REQUIRED')
    return p


def identities():
    if ROOT.resolve() != ROOT or any((p/'.git').exists() for p in (ROOT, *ROOT.parents)):
        raise Refusal('GIT_FREE_RUNTIME_REQUIRED')
    verify_candidate(ROOT)
    proof = source_proof(ROOT)
    lock = read_json((ROOT/'upstream.lock.json').read_text())
    actual = sha256((ROOT/'snapshot/master_template.docx').read_bytes()).hexdigest()
    if proof['upstream_commit'] != SOURCE_SHA or actual != TEMPLATE_SHA:
        raise Refusal('SOURCE_TEMPLATE_DRIFT')
    return {'source_sha': SOURCE_SHA, 'template_sha256': actual, 'template_blob': lock['template_blob'],
        'source_lock_sha256': proof['source_lock'], 'snapshot_manifest_sha256': proof['manifest'],
        'accepted_lock_sha256': sha256((ROOT/'accepted.lock.json').read_bytes()).hexdigest()}


def key(finding):
    return {'locator': finding['locator'], 'field': finding['field'], 'slurry': finding['slurry']}


def literal(element, document):
    literal_paragraph(element, document)
    bad = {qn('w:'+n) for n in ('sdt','hyperlink','customXml','smartTag','ins','del','moveFrom','moveTo',
        'rPrChange','pPrChange','tcPrChange','tblPrChange','drawing','pict','sym','object','altChunk')}
    if any(n.tag in bad for n in element.iter()):
        raise Refusal('DYNAMIC_OR_NONLITERAL_XML')
    # Table styles and docDefaults also affect scalar visibility/numbering.
    forbidden = {qn('w:'+n) for n in ('numPr','vanish','webHidden','fldSimple','fldChar','instrText')}
    styles = {s.get(qn('w:styleId')): s for s in document.styles.element}
    pending = [n.get(qn('w:val')) for n in element.iter()
        if n.tag in {qn('w:'+tag) for tag in ('tblStyle','pStyle','rStyle')}]
    defaults = document.styles.element.find(qn('w:docDefaults'))
    if defaults is not None and any(n.tag in forbidden for n in defaults.iter()):
        raise Refusal('NONLITERAL_DOCUMENT_DEFAULTS')
    seen = set()
    while pending:
        name = pending.pop()
        if name in seen: continue
        seen.add(name)
        style = styles.get(name)
        if style is None: raise Refusal('UNRESOLVED_FORMATTING_STYLE')
        if any(n.tag in forbidden for n in style.iter()): raise Refusal('NONLITERAL_TABLE_STYLE')
        base = style.find(qn('w:basedOn'))
        if base is not None: pending.append(base.get(qn('w:val')))


GROUP_SCHEMA='c10.2'
GROUP_HEADERS={4:'(lbs or gal)/sk',5:'(lbs or gal)/bbl',6:'lbs or gal (with dead Vol.)'}


def group_column(finding):
    return next((col for col,label in GROUP_HEADERS.items() if str(finding.get('field','')).startswith('cement_program.additives.') and finding['field'].endswith('.'+label)),None)


def original_additives_grid(table, finding):
    """Only the pinned ordinary Additives table's omitted trailing grid column."""
    if (finding.get('slurry') not in ORDINARY or finding['locator']['row']<2
            or finding['locator']['column']!=(3 if finding.get('field')=='field_additive' else group_column(finding))):
        raise Refusal('ORIGINAL_ADDITIVES_GRID_NOT_PROVED')
    rows=table.findall(qn('w:tr'));grid=table.findall(qn('w:tblGrid'))
    if (len(grid)!=1 or len(grid[0])!=8 or any(n.tag!=qn('w:gridCol') for n in grid[0])
            or len(rows)<3 or len(list(table.iter(qn('w:tbl'))))!=1):
        raise Refusal('ORIGINAL_ADDITIVES_GRID_NOT_PROVED')
    title=rows[0].findall(qn('w:tc'))
    spans=rows[0].findall('.//'+qn('w:gridSpan'))
    if (len(title)!=1 or text_of(title[0])!=finding['slurry']+' Cement Slurry Additives Data'
            or len(spans)!=1 or spans[0].getparent().tag!=qn('w:tcPr')
            or spans[0].get(qn('w:val'))!='8'
            or any(n.tag in {qn('w:'+x) for x in ('gridBefore','gridAfter','vMerge','hMerge')} for n in rows[0].iter())):
        raise Refusal('ORIGINAL_ADDITIVES_TITLE_NOT_PROVED')
    for row in rows[1:]:
        cells=row.findall(qn('w:tc'));props=row.findall(qn('w:trPr'))
        after=row.findall('.//'+qn('w:gridAfter'))
        if (len(cells)!=7 or len(props)!=1 or len(after)!=1 or after[0].getparent() is not props[0]
                or set(after[0].attrib)!={qn('w:val')} or after[0].get(qn('w:val'))!='1'
                or any(n.tag in {qn('w:'+x) for x in ('gridSpan','vMerge','hMerge','gridBefore')} for n in row.iter())):
            raise Refusal('ORIGINAL_ADDITIVES_ROW_NOT_PROVED')
    if [text_of(c) for c in rows[1].findall(qn('w:tc'))]!=[
            'Item','Name','Material Type','lbs or gal','(lbs or gal)/sk',
            '(lbs or gal)/bbl','lbs or gal\n(with dead Vol.)']:
        raise Refusal('ORIGINAL_ADDITIVES_HEADER_NOT_PROVED')


def target(document, finding):
    loc = finding['locator']
    if loc['table_path'] or loc['column_span'] != 1:
        raise Refusal('NESTED_OR_MERGED_TARGET')
    body = document.element.body
    table = body[loc['body_block']]
    if table.tag != qn('w:tbl'): raise Refusal('PHYSICAL_TABLE_REQUIRED')
    literal(table, document)
    # Prove the physical Cementing Program heading as well as the table identity.
    boundaries = [p for p in list(body)[:loc['body_block']] if p.tag == qn('w:p') and heading(text_of(p)) is not None]
    if not boundaries or heading(text_of(boundaries[-1])) != 'cement':
        raise Refusal('CEMENT_SECTION_NOT_PROVED')
    literal(boundaries[-1], document)
    row = table.findall(qn('w:tr'))[loc['row']]
    cells = row.findall(qn('w:tc'))
    grid = table.find(qn('w:tblGrid'))
    if (grid is not None and len(grid)==8 and (finding.get('field')=='field_additive' or group_column(finding))
            and text_of(table.findall(qn('w:tr'))[0])==finding.get('slurry','')+' Cement Slurry Additives Data'):
        original_additives_grid(table, finding)
    else:
        if any(n.tag in {qn('w:'+x) for x in ('gridSpan','vMerge','hMerge','gridBefore','gridAfter')} for n in row.iter()):
            raise Refusal('MERGED_OR_IRREGULAR_TARGET_ROW')
        if grid is None or len(grid) != len(cells): raise Refusal('IRREGULAR_PHYSICAL_GRID')
    title = table.findall(qn('w:tr'))[0].findall(qn('w:tc'))
    suffix = 'Data' if finding.get('field') in ('yield','density') else 'Blend Data'
    if finding.get('field')=='field_additive' or group_column(finding):
        suffix = 'Additives Data' if text_of(title[0]).endswith(' Slurry Additives Data') else 'Blend Data'
    # The source title is one physical cell, never duplicate title cells deduplicated by text.
    if (len(title)!=1 or text_of(title[0])!=finding.get('slurry','')+' Cement Slurry '+suffix):
        raise Refusal('AMBIGUOUS_PHYSICAL_TABLE_TITLE')
    cell = cells[loc['column']]
    paragraphs = cell.findall(qn('w:p'))
    if len(paragraphs) != 1 or any(n.tag not in (qn('w:tcPr'),qn('w:p')) for n in cell):
        raise Refusal('SINGLE_PLAIN_PARAGRAPH_REQUIRED')
    p = paragraphs[0]
    if list(cell).index(p) != loc['paragraph']: raise Refusal('PARAGRAPH_LOCATOR_DRIFT')
    if any(n.tag not in (qn('w:pPr'),qn('w:r')) for n in p): raise Refusal('PLAIN_RUN_REQUIRED')
    runs = p.findall(qn('w:r'))
    if len(runs) != 1 or any(n.tag not in (qn('w:rPr'),qn('w:t')) for n in runs[0]):
        raise Refusal('SPLIT_OR_COMPLEX_RUN_REQUIRES_MANUAL_CORRECTION')
    texts = runs[0].findall(qn('w:t'))
    if len(texts) != 1 or texts[0].text != finding['raw_reported_text']:
        raise Refusal('EXACT_PHYSICAL_TEXT_NOT_PROVED')
    if set(texts[0].attrib) - {'{http://www.w3.org/XML/1998/namespace}space'}:
        raise Refusal('UNSUPPORTED_TEXT_ATTRIBUTES')
    settings = document.settings.element
    if any(settings.find(qn('w:'+name)) is not None for name in ('documentProtection','trackRevisions')):
        raise Refusal('PROTECTED_OR_TRACKED_DOCUMENT')
    path = []
    node = texts[0]
    while node.getparent() is not None:
        parent = node.getparent(); path.append(list(parent).index(node)); node = parent
    return tuple(reversed(path))



def source_edit(document, finding, source):
    """One strict physical/source witness shared by preview and apply."""
    field = finding['field']
    if field not in EDITABLE_FIELDS:raise Refusal('UNSUPPORTED_CORRECTION_FIELD')
    path = target(document, finding)
    if field in ('density','field_additive'):
        loc=finding['locator'];table=document.element.body[loc['body_block']]
        title=text_of(table.findall(qn('w:tr'))[0])
        titles=[text_of(t.findall(qn('w:tr'))[0]) for t in document.element.body.iter(qn('w:tbl')) if t.findall(qn('w:tr'))]
        if titles.count(title)!=1:raise Refusal('UNIQUE_PHYSICAL_TABLE_REQUIRED')
        cells=table.findall(qn('w:tr'))[loc['row']].findall(qn('w:tc'))
        if field=='density' and (loc['column']<1 or text_of(cells[loc['column']-1])!='Slurry Weight'):
            raise Refusal('SLURRY_WEIGHT_LABEL_NOT_PROVED')
    if field=='yield': replacement=source['display']['yield_cuft_sk']+' cuft/sk'
    elif field=='sacks': replacement=source['blend'][0]['sks or lbs']
    elif field=='density': replacement=source['density']+' pcf'
    else:
        loc=finding['locator'];table=document.element.body[loc['body_block']]
        rr=table.findall(qn('w:tr'));cells=rr[loc['row']].findall(qn('w:tc'))
        title=text_of(rr[0]);blend=title==finding['slurry']+' Cement Slurry Blend Data'
        column='sks or lbs' if blend else 'lbs or gal'
        header=rr[1].findall(qn('w:tc'))
        if (loc['row']<2 or loc['column']!=3 or len(cells)!=(5 if blend else 7)
                or len(header)!=len(cells) or [text_of(c) for c in header[:4]]!=['Item','Name','Material Type',column]):
            raise Refusal('EXACT_MATERIAL_QUANTITY_COLUMN_NOT_PROVED')
        name,kind=text_of(cells[1]),text_of(cells[2])
        rows=source['blend'][1:] if blend else source['additives']
        matches=[row for row in rows if row['Name']==name and row['Material Type']==kind]
        if len(matches)!=1 or str(matches[0]['Item'])!=text_of(cells[0]):
            raise Refusal('UNIQUE_SOURCE_MATERIAL_ROW_NOT_PROVED')
        replacement=matches[0][column]
        expected=replacement.removesuffix(' lb') if blend else replacement.removesuffix(' gal')
        if expected!=finding['source_rounded_expected']:
            raise Refusal('SOURCE_MATERIAL_DISPLAY_NOT_PROVED')
        return path,replacement
    if replacement!=finding['source_rounded_expected']+' '+finding['unit']:
        raise Refusal('SOURCE_DISPLAY_NOT_PROVED')
    return path,replacement


def spans(raw):
    """XML parser byte offsets, not string search or whole-XML serialization."""
    parser = xml.parsers.expat.ParserCreate()
    stack = []; found = {}
    def start(name, attributes):
        if stack:
            path = stack[-1][0] + (stack[-1][1],); stack[-1][1] += 1
        else: path = ()
        stack.append([path,0,raw.index(b'>',parser.CurrentByteIndex)+1])
    def end(name):
        path, _, begin = stack.pop(); found[path] = (begin,parser.CurrentByteIndex)
    def unsupported(*args): raise Refusal('COMMENT_PI_OR_ENTITY_XML_UNSUPPORTED')
    parser.StartElementHandler = start; parser.EndElementHandler = end
    parser.CommentHandler = unsupported; parser.ProcessingInstructionHandler = unsupported
    parser.StartDoctypeDeclHandler = unsupported; parser.EntityDeclHandler = unsupported
    parser.Parse(raw, True)
    return found


def proposals(path, operator):
    import c02_compare as cc
    pins = identities(); original = safe_input(path); operator_sha = digest(operator)
    comparison = cc.compare_document(path, operator)
    if comparison['status'] != 'PARTIAL_FINDINGS_ONLY': raise Refusal('SOURCE_COMPARISON_UNAVAILABLE')
    if digest(operator)!=operator_sha: raise Refusal('SOURCE_MUTATED_INDEPENDENT_OPERATOR')
    bindings = dict(pins, original_document_sha256=sha256(original).hexdigest(), operator_sha256=operator_sha)
    if (comparison['source_document_sha256'] != bindings['original_document_sha256']
            or comparison['reference']['operator_input_sha256'] != bindings['operator_sha256']):
        raise Refusal('SOURCE_DOCUMENT_OR_OPERATOR_DRIFT')
    document = Document(BytesIO(original)); offers = []
    for f in comparison['findings']:
        if f['result'] != 'DISCREPANCY': continue
        item = dict(key(f), original_raw_text=f['raw_reported_text'], replacement=None,
            action='MANUAL_CORRECTION_REQUIRED', reason='Unsupported field/role; no automatic dependency selection',
            dependency_group=str(f['slurry'])+':automatic-cement', source_function=f['source_function'])
        if (f['field'] in EDITABLE_FIELDS and f['mapping_state']=='IDENTIFIED' and f['section']=='cement'
                and f['slurry'] in ORDINARY and operator['job_type'] not in ('CMT PLUG WITH CT','CMT SQUEEZE')):
            try:
                path_key,replacement = source_edit(document, f, comparison['reference']['slurries'][f['slurry']])
                with zipfile.ZipFile(BytesIO(original)) as z: xml = z.read('word/document.xml')
                start, end = spans(xml)[path_key]
                if xml[start:end] != f['raw_reported_text'].encode(): raise Refusal('NONLITERAL_TEXT_ENCODING')
                item.update(action='SELECTABLE', replacement=replacement, reason='Fresh original engine + unique literal cell')
            except (ValueError, KeyError, IndexError) as error:
                item['reason'] = str(error)
        item['finding_id'] = digest({'bindings': bindings, 'finding': item})
        offers.append(item)
    return {'schema': SCHEMA, 'status':'PARTIAL_FINDINGS_ONLY', 'transaction_status':'PREVIEW_ONLY',
        'bindings':bindings, 'proposals':offers, 'comparison_before':comparison,
        'recheck_scope':{'C01R':'FRESH_PARSE', 'C02':'FRESH_SOURCE_COMPARISON',
            'C03_C09':'NOT_VERIFIABLE: independent adapter-specific references/rechecks not supplied'},
        'manual_correction_classes':['C04 dependency locations and gross quantities','NOTE/procedure/narrative',
            'Laboratory/observed measurements','CT/special fluids/solver changes','Split/merged/dynamic text'],
        'limitations':['Only source-proved ordinary cement Yield/Sacks, Slurry Weight and field-additive quantity literal cells are editable; no whole-program PASS',
            'C04 gross/NOTE/procedure, measured Lab, special fluids, CT and full cascades require manual correction or later scope',
            'Density/recipe/volume/water/DV/gross/preparation/sequence/placement/Lab/NOTE/Procedure/Summary dependencies are not automatically corrected or reverified; dependency_group_complete remains false',
            'Every original C02 finding is retained; other adapters/coverage remain unverified, not repaired']}


def program_comparison(path, operator, c02, preparation):
    from cement_program import compare_document
    return compare_document(path,operator,{'c02':c02,'source_document_sha256':c02['source_document_sha256']},preparation)


def program_equal(left, right):
    """Only source-validated cold/warm trace variation may differ."""
    from copy import deepcopy
    a,b=deepcopy(left),deepcopy(right)
    for value in (a,b):
        ref=value['reference']
        if not {'phase_5_cement.py:build_cement_tables','phase_10_procedure.py:_word_program_quantities'}<=set(ref['source_calls']):
            raise Refusal('B4_PRODUCER_TRACE_REQUIRED')
        ref.pop('source_calls')
        ref['reference']['cement_reference'].pop('source_calls')
    return a==b


def group_edit(document, member):
    f=member['finding'];path=target(document,f);loc=f['locator']
    table=document.element.body[loc['body_block']];rows=table.findall(qn('w:tr'))
    title=text_of(rows[0]);titles=[text_of(t.findall(qn('w:tr'))[0]) for t in document.element.body.iter(qn('w:tbl')) if t.findall(qn('w:tr'))]
    cells=rows[loc['row']].findall(qn('w:tc'));identity=[text_of(c) for c in cells[:3]]
    if titles.count(title)!=1 or identity!=member['material_identity']:
        raise Refusal('UNIQUE_ADDITIVES_MATERIAL_REQUIRED')
    if sum([text_of(c) for c in row.findall(qn('w:tc'))[:3]]==identity for row in rows[2:])!=1:
        raise Refusal('DUPLICATE_ADDITIVES_MATERIAL')
    if member['replacement']!=f['source_rounded_expected']+(' '+f['unit'] if f['unit'] else ''):
        raise Refusal('EXACT_B4_SOURCE_DISPLAY_REQUIRED')
    return path,member['replacement']


def session_proposals(path, operator, context):
    if (type(context) is not dict or set(context)!={'request','preparation'}
            or type(context['request']) is not dict or type(context['preparation']) is not dict):
        raise Refusal('CURRENT_SESSION_PREPARATION_REQUIRED')
    before=proposals(path,operator);request=context['request'];prep=context['preparation']
    if (set(request)!={'baseline_report_id','session_id','revision','original_document_sha256','original_operator_sha256','source_pins','ordinary_slurries','preparation_sha256'}
            or request.get('original_document_sha256')!=before['bindings']['original_document_sha256']
            or request.get('original_operator_sha256')!=digest(operator)
            or request.get('source_pins')!={k:before['bindings'][k] for k in identities()}
            or request.get('preparation_sha256')!=digest(prep)
            or request.get('revision') is not None and type(request['revision']) is not str
            or not all(type(request.get(k)) is str and request[k] for k in ('session_id','baseline_report_id'))):
        raise Refusal('CURRENT_SESSION_PREPARATION_BINDING_DRIFT')
    program=program_comparison(path,operator,before['comparison_before'],prep)
    before.update(schema=GROUP_SCHEMA,program_before=program,group_context=context,row_groups=[])
    before['bindings'].update(preparation_sha256=digest(prep),session_request_sha256=digest(request))
    document=Document(path);extra=[]
    for f in program['findings']:
        if group_column(f) and f['result']!='MATCH':
            extra.append(dict(key(f),original_raw_text=f['raw_reported_text'],replacement=None,
                action='MANUAL_CORRECTION_REQUIRED',reason='Complete source-proved row and explicit independent DV required',
                authority='B4',source_function=f['source_function']))
    before['proposals']+=extra
    for role,ref in program['reference']['reference']['slurries'].items():
        if (role not in ORDINARY or operator['job_type'] in ('CMT PLUG WITH CT','CMT SQUEEZE')
                or ref['gross_available'] is not True or type(prep.get(role,{}).get('dead_volume_bbl')) not in (int,float)):
            continue
        for row in ref['additives']:
            members=[]
            try:
                base=[f for f in before['comparison_before']['findings'] if f.get('field')=='field_additive' and f.get('slurry')==role
                    and f.get('mapping_state')=='IDENTIFIED' and f['result'] in ('MATCH','DISCREPANCY')
                    and f.get('locator',{}).get('column')==3]
                base=[f for f in base if [text_of(c) for c in document.element.body[f['locator']['body_block']].findall(qn('w:tr'))[f['locator']['row']].findall(qn('w:tc'))[:3]]==[str(row['Item']),row['Name'],row['Material Type']]]
                if len(base)!=1:raise Refusal('UNIQUE_C02_BASE_MEMBER_REQUIRED')
                base=base[0];table=document.element.body[base['locator']['body_block']];original_additives_grid(table,base)
                path_key,replacement=source_edit(document,base,before['comparison_before']['reference']['slurries'][role])
                members.append({'finding':base,'replacement':replacement,'authority':'C02'})
                for col,label in GROUP_HEADERS.items():
                    matches=[f for f in program['findings'] if f['field']=='cement_program.additives.'+row['Name']+'.'+label
                        and f['slurry']==role and f['section']=='cement' and f['locator']==dict(base['locator'],column=col)
                        and f['result'] in ('MATCH','DISCREPANCY')]
                    if len(matches)!=1:raise Refusal('QUALIFIED_B4_MEMBER_REQUIRED')
                    member={'finding':matches[0],'replacement':str(row[label]),'authority':'B4',
                        'material_identity':[str(row['Item']),row['Name'],row['Material Type']]}
                    group_edit(document,member);members.append(member)
                with zipfile.ZipFile(path) as z:xml=z.read('word/document.xml')
                for member in members:
                    f=member['finding'];pk=target(document,f);a,b=spans(xml)[pk]
                    if xml[a:b]!=f['raw_reported_text'].encode():raise Refusal('NONLITERAL_GROUP_TEXT')
                    if f['result']=='MATCH' and f['raw_reported_text']!=member['replacement']:raise Refusal('EXACT_MATCH_MEMBER_DISPLAY_REQUIRED')
                group={'slurry':role,'material_identity':[str(row['Item']),row['Name'],row['Material Type']],
                    'members':members,'preparation':ref['preparation']}
                group['group_id']=digest({'bindings':before['bindings'],'row':group})
                edits=[]
                for member in members:
                    f=member['finding']
                    if f['result']=='DISCREPANCY':
                        offers=[p for p in before['proposals'] if key(p)==key(f)]
                        if len(offers)!=1:raise Refusal('UNIQUE_GROUP_OFFER_REQUIRED')
                        edits.append((offers[0],member))
                for offer,member in edits:
                    offer.update(action='SELECTABLE',replacement=member['replacement'],row_group_id=group['group_id'],material_identity=group['material_identity'],
                        reason='Explicit coordinated Additives row selection required for any B4 member')
                before['row_groups'].append(group)
            except (ValueError,KeyError,IndexError):
                # Legacy base offers retain their original admission; new B4 cells stay manual.
                continue
    for item in before['proposals']:
        item.pop('finding_id',None);item['finding_id']=digest({'bindings':before['bindings'],'finding':item})
    for group in before['row_groups']:
        group['required_ids']=[p['finding_id'] for p in before['proposals'] if p.get('row_group_id')==group['group_id']]
    before['limitations']+=['B4 row groups require every discrepant member explicitly selected; MATCH members are reverified, never edited. Only the selected row display is complete; all other engineering dependencies and C03-C09 remain manual/not reverified.']
    return before


def group_selection(before, selected):
    ids={p['finding_id'] for p in selected};groups=[]
    for p in selected:
        if p.get('authority')=='B4':
            matches=[g for g in before.get('row_groups',[]) if g['group_id']==p.get('row_group_id')]
            if len(matches)!=1 or not set(matches[0]['required_ids'])<=ids:raise Refusal('INCOMPLETE_EXPLICIT_ADDITIVES_ROW_SELECTION')
            if matches[0] not in groups:groups.append(matches[0])
    return groups


def verify_group_recheck(before, after, program_after, selected):
    groups=group_selection(before,selected)
    b4={digest(p['locator']):p for p in selected if p.get('authority')=='B4'}
    wanted={digest(key(p)):p for p in selected if p.get('authority')!='B4'}
    old=before['comparison_before'];new=after
    if ({k:v for k,v in old['reference'].items() if k!='source_calls'}!={k:v for k,v in new['reference'].items() if k!='source_calls'}
            or not {'phase_5_cement.py:build_cement_tables','phase_10_procedure.py:_word_program_quantities'}<=set(new['reference']['source_calls'])):
        raise Refusal('GROUP_C02_SOURCE_IDENTITY_DRIFT')
    if len(old['findings'])!=len(new['findings']) or old['reference']['slurries']!=new['reference']['slurries']:
        raise Refusal('GROUP_C02_REFERENCE_OR_CLAIM_DRIFT')
    for a,b in zip(old['findings'],new['findings']):
        if key(a)!=key(b):raise Refusal('GROUP_C02_LOCATOR_DRIFT')
        if digest(key(a)) in wanted:
            if b['result']!='MATCH' or b['raw_reported_text']!=wanted[digest(key(a))]['replacement']:raise Refusal('GROUP_C02_RECHECK_FAILED')
        elif digest(a['locator']) in b4:
            p=b4[digest(a['locator'])]
            mutable={'source_document_sha256','raw_reported_text','parser_value_state','reported_state'}
            if (a['mapping_state']!='UNIMPLEMENTED' or b['raw_reported_text']!=p['replacement']
                    or {k:v for k,v in a.items() if k not in mutable}!={k:v for k,v in b.items() if k not in mutable}):
                raise Refusal('B4_RAW_ONLY_C02_DRIFT')
        elif {k:v for k,v in a.items() if k!='source_document_sha256'}!={k:v for k,v in b.items() if k!='source_document_sha256'}:
            raise Refusal('GROUP_UNSELECTED_C02_DRIFT')
    old=before['program_before'];new=program_after
    if (not program_equal({'reference':old['reference']},{'reference':new['reference']})
            or new['source_document_sha256']!=after['source_document_sha256']
            or any(f['source_document_sha256']!=new['source_document_sha256'] for f in new['findings'])
            or len(old['findings'])!=len(new['findings'])):raise Refusal('B4_REFERENCE_DRIFT')
    all_members={digest(key(m['finding'])):m for g in groups for m in g['members'] if m['authority']=='B4'}
    for a,b in zip(old['findings'],new['findings']):
        if key(a)!=key(b):raise Refusal('B4_LOCATOR_DRIFT')
        p=all_members.get(digest(key(a)))
        if p:
            if b['result']!='MATCH' or b['raw_reported_text']!=p['replacement']:raise Refusal('B4_MEMBER_NOT_MATCH')
        elif {k:v for k,v in a.items() if k!='source_document_sha256'}!={k:v for k,v in b.items() if k!='source_document_sha256'}:
            raise Refusal('UNSELECTED_B4_DRIFT')
    return [g['group_id'] for g in groups]


def package_copy(original, changes):
    with zipfile.ZipFile(BytesIO(original)) as src:
        xml = src.read('word/document.xml'); offsets = spans(xml); edits = []
        for path, old, new in changes:
            start, end = offsets[path]
            if xml[start:end] != old.encode(): raise Refusal('XML_TEXT_DRIFT')
            edits.append((start,end,new.encode()))
        for start,end,new in sorted(edits, reverse=True): xml = xml[:start]+new+xml[end:]
        data = BytesIO()
        with zipfile.ZipFile(data,'w') as dst:
            dst.comment = src.comment
            for info in src.infolist():
                dst.writestr(copy(info), xml if info.filename=='word/document.xml' else src.read(info))
        candidate = data.getvalue()
        with zipfile.ZipFile(BytesIO(candidate)) as dst:
            if src.namelist()!=dst.namelist() or src.comment!=dst.comment or dst.testzip() is not None:
                raise Refusal('PACKAGE_STRUCTURE_DRIFT')
            for old,new in zip(src.infolist(),dst.infolist()):
                ignore = {'header_offset','_end_offset','CRC','file_size','compress_size'}
                attributes = set(zipfile.ZipInfo.__slots__)-ignore
                if any(getattr(old,k,None)!=getattr(new,k,None) for k in attributes):
                    raise Refusal('ZIP_METADATA_CANNOT_BE_PRESERVED')
                if old.filename!='word/document.xml' and src.read(old)!=dst.read(new):
                    raise Refusal('UNSELECTED_PACKAGE_PART_CHANGED')
                if old.filename!='word/document.xml' and old.compress_size!=new.compress_size:
                    raise Refusal('UNSELECTED_ZIP_METADATA_CANNOT_BE_PRESERVED')
    return candidate


def recheck(path, before, selected):
    import c02_compare as cc
    after = cc.compare_document(path, before['comparison_before']['reference']['operator_inputs'])
    if after['status']!='PARTIAL_FINDINGS_ONLY': raise Refusal('RECHECK_UNAVAILABLE_NOT_VERIFIABLE')
    if before['schema']==GROUP_SCHEMA:
        program_after=program_comparison(path,before['comparison_before']['reference']['operator_inputs'],after,before['group_context']['preparation'])
        before['completed_additives_rows']=verify_group_recheck(before,after,program_after,selected)
        before['program_after']=program_after
        return after
    old = before['comparison_before']['findings']; new = after['findings']
    if len(old)!=len(new): raise Refusal('RECHECK_CLAIM_LOSS')
    wanted = {digest(key(x)):x for x in selected}
    for a,b in zip(old,new):
        k = digest(key(a))
        if key(a)!=key(b): raise Refusal('RECHECK_LOCATOR_DRIFT')
        if k in wanted:
            if b['result']!='MATCH' or b['raw_reported_text']!=wanted[k]['replacement']:
                raise Refusal('SELECTED_CLAIM_NOT_RECHECKED')
        elif {k:v for k,v in a.items() if k!='source_document_sha256'}!={k:v for k,v in b.items() if k!='source_document_sha256'}:
            raise Refusal('UNSELECTED_FINDING_CHANGED')
    if before['comparison_before']['reference']['slurries']!=after['reference']['slurries']:
        raise Refusal('SOURCE_REFERENCE_CHANGED')
    return after


def verify_json_files(files, operator, selection):
    if files is None: return
    if not isinstance(files,list) or len(files)!=(2 if selection is not None else 1):
        raise Refusal('INVALID_JSON_INPUT_BINDINGS')
    for item,value in zip(files, [operator,selection]):
        p = Path(item['path']).absolute()
        if p.resolve()!=p or not p.is_file() or not p.is_relative_to(ROOT/'tmp'):
            raise Refusal('PRIVATE_JSON_PATH_REQUIRED')
        if any((parent/'.git').exists() for parent in (p.parent,*p.parents)):
            raise Refusal('GIT_WORKTREE_PROHIBITED')
        raw = p.read_bytes()
        if sha256(raw).hexdigest()!=item['sha256'] or read_json(raw)!=value:
            raise Refusal('INPUT_JSON_DRIFT')


def execute(docx, operator, selection=None, output=None, json_inputs=None, _session_context=None):
    verify_json_files(json_inputs,operator,selection)
    path = private_path(docx); before = proposals(path, operator) if _session_context is None else session_proposals(path,operator,_session_context)
    if selection is None and output is None: return before
    if (type(selection) is not dict or set(selection)!={'schema','bindings','selected'}
            or selection['schema']!=before['schema'] or selection['bindings']!=before['bindings']):
        raise Refusal('STALE_OR_FORGED_BINDINGS')
    selected = selection['selected']
    if not isinstance(selected,list) or not selected or any(type(x) is not dict for x in selected):
        raise Refusal('EXPLICIT_ENUMERATED_SELECTION_REQUIRED')
    ids = [x.get('finding_id') for x in selected]
    if len(ids)!=len(set(ids)): raise Refusal('DUPLICATE_SELECTION')
    for item in selected:
        if item not in before['proposals']: raise Refusal('STALE_OR_FORGED_FINDING_LOCATOR_REPLACEMENT')
        if item['action']!='SELECTABLE': raise Refusal('MANUAL_CORRECTION_REQUIRED')
    if before['schema']==GROUP_SCHEMA:group_selection(before,selected)
    output = private_path(output,False)
    original = safe_input(path)
    if sha256(original).hexdigest()!=before['bindings']['original_document_sha256']: raise Refusal('ORIGINAL_DRIFT')
    document = Document(BytesIO(original))
    changes=[]
    for item in selected:
        if item.get('authority')=='B4':
            members=[m for g in before['row_groups'] for m in g['members'] if key(m['finding'])==key(item)]
            if len(members)!=1:raise Refusal('UNIQUE_B4_SELECTED_MEMBER_REQUIRED')
            path_key,replacement=group_edit(document,members[0])
            if replacement!=item['replacement']:raise Refusal('B4_REPLACEMENT_DRIFT')
            changes.append((path_key,item['original_raw_text'],replacement));continue
        matches=[f for f in before['comparison_before']['findings'] if key(f)==key(item)]
        if len(matches)!=1:raise Refusal('UNIQUE_CURRENT_FINDING_REQUIRED')
        path_key,replacement=source_edit(document,matches[0],before['comparison_before']['reference']['slurries'][item['slurry']])
        if replacement!=item['replacement']:raise Refusal('SOURCE_REPLACEMENT_DRIFT')
        changes.append((path_key,item['original_raw_text'],replacement))
    candidate = package_copy(original, changes)
    if os.name=='nt':
        # Single-user Windows: ordinary staged bytes, source recheck and an
        # atomic no-clobber hard link. No ACL policy or custom Win32 handles.
        staged=output.parent/('.c10-'+uuid.uuid4().hex+'.docx')
        created=False
        try:
            with staged.open('xb') as handle:
                created=True;handle.write(candidate);handle.flush();os.fsync(handle.fileno())
            after=recheck(staged,before,selected)
            current=identities()
            if current!={k:before['bindings'][k] for k in current}:raise Refusal('SOURCE_IDENTITY_DRIFT')
            if (sha256(safe_input(private_path(path))).hexdigest()!=before['bindings']['original_document_sha256']
                    or digest(operator)!=before['bindings']['operator_sha256']
                    or after['source_document_sha256']!=sha256(candidate).hexdigest()
                    or safe_input(private_path(staged))!=candidate):
                raise Refusal('ORIGINAL_OPERATOR_OR_CANDIDATE_CHANGED_BEFORE_PUBLICATION')
            verify_json_files(json_inputs,operator,selection)
            private_path(output,False)
            result=dict(before,transaction_status='COPY_CREATED',comparison_after=after,
                selected=selected,unselected=[x for x in before['proposals'] if x not in selected],
                original_document_sha256=before['bindings']['original_document_sha256'],
                new_document_sha256=sha256(candidate).hexdigest(),output_path=str(output),
                unchanged_package_parts=True,dependency_group_complete=False)
            os.link(staged,output)
            return result
        finally:
            if created:staged.unlink()
    # Directory descriptors prevent symlink-parent substitution; hard-link is atomic/no-clobber.
    fd = os.open(ROOT/'tmp', os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    temporary = '.c10-'+uuid.uuid4().hex+'.docx'
    staged = None
    try:
        for part in output.parent.relative_to(ROOT/'tmp').parts:
            child = os.open('/proc/self/fd/'+str(fd)+'/'+part, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            os.close(fd); fd = child
        base = '/proc/self/fd/'+str(fd)+'/'
        staged = base+temporary
        with open(staged,'xb') as handle:
            handle.write(candidate); handle.flush(); os.fsync(handle.fileno())
        after = recheck(Path(staged),before,selected)
        current = identities()
        if current!= {k:before['bindings'][k] for k in current}:
            raise Refusal('SOURCE_IDENTITY_DRIFT')
        if sha256(safe_input(private_path(path))).hexdigest()!=before['bindings']['original_document_sha256'] or digest(operator)!=before['bindings']['operator_sha256']:
            raise Refusal('ORIGINAL_OR_OPERATOR_CHANGED_BEFORE_PUBLICATION')
        if Path(base).resolve()!=output.parent: raise Refusal('OUTPUT_PARENT_MOVED')
        verify_json_files(json_inputs,operator,selection)
        result = dict(before,transaction_status='COPY_CREATED', comparison_after=after,
            selected=selected, unselected=[x for x in before['proposals'] if x not in selected],
            original_document_sha256=before['bindings']['original_document_sha256'],
            new_document_sha256=sha256(candidate).hexdigest(), output_path=str(output),
            unchanged_package_parts=True, dependency_group_complete=False)
        os.link(staged,base+output.name,follow_symlinks=False)
        return result
    finally:
        if staged is not None and Path(staged).exists(): os.unlink(staged)
        os.close(fd)


def call(payload):
    environment = dict(os.environ,PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(ROOT/'tmp'),
        XDG_CACHE_HOME=str(ROOT/'cache'),XDG_CONFIG_HOME=str(ROOT/'cache/config'),MPLCONFIGDIR=str(ROOT/'cache/mpl'))
    p = subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),'--worker'],
        input=json.dumps(payload,allow_nan=False),text=True,capture_output=True,cwd=ROOT,env=environment,timeout=120)
    if p.returncode not in (0,2): raise Refusal('ISOLATED_TRANSACTION_FAILED')
    result = read_json(p.stdout)
    if (p.returncode==0)!=(result.get('status')=='PARTIAL_FINDINGS_ONLY'):
        raise Refusal('ISOLATED_TRANSACTION_STATUS_MISMATCH')
    return result


def propose(docx, operator):
    return call({'docx':str(docx),'operator':operator})


def apply(docx, operator, selection, output):
    return call({'docx':str(docx),'operator':operator,'selection':selection,'output':str(output)})


def _session_propose(docx,operator,context):
    return call({'docx':str(docx),'operator':operator,'_session_context':context})


def _session_apply(docx,operator,selection,output,context):
    return call({'docx':str(docx),'operator':operator,'selection':selection,'output':str(output),'_session_context':context})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker',action='store_true'); parser.add_argument('operator_json',nargs='?')
    parser.add_argument('docx',nargs='?'); parser.add_argument('--selection'); parser.add_argument('--output')
    args = parser.parse_args()
    try:
        if args.worker:
            from engineering_source import install_audit
            install_audit()
            # Same pure original-source bridge used by accepted C03; no live state or formulas replaced.
            import c02_compare as cc
            from c02_engine import reference
            cc.engine = reference
            result = execute(**read_json(sys.stdin.read()))
        else:
            if not args.operator_json or not args.docx or bool(args.selection)!=bool(args.output):
                raise Refusal('OPERATOR_DOCX_AND_EXPLICIT_SELECTION_OUTPUT_PAIR_REQUIRED')
            files = [Path(args.operator_json).absolute()]+([Path(args.selection).absolute()] if args.selection else [])
            for p in files:
                if p.resolve()!=p or not p.is_file() or not p.is_relative_to(ROOT/'tmp'): raise Refusal('PRIVATE_JSON_PATH_REQUIRED')
            raw = [p.read_bytes() for p in files]
            payload = {'docx':args.docx,'operator':read_json(raw[0])}
            if args.selection: payload.update(selection=read_json(raw[1]),output=args.output)
            payload['json_inputs'] = [{'path':str(p),'sha256':sha256(v).hexdigest()} for p,v in zip(files,raw)]
            # Recheck these byte bindings in the worker immediately before publication.
            result = call(payload)
    except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,zipfile.BadZipFile,xml.parsers.expat.ExpatError) as error:
        result = {'schema':SCHEMA,'status':'INPUT_REJECTED','transaction_status':'NO_COPY_CREATED',
            'reason':str(error) if isinstance(error,Refusal) else 'UNSAFE_OR_UNVERIFIABLE_CORRECTION',
            'required_action':'MANUAL_CORRECTION_REQUIRED; no repaired claim or copy is certified'}
    print(json.dumps(result,sort_keys=True,allow_nan=False))
    return 0 if result['status']=='PARTIAL_FINDINGS_ONLY' else 2


if __name__=='__main__': raise SystemExit(main())
