"""Run from a provisioned Git-free runtime: streamlit run c10_delivery.py."""
from hashlib import sha256
import json
from subprocess import TimeoutExpired
from zipfile import BadZipFile
import pandas as pd
import streamlit as st
import g07_report as report
import c10_delivery as delivery


def main():
    st.set_page_config(page_title='Cementing Program Checker', layout='wide')
    st.title('Cementing Program Checker')
    st.caption('PARTIAL_FINDINGS_ONLY — individual checks only; no overall program PASS.')
    try:
        report.identities()
        if st.get_option('browser.gatherUsageStats'):
            raise ValueError('Start with --browser.gatherUsageStats false')
        if '_private' not in st.session_state:
            st.session_state['_private'] = report.PrivateSession()
            st.session_state['_catalog'] = st.session_state['_private'].source_catalog
        session = st.session_state['_private']; catalog = st.session_state['_catalog']
        session.folder_check()
    except TimeoutExpired:
        st.session_state.pop('engineer_message', None)
        st.error('NOT_VERIFIABLE: source catalog timed out; no checks were run.'); st.stop()
    except (ValueError, RuntimeError, OSError) as error:
        st.error('Private runtime unavailable or identity/configuration rejected. '+str(error)); st.stop()
    with st.expander('Document and independent job inputs', expanded=True):
        upload = st.file_uploader('Original DOCX (maximum 32 MiB)', type=['docx'])
        job = st.selectbox('Job type', catalog['jobs'], index=None, key='job')
        mud = st.selectbox('Independent mud type', ['WBM', 'OBM'], index=None, key='mud')
        eligible = catalog['eligible'][job][mud] if job and mud else []
        active = st.multiselect('Active fluids', eligible, key=f'active:{job}:{mud}')
        active = [f for f in catalog['order'] if f in active]
        st.text('Source pumping order: '+', '.join(active))
        st.caption('Enter independent facts only. Nothing is populated from Word. Optional fluids are never mandatory.')
    fluid_inputs = {}; slurries = {}; completion = True; neat_confirmations={}; preparation={}
    spacer_context = {'selected': False}; spacer_config = None; preflush_context=None; spacer_system=None; mud_system_measurements=None
    for fluid in active:
        with st.expander(fluid+' — independent fluid / formulation inputs', expanded=True):
            prefix = f'{job}:{fluid}:'
            volume = st.number_input(fluid+' client volume (bbl)', value=None, key=prefix+'volume')
            if fluid=='Spacer':spacer_system=st.selectbox('Spacer system',catalog['spacer_systems'],index=None,key=prefix+'system')
            density = None if fluid=='Spacer' and spacer_system=='Mud System' else st.number_input(fluid+' density (pcf)', value=None, key=prefix+'density')
            rate = st.text_input(fluid+' pump rate (bbl/min; original source range syntax allowed)', key=prefix+'rate')
            material = '' if fluid=='Spacer' and spacer_system=='Mud System' else st.text_input(fluid+' material name (optional independent name)', key=prefix+'material')
            fluid_inputs[fluid] = {'volume': volume, 'density': density, 'pump_rate': rate}
            if fluid=='Spacer' and spacer_system=='Mud System':
                fluid_inputs[fluid].pop('density')
                material=''
            if material: fluid_inputs[fluid]['material_name'] = material
            if fluid == 'Pre Flush':
                kind=st.selectbox('Pre Flush source formulation type',catalog['procedure']['preflush_types'],index=None,key=prefix+'preflush:type')
                preflush_context={'type':kind}
                dead=st.number_input('Pre Flush independent Dead Volume (bbl; optional)',value=None,key=prefix+'preflush:dead')
                if dead is not None:preflush_context['dead_vol']=dead
                if kind in ('Brine (Water + NaCl)','Combined (Water + NaCl + Wash)'):
                    preflush_context['nacl_multiplier']=st.number_input('Pre Flush independent salt ratio (lb/bbl)',value=None,key=prefix+'preflush:salt')
                if kind in ('Water + Chemical Wash','Combined (Water + NaCl + Wash)'):
                    preflush_context['wash_multiplier']=st.number_input('Pre Flush independent chemical wash ratio (gal/bbl)',value=None,key=prefix+'preflush:wash')
            if fluid=='Spacer' and spacer_system=='Mud System':
                spacer_context={'selected':True,'system':'Mud System',
                    'dead_vol':st.number_input('Mud System independent Dead Volume (bbl)',value=None,key=prefix+'mud:dead'),
                    'thinner_dose':st.number_input('Magneset Thinner independent dose (lb/bbl)',value=None,step=0.001,format='%.3f',key=prefix+'mud:dose')}
                spacer_config,spacer_status=report.standalone_spacer_input({'active_fluids':active},spacer_context,catalog)
                st.text('Mud System: '+spacer_status['status'])
            if fluid == 'Spacer' and spacer_system!='Mud System':
                spacer_context = {'selected': st.checkbox('Check configured Standalone Spacer', key=prefix+'standalone:selected')}
                if spacer_context['selected']:
                    options = catalog['standalone_spacer']
                    spacer_context.update(
                        mode=st.selectbox('Spacer weighting-agent mode', options['modes'], index=None, key=prefix+'standalone:mode'),
                        dead_vol=st.number_input('Spacer independent Dead Volume (bbl)', value=None, min_value=0.0, key=prefix+'standalone:dead'),
                        tank_name=st.selectbox('Spacer mixing tank', options['tanks'][job], index=None, key=prefix+'standalone:tank'))
                    for field,label in (('o_spacer_dose','O-Spacer (lb/bbl freshwater)'),('surfactant_dose','Surfactant (gal/bbl freshwater)'),('defoamer_dose','Defoamer (lb/bbl freshwater)')):
                        spacer_context[field]=st.number_input('Spacer independent '+label,value=None,step=0.001,format='%.3f',key=prefix+field)
                    if spacer_context['mode'] == 'Limestone + Barite':
                        spacer_context['limestone_available_lb'] = st.number_input('Spacer available Limestone inventory (lb)', value=None, min_value=0.0, key=prefix+'standalone:limestone')
                        spacer_context['barite_available_lb'] = st.number_input('Spacer available Barite inventory (lb)', value=None, min_value=0.0, key=prefix+'standalone:barite')
                    spacer_config, spacer_status = report.standalone_spacer_input(
                        {'job_type': job, 'mud_type': mud, 'active_fluids': active}, spacer_context, catalog)
                    st.text('Configured Standalone Spacer: '+spacer_status['status'])
            if fluid in catalog['cement_roles']:
                base = st.selectbox(fluid+' base cement', catalog['cement_names'], index=None, key=prefix+'base')
                sg = st.number_input(fluid+' independently supplied cement SG', value=None, key=prefix+'sg')
                neat = st.checkbox(fluid+' has no additives (explicit neat formulation)', key=prefix+'neat')
                neat_confirmations[fluid]=neat
                preparation[fluid]={
                    'tank_name':st.selectbox(fluid+' baseline mixing tank (optional)',catalog['procedure']['tanks'].get(job,[]),index=None,key=prefix+'preparation:tank'),
                    'dead_volume_bbl':st.number_input(fluid+' baseline Dead Volume (bbl; optional)',value=None,key=prefix+'preparation:dead')}

                adds = []
                if not neat:
                    adds = report.clean_rows(st.data_editor(pd.DataFrame(columns=['Material Type', 'Name', 'Physical State', 'Mix Method', 'User Input', 'Density']).astype({'User Input': 'float64', 'Density': 'float64'}),
                        num_rows='dynamic', key=prefix+'additives', hide_index=True).to_dict('records'))
                    st.caption('Enter source-valid material identity, Powder/Liquid, Dry Blend/In Mix Water, dosage and any required independent density. No recipe defaults.')
                ready = volume is not None and density is not None and base is not None and sg is not None and (neat or bool(adds))
                ready = ready and all(set(a) >= {'Material Type', 'Name', 'Physical State', 'Mix Method', 'User Input'} for a in adds)
                completion = completion and ready
                slurries[fluid] = {'client_volume_bbl': volume, 'density_pcf': density,
                    'base_cement': base, 'cement_sg': sg, 'additives': adds}
    cop = {'job_type': job, 'active_fluids': active, 'slurries': slurries} if job and active and slurries and completion else None
    fop = {'job_type': job, 'mud_type': mud, 'fluids': fluid_inputs} if job and active and all(
        f['volume'] is not None and (name=='Spacer' and spacer_system=='Mud System' or f.get('density') is not None) and f['pump_rate'].strip() for name,f in fluid_inputs.items()) else None
    if fop is not None and spacer_config is not None:
        fop['spacer_system_config' if spacer_system=='Mud System' else 'standalone_spacer'] = spacer_config
    if fop is not None and preflush_context is not None and all(v is not None for v in preflush_context.values()):
        fop['preflush_config']=preflush_context
    if spacer_system=='Mud System':
        weight=fluid_inputs.get('Displacement Fluid',{}).get('density')
        if 'Displacement Fluid' not in active:
            weight=st.number_input('Independent Mud Weight (pcf)',value=None,key=f'{job}:mud-weight')
            if fop is not None:fop['mud_density']=weight
        st.text('Effective Mud Weight (pcf): '+str(weight if weight is not None else 'INPUT_INCOMPLETE'))
        if spacer_config is None:fop=None
    choices=None
    with st.expander('Independent source prerequisites (C06)'):
        hardware_on = st.checkbox('Provide independent equipment and well prerequisites')
        hardware = []; well_context={'geothermal_selected':False,'placement_selected':False,'fluids_selected':False}; hop=None
        if hardware_on:
            hardware = report.clean_rows(st.data_editor(pd.DataFrame(columns=catalog['hardware_fields']).astype({
                k: 'float64' for k in ('ID (in)', 'Joint (m)', 'Weight (ppf)', 'Collapse (psi)', 'Burst (psi)')}),
                column_config={'Description':st.column_config.SelectboxColumn('Description',options=catalog['well']['descriptions_by_job'].get(job,catalog['hardware_descriptions']))},
                num_rows='dynamic', hide_index=True, key=f'hardware:{job}').to_dict('records'))
            st.text('Source descriptions: '+', '.join(catalog['hardware_descriptions']))
            st.caption('MD (m) retains original scalar/range syntax. Optional blanks are not measurements; Open Hole masks and CT setting-depth rules remain source-owned.')
            choices=None
            try:choices=session.current_hardware_choices(job,hardware)
            except (ValueError,RuntimeError,OSError,KeyError,TypeError):st.error('NOT_VERIFIABLE: Hardware choice receipt rejected; inspect current independent rows again.')
            if st.button('Inspect source Hardware target and host choices',disabled=not(job and hardware and all('Description' in r and 'MD (m)' in r for r in hardware))):
                try:
                    with st.spinner('Inspecting independent source Hardware choices'):choices=session.inspect_hardware_choices(job,hardware,
                        ct_main_volume=fluid_inputs.get('Main',{}).get('volume') if job=='CMT PLUG WITH CT' else None)
                except (ValueError,RuntimeError,OSError,KeyError,TypeError,TimeoutExpired):st.error('NOT_VERIFIABLE: source Hardware choices unavailable; no target or host is inferred.')
            options=catalog['well'];prefix=f'c06:{job}:'
            well_context['well_geometry']={'version':options['geometry_version'],
                'type':st.selectbox('C06 independent well type',options['types'],index=None,key=prefix+'type'),
                'td_m':st.number_input('C06 independent Vertical total depth (m)',value=None,key=prefix+'td')}
            well_context['geothermal_selected']=st.checkbox('C06 check independent Vertical geothermal / temperature',key=prefix+'geothermal')
            if well_context['geothermal_selected']:
                source=st.selectbox('C06 independent temperature source',options['temperature_sources'],index=None,key=prefix+'temp-source')
                well_context['geothermal_config']={'version':options['geothermal_version'],'source':source,
                    'surface_temp':st.number_input('C06 independent surface temperature (degF)',value=None,key=prefix+'surface'),
                    'value':st.number_input('C06 independent '+(source or 'temperature source value')+(' (degF/100ft)' if source=='Temperature Gradient' else ' (degF)'),value=None,key=prefix+'temp-value')}
            kind=options['chart_jobs'].get(job)
            well_context['placement_selected']=st.checkbox('C06 check optional source placement / capacity (informational)',key=prefix+'placement',disabled=kind is None)
            if kind is None:st.caption('Source chart geometry is NOT_VERIFIABLE for this job; no casing substitution or Survey input.')
            if well_context['placement_selected']:
                scopes=choices['source']['reference']['source_hardware_token_scopes'] if choices else {'target':{},'host':{}}
                supplied=scopes['target']
                manual=catalog['procedure']['manual_target'];targets=[manual]+[k for k,v in supplied.items() if v['description'] in options['target_descriptions'][job]]
                target=st.selectbox('C06 placement target',targets,index=None,format_func=lambda k:'Independent manual target depth' if k==manual else supplied[k]['label'],key=prefix+'target')
                config={'job_type':job,'target_row':target,'chart_excess_mode':st.selectbox('C06 chart excess mode',catalog['procedure']['excess_modes'],index=None,key=prefix+'excess')}
                if target==manual:config['manual_depth_m']=st.number_input('C06 independent manual target depth (m)',value=None,key=prefix+'target-md')
                if config['chart_excess_mode']=='apply':
                    for field,label in catalog['procedure']['excess_fields']:
                        value=st.number_input('C06 '+label,value=None,key=prefix+field)
                        if value is not None:config[field]=value
                if kind=='tieback':
                    config['host_row']=st.selectbox('C06 explicit source Tie Back host',list(scopes['host']),index=None,format_func=lambda k:scopes['host'][k]['label'],key=prefix+'host')
                    lap=st.number_input('C06 independent Tie Back liner lap (m; optional)',value=None,key=prefix+'lap')
                    if lap is not None:config['tie_back_liner_lap_m']=lap
                well_context['placement_config']=config
                well_context['fluids_selected']=st.checkbox('C06 use current independent C05 fluid volumes for placement',key=prefix+'fluids')
            hop,well_status=report.well_input({'job_type':job,'mud_type':mud,'active_fluids':active,'fluids':fop},hardware,well_context,catalog,choices)
            st.text('C06 independent source context: '+json.dumps(well_status,sort_keys=True))
            st.caption('Vertical only; Survey excluded. Source validates applicable excess/host/geometry. Capacity and placement are INFORMATIONAL; Client Requested Volume is never replaced by capacity.')
    with st.expander('Independent laboratory observations (partial C07)'):
        lab_on = st.checkbox('Check partial laboratory evidence')
        conditions = {}; measurements = {}; measured_fluid = None; measured_fluids = []; lab_confirmed = False; lab_groups = {}; lab_lots={}; lab_lot_rows=[]
        if lab_on:
            for key, label in (('bhct', 'BHCT (degF)'), ('bhst', 'BHST (degF)'), ('bhsp', 'BHSP (psi)'),('mud_density','Lab independent mud density (pcf; optional)')):
                if key=='mud_density' and spacer_system=='Mud System':continue
                value = st.number_input(label, value=None, key=f'lab:{job}:{key}')
                if value is not None: conditions[key] = value
            if job=='CMT PLUG WITH CT' and spacer_system=='Mud System' and weight is not None:
                conditions['mud_density']=weight  # Same independent authority, never a second Lab weight input.
            lab_roles = [f for f in active if f in catalog['lab']['roles']]
            measured_fluid = st.selectbox('Measured fluid', lab_roles, index=None, key=f'lab-fluid:{job}')
            additional = st.multiselect('Additional measured fluids (independent observations for each)',
                [f for f in lab_roles if f != measured_fluid], key=f'lab-additional:{job}:{measured_fluid}')
            measured_fluids = [f for f in active if f == measured_fluid or f in additional]
            for fluid in measured_fluids:
                qc = {}; prefix = f'lab:{job}:{fluid}:'
                st.text(fluid+' — independent laboratory observations')
                for key, label in (() if fluid=='Spacer' and spacer_system=='Mud System' else (('free_water', 'Free water (ml)'), ('free_water_45', 'Free water at 45 degrees (ml)'), ('surface_hardened_hours', 'Surface hardened hours'))):
                    value = st.number_input(fluid+' '+label, value=None, key=prefix+key)
                    if value is not None: qc[key] = value
                rheology = {}
                for dataset, label in catalog['lab']['datasets']:
                    selected = st.checkbox(fluid+' '+label+' measured dataset', key=prefix+dataset+':selected')
                    rheology[dataset] = {'selected': selected}
                    if selected:
                        rheology[dataset]['readings'] = {str(rpm): st.number_input(fluid+' '+label+f' {rpm} RPM', value=None,
                            key=prefix+dataset+':'+str(rpm)) for rpm in catalog['lab']['rpm_order']}
                        for field, text in (('gel_10_sec', 'Gel 10 sec'), ('gel_10_min', 'Gel 10 min')):
                            rheology[dataset][field] = st.text_input(fluid+' '+label+' '+text+" (number or '-')", key=prefix+dataset+':'+field)
                if any(r['selected'] for r in rheology.values()): qc['rheology'] = rheology
                groups = {}; lab_groups[fluid] = groups
                if fluid in catalog['lab']['ordinary_roles']:
                    groups['filtrate'] = st.checkbox(fluid+' independent measured API filtrate', key=prefix+'filtrate:selected')
                    if groups['filtrate']: qc['api_fl'] = st.number_input(fluid+' Filtrate at 30 min (ml)', value=None, key=prefix+'api_fl')
                    groups['thickening'] = st.checkbox(fluid+' independent thickening test', key=prefix+'thickening:selected')
                    if groups['thickening']:
                        for field, label, kind in catalog['lab']['thickening_fields']:
                            value = (st.number_input(fluid+' Thickening '+label, value=None, key=prefix+field) if kind == 'number'
                                else st.text_input(fluid+' Thickening '+label+' (HH:MM)', key=prefix+field))
                            if field != 'thickening_enter_time' or value: qc[field] = value
                    compressive = {}
                    for test, fields in catalog['lab']['compressive_fields'].items():
                        selected = st.checkbox(fluid+' measured '+test.upper()+' compressive test', key=prefix+test+':selected')
                        compressive[test] = {'selected': selected}
                        if selected:
                            for field, label in fields:
                                compressive[test][field] = st.number_input(fluid+' '+test.upper()+' '+label, value=None, key=prefix+test+':'+field)
                    if any(r['selected'] for r in compressive.values()): qc['compressive'] = compressive
                measurements[fluid] = qc
            lab_lot_rows=report.clean_rows(st.data_editor(pd.DataFrame(columns=['Fluid','Source Code','Actual Lot']),
                num_rows='dynamic',hide_index=True,key=f'lab-lots:{job}').to_dict('records'))
            for row in lab_lot_rows:
                if (set(row)!={'Fluid','Source Code','Actual Lot'} or row['Fluid'] not in active
                        or lab_lots is None or row['Source Code'] in lab_lots.get(row['Fluid'],{})):
                    lab_lots=None;break
                lab_lots.setdefault(row['Fluid'],{})[row['Source Code']]=row['Actual Lot']
            if spacer_system=='Mud System' and 'Spacer' in measurements:
                mud_system_measurements=measurements.pop('Spacer')
                measured_fluids=[f for f in measured_fluids if f!='Spacer']
            if lab_lots is None:st.warning('Lab lot entries require an active fluid, unique exact source Code and actual independent lot text.')
            lab_confirmed = st.checkbox('I confirm these independent Lab reference inputs (not Word approval)',
                key='lab-confirmed:'+report.digest({'job':job,'mud':mud,'active':active,'conditions':conditions,
                    'measurements':measurements,'mud_system_measurements':mud_system_measurements,'cement':cop,'fluids':fop,'lots':lab_lots,'lot_rows':lab_lot_rows}))
            st.caption('Observations are independent; PV/YP and admitted API/strength use original source functions. Automatic 600-mL recipe masses are not measurements. Shared Main Lab applies to CT only with its current independent formulation and proved Lab layout; stages and unsupported Word roles remain NOT_VERIFIABLE. Optional lots use exact source Code; placeholders are not actual lots.')
    if fop is not None and spacer_system=='Mud System':
        fop['mud_system_review']={'conditions':{k:conditions[k] for k in ('bhct','bhst') if k in conditions},
            'measurements':mud_system_measurements,'confirmed':lab_confirmed}
    lop = None
    if lab_on and job and active and (conditions or measurements or cop):
        lop = {'job_type': job, 'mud_type': mud, 'active_fluids': active, 'conditions': conditions, 'measurements': measurements, 'confirmed': lab_confirmed}
        if lab_lots or lab_lots is None:lop['lots']=lab_lots
        if cop: lop['cement_operator'] = cop
        if fop is not None and spacer_config is not None: lop['spacer_operator'] = fop
    with st.expander('Independently approved Executive Summary text (C08)'):
        text = st.text_area('Independent approved summary reference', key=f'summary:{job}')
        approval = st.text_input('Independent approval reference', key=f'approval:{job}')
        confirmed = st.checkbox('I confirm this reference was independently approved', key=f'approved:{job}')
    sop = {'job_type': job, 'manual_summary': {'text': text, 'approval_reference': approval, 'text_sha256': sha256(text.encode()).hexdigest()}} if job and text.strip() and approval.strip() and confirmed else None
    inputs = {'job_type':job,'mud_type':mud,'active_fluids':active,'cement': cop, 'fluids': fop, 'hardware': hop if hardware_on else None, 'lab': lop, 'summary': sop,'preparation':preparation}
    with st.expander('Optional independent Summary / Procedure context (C08/C09)'):
        procedure = {'selected': st.checkbox('Check source-backed Procedure and ordered NOTES', key='c09:selected'),
            'automatic_summary': st.checkbox('Check automatic source-backed Executive Summary', key='c08:automatic')}
        summary_conflict=procedure['automatic_summary'] and confirmed
        if summary_conflict:st.warning('Resolve the Summary mode conflict: deselect automatic Summary or independent manual approval.')
        if procedure['selected'] or procedure['automatic_summary']:
            options = catalog['procedure']; prefix = f'c09:{job}:'
            ct=job=='CMT PLUG WITH CT';shared_well=(hop or {}).get('well_geometry',{})
            scopes=choices['source']['reference']['source_hardware_token_scopes'] if choices else {'target':{},'host':{},'summary_context':{}}
            procedure.update(
                well_type=shared_well.get('type') if ct else st.selectbox('Narrative canonical well type', options['well_types'], index=None, key=prefix+'well_type'),
                td_m=shared_well.get('td_m') if ct else st.number_input('C09 independent vertical well depth (m)', value=None, key=prefix+'td') if procedure['selected'] else None,
                geo_md=shared_well.get('td_m') if ct else st.number_input('Narrative independent measured MD (m)', value=None, key=prefix+'md'),
                target_mode=st.selectbox('Narrative placement target', [*scopes['target']] if ct else [options['manual_target'],*scopes['target']], index=None,
                    format_func=lambda token:'Independent manual target depth' if token==options['manual_target'] else scopes['target'][token]['label'], key=prefix+'target_mode'),
                target_depth_m=None if ct else st.number_input('Narrative independent placement target depth (m MD)', value=None, key=prefix+'target'),
                excess_mode=st.selectbox('Narrative source excess mode', options['excess_modes'], index=None, key=prefix+'excess_mode'),
                no_additional_context=st.checkbox('Narrative summary context has no additional hardware qualifiers', key=prefix+'context'),
                excess={}, roles={})
            if ct:
                st.caption('CT reuses the independent Vertical well/temperature, Main formulation, preparation and confirmed Lab observations above. Final field displacement and CT capacity still require rig-site confirmation.')
                stage=(choices or {}).get('ct_stage_choice',{})
                if stage.get('volume_input_sha256')==report.digest(fluid_inputs.get('Main',{}).get('volume')):
                    if not stage['implicit']:
                        procedure['ct_stage_count']=st.selectbox('CT stage count for current Main volume',stage['counts'],index=None,
                            key=prefix+'stages:'+stage['main_volume'])
                else:st.info('Inspect source Hardware choices for the current Main volume before selecting CT stages.')
            if not procedure['no_additional_context']:
                procedure['placement_context_rows']=st.multiselect('Narrative source summary context rows',list(scopes['summary_context']),format_func=lambda token:scopes['summary_context'][token]['label'],key=prefix+'summary_rows')
                procedure['additional_context_selected']=st.checkbox('I confirm the selected narrative hardware qualifiers',key=prefix+'qualifiers_confirmed')
            if 'TIE BACK' in (job or ''):
                procedure['host_row']=st.selectbox('Narrative Tie Back source host',list(scopes['host']),index=None,format_func=lambda token:scopes['host'][token]['label'],key=prefix+'host')
                procedure['tie_back_origin']=st.selectbox('Narrative Tie Back source origin',options['tie_back_origins'],index=None,key=prefix+'origin')
                procedure['tie_back_liner_lap_m']=st.number_input('Narrative independent Tie Back liner lap (m MD; optional)',value=None,key=prefix+'tie_lap')
            if 'SQUEEZE' in (job or ''):
                procedure['squeeze_scope']=st.selectbox('Narrative Squeeze source scope',options['squeeze_scopes'],index=None,format_func=lambda scope:scope or 'Generic (source-defined)',key=prefix+'scope')
                procedure['squeeze_context_row']=st.selectbox('Narrative Squeeze source context',list(scopes['summary_context']),index=None,format_func=lambda token:scopes['summary_context'][token]['label'],key=prefix+'squeeze_row')
            if procedure['excess_mode'] == 'apply':
                for field, label in options['excess_fields']:
                    procedure['excess'][field] = st.number_input('Narrative '+label, value=None, key=prefix+field)
            for role in active:
                if role not in options['roles']: continue
                key = prefix+role+':'
                procedure['roles'][role] = {
                    'top_mode': st.selectbox('Narrative '+role+' Top mode', options['top_modes'], index=None, key=key+'top_mode'),
                    'top_depth': st.number_input('Narrative '+role+' Top depth (m MD; Surface permits blank or zero)', value=None, key=key+'top'),
                    'volume_basis': st.selectbox('Narrative '+role+' volume basis', options['volume_bases'], index=None, key=key+'basis')}
                qualifiers={}
                if job in options['overlap_jobs']:
                    overlap=st.number_input('Narrative '+role+' independent Overlap (m; optional)',value=None,key=key+'overlap')
                    if overlap is not None:qualifiers['overlap_m']=overlap
                for field,label in options['excess_fields']:
                    if st.checkbox('Narrative '+role+' override '+label,key=key+field+':selected'):
                        qualifiers[field]=st.number_input('Narrative '+role+' '+label,value=None,key=key+field)
                for number,host,label in ([('wet_stands','wet_inside_host_row','wet stands')] if 'LNR' in (job or '') else [])+([('liner_lap_m','liner_lap_host_row','liner lap (m)')] if 'LNR' in (job or '') and 'TIE BACK' not in job else []):
                    if st.checkbox('Narrative '+role+' include '+label,key=key+number+':selected'):
                        qualifiers[number]=st.number_input('Narrative '+role+' independent '+label,value=None,key=key+number)
                        qualifiers[host]=st.selectbox('Narrative '+role+' '+label+' source host',list(scopes['host']),index=None,format_func=lambda token:scopes['host'][token]['label'],key=key+host)
                if qualifiers:procedure['roles'][role]['qualifiers']=qualifiers
                if job not in ('CMT PLUG','CMT SQUEEZE'):
                    procedure['roles'][role]['report_bottom_depth']=st.number_input('Narrative '+role+' independent Word Bottom override (m MD; optional)',value=None,key=key+'report-bottom')
                if procedure['selected'] or ct:
                    hours=measurements.get(role,{}).get('surface_hardened_hours')
                    if hours is None:hours=st.number_input('C09 '+role+' observed surface-hardened hours',value=None,key=key+'hours')
                    procedure['roles'][role]['surface_hardened_hours']=hours
            st.caption('Independent source job, fluid, Hardware and placement context. CT needs current measured review and the original operational gate. Non-CT Summary-only needs no C09 preparation measurements; narrative findings are read-only.')
        inputs['procedure'], procedure_status = report.procedure_input(inputs, procedure, catalog,choices=choices)
        if procedure['selected']: st.text('C09: '+procedure_status)
        if procedure['automatic_summary'] and not summary_conflict:
            inputs['summary'], summary_status = report.procedure_input(inputs, procedure, catalog, summary_only=True,choices=choices)
            st.text('C08 automatic: '+summary_status)
    # Include incomplete drafts, not just admitted operators, in stale-result invalidation.
    draft = {'job': job, 'mud': mud, 'active': active, 'fluid_inputs': fluid_inputs, 'slurries': slurries,
        'hardware_on': hardware_on, 'hardware': hardware, 'lab_on': lab_on, 'conditions': conditions,
        'well_context':well_context,
        'measurements': measurements, 'mud_system_measurements':mud_system_measurements, 'measured_fluid': measured_fluid, 'neat_confirmations':neat_confirmations,
        'measured_fluids': measured_fluids, 'lab_confirmed': lab_confirmed, 'lab_groups': lab_groups,
        'lab_lots':lab_lots,'lab_lot_rows':lab_lot_rows,
        'summary_text': text, 'approval': approval, 'confirmed': confirmed, 'procedure': procedure,
        'standalone_spacer': spacer_context, 'preflush_config':preflush_context,'preparation':preparation}
    raw = upload.getvalue() if upload else b''
    revision = report.submission_revision(raw,upload.name if upload else None,inputs,draft)
    if session.invalidate(revision): st.session_state.pop('engineer_message', None)
    admission=report.cement_admission(inputs,catalog)
    st.text('Cement submission: '+admission['status'])
    st.text('Backend submission SHA256: '+report.digest(inputs))
    if admission['status'] in ('INPUT_INCOMPLETE','INPUT_REJECTED'):st.warning(admission['reason'])
    with st.expander('Review committed independent inputs'):
        with st.container(key='g07-input-review'):
            st.code(json.dumps({'revision':revision,'inputs':inputs,'draft':draft},sort_keys=True,indent=2),language='json')
    independent_runnable=(fop is not None or hop is not None or sop is not None and not procedure['automatic_summary']
        or lop is not None and (bool(conditions) or any(bool(qc) for qc in measurements.values())))
    if st.button('Run Check', disabled=not(upload and job and mud and active) or summary_conflict or admission['status'] in ('INPUT_INCOMPLETE','INPUT_REJECTED') and not independent_runnable, type='primary'):
        session.result = None; st.session_state.pop('engineer_message', None)
        try:
            with st.spinner('Running supplied source-backed checks'):
                path = session.store(upload.name, raw); result = session.check(path, inputs,revision=revision,draft=draft)
            st.session_state['engineer_message'] = result['message']
        except BadZipFile:
            session.result = None; st.error('INPUT_REJECTED: invalid DOCX package; no check result is available.')
        except TimeoutExpired:
            session.result = None; st.error('NOT_VERIFIABLE: source process timed out; no check result is available.')
        except (ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
            session.result = None; st.error('INPUT_REJECTED / NOT_VERIFIABLE: document, independent inputs or source boundary rejected the check.')
    if session.result is not None:
        try:result=session.current()
        except (BadZipFile,ValueError,RuntimeError,OSError,KeyError):
            session.result = None
            st.session_state.pop('engineer_message',None);st.error('Run receipt rejected; recompute current independent inputs.');st.stop()
        st.subheader('English findings — PARTIAL_FINDINGS_ONLY')
        st.text('Run outcome: '+result['run_outcome'])
        st.text('Run receipt: '+result['receipt']['run_id'])
        st.text('Report identity: '+result['report_id'])
        st.caption('Original DOCX SHA256: '+result['document_sha256']+'. Original bytes unchanged. Raw non-ASCII claims are escaped in the table and retained in evidence.')
        for name, status in result['availability'].items(): st.text(name+': '+status)
        visible = [{k: v for k, v in row.items() if k not in ('Judgments', 'Message eligible')} for row in result['rows']]
        st.dataframe(pd.DataFrame(visible), hide_index=True, width='stretch')
        with st.expander('Original findings, overlapping judgments and provenance'):
            st.json(result)
        with st.container(key='g07-message-copy'):
            st.subheader('Editable engineer message')
            edited = st.text_area('Engineer message', key='engineer_message', height=180)
            st.caption('Copy Message: commit edits with Ctrl+Enter or leave the field, then use the native copy icon below. It copies the currently displayed edited text for the current run receipt.')
            st.code(edited, language=None, wrap_lines=True)
        with st.expander('Optional G06-A client-volume reference impact'):
            st.text('Proposed client volume — source-reference impact only; no Word edit')
            st.caption('The authoritative client request, baseline findings and engineer message remain unchanged. Source eligibility and physical Yield/Sacks identity are inspected only on preview. C09 Dead Volume is not carried into G06-A.')
            cop = result['receipt']['inputs_snapshot'].get('cement') or {}
            roles = [n for n in catalog['order'] if n in cop.get('slurries', {}) and n in catalog['procedure']['roles']]
            selected = st.selectbox('G06-A selected active ordinary slurry', roles, index=None, key='g06a:selected')
            proposed = st.number_input('G06-A proposed client volume (bbl)', value=None, key='g06a:volume')
            preview = None; ready = False
            try:
                preview = session.current_volume_preview(selected, proposed); ready = True
            except (ValueError, OSError, KeyError, TypeError):
                pass  # Incomplete/invalid controls invalidate preview only, never the baseline.
            if st.button('Preview client-volume reference impact', disabled=not ready):
                try:
                    with st.spinner('Inspecting the bound source reference'):
                        preview = session.preview_volume(selected, proposed)
                except TimeoutExpired:
                    preview = None; st.error('NOT_VERIFIABLE: G06-A source process timed out; no preview is available. Baseline unchanged.')
                except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
                    preview = None; st.error('INPUT_REJECTED / NOT_VERIFIABLE: G06-A selection, physical claims or source reference could not be proved. No preview is available; baseline unchanged.')
            if preview is None:
                st.text('G06-A: NOT_RUN / NOT_VERIFIABLE — a current admitted C02/C03 run, one selected slurry and a finite positive proposal are required; no preview is credited.')
            else:
                impact = preview['impact']
                st.text('G06-A: CLIENT_VOLUME_REFERENCE_IMPACT — PARTIAL_FINDINGS_ONLY')
                st.text('G06-A preview receipt: '+preview['receipt']['preview_run_id'])
                st.text('Preview identity: '+preview['preview_id'])
                volume_row = next(r for r in impact['source_dependency_ledger'] if r['dependency'] == 'client_requested_volume')
                st.text('Authoritative baseline reference: '+str(volume_row['old_full_precision'])+' bbl; proposed reference only: '+str(volume_row['new_full_precision'])+' bbl.')
                for title, key in (('Source-reference dependencies', 'source_dependency_ledger'),
                        ('Original Word claims — unchanged', 'word_claim_impacts'),
                        ('Unresolved dependencies', 'unresolved_dependencies')):
                    st.text(title)
                    st.dataframe(pd.DataFrame([{k: report.ascii_text(v) if v is not None else 'null'
                        for k, v in row.items()} for row in impact[key]]), hide_index=True, width='stretch')
                st.caption('Unproved source display changes remain null. MATCH/DISCREPANCY compares unchanged Word with a proposed reference; nothing has been repaired. Calculated recipe is not measured Lab.')
                st.text(impact['reference_dead_volume_policy'])
                with st.expander('G06-A preview bindings and complete provenance'):
                    st.json(preview)
        with st.expander('Optional G06-B explicit Dead Volume impact'):
            st.caption('Read-only source what-if. Historical DV is inferred and nonunique, never measured. Client Requested Volume, baseline findings, engineer message and original Word remain unchanged. C09 DV is not reused.')
            cop = result['receipt']['inputs_snapshot'].get('cement') or {}
            roles = [n for n in catalog['order'] if n in cop.get('slurries', {}) and n in catalog['procedure']['roles']]
            selected_dv = st.selectbox('G06-B selected active ordinary slurry', roles, index=None, key='g06b:selected')
            proposed_dv = st.number_input('G06-B independent proposed Dead Volume (bbl)', min_value=0.0, value=None, key='g06b:dv')
            dv_preview = None; dv_ready = False
            try:
                dv_preview = session.current_dead_volume_preview(selected_dv, proposed_dv); dv_ready = True
            except (ValueError, OSError, KeyError, TypeError, ArithmeticError):
                pass  # DV controls invalidate only their own optional evidence.
            if st.button('Preview explicit Dead Volume impact', disabled=not dv_ready):
                try:
                    with st.spinner('Proving original NOTE/gross claims and source impact'):
                        dv_preview = session.preview_dead_volume(selected_dv, proposed_dv)
                except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
                    dv_preview = None
                    st.error('NOT_VERIFIABLE: G06-B physical claims, current receipt or source availability could not be proved. No DV preview is credited; baseline unchanged.')
            if dv_preview is None:
                st.text('G06-B: NOT_RUN / NOT_VERIFIABLE — select one current admitted ordinary slurry and an independent finite DV of zero or greater, then explicitly preview.')
            else:
                impact = dv_preview['impact']; ledger = impact['impact_ledger']
                note = impact['selected_claims']['water']
                st.text('G06-B: EXPLICIT_DV_IMPACT — PARTIAL_FINDINGS_ONLY')
                st.text('G06-B preview receipt: '+dv_preview['receipt']['preview_run_id'])
                st.text('DV preview identity: '+dv_preview['preview_id'])
                st.text('Original Word NOTE — unchanged: '+report.ascii_text(note['raw_text']))
                st.json({'original_NOTE_locator': note['locator'],
                    'historical_DV_qualification': ledger['before_qualification'],
                    'inferred_nonunique_historical_DV_bbl': ledger['before_dv_interval'],
                    'explicit_proposed_DV_bbl': ledger['explicit_dead_volume_bbl'],
                    'unchanged_pure_Mix_Water_full_precision_bbl': ledger['pure_mix_water_full_precision_bbl'],
                    'source_after_total_preparation_water_full_precision_bbl': ledger['source_after_total_preparation_water_full_precision_bbl'],
                    'source_after_NOTE_display_bbl': ledger['source_after_NOTE_display_bbl'],
                    'historical_exact_delta': ledger['historical_exact_delta']})
                st.text('Gross additives — original Word claims/locators and proposed source displays')
                st.dataframe(pd.DataFrame([{k: report.ascii_text(v) if v is not None else 'null'
                    for k, v in row.items()} for row in ledger['gross_additives']]), hide_index=True, width='stretch')
                st.text('Unresolved dependencies')
                st.dataframe(pd.DataFrame(impact['unresolved_dependencies']), hide_index=True, width='stretch')
                st.caption('Gross full precision is unexposed/null. Display agreement is not an exact historical change. No NOTE, Procedure, Summary, measured Lab or Word correction is generated; no whole-program certification.')
                with st.expander('G06-B source invariants, original C03 and complete provenance'):
                    st.json(dv_preview)
        with st.expander('Optional C10 selective safe-copy DOCX'):
            st.caption('PARTIAL_FINDINGS_ONLY; selectable source-proved ordinary Yield/Sacks, Slurry Weight and field-additive quantities only; original Word unchanged; unselected and dependent items unverified/manual; no overall PASS.')
            inspection = None; copy_ready = False
            try:
                inspection = session.current_copy_proposals(); copy_ready = True
            except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError):
                pass
            if st.button('Inspect C10 selective-copy proposals', disabled=not copy_ready):
                try:
                    with st.spinner('Inspecting source replacements and physical cells'):
                        inspection = session.inspect_copy_proposals()
                except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
                    inspection = None
                    st.error('NOT_VERIFIABLE: C10 proposal/source inspection failed. No copy or download is available; original and baseline unchanged.')
            if inspection is None:
                st.text('C10: NOT_RUN — a current source-admitted run and explicit proposal inspection are required.')
            else:
                st.text('C10: PREVIEW_ONLY — no DOCX has been created by this inspection.')
                st.text('C10 inspection receipt: '+inspection['receipt']['inspection_run_id'])
                st.dataframe(pd.DataFrame([{k:report.ascii_text(v) for k,v in p.items()}
                    for p in inspection['proposal']['proposals']]), hide_index=True, width='stretch')
                for text in inspection['proposal']['limitations']: st.text(text)
                selected_ids = []
                if inspection['proposal']['schema']=='c10.2':st.caption('For a new Additives dosage/gross cell, explicitly select every discrepant cell of the same named row, including base quantity. MATCH cells are only reverified. Other dependencies and C03–C09 remain manual/not reverified.')
                for item in inspection['proposal']['proposals']:
                    if item['action'] != 'SELECTABLE': continue
                    label = 'C10 '+item['slurry']+' '+item['field']+': '+report.ascii_text(item['original_raw_text'])+' -> '+report.ascii_text(item['replacement'])
                    if 'material_identity' in item:label+=' [Item '+item['material_identity'][0]+'; '+item['material_identity'][1]+'; '+item['material_identity'][2]+']'
                    if st.checkbox(label, key='c10:'+inspection['proposal_id']+':'+item['finding_id']):
                        selected_ids.append(item['finding_id'])
                if not any(p['action'] == 'SELECTABLE' for p in inspection['proposal']['proposals']):
                    st.text('No SELECTABLE C10 claim. Manual/unverified items cannot generate a copy.')
                consent = st.checkbox('Confirm creation of a new DOCX for only the individually selected C10 cells',
                    key='c10:confirm:'+inspection['proposal_id']+':'+report.digest(selected_ids), disabled=not selected_ids)
                created = None
                try: created = session.current_created_copy(selected_ids, consent)
                except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError): pass
                group_ready=True
                if inspection['proposal']['schema']=='c10.2' and selected_ids:
                    from c10_corrections import group_selection
                    try:group_selection(inspection['proposal'],[p for p in inspection['proposal']['proposals'] if p['finding_id'] in selected_ids])
                    except ValueError:
                        group_ready=False;st.text('Incomplete Additives row selection: select every discrepant member of this row explicitly. No copy is available.')
                if st.button('Create selected-copy DOCX', disabled=not(selected_ids and consent and group_ready)):
                    try:
                        with st.spinner('Applying and rechecking exact selected cells'):
                            created = session.create_selected_copy(selected_ids, consent)
                    except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
                        created = None
                        st.error('NOT_VERIFIABLE: C10 creation/recheck or private cleanup failed. No download is credited; original and baseline unchanged.')
                if created is not None:
                    if created['transaction'].get('completed_additives_rows'):st.text('C10: COPY_CREATED — selected Additives row source rechecked; dependent program remains partial/manual.')
                    else:st.text('C10: COPY_CREATED — selected C02 cells rechecked; dependent program remains partial/manual.')
                    st.text('C10 copy receipt: '+created['receipt']['copy_run_id'])
                    st.caption('C10 delivery requires the current selection, consent and run. Changing them, independent inputs or the upload revokes subsequent transfers. Saved files cannot be recalled. PARTIAL_FINDINGS_ONLY; original Word unchanged.')
                    try:
                        st.html(delivery.issue(session, st.context.cookies.get(delivery.COOKIE), selected_ids, consent))
                    except (ValueError, RuntimeError, OSError, KeyError, TypeError):
                        st.error('NOT_VERIFIABLE: authorized delivery unavailable. Use the documented entrypoint; no download is available.')
                    with st.expander('C10 selected/unselected recheck and copy provenance'):
                        st.json({k:v for k,v in created.items() if k != 'bytes'})
                with st.expander('C10 complete proposal and source provenance'):
                    st.json(inspection)
        if st.button('Generate Audit Report (DOCX)'):
            try:session.generate_audit()
            except (ValueError,RuntimeError,OSError,KeyError,TypeError):st.error('Audit unavailable: current evidence or safe rendering could not be verified.')
        try:
            audit=session.current_audit()
            if audit is not None:
                st.caption('Audit ID: '+audit['audit_id']+'; DOCX SHA256: '+audit['receipt']['output_sha256'])
                st.html(delivery.issue_audit(session,st.context.cookies.get(delivery.COOKIE)))
        except (ValueError,RuntimeError,OSError,KeyError,TypeError):st.error('Audit revoked or unavailable for this current run.')
    else:
        st.info('NOT_RUN — enter independent inputs and select Run Check. Previous results and messages are cleared when document or inputs change.')
    with st.expander('Coverage and blocked dependencies'):
        for name, status in report.BLOCKED.items(): st.text(name+': '+status)
        st.text('Tubular and Casing Hardware Word claims, cover/document control, survey, centralizer, pore/frac, IOD, images, schematic and charts are excluded. Equipment inputs support source calculations only. The selected C10 copy and separate evidence-only Audit DOCX use owner-only downloads; no automatic sending is available.')
    from fluid_revision_ui import render as render_revision
    render_revision(session, catalog, upload)


if __name__ == '__main__': main()
