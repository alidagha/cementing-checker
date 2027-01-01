"""Typed engineer inputs for the owned native revision, independent of Check UI."""
from copy import deepcopy
import json
import pandas as pd
import streamlit as st

from fluid_revision import SessionRevision, digest, revision_options


def rows(frame):
    """Nullable editor cells stay missing; entirely empty insertion rows are drafts."""
    result = []
    for row in frame.astype(object).where(frame.notna(), None).to_dict('records'):
        if any(value is not None and value != '' for value in row.values()):
            result.append(row)
    return result


def numeric(label, key, *, value=None, **options):
    return st.number_input(label, value=value, key=key, **options)


def guidance(reason):
    text = str(reason)
    if any(token in text for token in ('/tmp/', '/workspace/', 'Traceback', 'snapshot/', '.py:')):
        return 'The current source or private context could not be verified. Recalculate from the current original and independent inputs.'
    return text.replace('hardware_table must be a pandas DataFrame or list of row mappings',
                        'Enter the required equipment rows in Well and report inputs').replace(
                            'hardware_table', 'equipment input table').replace(
                            'lab_qc_params', 'laboratory observations')


def observations(role, prefix, catalog):
    qc = {}
    st.caption('Enter observations independently. Calculated recipe quantities are shown separately.')
    rheology = {}
    for dataset, label in catalog['lab']['datasets']:
        if role == 'Displacement Fluid' and dataset != 'bhct_down':
            continue
        if st.checkbox(role+' — '+label+' measured', key=prefix+dataset+':selected'):
            values = {}
            with st.container():
                for rpm in catalog['lab']['rpm_order']:
                    values[str(rpm)] = numeric(role+' — '+label+' '+str(rpm)+' RPM', prefix+dataset+':rpm:'+str(rpm))
                gel10 = numeric(role+' — '+label+' Gel 10 sec', prefix+dataset+':gel10')
                gel600 = numeric(role+' — '+label+' Gel 10 min', prefix+dataset+':gel600')
            rheology[dataset] = {'selected': True, 'readings': values,
                                'gel_10_sec': gel10, 'gel_10_min': gel600}
    qc['rheology'] = rheology
    if role in catalog['lab']['ordinary_roles']:
        for field, label in [('api_fl','Collected filtrate (mL)'), ('free_water','Free Water 90° (mL)'),
                             ('free_water_45','Free Water 45° (mL)'),
                             ('surface_hardened_hours','Surface hardening time (h)')]:
            qc[field] = numeric(role+' — '+label, prefix+field)
        for field, label, kind in catalog['lab']['thickening_fields']:
            if kind == 'number':
                value = numeric(role+' — '+label, prefix+field)
            else:
                value = st.text_input(role+' — '+label+' (HH:MM)', key=prefix+field)
            if value is not None and value != '':
                qc[field] = value
        compressive = {}
        for test, fields in catalog['lab']['compressive_fields'].items():
            if st.checkbox(role+' — '+test.upper()+' observed', key=prefix+test+':selected'):
                compressive[test] = {'selected': True}
                for field, label in fields:
                    compressive[test][field] = numeric(role+' — '+test.upper()+' '+label,
                                                       prefix+test+':'+field)
        qc['compressive'] = compressive
    return qc


def source_preview(value, previous=None):
    source = value['source']
    st.success('Calculated design draft')
    if not source['report_gate']['ready']:
        st.info('Further source inputs or current review are required for a complete program.')
        st.text(guidance(source['report_gate'].get('reason', 'Review the current source prerequisites.')))
    else:
        st.info('The current native report prerequisites are satisfied. Engineering review remains required.')
    train = source['fluid_data']
    st.subheader('Fluids Sequence')
    st.dataframe(pd.DataFrame([{
        'Fluid': role, 'Name': record['material_name'], 'Density (lb/ft³)': record['density'],
        'Volume (bbl)': record['volume'], 'Pump rate (bbl/min)': record['pump_rate'],
        'Duration': record['duration_str'], 'Cumulated time': record['cumul_time_str']}
        for role, record in train.items()]), hide_index=True)
    for role, slurry in source['slurries'].items():
        st.subheader(role+' — Cementing Program')
        p = slurry['parameters']
        st.dataframe(pd.DataFrame([{
            'Yield (ft³/sk)': p.get('yield'), 'Base cement sacks': p.get('total_sacks'),
            'Mix Water (bbl)': p.get('mix_water'), 'Solution (bbl)': p.get('solution'),
            'Dead Volume (bbl)': p.get('dead_vol'), 'Cement SG': p.get('cmt_sg'),
            'Calculation': 'Automatic' if p.get('auto_calc') else 'Independent manual override'}]),
            hide_index=True)
        for title, key in [('Cement Slurry Blend Data','blend'), ('Cement Slurry Additives Data','additives'),
                           ('Laboratory calculated recipe','lab_recipe')]:
            if slurry.get(key):
                st.text(title)
                frame = pd.DataFrame(slurry[key])
                if key == 'lab_recipe':
                    frame = frame.drop(columns=['Lot No'], errors='ignore')
                    st.caption('Calculated sample quantities; these are not measured results.')
                st.dataframe(frame, hide_index=True)
        if slurry.get('preparation_note'):
            st.text(slurry['preparation_note'])
        if role in source['lab_roles']:
            st.text(role+' measured results: '+('current native confirmation' if
                    source['review_current'].get(role) else 'review pending'))
        else:
            st.text('The source has no measured Lab review for this fluid in the selected job.')
    if source.get('preflush'):
        st.subheader('Pre-flush Program')
        p = source['preflush']
        st.text(p['type'])
        labels = {'volume_bbl':'Programmed volume (bbl)', 'density_pcf':'Density (pcf)',
                  'water_base_bbl':'Nominal water (bbl)', 'water_total_bbl':'Prepared water including Dead Volume (bbl)',
                  'dead_vol_bbl':'Dead Volume (bbl)', 'nacl_lbs':'Prepared NaCl (lb)', 'wash_gal':'Prepared chemical wash (gal)'}
        st.dataframe(pd.DataFrame([{'Parameter':label,'Value':str(p[key])}
                                  for key,label in labels.items() if key in p]),hide_index=True)
    if source.get('spacer'):
        st.subheader('Spacer')
        st.text(source['spacer']['system'])
        formula = source['spacer']['formulation']
        labels = {'volume_bbl':'Programmed volume (bbl)', 'density_pcf':'Density (pcf)',
                  'water_base_bbl':'Nominal Fresh Water (bbl)', 'water_total_bbl':'Prepared Fresh Water (bbl)',
                  'required_mud_bbl':'Prepared Mud (bbl)', 'required_thinner_lb':'Prepared Magneset Thinner (lb)'}
        st.dataframe(pd.DataFrame([{'Parameter':label,'Value':str(formula[key])}
                                  for key,label in labels.items() if key in formula]),hide_index=True)
        if formula.get('materials'):
            st.dataframe(pd.DataFrame([{'Material':r['name'],'Material Type':r['material_type'],
                'Base Quantity':r['base'],'Gross Quantity':r['gross'],'Unit':r['unit'],
                'Dose':r['dose'],'Basis':r['basis']} for r in formula['materials']]),hide_index=True)
        if source['spacer'].get('lab_rows'):
            st.text('Calculated Spacer laboratory sample')
            st.dataframe(pd.DataFrame(source['spacer']['lab_rows']).drop(columns=['Lot No'],errors='ignore'),hide_index=True)
    if source.get('spacer_issue'):
        st.warning('Spacer calculation requires review: '+source['spacer_issue'])
    if source.get('placement'):
        st.subheader('Source placement')
        st.dataframe(pd.DataFrame([{'Slurry':r,'Top':v.get('top'),'Bottom':v.get('bottom'),
            'Returned at surface (bbl)':v.get('returned_bbl'),'Review required':v.get('issue','')}
            for r,v in source['placement'].items()]),hide_index=True)
    if source.get('ct_stages'):
        st.subheader('CT Main stages')
        stages = source['ct_stages']
        st.dataframe(pd.DataFrame({'Cement (bbl)': stages['cement_bbl'],
                                   'Water (bbl)': stages['water_bbl']}), hide_index=True)
    elif source.get('ct_stage_issue'):
        st.warning(source['ct_stage_issue'])
    if previous:
        changed = []
        old = previous['source']
        for role, record in train.items():
            prior = old['fluid_data'].get(role)
            if prior is None:
                changed.append({'Fluid':role,'Parameter':'Active fluid','Previous':'Absent','Current':'Added'})
                continue
            for key, label in (('volume','Volume (bbl)'),('density','Density (lb/ft³)'),
                               ('pump_rate','Pump rate (bbl/min)'),('duration_str','Duration')):
                if prior.get(key) != record.get(key):
                    changed.append({'Fluid':role,'Parameter':label,'Previous':str(prior.get(key)),
                                    'Current':str(record.get(key))})
        for role in set(old['fluid_data'])-set(train):
            changed.append({'Fluid':role,'Parameter':'Active fluid','Previous':'Present','Current':'Removed'})
        for role, slurry in source['slurries'].items():
            old_slurry = old['slurries'].get(role, {})
            for key, label in (('blend','Blend'),('additives','Additives'),('lab_recipe','Calculated laboratory recipe')):
                if old_slurry.get(key) != slurry.get(key):
                    changed.append({'Fluid':role,'Parameter':label,'Previous':'Previous formulation',
                                    'Current':'Recalculated formulation'})
        if changed:
            st.subheader('Changes in this revision')
            st.dataframe(pd.DataFrame(changed), hide_index=True)


def render(session, catalog, upload):
    with st.expander('Edit & Recalculate — independent design revision', expanded=False):
        st.caption('Original Word and Check & Correct remain separate. Enter independent design facts; Word values are not copied into these inputs.')
        if 'revision:options' not in st.session_state:
            st.session_state['revision:options'] = revision_options()
        options = st.session_state['revision:options']
        raw = upload.getvalue() if upload else b''
        original_key = digest({'bytes':raw.hex(), 'name':upload.name if upload else None})
        if st.session_state.get('revision:original') != original_key:
            old = st.session_state.pop('revision:model', None)
            if old is not None:
                old.close()
            st.session_state['revision:original'] = original_key
            st.session_state.pop('revision:accepted', None)
            st.session_state.pop('revision:previous', None)
        job = st.selectbox('Design job type', catalog['jobs'], index=None, key='revision:job')
        mud = st.selectbox('Design Mud System', ['WBM','OBM'], index=None, key='revision:mud')
        context = str(job)+'|'+str(mud)+'|'+original_key
        if st.session_state.get('revision:context') != context:
            old = st.session_state.pop('revision:model', None)
            if old is not None:
                old.close()
            st.session_state['revision:context'] = context
            st.session_state.pop('revision:accepted', None)
            st.session_state.pop('revision:previous', None)
            st.session_state['revision:roles'] = []
            st.session_state['revision:generations'] = {}
            st.info('Select current roles and recalculate after changing the original, job or Mud System.')
        prefix = 'revision:'+context+':'
        eligible = catalog['eligible'].get(job, {}).get(mud, [])
        selected = st.multiselect('Design active fluids', eligible, key=prefix+'active')
        active = [role for role in catalog['order'] if role in selected]
        old_roles = st.session_state['revision:roles']
        generations = st.session_state['revision:generations']
        for role in set(old_roles)-set(active):
            generations[role] = generations.get(role, 0)+1
        st.session_state['revision:roles'] = list(active)
        st.text('Native pumping order: '+', '.join(active))
        project = {'job_type':job, 'well_data':{'mud_type':mud},
                   'fluids_config':{'active':active, 'params':{}},
                   'cement_params':{}, 'cement_additives_dfs':{},
                   'lab_qc_params':{}, 'lab_grid_dfs':{}}
        accepted = st.session_state.get('revision:accepted')
        with st.expander('Well and report inputs required by the source', expanded=False):
            project['mud_density'] = st.text_input('Design Mud Weight (pcf; source range syntax allowed)', key=prefix+'weight')
            project['bhct'] = numeric('Design BHCT (°F)', prefix+'bhct')
            geometry_type = st.selectbox('Design well profile', ['Vertical','Directional'], index=None, key=prefix+'profile')
            geometry = {'version':catalog['well']['geometry_version'], 'type':geometry_type,
                        'td_m':numeric('Design total depth (m MD)', prefix+'td')}
            if geometry_type == 'Directional':
                geometry['survey'] = rows(st.data_editor(pd.DataFrame(columns=options['survey_columns']).astype('float64'),
                    num_rows='dynamic', hide_index=True, key=prefix+'survey'))
                st.caption('Trajectory stations are source calculation inputs; this workflow does not inspect a survey document.')
            project['well_geometry'] = geometry
            project['geothermal_config'] = {
                'version':catalog['well']['geothermal_version'],
                'source':st.selectbox('Design temperature source', catalog['well']['temperature_sources'],index=None,key=prefix+'thermal'),
                'surface_temp':numeric('Design surface temperature (°F)',prefix+'surface'),
                'value':numeric('Design BHST or temperature gradient',prefix+'thermal-value')}
            if st.checkbox('Provide independent BHSP',key=prefix+'manual-bhsp'):
                project['bhsp'] = st.text_input('Design BHSP (psi)',key=prefix+'bhsp')
            st.caption('Blank optional fields remain missing. Source-derived pressure uses the current well and Mud Weight when applicable.')
            hardware = rows(st.data_editor(pd.DataFrame(columns=catalog['hardware_fields']).astype({
                k:'float64' for k in ('ID (in)','Joint (m)','Weight (ppf)','Collapse (psi)','Burst (psi)')}),
                column_config={'Description':st.column_config.SelectboxColumn('Description',
                    options=catalog['well']['descriptions_by_job'].get(job,catalog['hardware_descriptions']))},
                num_rows='dynamic',hide_index=True,key=prefix+'equipment'))
            if hardware:
                project['hardware_table'] = hardware
            if st.checkbox('Provide source chart formation inputs', key=prefix+'formation'):
                for key,label in (('pore_gradient_emw_pcf','Pore Gradient (pcf EMW)'),
                                  ('frac_gradient_emw_pcf','Fracture Gradient (pcf EMW)')):
                    project['well_data'][key] = numeric('Design '+label,prefix+key)
                project['formation_pressure_config'] = {'mode':'basic','profile':[]}
            if st.checkbox('Provide independent Mud PV and YP', key=prefix+'mud-rheology'):
                project['plastic_viscosity'] = st.text_input('Design Mud PV (cP)',key=prefix+'pv')
                project['yield_point'] = st.text_input('Design Mud YP (lbf/100 ft²)',key=prefix+'yp')
            with st.expander('New report details',expanded=False):
                metadata = {}
                for field in options['document_fields']:
                    if field == 'job_type':
                        continue
                    value = st.text_input('Design '+field.replace('_',' ').title(),key=prefix+'doc:'+field)
                    if value:
                        metadata[field] = value
                if metadata:
                    metadata['job_type'] = job
                    project['doc_control'] = metadata
        for role in active:
            key = prefix+role+':'+str(generations.get(role,0))+':'
            with st.expander(role+' — design inputs', expanded=True):
                values = {'volume':numeric(role+' — Programmed volume (bbl)',key+'volume'),
                          'pump_rate':st.text_input(role+' — Pump rate (bbl/min; source range syntax allowed)',key=key+'rate')}
                system = None
                if role == 'Spacer':
                    system = st.selectbox('Design Spacer system',catalog['spacer_systems'],index=None,key=key+'system')
                if role == 'Displacement Fluid' or role == 'Spacer' and system == 'Mud System':
                    st.text(role+' density is derived from the current Design Mud Weight.')
                elif role in catalog['cement_roles'] or role == 'Spacer':
                    values['density'] = numeric(role+' — Target density (pcf)',key+'density')
                else:
                    values['density'] = st.text_input(role+' — Density (pcf; source range syntax allowed)',key=key+'density')
                if role in ('Pre Flush','Spacer Ahead','Spacer Behind'):
                    values['material_name'] = st.text_input(role+' — Material name',key=key+'material')
                elif role == 'Diesel':
                    st.text('Diesel material is fixed by the source.')
                project['fluids_config']['params'][role] = values
                if role in catalog['cement_roles']:
                    params = {'auto_calc':not st.checkbox(role+' — Use independent manual Yield and Mix Water',key=key+'manual'),
                              'base_cement':st.selectbox(role+' — Base cement',catalog['cement_names'],index=None,key=key+'base'),
                              'dead_vol':numeric(role+' — Dead Volume (bbl)',key+'dead'),
                              'tank_name':st.selectbox(role+' — Mixing tank',catalog['procedure']['tanks'].get(job,[]),index=None,key=key+'tank')}
                    source_sg = st.checkbox(role+' — Use source catalog cement SG',value=True,key=key+'catalog-sg')
                    params['cmt_sg_source'] = 'catalog' if source_sg else 'manual'
                    if not source_sg:
                        params['cmt_sg'] = numeric(role+' — Independent cement SG',key+'sg')
                    if not params['auto_calc']:
                        params['yield'] = numeric(role+' — Independent Yield (ft³/sk)',key+'yield')
                        params['mix_water'] = numeric(role+' — Independent Mix Water (bbl)',key+'water')
                    project['cement_params'][role] = params
                    neat = st.checkbox(role+' — Explicit neat cement formulation',key=key+'neat')
                    if neat:
                        additives = []
                    else:
                        additives = rows(st.data_editor(pd.DataFrame(columns=['Material Type','Name','Physical State',
                             'Mix Method','User Input','Density']).astype({'User Input':'float64','Density':'float64'}),
                             num_rows='dynamic',hide_index=True,key=key+'additives',
                             column_config={'Material Type':st.column_config.SelectboxColumn('Material Type',options=list(options['materials'])),
                               'Physical State':st.column_config.SelectboxColumn('Physical State',options=['Powder','Liquid']),
                               'Mix Method':st.column_config.SelectboxColumn('Mix Method',options=['Dry Blend','In Mix Water'])}))
                        st.caption('Choose a native material type and its exact catalog name or a permitted custom name. Dosage basis, salt handling and density validation belong to the source.')
                    project['cement_additives_dfs'][role] = additives
                    if not neat and not additives:
                        st.info(role+': confirm a neat formulation or enter the current additive rows.')
                        project['cement_additives_dfs'][role] = [{'Name':None}]
                    with st.expander(role+' — Placement and report values',expanded=False):
                        if role in catalog['procedure']['roles']:
                            top_mode = st.selectbox(role+' — Top mode',catalog['procedure']['top_modes'],index=None,key=key+'top-mode')
                            if top_mode is not None:
                                params['top_job_type'] = job
                                params['top_mode'] = top_mode
                            top = numeric(role+' — Top depth (m MD; when required)',key+'top-depth')
                            if top is not None:
                                params['top_depth'] = top
                            bottom = numeric(role+' — Optional Word Bottom override (m MD)',key+'bottom')
                            if bottom is not None:
                                params['report_bottom_depth'] = bottom
                if role == 'Pre Flush':
                    kind = st.selectbox('Design Pre Flush formulation',catalog['procedure']['preflush_types'],index=None,key=key+'type')
                    cfg = {'type':kind, 'dead_vol':numeric('Design Pre Flush Dead Volume (bbl)',key+'pre-dead')}
                    if kind in ('Brine (Water + NaCl)','Combined (Water + NaCl + Wash)'):
                        cfg['nacl_multiplier'] = numeric('Design Pre Flush NaCl ratio (lb/bbl)',key+'salt')
                    if kind in ('Water + Chemical Wash','Combined (Water + NaCl + Wash)'):
                        cfg['wash_multiplier'] = numeric('Design Pre Flush wash ratio (gal/bbl)',key+'wash')
                    project['preflush_config'] = cfg
                if role == 'Spacer':
                    if system == 'Mud System':
                        project['fluids_config']['spacer_system_config'] = {
                            'system':system, 'dead_vol':numeric('Design Mud System Dead Volume (bbl)',key+'mud-dead'),
                            'thinner_dose':numeric('Design Magneset Thinner dose (lb/bbl)',key+'thinner',step=0.001,format='%.3f')}
                    else:
                        cfg = {'mode':st.selectbox('Design Spacer weighting mode',catalog['standalone_spacer']['modes'],index=None,key=key+'mode'),
                               'tank_name':st.selectbox('Design Spacer mixing tank',catalog['standalone_spacer']['tanks'].get(job,[]),index=None,key=key+'spacer-tank'),
                               'dead_vol':numeric('Design Spacer Dead Volume (bbl)',key+'spacer-dead')}
                        st.caption('Initial conventional doses below are source defaults; review them before recalculating.')
                        for field,default in catalog['standalone_spacer']['dose_defaults'].items():
                            cfg[field] = numeric('Design Spacer '+field.replace('_',' '),key+field,value=float(default),step=0.001,format='%.3f')
                        if cfg['mode'] == 'Limestone + Barite':
                            cfg['limestone_available_lb'] = numeric('Design Limestone available (lb)',key+'limestone')
                            cfg['barite_available_lb'] = numeric('Design Barite available (lb)',key+'barite')
                        project['standalone_spacer_config'] = cfg
                applicable_labs = options['lab_roles'].get(job,{}).get(mud,{}).get(system or 'Spacer',[])
                with st.expander(role+' — Independent laboratory observations',expanded=False):
                    if role not in applicable_labs:
                        st.caption('The source does not offer a measured Lab review for this job/fluid context.')
                    lab_key = key+'lab:'+str(system or 'formulation')+':'
                    if st.checkbox(role+' — Enter measured laboratory data',key=lab_key+'measured',
                                   disabled=role not in applicable_labs):
                        qc = observations(role,lab_key,catalog)
                        if role == 'Spacer' and system == 'Mud System':
                            project['mud_system_spacer_lab_qc'] = qc
                        else:
                            project['lab_qc_params'][role] = qc
                        if role in catalog['cement_roles']:
                            if st.checkbox(role+' — Use independent observed recipe overrides',key=lab_key+'override'):
                                project['lab_grid_dfs'][role] = rows(st.data_editor(
                                    pd.DataFrame(columns=['Material','Concentration','Unit','Mass','Lot No']),
                                    column_config={'Unit':st.column_config.SelectboxColumn('Unit / Basis',options=options['lab_units'])},
                                    num_rows='dynamic',hide_index=True,key=lab_key+'rows'))
                                st.caption('These optional overrides are independent observations; calculated masses are not measurements.')
                            else:
                                st.caption('The source-calculated sample recipe is used. Entered QC observations remain independent; no measured mass is inferred.')
                                sample = (accepted or {}).get('source',{}).get('slurries',{}).get(role,{}).get('lab_recipe',[])
                                if sample:
                                    lots = rows(st.data_editor(pd.DataFrame([
                                        {'Material':r['Material'],'Lot No':''} for r in sample]),
                                        hide_index=True,disabled=['Material'],num_rows='fixed',key=lab_key+'lots'))
                                    if any(r['Lot No'] for r in lots) or role in (accepted or {}).get('inputs',{}).get('cement_lab_lots',{}):
                                        project.setdefault('cement_lab_lots',{})[role] = [
                                            {'Material':r['Material'],'Lot No':r['Lot No'] or ''} for r in lots]
                        elif role == 'Spacer' and system != 'Mud System' and accepted:
                            source_rows = (accepted['source'].get('spacer') or {}).get('lab_rows',[])
                            if source_rows:
                                lots = rows(st.data_editor(pd.DataFrame([
                                    {'Material':r['Material'],'Lot No':''} for r in source_rows]),
                                    hide_index=True,disabled=['Material'],num_rows='fixed',key=key+'spacer-lots'))
                                if any(r['Lot No'] for r in lots) or 'spacer_lab_lots' in accepted['inputs']:
                                    project['spacer_lab_lots'] = {r['Material']:r['Lot No'] or '' for r in lots}
        choices = None
        if accepted and accepted['inputs'].get('hardware_table') == project.get('hardware_table') and accepted['inputs']['job_type'] == job:
            choices = accepted['source'].get('hardware_choices')
        with st.expander('Placement, volume basis and CT stages',expanded=False):
            st.caption('Recalculate after entering equipment inputs to obtain current source target/host choices. Programmed volume and independent client-volume basis remain separate from theoretical placement.')
            if choices:
                pc = {'job_type':job,
                      'target_row':st.selectbox('Design placement target',list(choices['target']),
                          index=None,format_func=lambda t:choices['target'][t]['label'],key=prefix+'target'),
                      'chart_excess_mode':st.selectbox('Design excess mode',catalog['procedure']['excess_modes'],index=None,key=prefix+'excess')}
                if 'TIE BACK' in (job or ''):
                    pc['host_row'] = st.selectbox('Design placement host',list(choices['host']),index=None,
                        format_func=lambda t:choices['host'][t]['label'],key=prefix+'host')
                    pc['tie_back_liner_lap_m'] = numeric('Design tie-back liner lap (m)',prefix+'lap')
                for field,label in catalog['procedure']['excess_fields']:
                    if st.checkbox('Design override '+label,key=prefix+field+':selected'):
                        pc[field] = numeric('Design '+label,prefix+field)
                if pc['target_row'] is not None and pc['chart_excess_mode'] is not None:
                    project['placement_config'] = pc
            if job in ('CMT PLUG','CMT SQUEEZE') and st.checkbox('Design independent manual target depth',key=prefix+'manual-target'):
                project['placement_config'] = {'job_type':job,'target_row':catalog['procedure']['manual_target'],
                    'manual_depth_m':numeric('Design target depth (m MD)',prefix+'target-depth'),
                    'chart_excess_mode':'ignore'}
            summary = {'version':catalog['procedure']['summary_version'],'job_type':job,
                       'placement_context_rows':[], 'per_slurry':{}}
            if choices:
                scope = choices['summary_context']
                summary['placement_context_rows'] = st.multiselect('Design Summary placement context',
                    list(scope),format_func=lambda t:scope[t]['label'],key=prefix+'summary-context')
            for role in [r for r in active if r in catalog['procedure']['roles']]:
                basis = st.selectbox(role+' — Volume basis',catalog['procedure']['volume_bases'],index=None,key=prefix+role+':basis')
                record = {'volume_basis':basis} if basis else {}
                with st.expander(role+' — Optional Summary context',expanded=False):
                    for field,label in catalog['procedure']['excess_fields']:
                        if st.checkbox(role+' — Summary override '+label,key=prefix+role+':summary:'+field+':selected'):
                            record[field] = numeric(role+' — Summary '+label,prefix+role+':summary:'+field)
                    if 'LNR' in (job or ''):
                        for field,label in [('overlap_m','Overlap (m)'),('wet_stands','Wet stands')]+(
                                [('liner_lap_m','Liner lap (m)')] if 'TIE BACK' not in job else []):
                            if field=='overlap_m' and job not in catalog['procedure']['overlap_jobs']:
                                continue
                            value = numeric(role+' — '+label,prefix+role+':summary:'+field)
                            if value is not None:
                                record[field] = value
                        if choices:
                            for field,label in [('wet_inside_host_row','Wet stands host')]+(
                                    [('liner_lap_host_row','Liner lap host')] if 'TIE BACK' not in job else []):
                                host = st.selectbox(role+' — '+label,list(choices['host']),index=None,
                                    format_func=lambda t:choices['host'][t]['label'],key=prefix+role+':summary:'+field)
                                if host is not None:
                                    record[field] = host
                if record:
                    summary['per_slurry'][role] = record
            if 'TIE BACK' in (job or ''):
                origin = st.selectbox('Design tie-back origin',catalog['procedure']['tie_back_origins'],index=None,key=prefix+'origin')
                if origin is not None:
                    summary['tie_back_origin'] = origin
            if job == 'CMT SQUEEZE':
                squeeze = st.selectbox('Design squeeze scope',catalog['procedure']['squeeze_scopes'],index=None,key=prefix+'squeeze')
                if squeeze is not None:
                    summary['squeeze_scope'] = squeeze
                if squeeze and choices:
                    squeeze_row = st.selectbox('Design squeeze size context',
                        list(choices['summary_context']),index=None,
                        format_func=lambda t:choices['summary_context'][t]['label'],key=prefix+'squeeze-context')
                    if squeeze_row is not None:
                        summary['squeeze_context_row'] = squeeze_row
            if summary['per_slurry'] or summary['placement_context_rows'] or 'squeeze_scope' in summary or 'tie_back_origin' in summary:
                project['executive_summary_config'] = summary
            if job == 'CMT PLUG WITH CT' and 'Main' in active and accepted:
                stage = accepted['source'].get('ct_stage_choices')
                current_volume = project['fluids_config']['params']['Main']['volume']
                if stage and accepted['inputs']['fluids_config']['params']['Main']['volume'] == current_volume:
                    if stage['implicit']:
                        st.text('Native CT Main allocation uses one implicit stage.')
                    else:
                        count = st.selectbox('Design CT Main stage count',stage['counts'],index=None,
                                             key=prefix+'ct:'+stage['main_volume'])
                        if count is not None:
                            project['ct_stage_config'] = {'job_type':job,'main_volume':stage['main_volume'],'count':count}
                else:
                    st.info('Recalculate the current CT Main volume to obtain eligible stage choices.')
        st.session_state['revision:typed'] = deepcopy(project)
        try:
            candidate_digest = digest(project)
        except (ValueError,TypeError):
            candidate_digest = None
        model = st.session_state.get('revision:model')
        current = None
        if model is not None:
            try:
                current = model.current(model.owner,model.head)
            except (ValueError,RuntimeError,OSError):
                model.close()
                st.session_state.pop('revision:model',None)
                st.session_state.pop('revision:accepted',None)
                accepted = None
                model = None
                st.warning('Original or Check context changed. Recalculate to start a current design.')
        expected_parent = accepted['revision'] if accepted else None
        if st.button('Recalculate design',type='primary',
                     key='revision:recalculate:'+context+':'+str(expected_parent),
                     disabled=not(upload and job and mud and active)):
            try:
                with st.spinner('Recalculating with the native Cement App'):
                    if model is None:
                        model = SessionRevision.open(session,upload.name,raw,project)
                        st.session_state['revision:model'] = model
                        current = model.current(model.owner,model.head)
                    else:
                        previous = model.current(model.owner,expected_parent)
                        current = model.revise(model.owner,expected_parent,project)
                        st.session_state['revision:previous'] = previous
                    st.session_state['revision:accepted'] = current
                    st.rerun()
            except (ValueError,TypeError,RuntimeError,OSError,ArithmeticError) as error:
                current = None
                st.error('Design could not be calculated: '+guidance(error))
        fresh = current is not None and current['input_sha256'] == candidate_digest
        if not fresh:
            if accepted:
                st.warning('Pending edits — previous calculated values are historical. Recalculate before using them or reviewing measurements.')
            else:
                st.info('Enter independent design inputs and select Recalculate design.')
        else:
            source_preview(current,st.session_state.get('revision:previous'))
            with st.expander('Confirm current entered measurements',expanded=False):
                for role in current['source']['lab_roles']:
                    consent = st.checkbox(role+' — I confirm the entered laboratory observations for this current design',
                                          key='revision:consent:'+current['revision']+':'+role)
                    if st.button(role+' — Confirm measured results',key='revision:review:'+current['revision']+':'+role,
                                 disabled=current['source']['review_current'].get(role,False) or not consent or not(project.get('lab_qc_params',{}).get(role) or
                                                            role=='Spacer' and project.get('mud_system_spacer_lab_qc'))):
                        try:
                            result = model.confirm_measurements(model.owner,model.head,role,consent)
                            st.session_state['revision:accepted'] = result
                            st.rerun()
                        except (ValueError,TypeError,RuntimeError,OSError) as error:
                            st.error('Measured review remains pending: '+guidance(error))
            history = model.measurement_history(model.owner,model.head)
            if history:
                with st.expander('Previous laboratory observations — historical',expanded=False):
                    st.caption('These observations belong to earlier design inputs and provide no current review.')
                    for index,item in enumerate(history,1):
                        st.text('Earlier observation set '+str(index)+' — '+item['job_type'])
                        for role,qc in item['observations'].items():
                            st.text(role)
                            st.text('Independently entered observations retained privately; current confirmation is separate.')
