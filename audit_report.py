"""English, evidence-only audit projection; no engineering or source execution."""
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


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def literal(value):
    text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False)
    if re.search(r'(?:/workspace/|/tmp/|file://|[A-Za-z]:\\|\\\\[^\\])',text):
        raise ValueError('Audit contains a private/path-shaped value; export refused without truncation')
    if any(not (c in '\t\n\r' or 0x20<=ord(c)<=0xD7FF or 0xE000<=ord(c)<=0xFFFD or 0x10000<=ord(c)<=0x10FFFF) for c in text):
        return 'Escaped literal: '+json.dumps(text,ensure_ascii=True)
    return text


# These are source-template titles, not additional checking/admission rules.
SECTIONS={'summary':'Executive Summary','geothermal':'III. Geothermal Temperature Profile',
    'fluids':'IV. Fluids Sequence','cement':'V. Cementing Program','preflush':'VI. Pre-flush Program',
    'lab':'VII. Laboratory Report','procedure':'X. Cementing Procedure'}
TABLES={'Temperature':('geothermal',1),'Fluids':('fluids',1),
    '{{ s.name }} Cement Slurry Data':('cement',None),'{{ s.name }} Cement Slurry Blend Data':('cement',1),
    '{{ s.name }} Cement Slurry Additives Data':('cement',1),'Pre Flush Data':('preflush',2),
    'Spacer Data':('preflush',2),'Spacer Additives Data':('preflush',2),
    'Scavenger Cement Slurry Data':('preflush',None),'Scavenger Cement Slurry Blend Data':('preflush',1),
    'Scavenger Cement Slurry Additives Data':('preflush',1),'Test Basic Data':('lab',None),
    'Conventional':('lab',1),'Rheology Test':('lab',2),'Free Water Test':('lab',None),
    'Thickening Time Test':('lab',2),'Compressive Strength Test':('lab',None),
    'Spacer Lab Results':('lab',1),'Spacer Rheology':('lab',2)}


def _words(value):
    return ' '.join(str(value or '').split())


def _vocabulary():
    """Read only verified source labels. C01R remains the sole claim extractor."""
    from c10_corrections import ROOT,TEMPLATE_SHA
    raw=(ROOT/'snapshot/master_template.docx').read_bytes()
    if sha256(raw).hexdigest()!=TEMPLATE_SHA:raise ValueError('Audit template identity changed')
    result={}
    for table in Document(BytesIO(raw)).tables:
        title=_words(table.cell(0,0).text)
        if title not in TABLES:continue
        section,header=TABLES[title];rows=[[c.text for c in r.cells] for r in table.rows]
        slots={};expressions={}
        for ri,row in enumerate(rows):
            previous=''
            for ci,text in enumerate(row):
                clean=_words(text)
                if '{{' in text and '{%tr' not in text:
                    label=(_words(rows[header][ci]) if header is not None and ci<len(rows[header]) and ri>header else previous)
                    if label and '{{' not in label and '{%' not in label:
                        slots[(ri,ci)]=(label,text)
                        for expr in re.findall(r'\{\{(.*?)\}\}',text):expressions[re.sub(r'\s+','',expr)]=(label,text)
                elif clean and '{%' not in clean:previous=clean
        result[title]={'section':section,'headers':[_words(x) for x in rows[header]] if header is not None else [],
            'header':header,'slots':slots,'expressions':expressions}
    if set(result)!=set(TABLES):raise ValueError('Source report vocabulary is incomplete')
    return result


def _shown(value):
    if value is None:return 'Not stated'
    if value=='':return 'Blank'
    if isinstance(value,(str,int,float)):return literal(str(value))
    if isinstance(value,list) and all(isinstance(v,(str,int,float)) for v in value):return ' → '.join(_shown(v) for v in value)
    return 'Not established'


def _expected(f,context,adapter,report,copy):
    value=f.get('source_wording',f.get('source_rounded_expected'))
    if str(f.get('field','')).startswith('gross_additive.') and isinstance(value,list) and len(value)==2:
        return _shown(value[0])+' to '+_shown(value[1])+' (compatible range)'
    role=context['role'];kind='blend' if 'Blend Data' in context['table'] else 'additives'
    if context.get('material_identity') and adapter in ('C02','Cementing Program'):
        if adapter=='C02':
            result=(copy['transaction'].get('comparison_after') if copy else None) or report['results'].get('C03',{}).get('c02',{}) or report['results'].get('C02',{})
        else:
            result=(copy['transaction'].get('program_after') if copy else None) or report['results'].get('Cementing Program',{})
        reference=result.get('reference',{});reference=reference.get('reference',reference)
        items=reference.get('slurries',{}).get(role,{}).get(kind,[])
        matches=[row for row in items if [str(row.get(k,'')) for k in ('Item','Name','Material Type')]==context['material_identity']]
        if len(matches)==1 and context['parameter'] in matches[0]:return _shown(matches[0][context['parameter']])
    text=_shown(value);pattern=context.get('pattern','')
    if value is not None and not isinstance(value,(dict,list)) and text not in ('-','N/A') and pattern.count('{{')==1:
        before,rest=pattern.split('{{',1);_,after=rest.split('}}',1)
        if before and not text.startswith(before):text=before+text
        if after and not text.endswith(after):text+=after
    return text


def _material_label(material,identity,locator,records,header=1):
    """Use printed identity only when another row shares this display Name."""
    peers=[r for r in records if r['locator'].get('table')==locator.get('table')
        and r['locator'].get('body_block')==locator.get('body_block')
        and r['locator'].get('table_path')==locator.get('table_path')
        and r['locator'].get('column')==1 and r['locator'].get('row',0)>header
        and r['raw_text']==material]
    if identity is None or len({r['locator']['row'] for r in peers})<2:return material
    identities=[]
    for peer in peers:
        cells=sorted([r for r in records if r['locator'].get('table')==locator.get('table')
            and r['locator'].get('body_block')==locator.get('body_block')
            and r['locator'].get('table_path')==locator.get('table_path')
            and r['locator'].get('row')==peer['locator']['row']
            and r['locator'].get('column') in (0,1,2)],key=lambda r:r['locator']['column'])
        if [r['locator']['column'] for r in cells]!=[0,1,2]:return material
        identities.append([str(r['raw_text']) for r in cells])
    if identity[2] and sum(row[2]==identity[2] for row in identities)==1:
        return material+' (Material Type: '+identity[2]+')'
    if identity[0] and sum(row[0]==identity[0] for row in identities)==1:
        return material+' (Item '+identity[0]+')'
    return material+' (Item '+identity[0]+'; Material Type: '+identity[2]+')'


def _context(f,record,vocabulary,records,active):
    field=f.get('field') or '';role=f.get('slurry') or f.get('fluid') or f.get('association') or (record or {}).get('association') or ''
    section=f.get('section') or (record or {}).get('section');title=_words((record or {}).get('table_anchor'))
    if f.get('result') in ('MATCH', 'DISCREPANCY'):
        if section == 'cement' and (field in ('yield','density','sacks','field_additive')
                                    or field.startswith(('cement_program.','placement.'))):
            from c02_compare import program_title
            title=program_title(title)
        elif section == 'preflush' and field.startswith('preflush.') and title in ('Preflush Data', 'preflush Data'):
            title='Pre Flush Data'

    for source,contract in vocabulary.items():
        expected=source.replace('{{ s.name }}',str(role))
        if title!=expected:continue
        if '{{ s.name }}' in source and role not in active:return None
        loc=(record or {}).get('locator') or {};row=loc.get('row');column=loc.get('column');parameter='';pattern=''
        expression=re.sub(r'\s+','',str(f.get('source_projection_expression','')))
        if expression in contract['expressions']:parameter,pattern=contract['expressions'][expression]
        elif contract['header'] is not None and row is not None and column is not None and row>contract['header'] and column<len(contract['headers']):
            parameter=contract['headers'][column]
            # Repeated material-row positions come from C01R, not template row indices.
            patterns=[p for (ri,ci),(label,p) in contract['slots'].items() if ci==column and label==parameter]
            if patterns:pattern=patterns[0]
        elif (row,column) in contract['slots']:parameter,pattern=contract['slots'][(row,column)]
        material=f.get('material');identity=None
        if ('Blend Data' in title or 'Additives Data' in title) and row is not None and row>1:
            same=[r for r in records if r['locator'].get('table')==loc.get('table') and r['locator'].get('body_block')==loc.get('body_block') and r['locator'].get('table_path')==loc.get('table_path') and r['locator'].get('row')==row and r['locator'].get('column')==1]
            if len(same)==1 and not material:material=same[0]['raw_text']
            row_cells=[r for r in records if r['locator'].get('table')==loc.get('table') and r['locator'].get('body_block')==loc.get('body_block') and r['locator'].get('table_path')==loc.get('table_path') and r['locator'].get('row')==row and r['locator'].get('column') in (0,1,2)]
            row_cells=sorted(row_cells,key=lambda r:r['locator']['column'])
            if [r['locator']['column'] for r in row_cells]==[0,1,2]:identity=[str(r['raw_text']) for r in row_cells]
        return {'section':contract['section'],'table':title,'parameter':parameter,'role':role,'material':material or '',
            'pattern':pattern,'material_identity':identity,'material_label':_material_label(material or '',identity,loc,records,contract['header'] or 1),'structural':not parameter or row==0 or row==contract['header']}
    if record and record.get('locator',{}).get('table') is None and section in SECTIONS:
        note=record.get('note');step=record.get('step')
        if note is not None:return {'section':section,'table':str(role),'parameter':'NOTE '+str(note),'role':role,'material':'','structural':False}
        if section=='procedure' and step is not None:return {'section':section,'table':str(role),'parameter':'Step '+str(step),'role':role,'material':'','structural':False}
        if section in ('summary','procedure') and field and f.get('result')!='UNIMPLEMENTED':
            return {'section':section,'table':str(role),'parameter':SECTIONS[section],'role':role,'material':'','structural':False}
    if field=='ordered_notes.sequence':
        return {'section':'procedure','table':'','parameter':'NOTES — order','role':'','material':'','structural':False}
    if f.get('source_projection_expression'):
        expression=re.sub(r'\s+','',str(f['source_projection_expression']))
        known=[(title,contract,contract['expressions'][expression]) for title,contract in vocabulary.items() if expression in contract['expressions']]
        if len(known)==1:
            title,contract,(label,pattern)=known[0]
            return {'section':contract['section'],'table':title.replace('{{ s.name }}',str(role)),'parameter':label,'pattern':pattern,'role':role,'material':f.get('material') or '', 'structural':False}
    # Existing source-qualified omissions have no physical record. These exact
    # field families already name printed slots; they confer no new admission.
    if field.startswith('fluid.'):
        names={'material_name':'Name','density':'Density (lb/ft3)','volume':'Volume (bbl)','pump_rate':'Pump Rate (bbl/min)',
            'duration_str':'Duration (hr:mn)','cumul_time_str':'Cumulated Time (hr:mn)','type':'Type',
            'row_membership':'Type / Name','execution_order':'Type — order'}
        key=field.removeprefix('fluid.')
        if key in names:return {'section':'fluids','table':'Fluids','parameter':names[key],'role':role or f.get('material') or '', 'material':'','structural':False}
    if field=='cement_program.preparation':return {'section':'cement','table':str(role),'parameter':'Mixing NOTE / lbs or gal (with dead Vol.)','role':role,'material':'','structural':False}
    if field.startswith('well.'):
        names={'geo_md':'MD (m)','geo_tvd':'TVD (m)','bhst':'BHST (degF)','geo_gradient':'Gradient (degF/100ft)'}
        if field[5:] in names:return {'section':'geothermal','table':'Temperature','parameter':names[field[5:]],'role':'','material':'','structural':False}
    if section not in SECTIONS:
        for prefix,domain in [('lab.','lab'),('preflush.','preflush'),('spacer.','preflush'),('standalone_spacer.','preflush'),('scavenger.','preflush'),('procedure.','procedure'),('summary.','summary'),('placement.','cement')]:
            if field.startswith(prefix):section=domain;break
    if section in SECTIONS and field and f.get('result') not in ('UNIMPLEMENTED','MATCH'):
        return {'section':section,'table':'','parameter':SECTIONS[section],'role':role,'material':f.get('material') or '', 'structural':False,'unassociated':True}
    return None


def _table_name(context):
    title=context['table'];role=str(context['role'])
    return role+' — '+title if role and title and title!=role and not title.startswith(role+' ') else title or role


def _reason(f,hidden=False):
    field=f.get('field') or '';reason=str(f.get('reason','')).lower();state=str(f.get('result',''))
    if hidden:return 'The printed item could not be verified visibly and uniquely.'
    if field=='preparation_water_and_inferred_DV':return 'This mixing NOTE does not establish an exact independent preparation allowance.'
    if field=='cement_program.preparation':return 'Independent preparation information is required to verify the mixing NOTE and gross quantities.'
    if state=='DISCREPANCY':return 'Does not agree with the independent reference.'
    if any(x in reason for x in ('ambiguous','duplicate','split','not_proven','structure','association')):return 'The printed item or required reference could not be associated uniquely.'
    if any(x in reason for x in ('independent','unselected','unmeasured','conditions')):return 'Required independent information or test conditions have not been established.'
    if state=='UNIMPLEMENTED':return 'Check not available for these printed fields in the completed review.'
    return 'Not verified in the completed checks; engineering review is required.'


def projection(report, inspection, copy, generated):
    """Engineer-facing blocks; complete judgment accounting stays private/digest-bound."""
    vocabulary=_vocabulary();records=report['original_records'];by_locator={}
    for record in records:by_locator.setdefault(digest(record['locator']),[]).append(record)
    inputs=report['receipt']['inputs_snapshot'];active=inputs.get('active_fluids') or []
    selected={};after={};edits=[];completed=[];unchanged_members=[]
    if copy:
        tx=copy['transaction']
        for item in tx['selected']:
            adapter='Cementing Program' if item.get('authority')=='B4' else 'C02'
            old=tx['program_before']['findings'] if adapter=='Cementing Program' else tx['comparison_before']['findings']
            following=tx['program_after']['findings'] if adapter=='Cementing Program' else tx['comparison_after']['findings']
            candidates=lambda seq:[f for f in seq if f.get('field')==item['field'] and f.get('slurry')==item['slurry'] and f.get('locator')==item['locator']]
            a,b=candidates(old),candidates(following)
            if len(a)!=1 or len(b)!=1 or a[0]['result']!='DISCREPANCY' or b[0]['result']!='MATCH' or b[0]['raw_reported_text']!=item['replacement'] or a[0]['raw_reported_text']!=item['original_raw_text']:
                raise ValueError('Applied audit edit lacks exact before/after authority')
            if any(row['Status'].find('UI: NOT_VERIFIABLE')>=0 and any(j['finding'].get('locator')==item['locator'] for j in row['Judgments']) for row in report['rows']):raise ValueError('Selected edit conflicts with physical visibility evidence')
            token=(adapter,digest(item['locator']),item['field'])
            if token in selected or any(digest(e['locator'])==token[1] for e in selected.values()):raise ValueError('Duplicate selected physical edit')
            selected[token]=item
            rr=by_locator.get(digest(item['locator']),[])
            context=_context(a[0],rr[0] if len(rr)==1 else None,vocabulary,records,active)
            if not context or context['structural'] or context.get('unassociated'):raise ValueError('Selected edit has no proved printed template parameter')
            edits.append(dict(context,old=item['original_raw_text'],new=b[0]['raw_reported_text'],token=token))
        completed=tx.get('completed_additives_rows',[])
        unchanged_members=[member for group in tx.get('row_groups',[]) if group['group_id'] in completed for member in group['members'] if member['finding']['result']=='MATCH']
        for adapter,key in [('C02','comparison_after'),('Cementing Program','program_after')]:
            for f in tx.get(key,{}).get('findings',[]):
                token=(adapter,digest(f.get('locator')),f.get('field'))
                if token in after:raise ValueError('Ambiguous candidate audit finding')
                after[token]=f
    entries=[];covered=set();contexts=[]
    for row in report['rows']:
        for j in row['Judgments']:
            original=j['finding'];loc=original.get('locator');rr=by_locator.get(digest(loc),[])
            context=_context(original,rr[0] if len(rr)==1 else None,vocabulary,records,active)
            token=(j['adapter'],digest(loc),original.get('field'));current=after.get(token,original)
            entry={'adapter':j['adapter'],'finding_sha256':digest(original),'locator':loc,'field':original.get('field'),
                'original':original,'candidate':after.get(token),'disposition':None}
            entries.append(entry);contexts.append((entry,row,context,current,token))
            if context and not context['structural'] and original.get('field') and original.get('result')!='UNIMPLEMENTED' and loc is not None:covered.add(digest(loc))
    # Conflicting judgments remain distinct. Identical engineering facts alone
    # may share a visible row; a raw-only duplicate never adds a new issue.
    facts={}
    for e,row,c,f,t in contexts:
        if c and not c['structural'] and f.get('result') in ('MATCH','DISCREPANCY'):
            key=(digest(e['locator']),e['field'],c['role'])
            facts.setdefault(key,set()).add(digest([f.get('raw_reported_text'),f.get('source_rounded_expected'),f.get('result')]))
    discrepancies={};review={};matched=set();present=set();coverage={}
    for e,row,c,f,token in contexts:
        original=e['original'];field=original.get('field') or '';loc=e['locator'];state=f.get('result','NOT_VERIFIABLE')
        if c:present.add(c['section'])
        if token in selected:e['disposition']='corrected';continue
        if state=='UNIMPLEMENTED' and loc is not None and digest(loc) in covered:e['disposition']='duplicate raw record; qualified engineering authority retained';continue
        if not c or c['structural']:
            if state=='DISCREPANCY' and field not in ('geometry.reference','job.word_identity'):
                raise ValueError('Engineering discrepancy has no safe template presentation binding')
            e['disposition']='structural / source-only / inactive / excluded presentation';continue
        conflict=len(facts.get((digest(loc),field,c['role']),set()))>1
        hidden='UI: NOT_VERIFIABLE' in row['Status']
        if state=='MATCH' and not hidden and not conflict:e['disposition']='matching';matched.add(c['section']);continue
        origin=' Original finding — not rechecked after correction.' if copy and token not in after else ''
        parameter=' — '.join(v for v in [_table_name(c),c.get('material_label',c['material']),c['parameter']] if v)
        raw=_shown(f.get('raw_reported_text'));expected=_expected(f,c,e['adapter'],report,copy);reason=_reason(f,hidden)+origin
        if field in ('ordered_notes.sequence','procedure.sequence') and 'expected_count' in f:
            label='NOTES' if field=='ordered_notes.sequence' else 'steps'
            raw=str(f.get('reported_count','Unconfirmed'))+' printed '+label+'; complete order/text not confirmed'
            expected=str(f['expected_count'])+' '+label+' in the approved order'
        if field=='fluid.row_membership':expected=_shown(f.get('material'));raw='No uniquely identified row' if f.get('reported_count')==0 else _shown(f.get('reported_count'))
        if conflict:reason='Conflicting findings: this printed item cannot be confirmed.'+origin
        if state=='DISCREPANCY' and not hidden:
            key=(c['section'],digest(loc),field,c['role'],parameter,raw,expected,reason)
            discrepancies[key]=[parameter,raw,expected,reason];e['disposition']='discrepancy';e['visible_key']=digest(key)
        else:
            e['disposition']='review';
            if (state=='UNIMPLEMENTED' or not field) and c['section'] in ('lab','geothermal','summary','procedure'):
                e['disposition']='review through section coverage';coverage[c['section']]=True;continue
            # Group unavailable source slots by actual table/role and reason,
            # not by low-level parser record or header count.
            key=(c['section'],c['table'],c['role'],reason)
            description=c['parameter']
            if c['material']:description=c.get('material_label',c['material'])+' — '+description
            if state!='UNIMPLEMENTED' and f.get('raw_reported_text') is not None:description+='; reported: '+raw
            review.setdefault(key,[])
            if description not in review[key]:review[key].append(description)
            e['visible_key']=digest(key)
    blocks=[]
    def p(text):blocks.append({'paragraph':literal(text)})
    def table(headers,rows):blocks.append({'table':[[literal(v) for v in headers]]+[[literal(v) for v in row] for row in rows]})
    p('Cementing Program — Review Report');p('Corrected Program Review' if copy else 'Original Program Review')
    if inputs.get('job_type'):p('Type of Job: '+str(inputs['job_type']))
    if active:p('Slurry / Fluid: '+', '.join(str(v) for v in active))
    incomplete=report['run_outcome']!='PARTIAL_FINDINGS_ONLY'
    if incomplete:p('The review is incomplete because required independent information was missing or could not be accepted. Further engineering review is required.')
    elif copy:p(str(len(edits))+' '+('value corrected' if len(edits)==1 else 'values corrected')+'; further review required.')
    elif discrepancies:p('Discrepancies require engineering review. No corrections made.')
    else:p('No discrepancies found in the completed checks; other information remains unverified. No corrections made.')
    # Section applicability comes from the actual current report, not from
    # static template presence. Pre-flush is omitted when conditionally inactive.
    for record in records:
        section=record.get('section')
        if section in ('summary','geothermal','lab','procedure'):present.add(section)
    adapter_sections={'C08':'summary','C06':'geothermal','C05':'fluids','Cementing Program':'cement','C07':'lab','C09':'procedure'}
    for adapter,section in adapter_sections.items():
        status=str(report['availability'].get(adapter,''))
        if section in present and ('NOT_RUN' in status or 'NOT_VERIFIABLE' in status or 'INPUT_' in status):coverage[section]=True
    p('Review summary')
    summary=[]
    for section,title in SECTIONS.items():
        if section not in present:continue
        if section in coverage:
            label={'lab':'Independent laboratory context is incomplete or was not provided; printed results have not been verified.',
                'procedure':'Independent procedure context is incomplete or was not provided.',
                'summary':'Independent summary context is incomplete or was not provided.',
                'geothermal':'Independent temperature context is incomplete or was not provided.'}.get(section,'Some printed items could not be verified.')
        elif section in matched:label='Completed checks reviewed; unresolved items, if any, are listed below.'
        else:label='Engineering review required; no completed verification is implied.'
        summary.append([title,label])
    if summary:table(['Program section','Review coverage'],summary)
    for section,title in SECTIONS.items():
        changes=[c for c in edits if c['section']==section];issues=[v for k,v in discrepancies.items() if k[0]==section]
        pending=[(' — '.join(v for v in [_table_name({'table':k[1],'role':k[2]}),', '.join(values)] if v),k[3]) for k,values in review.items() if k[0]==section]
        if not(changes or issues or pending):continue
        p(title)
        if changes:
            p('Corrections made');table(['Table / material / parameter','Original Word value','Verified corrected value','Status'],[
                [' — '.join(v for v in [_table_name(c),c.get('material_label',c['material']),c['parameter']] if v),_shown(c['old']),_shown(c['new']),'Corrected'] for c in changes])
            if unchanged_members:p('Other values in the selected material row were rechecked; no additional change is credited.')
        if issues:p('Outstanding discrepancies');table(['Parameter','Reported value','Expected value','Review required'],issues)
        if pending:p('Items requiring review / not verified');table(['Printed item','Review required'],pending)
    p('Review covers the checks performed on the program. Unverified items and changes outside the selected corrections require engineering review. This report is not program approval.')
    private={'template_sha256':__import__('c10_corrections').TEMPLATE_SHA,'report_id':report['report_id'],
        'original_sha256':report['document_sha256'],'input_sha256':report['operator_sha256'],
        'generated_utc':generated,'copy_id':copy['copy_id'] if copy else None,'copy_sha256':copy['receipt']['output_sha256'] if copy else None,
        'judgments':entries,'selected_edits':edits,'completed_additives_rows':completed,'reverified_unchanged_members':unchanged_members,
        'visible_discrepancies':len(discrepancies),'visible_review_groups':len(review),'coverage_sections':list(coverage)}
    return {'schema':SCHEMA,'blocks':blocks,'private':private}


def render(model):
    if sum(len(text.encode()) for b in model['blocks'] for text in ([b['paragraph']] if 'paragraph' in b else [v for row in b['table'] for v in row]))>LIMIT:raise ValueError('Audit text exceeds safe32MiB rendering bound; no findings truncated')
    doc=Document();core=doc.core_properties
    for key in ('author','last_modified_by','subject','keywords','comments','identifier','category','version'):setattr(core,key,'')
    core.title='Cementing Program — Review Report';core.language='en-US'
    from datetime import datetime,timezone
    stamp=model.get('private',{}).get('generated_utc')
    core.created=core.modified=datetime.fromisoformat(stamp) if stamp else datetime.now(timezone.utc)
    section=doc.sections[0];section.top_margin=section.bottom_margin=Inches(.55);section.left_margin=section.right_margin=Inches(.45)
    normal=doc.styles['Normal'];normal.font.name='Calibri';normal.font.size=Pt(10.5);normal.paragraph_format.space_after=Pt(4)
    # The library default thumbnail is not part of this asset-free audit.
    for key,rel in list(doc.part.package.rels.items()):
        if rel.reltype.endswith('/metadata/thumbnail'):del doc.part.package.rels[key]
    for part in doc.part.package.iter_parts():
        if str(part.partname)=='/docProps/app.xml':part._blob=b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"/>'
    for index,block in enumerate(model['blocks']):
        if 'paragraph' in block:
            style='Title' if index==0 else 'Heading 1' if block['paragraph'] in (*SECTIONS.values(),'Review summary','Corrections made','Outstanding discrepancies','Items requiring review / not verified') else None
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
    if any(getattr(doc.core_properties,key) for key in ('author','last_modified_by','subject','keywords','comments','identifier','category','version')):raise ValueError('Unexpected audit metadata')
    if any(e.tag in forbidden for e in doc.element.iter()) or actual!=model['blocks']:raise ValueError('Audit contents differ from current evidence')
