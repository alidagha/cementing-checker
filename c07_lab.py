"""C07 partial independent-observation, original-fit and source-recipe comparisons."""
import argparse
import hashlib
from collections import Counter, defaultdict
from decimal import Decimal
import json
from pathlib import Path
import re

from checker_parser import parse_docx, norm, heading, text_of, identity
from comparison_records import ROOT, tables, rows, regular_columns, finding, finish, assess, number
from engineering_source import request, SNAPSHOT
from docx import Document
from docx.oxml.ns import qn
from c10_corrections import literal
from c02_engine import read_json, SOURCE_SHA


def fluid_table(parsed, anchor, fluid, document):
    found = [t for t in tables(parsed) if norm(t[0]['table_anchor']) == norm(anchor) and t[0]['section'] == 'lab'
        and all(r['association'] == fluid and r['association_state'] == 'EXPLICIT' for r in t)]
    if len(found)!=1:return None
    table=found[0];loc=table[0]['locator'];body=document.element.body
    if loc['table_path']:return None
    sections=[b for b in body if b.tag==qn('w:p') and heading(text_of(b))=='lab']
    previous=[b for b in list(body)[:loc['body_block']] if b.tag==qn('w:p')]
    boundaries=[b for b in previous if heading(text_of(b)) is not None]
    roles=[b for b in previous if re.fullmatch(r'.+ Cement Slurry Results',text_of(b).strip())]
    try:
        if len(sections)!=1 or not boundaries or heading(text_of(boundaries[-1]))!='lab':return None
        literal(sections[0],document);literal(body[loc['body_block']],document)
        if fluid!='Spacer':
            caption=fluid+' Cement Slurry Results'
            supported={caption}
            if fluid in ('Lead #1','Lead #2'):
                supported.add(caption.replace(' #',' # '))
            # The last printed role heading must belong to this Lab section.
            if not roles or body.index(roles[-1])<=body.index(sections[0]):return None
            actual=text_of(roles[-1]).strip()
            if actual not in supported or identity(actual)!=[fluid]:return None
            role_headings=[b for b in list(body)[body.index(sections[0])+1:]
                           if b.tag==qn('w:p') and text_of(b).strip().endswith(' Cement Slurry Results')]
            following_section=next((body.index(b) for b in list(body)[body.index(sections[0])+1:]
                                    if b.tag==qn('w:p') and heading(text_of(b)) is not None),len(body))
            if sum(body.index(b)<following_section and identity(text_of(b))==[fluid] for b in role_headings)!=1:
                return None
            literal(roles[-1],document)
    except ValueError:return None
    return table


def expression_key(text):
    return re.sub(r'\s+', '', text)


def template_bindings(table, contract):
    """Prove source static labels/units/grid, then bind only known source expressions.

    Rows are identified by their static source labels, not rendered row/table indices.
    The candidate is never evaluated as Jinja. Unknown/duplicate/split structures fail closed.
    """
    if table is None:
        return {}
    source_rows = defaultdict(list); candidate_rows = defaultdict(list)
    for cell in contract:
        source_rows[cell['row']].append(cell)
    for record in table:
        candidate_rows[record['locator']['row']].append(record)
    if len(source_rows) != len(candidate_rows):
        return {}
    source_rows = [sorted(r, key=lambda c:c['column']) for r in source_rows.values()]
    candidate_rows = [sorted(r, key=lambda c:c['locator']['column']) for r in candidate_rows.values()]
    def shape(source, candidate):
        return [(c['column'],c['span']) for c in source] == [(c['locator']['column'],c['locator']['column_span']) for c in candidate]
    def pattern(text):
        parts = re.split(r'(\{\{.*?\}\})', ' '.join(text.split()))
        pieces=[]
        for i,p in enumerate(parts):
            if p.startswith('{{'):
                pieces.append('(.*?)');continue
            # A source placeholder may be empty. Preserve the unit literal while
            # allowing its boundary space to disappear under Word whitespace folding.
            left=i>0 and parts[i-1].startswith('{{') and p.startswith(' ')
            right=i+1<len(parts) and parts[i+1].startswith('{{') and p.endswith(' ')
            pieces.append(('\\s*' if left else '')+re.escape(p.strip() if left and right else p.lstrip() if left else p.rstrip() if right else p)+('\\s*' if right else ''))
        return '^'+''.join(pieces)+'$'
    def literal_weight(row):
        return sum(len(re.sub(r'\{\{.*?\}\}', '', c['text']).strip()) for c in row)
    used = set(); bindings = defaultdict(list)
    for source in sorted(source_rows, key=literal_weight, reverse=True):
        matches = []
        for index, candidate in enumerate(candidate_rows):
            if index in used or not shape(source,candidate):
                continue
            matched = [re.fullmatch(pattern(s['text']), ' '.join(c['raw_text'].split()), re.I|re.S) for s,c in zip(source,candidate)]
            if all(matched):matches.append((index,candidate,matched))
        if len(matches) != 1:
            return {}
        index, candidate, matched = matches[0]; used.add(index)
        for s,c,m in zip(source,candidate,matched):
            expressions = re.findall(r'\{\{(.*?)\}\}',s['text'])
            if len(expressions) == 1:
                bindings[expression_key(expressions[0])].append((c,m[1],s['text']))
    return dict(bindings)


def recipe_findings(table,groups,headers,fluid,lots,tolerances,raw,base_cement,spacer_total=None):
    findings=[];rr=rows(table) if table else []
    split=table is not None and len({(r['locator']['row'],r['locator']['column']) for r in table})!=len(table)
    segments={}
    for group in groups:
        starts=[i for i,row in enumerate(rr) if len(row)==1 and row[0]['raw_text']==group and row[0]['locator']['column_span']==6]
        if len(starts)!=1 or split:segments[group]=None;continue
        start=starts[0];end=next((i for i in range(start+1,len(rr)) if len(rr[i])==1),len(rr))
        segment=rr[start+1:end]
        valid=segment and regular_columns(segment[0]) and [norm(c['raw_text']) for c in segment[0]]==[norm(h) for h in headers]
        valid=valid and all(len(row)==6 and regular_columns(row) for row in segment[1:])
        segments[group]=segment[1:] if valid else None
    actual=[row for segment in segments.values() if segment for row in segment if row[1]['raw_text']]
    source_counts=Counter(r['Code'] for rs in groups.values() for r in rs if r['Code'])
    actual_counts=Counter(row[1]['raw_text'] for row in actual)
    function='c02_engine.reference / original Phase VII grid and separate_lab_tables; original Spacer sample/display'
    def add(record,field,value,full=None,numeric=False,tolerance=0,material=None,unit='',kind='AUTOMATIC_SOURCE_FORMULATION'):
        f=finding(record if value is not None else None,field,value,full,unit,function,tolerance,numeric)
        if record is not None:
            f.update(locator=record['locator'],section=record['section'],raw_reported_text=record['raw_text'])
            if value is None:f['reported_state']=record['value_state']
        f.update(slurry=fluid,material=material,reference_kind=kind,correction_eligible=False)
        if field!='lab.recipe_mass':f['read_only']=True
        if record and value is not None and not numeric and f['result'] in ('MATCH','DISCREPANCY'):
            f.update(result='MATCH' if record['raw_text']==str(value) else 'DISCREPANCY')
        findings.append(f);return f
    for group,expected in groups.items():
        segment=segments[group]
        if segment is None:
            for row in expected:
                if row['Code']:
                    name=base_cement if base_cement and row['Name'].casefold()==base_cement.casefold() else row.get('Name',row['Code'])
                    add(None,'lab.recipe_mass',row['Mass'],raw.get(row['Code']),True,tolerances.get(row['Code']) or 0,name,kind='AUTOMATIC_SOURCE_FORMULATION')
            add(None,'lab.recipe_binding',None,material=group)['reason']='Missing/ambiguous/hidden/split source subgroup, role or header'
            continue
        material_rows=[row for row in segment if row[1]['raw_text']]
        for code in sorted(set(r['Code'] for r in expected if r['Code'])|set(row[1]['raw_text'] for row in material_rows)):
            wanted=sum(r['Code']==code for r in expected);members=[r for r in material_rows if r[1]['raw_text']==code]
            if len(members)!=wanted or actual_counts[code]>1 or source_counts[code]>1:
                other=source_counts[code] and not wanted
                kind='misgrouped' if other else 'extra' if not wanted else 'missing' if not members else 'duplicate'
                f=add(members[0][1] if members else None,'lab.recipe_rows.'+kind,wanted,material=code)
                f.update(result='NOT_VERIFIABLE' if source_counts[code]>1 else 'DISCREPANCY',expected_count=wanted,reported_count=len(members),
                    reason='Exact source subgroup/material membership; no occurrence-order matching')
        for row in expected:
            code=row['Code']
            if not code:continue
            candidates=[r for r in material_rows if r[1]['raw_text']==code]
            candidate=candidates[0] if len(candidates)==1 and actual_counts[code]==source_counts[code]==1 else None
            material=row.get('Name',code)
            if base_cement and material.casefold()==base_cement.casefold():material=base_cement
            for index,field in ((0,'type'),(1,'code'),(2,'lot'),(3,'concentration'),(4,'unit'),(5,'mass')):
                record=candidate[index] if candidate else None;value=row[('Material Type','Code','Lot Number','Concentration','Design Unit','Mass')[index]]
                if field=='lot':
                    f=add(record,'lab.recipe_lot',value if code in lots else None,material=material,kind='INDEPENDENT_MATERIAL_LOT')
                    if code not in lots:f.update(reference_state='MISSING_INDEPENDENT_LOT',reason='No actual independent lot supplied; printed placeholders are not lot evidence')
                elif field=='mass':
                    record=record if candidate and candidate[0]['raw_text']==row['Material Type'] and tolerances.get(code) is not None and raw.get(code) is not None else None
                    f=add(record,'lab.recipe_mass',value,raw.get(code),True,tolerances.get(code) or 0,material)
                    f.update(unit='g/600 mL',tolerance_rule='Existing Owner mass thresholds; original source display')
                    if record:f['reason']='Original automatic source recipe comparison; no measured Lab prediction'
                elif field=='concentration':
                    match=re.fullmatch(r'([+-]?(?:\d+(?:\.\d*)?|\.\d+))(%)?',str(value))
                    if not match:raise ValueError('Unproved source concentration display')
                    add(record,'lab.recipe_concentration',match[1],numeric=True,material=material,unit=match[2] or '')
                else:add(record,'lab.recipe_'+field,value,material=material)
        totals=[r for r in segment if r[5]['raw_text'].strip() and (all(not c['raw_text'].strip() for c in r[:5]) or
            spacer_total is not None and r[0]['raw_text']=='Total Mass' and all(not c['raw_text'].strip() for c in r[1:5]))]
        expected_totals=[r['Mass'] for r in expected if not r['Code']] if spacer_total is None else [spacer_total]
        if expected_totals:
            complete=Counter(r['Code'] for r in expected if r['Code'])==Counter(r[1]['raw_text'] for r in material_rows)
            record=totals[0][5] if len(totals)==len(expected_totals)==1 and next((row for row in reversed(segment) if any(c['raw_text'].strip() for c in row)),None) is totals[0] and complete else None
            add(record,'lab.recipe_total',expected_totals[0],numeric=True,material=group,unit='')
    return findings


def compare_document(docx, operator):
    parsed = parse_docx(docx)
    if parsed['status'] == 'REJECTED':
        return {'status':'INPUT_REJECTED','reason':parsed['error'],'findings':[]}
    from comparison_records import spacer_claim_route
    blocked=spacer_claim_route(parsed,operator.get('spacer_operator'),Document(docx))
    try:
        source = request('lab',operator,**({'exclude_spacer':True} if blocked else {}))
    except (ValueError, TypeError) as error:
        return {'status':'REFERENCE_INPUT_ERROR','reason':str(error),'findings':[],'records':parsed['records']}
    ref = source['reference']
    if (source.get('source_sha')!=SOURCE_SHA or source.get('operator_input_sha256')!=hashlib.sha256(json.dumps(operator,sort_keys=True,allow_nan=False).encode()).hexdigest()
            or ref.get('template_sha256')!=hashlib.sha256((SNAPSHOT/'master_template.docx').read_bytes()).hexdigest()):
        raise ValueError('C07 source/operator/template identity is unproved')
    findings = [];document=Document(docx)
    for fluid,item in ref['fluids'].items():
        if item['role'] == 'WORD_MAPPING_NOT_VERIFIABLE':
            f=finding(None,'lab.applicability',None,None,'','materials_db.PHASE7_LAB_FLUIDS / pinned Word role',numeric=False)
            f.update(slurry=fluid,reason='No proven pinned-template Lab/stage mapping for this active role; no legacy alias')
            findings.append(f);continue
        bindings = {}
        for anchor,contract in ref['template_contracts'].items():
            bindings[anchor] = template_bindings(fluid_table(parsed,anchor,fluid,document),contract)
        prefix = 'standalone_spacer.lab.' if fluid=='Spacer' else 's.lab.'
        def one(anchor,expr):
            values=bindings.get(anchor,{}).get(expression_key(expr),[])
            return values[0] if len(values)==1 else None
        def matches(anchor,expr,expected):
            binding=one(anchor,expr)
            return binding is not None and expected is not None and assess(binding[1],'',expected,0)['result']=='MATCH'
        def bind(anchor,expr,field,expected,full,unit,function,numeric=True,permitted=True,kind='INDEPENDENT_MEASUREMENT'):
            binding=one(anchor,expr);record=binding[0] if binding else None
            available=expected not in (None,'','-') and permitted
            f=finding(dict(record,raw_text=binding[1]) if record is not None and available else None,
                field,expected,full,'',function,numeric=numeric,
                reason='STRUCTURE_PROVEN: unique explicit fluid, source expression, labels, units and grid' if binding else 'NOT_PROVEN: no unique source-compatible fluid/table/expression binding')
            if record is not None:
                f.update(locator=record['locator'],section=record['section'],raw_reported_text=record['raw_text'],
                    raw_reported_value=binding[1],source_template_pattern=binding[2])
                if not available:f['reported_state']=record['value_state']
            f.update(slurry=fluid,unit=unit,source_projection_expression=expr,
                correction_eligible=False,source_template_sha256=ref['template_sha256'],reference_state='AVAILABLE' if available else 'UNAVAILABLE_OR_CONDITIONS_UNPROVEN',reference_kind=kind)
            if available and f['result'] in ('MATCH','DISCREPANCY'):
                f['reason']='Partial comparison at original source display; '+kind.lower().replace('_',' ')+'; no whole-program approval'
            if binding and not permitted:f['association_proof']='STRUCTURE_PROVEN; independent test-condition association NOT_PROVEN'
            if not available:f['reason']='Unselected/missing independent reference, unmeasured value, or test conditions not proved; never a match'
            findings.append(f);return f
        display=item.get('display',{});lab=item['lab']
        for key,unit in (('bhct','degF'),('bhst','degF'),('bhsp','psi')):
            if fluid!='Spacer':
                bind('Test Basic Data','s.lab.'+key,'lab.condition.'+key,display.get(key),ref['conditions'].get(key),unit,
                    'phase_10_procedure._word_quantity_context / independent source-context condition',kind='INDEPENDENT_SOURCE_CONTEXT')
        if item['role']=='ordinary_lab' and ref['cement_reference'] and fluid in ref['cement_reference']['slurries']:
            base=ref['cement_reference']['slurries'][fluid]
            for key,expr,expected,raw,unit in (
                ('base_fluid','s.lab.base_fluid',display.get('base_fluid'),lab.get('base_fluid'),'gal/sk'),
                ('mix_fluid','s.lab.mix_fluid',display.get('mix_fluid'),lab.get('mix_fluid'),'gal/sk'),
                ('solution_density','s.lab.solution_density',display.get('solution_density'),lab.get('solution_density'),'pcf'),
                ('slurry_density','s.density_pcf',base['density'],float(base['density']),'pcf'),
                ('yield','s.yield_cuft_sk',base['display']['yield_cuft_sk'],base['calc']['yield_ft3_per_sk'],'ft3/sk')):
                bind('Test Basic Data',expr,'lab.formulation.'+key,expected,raw,unit,
                    'c02_engine.reference / phase_10_procedure._word_quantity_context',kind='AUTOMATIC_SOURCE_FORMULATION')
        if fluid!='Spacer' and 'mud_density' in ref['conditions']:
            bind('Test Basic Data','well_data.mud_density','lab.condition.mud_density',ref['conditions']['mud_density'],ref['conditions']['mud_density'],'pcf',
                'Independent Lab mud density / original template',kind='INDEPENDENT_SOURCE_CONTEXT')
        anchor='Spacer Rheology' if fluid=='Spacer' else 'Rheology Test'
        for dataset,data in item['rheology'].items():
            if not data.get('selected'):
                continue
            for key,unit in [(str(r),'Fann dial degrees') for r in (300,200,100,60,30,6,3)]+[
                ('pv_cp','cP'),('ty_lbf_100ft2','lbf/100ft2'),('gel_10_sec','Fann dial degrees'),('gel_10_min','Fann dial degrees')]:
                expr=prefix+f"rheology.get('{dataset}', {{}}).get('{key}', '-')"
                value=data.get('readings',{}).get(key) if key.isdigit() else data.get(key)
                expected=display.get('rheology',{}).get(dataset,{}).get(key)
                permitted=True
                if dataset!='surface_down':
                    b=one(anchor,expr)
                    temperatures=bindings[anchor].get(expression_key(prefix+'bhct'),[])
                    permitted=ref['temperature_valid'] and b is not None and any(
                        t[0]['locator']['column']==b[0]['locator']['column'] and assess(t[1],'',display.get('bhct'),0)['result']=='MATCH' for t in temperatures)
                    if item['role']=='ordinary_lab':
                        permitted=permitted and matches('Test Basic Data','s.lab.bhct',display.get('bhct'))
                bind(anchor,expr,'lab.rheology.'+dataset+'.'+key,expected,value,unit,
                    'engineering_tools.validate_lab_rheology / rheology.calculate_cemcade_bingham / phase_10_procedure._word_rheology',permitted=permitted,
                    kind='SOURCE_DERIVED_FROM_INDEPENDENT_MEASUREMENTS' if key in ('pv_cp','ty_lbf_100ft2') else 'INDEPENDENT_MEASUREMENT')
        for condition in bindings.get(anchor,{}).get(expression_key(prefix+'bhct'),[]):
            record,value,pattern=condition
            f=finding(dict(record,raw_text=value),'lab.condition.rheology.bhct',display.get('bhct'),ref['conditions'].get('bhct'),'',
                'phase_10_procedure._word_quantity_context / independent condition') if display.get('bhct') not in (None,'','-') else finding(None,'lab.condition.rheology.bhct',None,None,'','Independent BHCT unavailable')
            f.update(locator=record['locator'],section=record['section'],slurry=fluid,raw_reported_text=record['raw_text'],unit='degF',
                reference_kind='INDEPENDENT_SOURCE_CONTEXT',correction_eligible=False)
            findings.append(f)
        if item['role']!='ordinary_lab':continue
        free='Free Water Test | Fluid Loss Test'
        for key in ('free_water','free_water_45'):
            bind(free,'s.lab.'+key,'lab.'+key,display.get(key),lab.get(key),'mL in 250 mL @ 2hr',
                'engineering_tools.validate_lab_collection_results / source Word Free Water Test')
        fluid_loss_condition=ref['temperature_valid'] and matches(free,'s.lab.bhct',display.get('bhct'))
        bind(free,"s.lab.get('api_fl_collected', '-')",'lab.filtrate_30min',display.get('api_fl_collected'),lab.get('api_fl_collected'),'mL',
            'project_state.refresh_lab_payloads (collected input) / independent measured filtrate',permitted=fluid_loss_condition)
        bind(free,'s.lab.fluid_loss','lab.api_fluid_loss',display.get('fluid_loss'),lab.get('fluid_loss'),'mL',
            'project_state.refresh_lab_payloads (original admitted derivation)',permitted=fluid_loss_condition and item['payload_admitted'],kind='SOURCE_DERIVED_FROM_INDEPENDENT_MEASUREMENTS')
        basic=ref['temperature_valid'] and matches('Test Basic Data','s.lab.bhct',display.get('bhct')) and matches('Test Basic Data','s.lab.bhsp',display.get('bhsp'))
        thick='Thickening Time Test'
        thick_condition=basic and matches(thick,'s.lab.bhct',display.get('bhct')) and matches(thick,'s.lab.bhsp',display.get('bhsp'))
        for key in ('thickening_test_start','thickening_cell','thickening_30_bc','thickening_50_bc','thickening_time'):
            bind(thick,'s.lab.'+key,'lab.'+key,display.get(key),lab.get(key),'cell' if key=='thickening_cell' else 'HH:MM',
                'engineering_tools.validate_thickening_test / phase_10_procedure._word_quantity_context',numeric=key=='thickening_cell',permitted=thick_condition)
        for anchor,keys in ((free,('bhct',)),(thick,('bhct','bhsp'))):
            for key in keys:
                bind(anchor,'s.lab.'+key,'lab.condition.'+anchor+'.'+key,display.get(key),ref['conditions'].get(key),
                    'degF' if key=='bhct' else 'psi','phase_10_procedure._word_quantity_context',kind='INDEPENDENT_SOURCE_CONTEXT')
        comp='Compressive Strength Test';conditions=[]
        for test,fields in (('uca',('cs_8','cs_12','cs_24')),('crush',tuple('force_'+str(n) for n in range(1,5)))):
            values=lab.get('compressive',{}).get(test,{})
            selected=values.get('selected',False)
            if not selected:continue
            permitted=basic and matches('Test Basic Data','s.lab.bhst',display.get('bhst')) and matches(comp,'s.lab.'+test+'_temp',display.get(test+'_temp')) and matches(comp,'s.lab.'+test+'_pressure',display.get(test+'_pressure'))
            conditions.append(permitted)
            for key,unit in (('temp','degF'),('pressure','psi')):
                bind(comp,'s.lab.'+test+'_'+key,'lab.condition.'+test+'.'+key,display.get(test+'_'+key),
                    values.get(key,ref['conditions'].get('bhst' if key=='temp' else 'bhsp')),unit,
                    'phase_10_procedure._word_quantity_context',kind='INDEPENDENT_SOURCE_CONTEXT')

            for key in fields:
                bind(comp,'s.lab.'+test+'_'+key,'lab.'+test+'.'+key,display.get(test+'_'+key),values.get(key),'psi' if test=='uca' else 'lbf',
                    'engineering_tools.validate_compressive_test / phase_10_procedure._word_quantity_context',permitted=permitted)
        bind(comp,'s.lab.compressive_result','lab.compressive_result',display.get('compressive_result'),lab.get('compressive'),'psi (source summary)',
            'engineering_tools.validate_compressive_test / phase_10_procedure._word_quantity_context',numeric=False,permitted=bool(conditions) and all(conditions),kind='SOURCE_DERIVED_STRENGTH_SUMMARY')
    # Same original mass authority and thresholds, with the remaining printed
    # fields bound by unique Code and actual source subgroup, never row position.
    cement=ref['cement_reference']
    for fluid,groups in ref.get('recipe_tables',{}).items():
        base=cement['slurries'][fluid]
        table=fluid_table(parsed,'Conventional',fluid,document)
        expected=[r for group in groups.values() for r in group if r['Name']]
        tolerances={};raw={}
        for material in expected:
            name=material['Name'];inputs=[a for a in base['operator_additives'] if a['Name'].casefold()==name.casefold()]
            if name.casefold() in (base['base_cement'].casefold(),'base water'):tolerance=Decimal(1)
            elif len(inputs)==1:
                dose=Decimal(str(inputs[0]['User Input']))
                tolerance=Decimal('.3') if inputs[0]['Physical State']=='Liquid' or Decimal('.01')<=dose<=1 else Decimal(1) if dose>1 else Decimal(0)
            else:tolerance=None
            tolerances[material['Code']]=tolerance;raw[material['Code']]=base['raw_lab'].get(name.casefold())
        findings.extend(recipe_findings(table,groups,ref['mass_headers']['Conventional'],fluid,
            operator.get('lots',{}).get(fluid,{}),tolerances,raw,base['base_cement']))
    spacer=ref['spacer']
    if spacer:
        expected=spacer['display']['lab_rows'];sample={r['Material']:r for r in spacer['sample']['rows']}
        tolerances={r['Code']:1 if r['Code']=='Fresh Water' else Decimal('.3') if sample[r['Code']]['Unit'].startswith('gal/') else 0 for r in expected}
        table=fluid_table(parsed,'Spacer Lab Results','Spacer',document)
        spacer_findings=recipe_findings(table,{'Spacer Lab Results':expected},ref['mass_headers']['Spacer Lab Results'],'Spacer',
            operator.get('lots',{}).get('Spacer',{}),tolerances,{k:v['Mass'] for k,v in sample.items()},None,spacer['display']['lab_mass_g'])
        for f in spacer_findings:
            if f['field']=='lab.recipe_total':f.update(full_precision_expected=spacer['lab_mass_g'],unit='g/600 mL')
        findings.extend(spacer_findings)
    if not findings:
        findings.append(finding(None,'lab.reference',None,None,'','Independent active Lab reference unavailable',numeric=False))
    if blocked or ref.get('mud_system_review'):
        f=finding(None,'lab.mud_system_boundary',None,None,'','Original operational review; no printed Mud System Lab claim',numeric=False)
        f.update(reason=blocked or 'Current source operational review admitted separately; no printed Mud System Lab/cup comparison',read_only=True,correction_eligible=False)
        findings.append(f)
    return finish(parsed,source,findings,[
        'PARTIAL only. Every measured observation is independently supplied; automatic recipes never predict Lab measurements',
        'API derivation requires original complete-source admission and explicit independent reference confirmation; absence is not zero',
        'CT Main shares the ordinary source cup only; no CT stage/project/narrative credit. Scavenger/Diesel/Pre Flush/operational roles and IOD remain unverified',
        'Mix Water per sack, thickening enter time and surface hours have no separate locked Lab slot; no invented Word findings. Mud Density needs its independent reference',
        'Calculated cup masses are not actual weighed masses. Manual Override and absent actual lots are not certified; no new correction eligibility or authentic Golden credit'])


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('operator_json');ap.add_argument('docx');args=ap.parse_args()
    try:
        p=Path(args.operator_json).resolve(strict=True)
        if not p.is_relative_to(ROOT):raise ValueError('Operator input outside runtime')
        result=compare_document(args.docx,read_json(p.read_text()))
    except (ValueError,OSError,TypeError) as error:
        result={'status':'REFERENCE_INPUT_ERROR','reason':str(error),'findings':[]}
    print(json.dumps(result,indent=2,sort_keys=True,allow_nan=False))
    return 0 if result['status']=='PARTIAL_FINDINGS_ONLY' else 2


if __name__=='__main__':raise SystemExit(main())
