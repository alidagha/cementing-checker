"""C08 exact Executive Summary claims; partial findings, never a program approval."""
import argparse
import ast
from hashlib import sha256
from io import BytesIO
import json
import re
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from checker_parser import parse_docx, safe_input, heading, text_of
from comparison_records import finish
from narrative_source import request
from c02_engine import read_json, SOURCE_SHA, SNAPSHOT, MANIFEST_SHA, verify_source


def equivalent(text):
    # Horizontal whitespace only: paragraph/line breaks, case, units, punctuation stay meaningful.
    return '\n'.join(re.sub(r'[^\S\n]+',' ',line).strip() for line in text.replace('\r\n','\n').split('\n')).strip()


def literal_paragraph(element, document):
    """Raw text cannot prove Word list numbers, fields or hidden-text rendering."""
    unsupported={qn('w:'+tag) for tag in ('numPr','fldSimple','fldChar','instrText','vanish','webHidden')}
    if any(n.tag in unsupported for n in element.iter()):
        raise ValueError('Unproved Word numbering, field or hidden narrative text')
    styles={s.get(qn('w:styleId')):s for s in document.styles.element}
    pending=[n.get(qn('w:val')) for n in element.iter() if n.tag in (qn('w:pStyle'),qn('w:rStyle'))]
    pending.extend(key for key,s in styles.items() if s.get(qn('w:default'))=='1')
    seen=set()
    while pending:
        key=pending.pop()
        if key in seen:continue
        seen.add(key);style=styles.get(key)
        if style is None:continue
        if any(n.tag in unsupported for n in style.iter()):
            raise ValueError('Unproved inherited Word numbering or hidden narrative text')
        base=style.find(qn('w:basedOn'))
        if base is not None:pending.append(base.get(qn('w:val')))


def section_records(path, parsed, section):
    """Prove a single physical section envelope; no heading/table/text flattening."""
    original=safe_input(path)
    if sha256(original).hexdigest()!=parsed['source_document_sha256']:raise ValueError('Document changed during extraction')
    document=Document(BytesIO(original));body=document.element.body
    starts=[i for i,b in enumerate(body) if b.tag==qn('w:p') and heading(text_of(b))==section]
    if len(starts)!=1:raise ValueError('Missing/duplicate semantic section heading')
    start=starts[0];end=len(body)
    excluded_tocs={w['body_block'] for w in parsed.get('excluded_wrappers',[])
        if w['reason']=='TOC gallery, field and paragraph styles'}
    for i in range(start+1,len(body)):
        b=body[i]
        if i in excluded_tocs and b.tag==qn('w:sdt'):continue
        if b.tag==qn('w:p') and heading(text_of(b)) is not None:
            end=i;break
        if b.tag==qn('w:p') and text_of(b).strip():
            literal_paragraph(b,document)
            if any((n.tag==qn('w:t') and any(c in (n.text or '') for c in ('\n','\r')))
                    or (n.tag==qn('w:br') and n.get(qn('w:type')) not in (None,'textWrapping')) for n in b.iter()):
                raise ValueError('Unproved physical narrative line-break projection')
        style=b.find('./'+qn('w:pPr')+'/'+qn('w:pStyle'))
        if b.tag==qn('w:p') and text_of(b).strip() and style is not None and style.get(qn('w:val'),'').lower().startswith('heading'):
            raise ValueError('Unknown nonblank heading within narrative envelope')
        if text_of(b).strip() and b.tag!=qn('w:p'):
            raise ValueError('Narrative table/wrapper has no proved physical projection')
    records=[r for r in parsed['records'] if start<r['locator']['body_block']<end and r['raw_text'].strip()]
    physical=[i for i in range(start+1,end) if body[i].tag==qn('w:p') and text_of(body[i]).strip()]
    if [r['locator']['body_block'] for r in records]!=physical or any(r['section']!=section or r['locator'].get('table') is not None for r in records):
        raise ValueError('Narrative physical paragraphs are not completely indexed')
    return records

def source_paragraph_findings(parent, source, operator, module, template_sha):
    """Complete source p1/p2/p3 blocks; no numerical subclaim inference."""
    if source['reference']['kind']!='LOCKED_SOURCE_FROM_INDEPENDENT_INPUTS' or parent['locator'] is None:
        return []
    raw=parent['raw_reported_text'];expected=source['reference'].get('summary_text',source['reference']['text'])
    actual=raw.split('\n\n');parts=expected.split('\n\n')
    node=next(n for n in ast.parse(module).body if isinstance(n,ast.FunctionDef) and n.name=='generate_executive_summary')
    job=operator.get('program',operator)['job_type']
    names=['p1','p2','p3']
    if job=='CMT PLUG WITH CT':
        names.append('important')
        returns=[n for n in ast.walk(node) if isinstance(n,ast.Return) and isinstance(n.value,ast.JoinedStr)
            and [v.value.id for v in n.value.values if isinstance(v,ast.FormattedValue) and isinstance(v.value,ast.Name)]==names]
        if len(returns)!=1:return []
        final=returns[0]
    else:final=node.body[-1]
    # Pin the original non-CT return's source-owned paragraph boundaries.
    if not isinstance(final,ast.Return) or not isinstance(final.value,ast.JoinedStr):return []
    values=final.value.values
    if len(values)!=2*len(names)-1 or [v.value for v in values if isinstance(v,ast.Constant)]!=['\n\n']*(len(names)-1):return []
    if [v.value.id for v in values if isinstance(v,ast.FormattedValue) and isinstance(v.value,ast.Name)]!=names:return []
    if len(parts)!=len(names) or len(actual)!=len(names) or len(set(parts))!=len(names) or len(set(actual))!=len(names) or any(not p.strip() for p in actual):return []
    preamble={n.targets[0].id:ast.literal_eval(n.value) for n in node.body if isinstance(n,ast.Assign)
        and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ('p1','p2')}
    if parts[:2]!=[preamble.get('p1'),preamble.get('p2')]:return []
    findings=[];offset=0
    for i,(reported,wanted) in enumerate(zip(actual,parts)):
        findings.append(dict(parent,field='executive_summary.paragraph',source_wording=wanted,
            raw_reported_text=reported,result='MATCH' if equivalent(reported)==equivalent(wanted) else 'DISCREPANCY',
            reason='Complete source-owned paragraph in the proved single physical summary; no scalar claim',
            source_expression=names[i],source_ast_line=final.lineno,
            source_expression_sha256=sha256(ast.dump(final.value,include_attributes=False).encode()).hexdigest(),
            source_module_sha256=sha256(module).hexdigest(),job_type=job,
            character_span=[offset,offset+len(reported)],span_unit='character offsets in original C01R paragraph',
            measurement=False,read_only=True,correction_eligible=False,
            block_proof={'producer':'phase_10_procedure.py:generate_executive_summary',
                'module_sha256':sha256(module).hexdigest(),'template_sha256':template_sha,
                'physical_envelope':parent['association_proof'],'character_span':[offset,offset+len(reported)],
                'span_unit':'character offsets in original C01R paragraph','measurement':False}))
        offset+=len(reported)+2
    return findings


def placement_findings(parsed,source,document,*,path=None):
    """Four original report fields in visible, uniquely attributed Data slots."""
    from c05_fluids import visible_table
    from comparison_records import rows,regular_columns,finding,tables
    from c02_compare import program_bindings
    try:
        bindings=program_bindings(path,parsed) if path is not None else {}
    except (ValueError,OSError):
        return []
    fields=(('Top','top'),('Bottom','bottom'),('OH-CSG Excess','excess_oh'),('CSG-CSG Excess','excess_csg'))
    result=[]
    for role,expected in source['reference'].get('printed_placement',{}).items():
        title=role+' Cement Slurry Data'
        matching=[t for t in tables(parsed) if t[0]['section']=='cement'
                  and bindings.get(t[0]['locator']['table'],t[0]['table_anchor'])==title]
        table=visible_table(parsed,matching[0][0]['table_anchor'],'cement',document) if len(matching)==1 else None
        table=table if table and all(r['association']==role and r['association_state']=='EXPLICIT' for r in table) else None
        rr=rows(table) if table else []
        for label,key in fields:
            candidates=[row[i+1] for row in rr if len(row)==4 and regular_columns(row) for i in (0,2) if row[i]['raw_text']==label]
            record=candidates[0] if len(candidates)==1 else None;value=expected[key]
            full=source['reference'].get('placement_source_values',{}).get(role,{}).get(key)
            f=finding(record,'placement.'+key,value,full,'','phase_10_procedure._attach_placement_fields / placement.slurry_intervals / resolve_report_excess',numeric=False)
            f.update(slurry=role,reference_kind='SOURCE_REPORT_PLACEMENT',read_only=True,correction_eligible=False,
                independent_reference_sha256=source['operator_input_sha256'])
            if record and value=='N/A' and record['raw_text']=='N/A':f.update(result='MATCH',reason='Source-defined inapplicable report excess; not an inferred measured value')
            result.append(f)
    return result


def compare_document(path, operator, *, _current_reference=None):
    parsed=parse_docx(path)
    if parsed['status']=='REJECTED':return parsed
    finding={'field':'executive_summary','section':'summary','slurry':None,'locator':None,
        'result':'NOT_VERIFIABLE','reason':'Independent projection unavailable',
        'raw_reported_text':None,'reported_state':'MISSING','source_wording':None,
        'source_function':None,'original_source_orders':[],'association_proof':None}
    source={};admitted=False
    extra=[]
    from comparison_records import spacer_claim_route
    from docx import Document
    program=operator.get('program',operator)
    if 'manual_summary' not in program:
        reason=spacer_claim_route(parsed,program,Document(path))
        if reason:return {'status':'NOT_VERIFIABLE','reason':reason,'findings':[], 'records':parsed['records']}
    try:
        source=request(operator) if _current_reference is None else _current_reference
        verify_source()
        if not isinstance(source,dict) or not isinstance(source.get('reference'),dict):
            raise ValueError('C08 reference envelope is unproved')
        if source.get('source_sha')!=SOURCE_SHA or source.get('operator_input_sha256')!=sha256(json.dumps(operator,sort_keys=True,allow_nan=False).encode()).hexdigest():
            raise ValueError('C08 current source/operator identity is unproved')
        manifest=(SNAPSHOT.parent/'evidence/snapshot.sha256').read_bytes()
        if sha256(manifest).hexdigest()!=MANIFEST_SHA:raise ValueError('C08 source manifest drift')
        locked=dict(line.split('  ',1)[::-1] for line in manifest.decode().splitlines())
        template_sha=sha256((SNAPSHOT/'master_template.docx').read_bytes()).hexdigest()
        if template_sha!=locked['snapshot/master_template.docx'] or source.get('template_sha256')!=template_sha:
            raise ValueError('C08 template identity is unproved')
        manual=operator.get('manual_summary')
        kind='INDEPENDENT_APPROVED_MANUAL_TEXT' if manual is not None else 'LOCKED_SOURCE_FROM_INDEPENDENT_INPUTS'
        if source['reference']['kind']!=kind:raise ValueError('C08 reference mode crossed')
        if manual is not None:
            if (source['reference']['text']!=manual['text'] or source['reference'].get('approval_reference')!=manual['approval_reference']
                    or source['reference'].get('text_sha256')!=manual['text_sha256']):
                raise ValueError('C08 independent manual authority crossed')
        else:
            module=(SNAPSHOT/'phase_10_procedure.py').read_bytes()
            producer='phase_10_procedure.py:generate_executive_summary'
            ct=operator.get('program',operator)['job_type']=='CMT PLUG WITH CT'
            if ((source['reference'].get('summary_function') if ct else source['reference'].get('function'))!=producer
                    or producer not in source['reference'].get('source_calls',[])
                    or not isinstance(source.get('source_module_sha256'),dict)
                    or sha256(module).hexdigest()!=locked['snapshot/phase_10_procedure.py']
                    or source['source_module_sha256'].get('phase_10_procedure.py')!=sha256(module).hexdigest()):
                raise ValueError('C08 source producer identity is unproved')
            if operator.get('program',operator)['job_type']=='CMT PLUG WITH CT':
                required={'phase_7_lab.py:render','project_state.py:require_ct_report_implementation','project_state.py:prepare_calculations','phase_10_procedure.py:build_master_context'}
                if (source['reference'].get('ct_admission',{}).get('state')!='ORIGINAL_SOURCE_GATE_ADMITTED'
                        or not required<=set(source['reference'].get('source_calls',[]))):raise ValueError('CT original source gate/review proof is absent')
        expected=source['reference'].get('summary_text',source['reference']['text'])
        if not isinstance(expected,str) or not expected.strip():raise ValueError('C08 expected text is unproved')
        admitted=True
        finding.update(source_wording=expected,
            independent_reference_sha256=source.get('operator_input_sha256') or source['reference']['text_sha256'],
            reference_kind=source['reference']['kind'],source_function='phase_10_procedure.py:generate_executive_summary' if manual is None else source['reference']['function'])
        records=section_records(path,parsed,'summary')
        finding['original_source_orders']=[r['source_order'] for r in records]
        if len(records)!=1:
            finding['reason']='Pinned template has one summary paragraph with internal breaks; missing/repeated/split physical paragraphs unverified'
        else:
            record=records[0];raw=record['raw_text']
            finding.update(locator=record['locator'],raw_reported_text=raw,reported_state=record['value_state'],
                association_proof='Unique Executive Summary envelope; one physical source-template paragraph; complete raw record',
                result='MATCH' if equivalent(raw)==equivalent(expected) else 'DISCREPANCY',
                reason='Exact independent/source wording and break order, horizontal whitespace only')
            if record['value_state'] in ('MISSING','DASH','NA_PRINTED'):
                finding.update(result='NOT_VERIFIABLE',reason='Printed absence is not a narrative reference')
            elif manual is None:extra=source_paragraph_findings(finding,source,operator,module,template_sha)
    except (ValueError,TypeError,KeyError,OSError) as error:
        finding.update(result='NOT_VERIFIABLE',reason='C08 independent reference or physical Summary proof unavailable; manual review required.',reference_refusal=str(error))
    if admitted:
        from docx import Document
        extra+=placement_findings(parsed,source,Document(path),path=path)
    result=finish(parsed,source,[finding,*extra],[
        'PARTIAL_FINDINGS_ONLY; C01R claims remain indexed. No overall program PASS.',
        'Only the pinned single-paragraph summary presentation is supported; unknown structure fails closed.',
        'CT source admission is conditional on the original gate; authentic goldens and whole-program narrative parity NOT VERIFIED.',
        'Document-control metadata outside the source summary is not compared by C08.'])
    result['source_reference_admitted']=admitted
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('docx');parser.add_argument('operator_json')
    args=parser.parse_args();operator=read_json(Path(args.operator_json).read_text())
    print(json.dumps(compare_document(args.docx,operator),sort_keys=True,ensure_ascii=False,allow_nan=False))


if __name__=='__main__':main()
