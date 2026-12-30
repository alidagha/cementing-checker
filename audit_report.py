"""English, evidence-only audit projection; no engineering or source execution."""
from collections import Counter
from io import BytesIO
from hashlib import sha256
import json
import re
import zipfile
from docx import Document
from docx.shared import Inches, Pt
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

SCHEMA='audit.1'
LIMIT=32*1024*1024
EXCLUSIONS='Hardware Word; cover/document control/TOC; survey; IOD; pore/frac; Centralizer/AGCO; schematic; attachments/images/charts; Simulation/CFW/R4A/acceleration.'


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def literal(value):
    text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False)
    if re.search(r'(?:/workspace/|/tmp/|file://|[A-Za-z]:\\|\\\\[^\\])',text):
        raise ValueError('Audit contains a private/path-shaped value; export refused without truncation')
    if any(not (c in '\t\n\r' or 0x20<=ord(c)<=0xD7FF or 0xE000<=ord(c)<=0xFFFD or 0x10000<=ord(c)<=0x10FFFF) for c in text):
        return 'Escaped literal: '+json.dumps(text,ensure_ascii=True)
    return text


def projection(report, inspection, copy, generated):
    """Consume only existing in-scope G07 rows and verified current C10 evidence."""
    blocks=[]
    def p(text):blocks.append({'paragraph':literal(text)})
    def table(headers,rows):
        blocks.append({'table':[[literal(v) for v in headers]]+[[literal(v) for v in row] for row in rows]})
    p('Cementing Program — Checker Audit Report');p('PARTIAL_FINDINGS_ONLY — not engineering program approval')
    p('BEFORE / AFTER AUDIT — CURRENT VERIFIED CORRECTED COPY' if copy else 'BASELINE AUDIT — NO CURRENT CORRECTED COPY')
    inputs=report['receipt']['inputs_snapshot'];p('Generated UTC: '+generated)
    table(['Run / scope','Actual evidence'],[
        ['Original run outcome',report['run_outcome']],['Job',inputs.get('job_type')],['Active roles',inputs.get('active_fluids')],
        ['Report ID',report['report_id']],['Run ID',report['receipt']['run_id']],['Original DOCX SHA256',report['document_sha256']],
        ['Independent input SHA256',report['operator_sha256']]])
    p('Coverage and review priorities — discrepancies require review; missing, unimplemented and blocked claims are not checked engineering findings.')
    table(['Adapter','Actual availability'],list(report['availability'].items()))
    p('Completed adapters: '+literal(report['completed_adapters']))
    judgments=[(row,j) for row in report['rows'] for j in row['Judgments']]
    p('Original judgment counts (overlapping judgments, not verified claim counts): '+literal(dict(Counter(j['finding'].get('result','NOT_VERIFIABLE') for _,j in judgments))))
    physical={digest(j['finding']['locator']) for _,j in judgments if j['finding'].get('locator') is not None}
    p('In-scope physical locator groups: '+str(len(physical))+'; locator-less judgments: '+str(sum(j['finding'].get('locator') is None for _,j in judgments))+'. No engineering pass percentage.')
    selected={};after={};group_matches=[]
    if copy:
        tx=copy['transaction'];p('Actual applied edits — explicit selected cells only')
        for item in tx['selected']:
            adapter='Cementing Program' if item.get('authority')=='B4' else 'C02'
            before=tx['program_before']['findings'] if adapter=='Cementing Program' else tx['comparison_before']['findings']
            following=tx['program_after']['findings'] if adapter=='Cementing Program' else tx['comparison_after']['findings']
            a=[f for f in before if f.get('field')==item['field'] and f.get('slurry')==item['slurry'] and f.get('locator')==item['locator']]
            b=[f for f in following if f.get('field')==item['field'] and f.get('slurry')==item['slurry'] and f.get('locator')==item['locator']]
            if len(a)!=1 or len(b)!=1 or a[0]['result']!='DISCREPANCY' or b[0]['result']!='MATCH' or b[0]['raw_reported_text']!=item['replacement']:
                raise ValueError('Applied audit edit lacks exact before/after authority')
            selected[(adapter,digest(item['locator']),item['field'])]=item
        table(['Role / material / locator','Authority / field','Original -> source -> candidate','Verified result / finding / row'],[
            [str(x['slurry'])+' / '+literal(x.get('material_identity'))+' / '+literal(x['locator']),a+' / '+str(x['field']),
             literal(x['original_raw_text'])+' -> '+literal(x['replacement'])+' -> '+literal(x['replacement']),
             'DISCREPANCY -> MATCH; '+x['finding_id']+'; '+str(x.get('row_group_id'))] for (a,_,_),x in selected.items()])
        for group in tx.get('row_groups',[]):
            if group['group_id'] in tx.get('completed_additives_rows',[]):
                for member in group['members']:
                    f=member['finding']
                    if f['result']=='MATCH':group_matches.append([group['material_identity'],f['field'],f['locator'],member['replacement'],'Reverified MATCH; not selected or edited'])
        if group_matches:table(['Material','Field','Locator','Source/candidate','No-edit member'],group_matches)
        p('Copy ID: '+copy['copy_id']+'; copy run: '+copy['receipt']['copy_run_id'])
        p('Corrected DOCX SHA256: '+copy['receipt']['output_sha256']+'; selected count: '+str(len(tx['selected'])))
        p('Completed narrow Additives rows: '+literal(tx.get('completed_additives_rows',[]))+'; global dependency_group_complete: false')
        p('Only C02 and, where present, B4 were rechecked. C02 raw-only B4 locations remain UNIMPLEMENTED; they do not become C02 MATCH.')
        for adapter,key in [('C02','comparison_after'),('Cementing Program','program_after')]:
            if key in tx:
                for f in tx[key]['findings']:
                    token=(adapter,digest(f.get('locator')),f.get('field'))
                    if token in after:raise ValueError('Ambiguous candidate audit finding')
                    after[token]=f
    else:p('No corrected copy created/current; no corrections credited. After values: not applicable / not run.')
    offers={}
    if inspection:
        for item in inspection['proposal']['proposals']:
            offers[(digest(item['locator']),item['field'])]=item
    p('Complete original in-scope findings — original order and all overlapping judgments retained')
    rows=[]
    for row,j in judgments:
        f=j['finding'];loc=f.get('locator');adapter=j['adapter'];token=(adapter,digest(loc),f.get('field'));candidate=after.get(token)
        overlay='NOT_VERIFIABLE — physical/UI visibility unproved' if 'UI: NOT_VERIFIABLE' in row['Status'] else str(f.get('result'))
        offer=offers.get((digest(loc),f.get('field')));action='Original finding; no correction offer'
        if token in selected:action='Actually selected and applied'
        elif offer:action='Not applied: '+offer['action']+'; '+str(offer.get('reason'))
        if copy:
            candidate_text=(literal(candidate.get('raw_reported_text'))+'; '+str(candidate['result'])+'; '+('Applied' if token in selected else 'Unselected / retained or reverified')) if candidate else 'Not reverified on corrected copy — original finding shown'
        else:candidate_text='Not applicable / not run'
        rows.append([adapter+' / '+literal(f.get('section'))+' / '+literal(f.get('slurry') or f.get('fluid') or f.get('association')),
            literal(f.get('field'))+'\n'+literal(loc),literal(f.get('raw_reported_text')),
            literal(f.get('source_rounded_expected',f.get('source_wording')))+'\nUnit: '+literal(f.get('unit'))+'\nExposed full precision: '+literal(f.get('full_precision_expected')),
            'Underlying: '+str(f.get('result'))+'; effective: '+overlay+'\n'+str(f.get('reported_state'))+'\n'+str(f.get('reason')),
            candidate_text+'\n'+action,
            literal(f.get('source_function'))+'\n'+literal(f.get('source_sha'))+'\nIndependent reference: '+literal(f.get('independent_reference_sha256'))])
    if rows:table(['Adapter / section / role','Field / full locator','Original claim','Source / units / precision','Original judgment / visibility / reason','Candidate / application','Source provenance'],rows)
    else:p('No in-scope findings were produced; no checked credit.')
    p('Limitations and traceability')
    p('All judgments are partial. Raw UNIMPLEMENTED, missing, ambiguous, blocked and NOT_RUN items receive no checked credit. Original MATCH is not full-program approval. Other adapters are not reverified on the copy. C04/G06 what-if previews are not applied. Inferred DV is an interval, not an independent exact allowance. Measured and calculated data are not interchangeable.')
    p('Excluded categories only: '+EXCLUSIONS)
    p('W2 HOLD. Native Windows/Microsoft Word and authentic paired Golden are NOT_VERIFIABLE / NOT_RUN. No approval or signature is supplied.')
    table(['Identity','Full value'],list(report['pins'].items())+[
        ['Report / input binding',report['report_id']+' / '+report['operator_sha256']],
        ['Actual copy receipt digest',digest(copy['receipt']) if copy else 'Not applicable'],
        ['Actual transaction digest',copy['receipt']['transaction_sha256'] if copy else 'Not applicable']])
    p('Literal encoding: null means absent/unexposed, not zero. Values containing illegal OOXML codepoints use an explicitly labelled lossless JSON escaped literal. No data are silently truncated.')
    return {'schema':SCHEMA,'blocks':blocks}


def render(model):
    if sum(len(text.encode()) for b in model['blocks'] for text in ([b['paragraph']] if 'paragraph' in b else [v for row in b['table'] for v in row]))>LIMIT:raise ValueError('Audit text exceeds safe32MiB rendering bound; no findings truncated')
    doc=Document();section=doc.sections[0];section.top_margin=section.bottom_margin=Inches(.55);section.left_margin=section.right_margin=Inches(.45)
    normal=doc.styles['Normal'];normal.font.name='Calibri';normal.font.size=Pt(8);normal.paragraph_format.space_after=Pt(4)
    # The library default thumbnail is not part of this asset-free audit.
    for key,rel in list(doc.part.package.rels.items()):
        if rel.reltype.endswith('/metadata/thumbnail'):del doc.part.package.rels[key]
    for index,block in enumerate(model['blocks']):
        if 'paragraph' in block:
            style='Title' if index==0 else 'Heading 1' if block['paragraph'].startswith(('Coverage and review priorities','Actual applied edits','Complete original in-scope','Limitations and traceability')) else None
            doc.add_paragraph(block['paragraph'],style=style)
        else:
            values=block['table'];table=doc.add_table(rows=1,cols=len(values[0]));table.style='Table Grid';table.autofit=True
            header=table.rows[0];mark=OxmlElement('w:tblHeader');header._tr.get_or_add_trPr().append(mark)
            for cell,text in zip(header.cells,values[0]):cell.text=text
            for row in values[1:]:
                for cell,text in zip(table.add_row().cells,row):cell.text=text
    out=BytesIO();doc.save(out);raw=out.getvalue();validate(raw,model);return raw


def validate(raw,model):
    if type(raw) is not bytes or not 0<len(raw)<=LIMIT:raise ValueError('Audit exceeds safe32MiB boundary')
    with zipfile.ZipFile(BytesIO(raw)) as z:
        if z.testzip() is not None or len(z.namelist())!=len(set(z.namelist())):raise ValueError('Unsafe audit package')
        for name in z.namelist():
            if name.endswith('.bin') or '/media/' in name or '/embeddings/' in name:raise ValueError('Unexpected audit asset')
            if name.endswith('.rels') and b'TargetMode="External"' in z.read(name):raise ValueError('External audit resource prohibited')
    doc=Document(BytesIO(raw));actual=[]
    for element in doc.element.body:
        if element.tag==qn('w:p'):
            from docx.text.paragraph import Paragraph
            actual.append({'paragraph':Paragraph(element,doc).text})
        elif element.tag==qn('w:tbl'):
            from checker_parser import text_of
            actual.append({'table':[[text_of(c) for c in row.findall(qn('w:tc'))] for row in element.findall(qn('w:tr'))]})
        elif element.tag!=qn('w:sectPr'):raise ValueError('Unexpected audit body')
    forbidden={qn('w:'+x) for x in ('hyperlink','fldSimple','fldChar','instrText','drawing','pict','object','vanish','webHidden','ins','del','sdt','altChunk')}
    if any(e.tag in forbidden for e in doc.element.iter()) or actual!=model['blocks']:raise ValueError('Audit contents differ from current evidence')
