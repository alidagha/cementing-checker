"""C09 canonical independent state -> genuine source report text and ordered NOTES."""
from copy import deepcopy
import hashlib
import sys

from narrative_source import summary_reference


def ct_reference(operator,summary_only=False):
    """Current independent CT inputs through the real Phase VII UI and report gate."""
    import json
    import html
    from decimal import Decimal
    import pandas as pd
    import streamlit as st
    import materials_db as db
    import engineering_tools as eng
    import project_state as ps
    import phase_5_cement as phase5
    import phase_7_lab as phase7
    import phase_10_procedure as report
    import well_profile
    from ct_stages import validate_stage_config,ct_stage_projection,decimal_text,main_volume
    from engineering_source import lab_reference
    if type(operator) is not dict or not {'program','preparation','well_geometry','ct_context'}<=set(operator) or set(operator)-{'program','preparation','well_geometry','ct_context','manual_procedure'}:
        raise ValueError('Complete independent CT program, preparation, well and measured Lab context required')
    program=operator['program'];extra=operator['ct_context'];lab=extra.get('lab') if type(extra) is dict else None
    required={'job_type','fluids','hardware','placement_config','cement_operator','tops','executive_summary_config','geo_md'}
    if type(program) is not dict or not required<=set(program) or set(program)-required-{'mud_type','preflush_config','standalone_spacer','spacer_system_config','mud_density','mud_system_review'}:
        raise ValueError('Only explicit independent CT program fields accepted; no approval/cache state')
    if type(extra) is not dict or not {'lab','geothermal_config'}<=set(extra) or set(extra)-{'lab','geothermal_config','ct_stage_config'}:
        raise ValueError('Only independent CT Lab, geothermal inputs and current stage choice accepted')
    same=lambda a,b:json.dumps(a,sort_keys=True,allow_nan=False)==json.dumps(b,sort_keys=True,allow_nan=False)
    if (program.get('job_type')!=db.CT_JOB or type(lab) is not dict or lab.get('confirmed') is not True
            or lab.get('job_type')!=db.CT_JOB or not same(lab.get('cement_operator'),program.get('cement_operator'))
            or not same(lab.get('active_fluids'),program['cement_operator']['active_fluids'])
            or lab.get('mud_type')!=program.get('mud_type') or set(lab.get('measurements',{}))!={'Main'}):
        raise ValueError('CT requires the exact current independently confirmed Main Lab reference')
    conditions=lab.get('conditions',{})
    if not {'bhct','bhst','bhsp','mud_density'}<=set(conditions):raise ValueError('Independent current CT well/Lab conditions required')
    geometry=operator['well_geometry'];geothermal=extra['geothermal_config']
    if (type(geometry) is not dict or set(geometry)!={'version','type','td_m'}
            or type(geothermal) is not dict or set(geothermal)!={'version','source','surface_temp','value'}):
        raise ValueError('Explicit canonical CT Vertical/temperature source, value and surface temperature required; no defaults')
    well_profile.validate_well_inputs(geometry,geothermal)
    mud_system='spacer_system_config' in program
    if mud_system and not same(lab.get('spacer_operator'),{k:program[k] for k in ('job_type','mud_type','fluids','spacer_system_config','mud_density','mud_system_review') if k in program}):
        raise ValueError('CT Main Lab and separate Mud System review must bind the same current independent assembly')
    for role,key in (('Pre Flush','preflush_config'),('Spacer','standalone_spacer')):
        if role in program['fluids'] and key not in program and not (role=='Spacer' and mud_system):raise ValueError('Independent current '+role+' configuration required for CT report')
    if set(operator['preparation'])!={'Main'} or set(program.get('tops',{}))!={'Main'}:raise ValueError('Only current CT Main preparation and Top admitted')
    setup=operator['preparation']['Main'];recipe=program['cement_operator']['slurries'].get('Main')
    if (type(setup) is not dict or set(setup)!={'tank_name','dead_volume_bbl','surface_hardened_hours'}
            or setup['tank_name'] not in db.get_available_tanks(db.CT_JOB)
            or not same(setup['surface_hardened_hours'],lab['measurements']['Main'].get('surface_hardened_hours'))):
        raise ValueError('CT preparation and shared independent Lab surface hours must agree')
    for key in ('dead_volume_bbl','surface_hardened_hours'):
        if type(setup[key]) not in (int,float):raise ValueError('Independent numeric CT preparation required')
        eng.require_nonnegative_number(setup[key],key)
    if operator['well_geometry'].get('type')!='Vertical' or operator['well_geometry'].get('td_m')!=program.get('geo_md'):
        raise ValueError('Current independent Vertical CT TD/MD required')
    identity=hashlib.sha256(json.dumps(operator,sort_keys=True,allow_nan=False).encode()).hexdigest();state=st.session_state
    if '_checker_ct_input' not in state:
        if any(k!='$$STREAMLIT_INTERNAL_KEY_TESTING' for k in state):raise ValueError('Fresh CT source session required')
        from pumping_simulation import SIMULATION_PREFERENCE
        state[SIMULATION_PREFERENCE]=False
        checked=lab_reference(lab)
        if not checked['fluids']['Main']['payload_admitted']:raise ValueError('Incomplete independent measured CT Lab input')
        qc=deepcopy(lab['measurements']['Main'])
        eng.validate_lab_collection_results(qc);eng.validate_thickening_test(qc);eng.validate_compressive_test(qc);eng.validate_lab_rheology(qc,'Main')
        if not any(r.get('selected') for r in qc.get('rheology',{}).values()):raise ValueError('Explicit measured CT rheology required')
        state['job_type']=db.CT_JOB;state['mud_type']=program['mud_type'];state['material_property_schema']=ps.MATERIAL_PROPERTY_SCHEMA
        state['hardware_table']=pd.DataFrame(program['hardware']);state['well_geometry']=deepcopy(operator['well_geometry'])
        state['geothermal_config']=deepcopy(extra['geothermal_config']);state['mud_density']=conditions['mud_density']
        state['bhsp']=conditions['bhsp'];state['well_data']=deepcopy(conditions)
        state['fluids_config']={'active':deepcopy(lab['active_fluids']),'params':deepcopy(program['fluids'])}
        if mud_system:
            from engineering_source import mud_system_state
            original=mud_system_state(program)
            if (not same(program['mud_system_review']['conditions'],{k:conditions[k] for k in ('bhct','bhst')})
                    or eng.require_fluid_density('Displacement Fluid',original['mud_density'])!=eng.require_fluid_density('Displacement Fluid',conditions['mud_density'])):
                raise ValueError('CT Main well conditions and shared Mud System weight/review conflict')
            state['fluids_config']['spacer_system_config']=deepcopy(program['spacer_system_config'])
            state[ps.MUD_SYSTEM_SPACER_QC]=deepcopy(original[ps.MUD_SYSTEM_SPACER_QC])
            state['_checker_ct_mud_observations']=deepcopy(original[ps.MUD_SYSTEM_SPACER_QC])
            # Never transport the validation session receipt: original Phase VII below confirms this CT session.
        if not mud_system and 'Displacement Fluid' in program['fluids'] and program['fluids']['Displacement Fluid']['density']!=conditions['mud_density']:
            raise ValueError('CT planning Displacement Fluid and independent mud density conflict')
        state['placement_config']=deepcopy(program['placement_config']);state['executive_summary_config']=deepcopy(program['executive_summary_config'])
        if state['placement_config'].get('target_row')=='__manual__':raise ValueError('CT requires the actual source-issued CT Hardware setting record; no manual target substitute')
        state['cement_params']={'Main':{**program['tops']['Main'],'auto_calc':True,'dead_vol':setup['dead_volume_bbl'],
            'tank_name':setup['tank_name'],'base_cement':recipe['base_cement'],'cmt_sg':recipe['cement_sg'],'cmt_sg_source':'manual'}}
        state['cement_additives_dfs']={'Main':pd.DataFrame(recipe['additives'],columns=[*phase5.REQUIRED_ADDITIVE_COLUMNS,'Density'])}
        for key in ('preflush_config','standalone_spacer'):
            if key in program:state['standalone_spacer_config' if key=='standalone_spacer' else key]=deepcopy(program[key])
        if 'ct_stage_config' in extra:
            state['ct_stage_config']=deepcopy(extra['ct_stage_config'])
            if extra['ct_stage_config'].get('main_volume')!=decimal_text(main_volume(state)):raise ValueError('Source-canonical current CT Main stage identity required')
        validate_stage_config(state)  # Reject stale choices before refresh reconciliation.
        issues=ps.refresh_well_derived(state)
        if issues or state['well_data'].get('bhst')!=conditions['bhst'] or state['geo_md']!=program['geo_md']:
            raise ValueError('CT resolved well and independent Lab context disagree: '+' | '.join(issues))
        ps.refresh_fluids(state)
        if list(state['fluid_data'])!=lab['active_fluids']:raise ValueError('CT active fluid identities changed')
        issues=phase5.refresh_cement_calculations(state)+ps.refresh_preflush(state)
        if issues:raise ValueError(' | '.join(issues))
        state['lab_qc_params']={'Main':qc}
        if lab.get('lots'):
            grid=phase7.build_lab_df_from_phase5(state['cement_additives_dfs']['Main'],base_cement=recipe['base_cement'],
                slurry_weight_pcf=recipe['density_pcf'],slurry_volume_bbl=recipe['client_volume_bbl'],cmt_sg=recipe['cement_sg'],recalculate_mass=True)
            for group in checked['recipe_tables']['Main'].values():
                for row in group:
                    if row['Code'] in lab['lots'].get('Main',{}):grid.loc[grid['Material']==row['Name'],'Lot No']=lab['lots']['Main'][row['Code']]
            state['lab_grid_dfs']={'Main':grid}
        state['_checker_ct_input']=identity;state['_checker_ct_recipe']=checked['recipe_tables']['Main']
        state['_checker_ct_observations']=deepcopy(qc)
    if state['_checker_ct_input']!=identity:raise ValueError('Stale CT independent inputs; a fresh source session is required')
    phase7.render()  # Original source owns synchronization and confirmation.
    qc=state['lab_qc_params']['Main'];grid=state['lab_grid_dfs']['Main']
    def unchanged(wanted,actual):
        for key,value in wanted.items():
            if key not in actual:return False
            current=actual[key]
            if isinstance(value,dict) and isinstance(current,dict):
                if not unchanged(value,current):return False
            elif type(value) in (int,float) and type(current) in (int,float):
                if Decimal(str(value))!=Decimal(str(current)):return False
            elif key in ('gel_10_sec','gel_10_min'):
                if str(value)!=str(current):return False
            elif not same(value,current):return False
        return True
    if not unchanged(state['_checker_ct_observations'],qc):raise ValueError('Source UI changed independently supplied CT observations')
    conventional,additives=report.separate_lab_tables(grid,state['cement_additives_dfs']['Main'])
    if not same({'Conventional':conventional,'Additives':additives},state['_checker_ct_recipe']):raise ValueError('Source CT grid differs from current independent B5 recipe/lots')
    if not qc.get('reviewed'):st.stop()
    if (qc.get('review_signature')!=eng.lab_review_signature(qc,grid)
            or state.get('lab_source_signatures',{}).get('Main')!=phase7.lab_source_signature(state,'Main')):
        raise ValueError('Original CT source review is stale')
    if mud_system:
        if not unchanged(state['_checker_ct_mud_observations'],state[ps.MUD_SYSTEM_SPACER_QC]):raise ValueError('Source UI changed independent CT Mud System observations')
        try:ps.require_measured_lab_review(state,'Spacer')
        except ValueError:st.stop()
    ps.require_ct_report_implementation(state)
    summary=summary_reference(program)  # Original gate is now genuinely current.
    specs=report.synchronize_report_texts()
    if any(v['pending'] for v in specs.values()):raise ValueError('CT source text requires manual review')
    full=report.build_master_context()  # Already escaped by the original producer.
    keep={'executive_summary','procedure_steps','slurries','fluids_train','well_data','hardware','preflush','standalone_spacer','mud_system_spacer','spacers',
        'spacer_volume_bbl','spacer_density_note','all_notes','has_preflush','has_spacer','has_scavenger','has_open_hole_notes',
        'has_centralizer','scavenger','note_geothermal','note_densities','note_maxpump','note_dispvol','note_hydrostatic','note_porefrac','note_vertical','note_centralizer'}
    context={k:v for k,v in full.items() if k in keep};official=specs['procedure_text']['generated']
    text=summary['text'] if summary_only else official;manual=operator.get('manual_procedure');kind='LOCKED_SOURCE_FROM_INDEPENDENT_INPUTS'
    if manual is not None and not summary_only:
        from narrative_source import manual_reference
        text=manual_reference({'job_type':db.CT_JOB,'manual_summary':manual})['text'];kind='INDEPENDENT_APPROVED_MANUAL_TEXT'
        context['procedure_steps']=report._escape_xml_special_chars([line for line in text.splitlines() if line.strip()])
    stage=ct_stage_projection(state)
    from placement import ct_setting_depth
    stage={k:[str(x) for x in v] if isinstance(v,(list,tuple)) else str(v) if type(v).__name__=='Decimal' else v for k,v in stage.items()}
    return {'text':text,'summary_text':summary['text'],'official_generated_text':official,
        'summary_function':'phase_10_procedure.py:generate_executive_summary',
        'procedure_steps':[html.unescape(x) for x in context['procedure_steps']],'kind':kind,
        'function':'phase_10_procedure.py:generate_executive_summary' if summary_only else 'phase_10_procedure.py:generate_official_procedure; build_ordered_notes; synchronize_report_texts',
        'procedure_source_signature':specs['procedure_text']['signature'],'manual_reference':manual,
        'all_source_notes':[html.unescape(x) for x in full['all_notes']],'context':context,'context_is_escaped':True,
        'preparation':{'Main':{'pure_water_bbl':state['cement_params']['Main']['mix_water'],'tank_name':setup['tank_name'],'dead_volume_bbl':setup['dead_volume_bbl']}},
        'special_roles':['Spacer'] if full['has_spacer'] else [],'printed_placement':summary['printed_placement'],
        'section_vi_reference':{'preflush':full['preflush'],'spacers':full['spacers'],
            **({'mud_system_spacer':full['mud_system_spacer']} if mud_system else {}),
            'spacer_volume_bbl':full['spacer_volume_bbl'],'spacer_density_note':full['spacer_density_note']},
        'ct_admission':{'state':'ORIGINAL_SOURCE_GATE_ADMITTED','review_transition':'phase_7_lab.render:Confirm measured lab results',
            'review_signature':qc['review_signature'],'source_signature':state['lab_source_signatures']['Main'],
            **({'mud_system_review_digest':ps.operational_lab_review_digest(state,'Spacer')} if mud_system else {}),
            'stage_projection':stage,'setting_depth_m':ct_setting_depth(state['hardware_table'])},
        'cement_calls':summary['cement_calls']}


def procedure_reference(operator):
    import pandas as pd
    import streamlit as st
    import materials_db as db
    import engineering_tools as eng
    import project_state
    import phase_5_cement as phase5
    import phase_10_procedure as report
    import well_profile
    from checker_parser import heading
    if isinstance(operator,dict) and operator.get('program',{}).get('job_type')==db.CT_JOB:return ct_reference(operator)
    if not isinstance(operator,dict) or not {'program','preparation','well_geometry'}<=set(operator) or set(operator)-{'program','preparation','well_geometry','manual_procedure'}:
        raise ValueError('Independent program, per-slurry preparation and well_geometry required')
    program=operator['program'];summary=summary_reference(program)
    active=summary['fluid_order'];slurries=list(program['cement_operator']['slurries'])
    if 'Pre Flush' in active and 'preflush_config' not in program:
        raise ValueError('Current independent Pre Flush chemistry required for Procedure')
    if 'Spacer' in active and not set(program)&{'standalone_spacer','spacer_system_config'}:
        raise ValueError('Current independent Standalone Spacer recipe required for NOTES')
    if set(operator['preparation'])!=set(slurries):raise ValueError('Exactly active slurry preparation inputs required')
    geometry=deepcopy(operator['well_geometry'])
    if not isinstance(geometry,dict) or geometry.get('type') not in ('Vertical','Directional'):
        raise ValueError('Explicit canonical well type required for NOTE applicability')
    if 'survey' in geometry:
        geometry['survey']=pd.DataFrame(geometry['survey'],columns=well_profile.SURVEY_COLUMNS)
    well_profile.validate_well_inputs(geometry,{})
    # This is the real session owned by the isolated ScriptRunner. Only independent
    # canonical inputs are installed; original refresh functions own derived caches.
    state=st.session_state
    if any(k!='$$STREAMLIT_INTERNAL_KEY_TESTING' for k in state):
        raise ValueError('Narrative session was not fresh')
    from pumping_simulation import SIMULATION_PREFERENCE
    state[SIMULATION_PREFERENCE]=False
    state['job_type']=program['job_type']
    state['mud_type']=program.get('mud_type','WBM')
    for key in ('preflush_config','standalone_spacer'):
        if key in program:state['standalone_spacer_config' if key=='standalone_spacer' else key]=deepcopy(program[key])
    state['fluids_config']={'active':active,'params':deepcopy(program['fluids'])}
    if 'spacer_system_config' in program:
        from engineering_source import mud_system_state
        original=mud_system_state(program)
        for key in ('fluids_config','mud_density','well_data','mud_system_spacer_lab_qc','operational_lab_review_receipts'):
            state[key]=deepcopy(original[key])
    state['hardware_table']=pd.DataFrame(program['hardware'])
    state['geo_md']=program['geo_md'];state['placement_config']=deepcopy(program['placement_config'])
    state['executive_summary_config']=deepcopy(program['executive_summary_config'])
    state['well_geometry']=geometry
    params={};frames={}
    for name in slurries:
        setup=operator['preparation'][name];recipe=program['cement_operator']['slurries'][name]
        fields={'tank_name','dead_volume_bbl'} | ({'surface_hardened_hours'} if name in db.PLACEMENT_SLURRIES else set())
        if not isinstance(setup,dict) or set(setup)!=fields:
            raise ValueError('Independent tank, allowance and observed surface hours required')
        if setup['tank_name'] not in db.get_available_tanks(program['job_type']):raise ValueError('Tank not available for source job')
        for key in fields-{'tank_name'}:
            if isinstance(setup[key],bool) or not isinstance(setup[key],(int,float)):
                raise ValueError('Independent finite numeric preparation/observation required')
            eng.require_nonnegative_number(setup[key],key)
        params[name]={**program['tops'].get(name,{}), 'auto_calc':True,'dead_vol':setup['dead_volume_bbl'],
            'tank_name':setup['tank_name'],'base_cement':recipe['base_cement'],
            'cmt_sg':recipe['cement_sg'],'cmt_sg_source':'manual'}
        frames[name]=pd.DataFrame(recipe['additives'],columns=[*phase5.REQUIRED_ADDITIVE_COLUMNS,'Density'])
    state['cement_params']=params;state['cement_additives_dfs']=frames
    project_state.refresh_fluids(state)
    if list(state['fluid_data'])!=active:raise ValueError('Source active train changed')
    issues=phase5.refresh_cement_calculations(state)
    if issues:raise ValueError(' | '.join(issues))
    issues=project_state.refresh_preflush(state)
    if issues:raise ValueError(' | '.join(issues))
    specs=report.synchronize_report_texts()
    if any(v['pending'] for v in specs.values()):raise ValueError('Source reports pending manual review')
    official=specs['procedure_text']['generated']
    if report.UNRESOLVED_INPUT_TOKEN.search(official):raise ValueError('Source requires additional operational inputs')
    text=official;kind='LOCKED_SOURCE_FROM_INDEPENDENT_INPUTS';manual=None
    if 'manual_procedure' in operator:
        manual=operator['manual_procedure']
        if not isinstance(manual,dict) or set(manual)!={'text','approval_reference','text_sha256'}:
            raise ValueError('Explicit independent approved procedure and provenance required')
        if not isinstance(manual['text'],str) or not manual['text'].strip() or not isinstance(manual['approval_reference'],str) or not manual['approval_reference'].strip():
            raise ValueError('Missing independently approved procedure')
        if hashlib.sha256(manual['text'].encode()).hexdigest()!=manual['text_sha256']:raise ValueError('Approved procedure SHA drift')
        text=manual['text'];kind='INDEPENDENT_APPROVED_MANUAL_TEXT'
    # Physical line projection of the source text through the existing template
    # paragraph loop. No step renumbering, sentence generation or wording rewrite.
    lines=[line for line in text.split('\n') if line.strip()]
    if lines and heading(lines[0])=='procedure':lines=lines[1:]
    if not lines or any(heading(line) is not None for line in lines):raise ValueError('Ambiguous procedure boundary in independent text')
    payload=[]
    for name in report.REPORT_SLURRY_ORDER:
        if name not in slurries:continue
        p=state['cement_params'][name]
        payload.append({'name':name,'mixing_tank':p['tank_name'],
            **summary['printed_placement'].get(name,{}),
            'mix_water_bbl':p['mix_water'],'total_water_bbl':p['mix_water']+p['dead_vol'],
            'yield_cuft_sk':p['yield'],'total_sacks':p['total_sacks'],
            'blends':state['cement_blend_'+name].to_dict('records'),
            'additives':state['cement_calc_'+name].to_dict('records'),
            'lab':{'surface_hardened_hours':operator['preparation'][name]['surface_hardened_hours'],
                'rheology':{}}})
    scavenger=None;spacer=None
    if 'Scavenger' in slurries:
        p=state['cement_params']['Scavenger']
        scavenger={'name':'Scavenger','volume_bbl':state['fluid_data']['Scavenger']['volume'],
            'density_pcf':state['fluid_data']['Scavenger']['density'],
            'yield_cuft_sk':p['yield'],'solution':p['solution'],'mix_water_bbl':p['mix_water'],
            'total_sacks':p['total_sacks'],'total_water_bbl':p['mix_water']+p['dead_vol'],
            'mixing_tank':p['tank_name'],'blends':state['cement_blend_Scavenger'].to_dict('records'),
            'additives':state['cement_calc_Scavenger'].to_dict('records')}
    if 'Spacer' in active and 'spacer_system_config' not in program:
        from engineering_source import fluid_reference
        scoped=fluid_reference({k:program[k] for k in ('job_type','fluids','mud_type','standalone_spacer') if k in program})['spacer']
        from standalone_spacer import lab_sample
        sample=lab_sample(scoped['recipe'])
        types={m['name']:m['material_type'] for m in scoped['recipe']['materials']}
        spacer={'volume':scoped['volume_display'],'density':scoped['density_display'],
            'rows':scoped['rows'],'note_body':scoped['recipe']['note'],'lab':{'rheology':{}},
            'lab_rows':[dict(row,**{'Code':row['Material'],
                'Material Type':'Water' if row['Material']=='Fresh Water' else types[row['Material']],
                'Lot Number':'','Design Unit':row['Unit']}) for row in sample['rows']],
            'lab_mass_g':sample['mass_g']}
    mud_spacer=None
    if 'spacer_system_config' in program:
        from engineering_source import fluid_reference
        mud_spacer=fluid_reference({k:program[k] for k in ('job_type','fluids','mud_type','spacer_system_config','mud_density','mud_system_review') if k in program})['mud_system_spacer']
    notes=report.build_ordered_notes(program['job_type'],{},state['total_pump_time_min'],payload,
        report.centralizer_applicable(program['job_type']),is_vertical=geometry['type']=='Vertical',
        scavenger_payload=scavenger,spacer_payload=spacer)
    context={**notes,'executive_summary':summary['text'],'procedure_steps':lines,
        'slurries':payload,'fluids_train':list(state['fluid_data'].values()),
        'well_data':{},'hardware':[],'has_preflush':False,'has_spacer':spacer is not None,'has_scavenger':scavenger is not None,
        'standalone_spacer':spacer,'scavenger':scavenger,**({'mud_system_spacer':mud_spacer} if mud_spacer else {}),
        'has_open_hole_notes':report.centralizer_applicable(program['job_type'])}
    return {'text':text,'official_generated_text':official,'procedure_steps':lines,
        'kind':kind,'function':'phase_10_procedure.py:generate_official_procedure; build_ordered_notes; synchronize_report_texts',
        'procedure_source_signature':specs['procedure_text']['signature'],
        'manual_reference':manual,'all_source_notes':notes['all_notes'],'context':context,
        'preparation':{n:{'pure_water_bbl':state['cement_params'][n]['mix_water'],
            'tank_name':state['cement_params'][n]['tank_name'],
            'dead_volume_bbl':state['cement_params'][n]['dead_vol']} for n in slurries},
        'special_roles':(['Spacer'] if spacer else [])+(['Scavenger'] if scavenger else []),
        'printed_placement':summary['printed_placement'],'cement_calls':summary['cement_calls']}
