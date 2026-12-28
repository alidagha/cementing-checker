"""G01 isolated calls to locked App authorities; no engineering formulas here."""
import hashlib
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SNAPSHOT = ROOT / 'snapshot'
sys.path.insert(0, str(ROOT / 'c02'))
from c02_engine import SOURCE_SHA, read_json, verify_source, source_origin, ProjectionIsolation


def request(action, operator, **kwargs):
    """Execute only in a provisioned private runtime, never a public checkout."""
    if not SNAPSHOT.is_dir() or any((p / '.git').exists() for p in (ROOT, *ROOT.parents)):
        raise ValueError('A separate provisioned, Git-free runtime is required')
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMPDIR=str(ROOT / 'tmp'),
        XDG_CACHE_HOME=str(ROOT / 'cache'), XDG_CONFIG_HOME=str(ROOT / 'cache/config'),
        MPLCONFIGDIR=str(ROOT / 'cache/mpl'))
    try:
        process = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve())],
            input=json.dumps(dict(action=action, operator=operator, **kwargs), allow_nan=False),
            text=True, capture_output=True, cwd=ROOT, env=environment, timeout=90)
    except subprocess.TimeoutExpired as error:
        raise ValueError('Source subprocess time limit') from error
    if process.returncode:
        raise ValueError('Source subprocess failed: ' + process.stderr[-500:])
    result = read_json(process.stdout)
    if 'error' in result:
        raise ValueError(result['error'])
    if result.get('source_sha') != SOURCE_SHA:
        raise ValueError('Source SHA drift')
    return result


def cement_reference(operator):
    """One original-source projection of the independently admitted program."""
    from c02_engine import reference
    import pandas as pd
    import materials_db as db
    import engineering_tools as eng
    import phase_5_cement as phase5
    import phase_10_procedure as report
    if type(operator) is not dict or set(operator)!={'cement_operator','preparation'}:
        raise ValueError('Independent cement operator and optional shared preparation required')
    cop=operator['cement_operator'];preparation=operator['preparation']
    base=reference(cop)
    if type(preparation) is not dict or set(preparation)-set(base['slurries']):
        raise ValueError('No inactive preparation role')
    projected={};payload=[];scavenger=None
    for role,original in base['slurries'].items():
        recipe=cop['slurries'][role];setup=preparation.get(role,{})
        if type(setup) is not dict or set(setup)-{'tank_name','dead_volume_bbl'}:
            raise ValueError('Exact independent preparation fields required')
        tank=setup.get('tank_name');dead=setup.get('dead_volume_bbl')
        if tank is not None and tank not in db.get_available_tanks(cop['job_type']):
            raise ValueError('Tank not available for source job')
        if dead is not None:
            if type(dead) not in (int,float):raise ValueError('Typed independent dead volume required')
            eng.require_nonnegative_number(dead,'Dead Volume')
        params={'auto_calc':True,'dead_vol':0.0 if dead is None else dead,
            'cmt_sg':recipe['cement_sg'],'base_cement':recipe['base_cement'],
            'tank_name':tank or '<NOT COMPARED>'}
        eng.validate_cement_parameters(params)
        before=json.dumps(original,sort_keys=True,allow_nan=False)
        frame=pd.DataFrame(original['operator_additives'],columns=[*phase5.REQUIRED_ADDITIVE_COLUMNS,'Density'])
        blend,adds,_=phase5.build_cement_tables(params,frame,original['calc'])
        b,a=blend.to_dict('records'),adds.to_dict('records')
        def base_rows(rows):return [{k:v for k,v in row.items() if k!='lbs or gal (with dead Vol.)'} for row in rows]
        if (b!=original['blend'] or base_rows(a)!=base_rows(original['additives'])
                or json.dumps(original,sort_keys=True,allow_nan=False)!=before):
            raise ValueError('Source base/Yield/Sacks/Lab invariance failed')
        calc=original['calc']
        row={'name':role,'volume_bbl':recipe['client_volume_bbl'], 'density_pcf':float(original['density']),
            'yield_cuft_sk':calc['yield_ft3_per_sk'],'solution':calc['field_solution_bbl'],
            'mix_water_bbl':calc['field_water_bbl'],'total_sacks':calc['field_sacks'],
            'total_water_bbl':calc['field_water_bbl']+(0 if dead is None else dead),
            'mixing_tank':tank or '<NOT COMPARED>','blends':b,'additives':a,
            'lab_conventional':[],'lab_additives':[],'lab':{'rheology':{},'surface_hardened_hours':0}}
        projected[role]={'word':report._word_program_quantities(row),'blend':b,'additives':a,
            'preparation':deepcopy(setup),'gross_available':dead is not None,
            'pure_mix_water_bbl':calc['field_water_bbl'],'note_body':None,
            'total_water_bbl':row['total_water_bbl'] if dead is not None else None}
        if role=='Scavenger':scavenger=row
        else:payload.append(row)
    # CT NOTE production requires the independent Phase VII stage project, which
    # this automatic C02 contract does not admit. Never borrow ordinary NOTES.
    if cop['job_type']!=db.CT_JOB:
        notes=report.build_ordered_notes(cop['job_type'],{},1,payload,False,scavenger_payload=scavenger)
        for row in [*notes['slurries'],*([scavenger] if scavenger is not None else [])]:
            setup=projected[row['name']]['preparation']
            if setup.get('tank_name') is not None and setup.get('dead_volume_bbl') is not None:
                projected[row['name']]['note_body']=row['note_mix'].split(': ',1)[1]
    return {'cement_reference':base,'slurries':projected,'ct_note_blocked':cop['job_type']==db.CT_JOB,
        'base_invariants_preserved':True,'fixture_context':{'slurries':payload,
        'scavenger':scavenger,'has_scavenger':scavenger is not None}}


def render_cement_fixture(reference, destination):
    """Synthetic pinned-template control; never a full App/independent Golden."""
    from docxtpl import DocxTemplate
    import phase_10_procedure as report
    context=reference['fixture_context']
    notes=report.build_ordered_notes(reference['cement_reference']['operator_inputs']['job_type'],{},1,
        context['slurries'],False,scavenger_payload=context['scavenger']) if not reference['ct_note_blocked'] else {}
    context={**context,**notes,'well_data':{},'hardware':[],'fluids_train':[],
        'has_preflush':False,'has_spacer':False,'procedure_steps':[],
        'executive_summary':'SYNTHETIC source projection; no engineering approval.'}
    template=DocxTemplate(SNAPSHOT/'master_template.docx')
    template.render(report._escape_xml_special_chars(report._word_quantity_context(context)))
    template.save(destination)


def mud_system_state(operator, *, require_review=True):
    """Independent input -> original system validators and genuine review transition."""
    import standalone_spacer as spacer
    import project_state as ps
    import engineering_tools as eng
    config=operator['spacer_system_config']
    if ('standalone_spacer' in operator or 'Spacer' not in operator['fluids']
            or type(config) is not dict or set(config)!={'system','dead_vol','thinner_dose'}
            or config['system']!='Mud System' or operator.get('mud_type') not in ('WBM','OBM')):
        raise ValueError('Exclusive active independent Mud System configuration required')
    spacer.validate_system_config(config)
    row=operator['fluids']['Spacer']
    if type(row.get('volume')) not in (int,float) or not math.isfinite(row['volume']):
        raise ValueError('Typed finite independent Mud System programmed volume required')
    if set(row)-{'volume','pump_rate'}:
        raise ValueError('Mud System uses shared Mud Weight and source material; no second Spacer density/material')
    weight=operator['fluids'].get('Displacement Fluid',{}).get('density',operator.get('mud_density'))
    if 'mud_density' in operator and eng.require_fluid_density('Displacement Fluid',operator['mud_density'])!=eng.require_fluid_density('Displacement Fluid',weight):
        raise ValueError('Conflicting independent Mud Weight authorities')
    state={'job_type':operator['job_type'],'mud_type':operator['mud_type'],'mud_density':weight,
        'fluids_config':{'active':list(operator['fluids']),'params':deepcopy(operator['fluids']),
            'spacer_system_config':deepcopy(config)}}
    spacer.mud_system_formulation(state)
    if not require_review:return state
    review=operator.get('mud_system_review')
    if review is None:raise ValueError('Current independently confirmed Mud System measured review required')
    if (type(review) is not dict or set(review)!={'conditions','measurements','confirmed'}
            or type(review['conditions']) is not dict or set(review['conditions'])!={'bhct','bhst'}
            or review['confirmed'] is not True):
        raise ValueError('Only current independent temperatures, measured rheology and explicit confirmation admitted')
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in review['conditions'].values()):
        raise ValueError('Finite typed independent review temperatures required')
    state['well_data']=deepcopy(review['conditions'])
    state[ps.MUD_SYSTEM_SPACER_QC]=deepcopy(review['measurements'])
    # This is the original Phase VII button's transition, never a constructed receipt.
    ps.confirm_operational_lab_review(state,'Spacer')
    ps.require_measured_lab_review(state,'Spacer')
    return state


def fluid_reference(operator, *, exclude_spacer=False):
    import materials_db as db
    import project_state as state_source
    import standalone_spacer as spacer
    import phase_10_procedure as report
    allowed = {'job_type', 'fluids', 'mud_type', 'standalone_spacer', 'preflush_config', 'spacer_system_config', 'mud_density', 'mud_system_review'}
    if not isinstance(operator, dict) or set(operator) - allowed or not {'job_type', 'fluids'} <= set(operator):
        raise ValueError('Expected job_type and independent fluids; optional mud_type/standalone_spacer')
    if operator['job_type'] not in db.JOB_TYPES or not isinstance(operator['fluids'], dict):
        raise ValueError('Unknown source job or invalid fluid inputs')
    fluids = operator['fluids']
    if not fluids or set(fluids) - set(db.HYDRAULIC_EXECUTION_ORDER):
        raise ValueError('Unknown/empty active fluid selection')
    if 'Diesel' in fluids and operator.get('mud_type') not in ('WBM', 'OBM'):
        raise ValueError('Independent mud_type required to establish Diesel applicability')
    mud_system='spacer_system_config' in operator
    if mud_system and operator['job_type']==db.CT_JOB and not exclude_spacer:
        raise ValueError('Mud System CT terminal applicability is unproved; no qualified reference or conventional substitution')
    if not mud_system and set(operator)&{'mud_density','mud_system_review'}:raise ValueError('No inactive Mud System inputs')
    if 'standalone_spacer' in operator and mud_system:raise ValueError('Mutually exclusive Spacer systems required')
    for name, values in fluids.items():
        required={'volume','pump_rate'} if mud_system and name=='Spacer' else {'volume','density','pump_rate'}
        if not isinstance(values, dict) or set(values) - {'volume', 'density', 'pump_rate', 'material_name'} or not required <= set(values):
            raise ValueError('Explicit volume/density/pump_rate required for each active fluid')
        # Source accepts ranges for density/rate; booleans are not measurements.
        if any(isinstance(values[k], bool) or values[k] is None for k in required):
            raise ValueError('Missing/boolean fluid input')
    state = {'job_type': operator['job_type'], 'mud_type': operator.get('mud_type', 'WBM'),
        'fluids_config': {'active': list(fluids), 'params': fluids},
        'mud_density': fluids.get('Displacement Fluid', {}).get('density')}
    if mud_system:state=mud_system_state(operator,require_review=not exclude_spacer)
    state_source.refresh_fluids(state)
    if set(state['fluid_data']) != set(fluids):
        raise ValueError('Source applicability rejected an explicitly active fluid')
    reference = {'fluids': state['fluid_data'], 'order': list(state['fluid_data']),
        'total_pump_time_min': state['total_pump_time_min'], 'spacer': None}
    if 'preflush_config' in operator:
        if 'Pre Flush' not in fluids:raise ValueError('No inactive Pre Flush chemistry')
        config=operator['preflush_config']
        # The source refresh has historical defaults. Independent input must be
        # explicit before that authority runs; no cached chemistry is accepted.
        if not isinstance(config,dict) or set(config)-{'type','nacl_multiplier','wash_multiplier','dead_vol'} or 'type' not in config:
            raise ValueError('Explicit current source Pre Flush type required')
        required={'type'}
        kind=config['type']
        if kind in ('Brine (Water + NaCl)','Combined (Water + NaCl + Wash)'):required.add('nacl_multiplier')
        if kind in ('Water + Chemical Wash','Combined (Water + NaCl + Wash)'):required.add('wash_multiplier')
        if 'dead_vol' in config:required.add('dead_vol')
        if set(config)!=required:raise ValueError('Exact independent Pre Flush chemistry quantities required')
        from engineering_tools import require_nonnegative_number
        for key in required-{'type'}:
            if type(config[key]) not in (int,float):raise ValueError('Typed Pre Flush quantity required')
            require_nonnegative_number(config[key],key)
        state['preflush_config']=deepcopy(config)
        issues=state_source.refresh_preflush(state)
        if issues:raise ValueError(' | '.join(issues))
        reference['preflush']=deepcopy(state['preflush_calc'])
        # Report-only serialization from the locked build_master_context. The
        # original Phase VI payload owns every quantity and conditional branch.
        data=reference['preflush'];preflush_rows=[{'Item':1,'Name':'Fresh Water','Material Type':'Water',
            'amount':f"{data['water_bbl']:.1f} bbl",'ratio':'-'}]
        for quantity,multiplier,name,kind,unit in (('nacl_lbs','nacl_multiplier','Salt','NaCl','lb'),
                ('wash_gal','wash_multiplier','Chemical Wash','Wash','gal')):
            if data.get(quantity,0)>0:
                preflush_rows.append({'Item':len(preflush_rows)+1,'Name':name,'Material Type':kind,
                    'amount':f"{data[quantity]:.1f} {unit}",'ratio':f"{data[multiplier]:.1f}"})
        data.update(rows=preflush_rows,volume=data['volume_bbl'],weight=data['density_pcf'])
    projected = report._word_quantity_context({'fluids_train': list(state['fluid_data'].values())})['fluids_train']
    reference['word_fluids'] = dict(zip(reference['order'], projected, strict=True))
    if 'standalone_spacer' in operator and not exclude_spacer:
        if 'Spacer' not in fluids:
            raise ValueError('No inactive Spacer formulation inputs')
        state['standalone_spacer_config'] = operator['standalone_spacer']
        recipe = spacer.formulation_from_state(state)
        rows = spacer.field_rows(recipe)
        # Exact report-only projection from build_master_context; engine untouched.
        from engineering_tools import round_half_up
        for row, material in zip(rows, recipe['materials']):
            row[spacer.FIELD_COLUMNS[4]] = f"{round_half_up(material['dose'], 1):.1f}" + (' gal/bbl' if material['unit'] == 'gal' else '')
        reference['spacer'] = {'recipe': recipe, 'rows': rows,
            'volume_display': f"{round_half_up(recipe['pumped_volume_bbl'], 1):.1f}",
            'density_display': f"{recipe['density_pcf']:g}",
            'tank': operator['standalone_spacer']['tank_name']}
    if mud_system and not exclude_spacer:
        from engineering_tools import round_half_up
        recipe=spacer.mud_system_formulation(state);dose=spacer.mud_system_spacer_dose(state)
        # Same original report-only presentation as the witnessed master context;
        # all quantities come from the original formulation/rounding authorities.
        reference['mud_system_spacer']={'recipe':recipe,'volume':f"{round_half_up(recipe['volume_bbl'],1):.1f}",
            'weight':f"{recipe['density_pcf']:g}",'rows':[
                {'Name':'Mud','Material Type':'Mud System','amount':f"{round_half_up(recipe['required_mud_bbl'],1):.1f} bbl",'ratio':'-'},
                {'Name':'Magneset Thinner','Material Type':'Dispersant','amount':f"{round_half_up(recipe['required_thinner_lb'],1):.1f} lb",'ratio':f"{round_half_up(dose,1):.1f}"}],
            'review_digest':state_source.operational_lab_review_digest(state,'Spacer'),
            'source_signature':report.fingerprint([recipe,dose,state_source.operational_lab_review_digest(state,'Spacer')])}
    if exclude_spacer:
        reference['spacer_scope']='WITHHELD_BEFORE_CHEMISTRY'
        reference['fluids']={k:v for k,v in reference['fluids'].items() if k!='Spacer'}
        reference['word_fluids']={k:v for k,v in reference['word_fluids'].items() if k!='Spacer'}
        reference['order']=[n for n in reference['order'] if n!='Spacer']
        reference['total_pump_time_min']=None
    spacer_payload = {'note_body': reference['spacer']['recipe']['note']} if reference['spacer'] else None
    notes = report.build_ordered_notes(operator['job_type'], {}, state['total_pump_time_min'], [], False,
        spacer_payload=spacer_payload)
    if spacer_payload:
        reference['spacer']['note_mix'] = spacer_payload['note_mix']
    reference['notes'] = notes
    return reference


def render_fluid_fixture(reference, destination):
    """Pinned-template synthetic projection, NOT a full App export or golden."""
    from docxtpl import DocxTemplate
    import phase_10_procedure as report
    context = {'fluids_train': list(reference['fluids'].values()), **reference['notes'],
        'slurries': [], 'has_spacer': reference['spacer'] is not None,
        'well_data': {}, 'hardware': [], 'has_preflush': 'preflush' in reference, 'has_scavenger': False,
        'executive_summary': 'SYNTHETIC C05 structural control; not an App golden or measured laboratory report.',
        'procedure_steps': []}
    if 'mud_system_spacer' in reference:context['mud_system_spacer']=reference['mud_system_spacer']
    if 'preflush' in reference:context['preflush']=reference['preflush']
    if reference['spacer']:
        s = reference['spacer']
        from standalone_spacer import lab_sample
        sample = lab_sample(s['recipe'])
        types = {m['name']: m['material_type'] for m in s['recipe']['materials']}
        context['standalone_spacer'] = {'volume': s['volume_display'], 'density': s['density_display'],
            'rows': s['rows'], 'note_mix': s['note_mix'],
            'lab': {'rheology': {}}, 'lab_rows': [dict(row, **{'Code': row['Material'],
                'Material Type': 'Water' if row['Material'] == 'Fresh Water' else types[row['Material']],
                'Lot Number': '', 'Design Unit': row['Unit']}) for row in sample['rows']],
            'lab_mass_g': sample['mass_g']}
    template = DocxTemplate(str(SNAPSHOT / 'master_template.docx'))
    template.render(report._escape_xml_special_chars(report._word_quantity_context(context)))
    template.save(str(destination))


HARDWARE_FIELDS = ('Description', 'MD (m)', 'Size (in)', 'ID (in)', 'Joint (m)',
                   'Weight (ppf)', 'Grade', 'Collapse (psi)', 'Burst (psi)')


def well_reference(operator):
    import pandas as pd
    import materials_db as db
    import installed_geometry as installed
    import placement
    import cement_chart_model as chart
    import well_profile
    allowed = {'job_type', 'hardware', 'placement_config', 'well_geometry', 'geothermal_config', 'fluids', 'mud_type'}
    if not isinstance(operator, dict) or set(operator) - allowed or not {'job_type', 'hardware'} <= set(operator):
        raise ValueError('Expected canonical job and independent hardware; only documented optional geometry/fluid inputs')
    job = operator['job_type']
    if job not in db.JOB_TYPES or not isinstance(operator['hardware'], list) or not operator['hardware']:
        raise ValueError('Unknown job or empty independent Hardware')
    hardware = operator['hardware']
    for row in hardware:
        if not isinstance(row, dict) or set(row) - set(HARDWARE_FIELDS) or not {'Description', 'MD (m)'} <= set(row):
            raise ValueError('Canonical Hardware columns and explicit Description/MD required')
        if row['Description'] not in db.HARDWARE_DESCRIPTIONS and not (job == db.CT_JOB and row['Description'] == 'CT'):
            raise ValueError('Unknown source Hardware description')
        if row['Description'] != 'CT':
            if row['Description'] in ('Tie Back Liner Lap','Previous Tie Back Liner Lap'):
                installed.point_depth(row['MD (m)'],row['Description'])
            else:
                installed.md_bounds(row['MD (m)'])
            if row.get('Size (in)') is not None:
                installed.positive_size(row['Size (in)'])
        for value in row.values():
            if isinstance(value, bool) or isinstance(value, (list, dict)) or isinstance(value, float) and not math.isfinite(value):
                raise ValueError('Finite scalar Hardware properties required; missing is not zero')
    frame = pd.DataFrame(hardware)
    if 'fluids' in operator and not isinstance(operator['fluids'], dict):
        raise ValueError('Independent fluids must be a canonical map; absent does not mean zero')
    display = []
    for original in hardware:
        row = {k: '-' if original.get(k) is None or str(original.get(k)).strip() == '' else original[k] for k in HARDWARE_FIELDS}
        try:
            scalar_md = float(row['MD (m)'])
        except (ValueError, TypeError, OverflowError):
            pass
        else:
            if math.isfinite(scalar_md):
                row['MD (m)'] = f'{scalar_md:.1f}'
        if row['Description'] == 'Open Hole Size':
            for field in ('Joint (m)', 'Weight (ppf)', 'Grade', 'Collapse (psi)', 'Burst (psi)'):
                row[field] = '-'
        display.append(row)
    result = {'hardware': hardware, 'hardware_display': display, 'well': None,
        'job_support_matrix': {j: {'canonical': True, 'hardware': 'EXCLUDED_BY_OWNER_SCOPE',
            'chart_geometry': chart.chart_job_kind(j) or 'NOT_VERIFIABLE',
            'ct_setting_depth': j == db.CT_JOB, 'golden_parity': 'NOT_RUN'} for j in db.JOB_TYPES},
        'source_hardware_choices': placement.hardware_choices(frame, placement.HOST_DESCRIPTIONS),
        'geometry': {'status': 'NOT_VERIFIABLE', 'reason': 'No independent placement configuration supplied'}}
    # Keep the legacy host map; narrative consumers need purpose-scoped tokens.
    # Count the original producer tokens per physical row before allowing selection.
    scopes={'host':placement.HOST_DESCRIPTIONS,
        'target':placement.target_descriptions(job),
        'summary_context':placement.HOST_DESCRIPTIONS | {'Open Hole Size','Tie Back Liner Shoe'}}
    token_scopes={};ambiguous={}
    for purpose,descriptions in scopes.items():
        produced=placement.hardware_choices(frame,descriptions);counts={}
        for index in range(len(frame)):
            for token in placement.hardware_choices(frame.iloc[[index]],descriptions):
                counts[token]=counts.get(token,0)+1
        ambiguous[purpose]=[token for token,count in counts.items() if count!=1]
        token_scopes[purpose]={token:row for token,row in produced.items() if counts[token]==1}
    result['source_hardware_token_scopes']=token_scopes
    result['source_hardware_ambiguous_tokens']=ambiguous
    if ('well_geometry' in operator) != ('geothermal_config' in operator):
        raise ValueError('Provide both independent well_geometry and geothermal_config; no temperature defaults invented')
    if 'well_geometry' in operator:
        geometry = dict(operator['well_geometry'])
        if not isinstance(geometry.get('survey', []), list) or any(not isinstance(r, dict) or set(r) != set(well_profile.SURVEY_COLUMNS) for r in geometry.get('survey', [])):
            raise ValueError('Survey stations require exactly source MD/Deviation/Azimuth fields')
        geometry['survey'] = pd.DataFrame(geometry.get('survey', []), columns=well_profile.SURVEY_COLUMNS)
        geothermal = operator['geothermal_config']
        if not {'source', 'surface_temp', 'value'} <= set(geothermal):
            raise ValueError('Explicit temperature source, value and surface temperature required')
        projections, _, issues = well_profile.resolve_well_profile(geometry, geothermal)
        if issues:
            raise ValueError(' | '.join(issues))
        result['well'] = {'full_precision': projections, 'display': dict(projections,
            geo_gradient=f"{projections['geo_gradient']:.2f}")}
    if result['well']:
        from io import BytesIO
        from docx import Document
        from well_report import _format_geothermal_tvd
        stream=BytesIO();render_well_fixture(result,stream);stream.seek(0)
        document=Document(stream);_format_geothermal_tvd(document)
        table=next(t for t in document.tables if t.cell(0,0).text=='Temperature')
        result['well']['display']['geo_tvd']=table.cell(2,1).text
    if job == db.CT_JOB:
        result['ct_setting_depth_m'] = placement.ct_setting_depth(frame)
    if 'placement_config' in operator:
        config = operator['placement_config']
        allowed_config = {'job_type', 'target_row', 'manual_depth_m', 'chart_excess_mode',
            'excess_csg_oh_pct', 'excess_csg_csg_pct', 'host_row', 'tie_back_liner_lap_m'}
        if not isinstance(config, dict) or set(config) - allowed_config:
            raise ValueError('Unsupported placement configuration fields')
        state = {'job_type': job, 'hardware_table': frame, 'placement_config': config}
        try:
            geometry = chart.resolve_chart_geometry(state)
            if geometry is None:
                result['geometry'] = {'status': 'NOT_VERIFIABLE', 'reason': 'Source chart path excludes Plug/Squeeze/CT; no generic substitution'}
            else:
                total = chart.interval_volume(geometry['capacity_segments'], 0, geometry['shoe_md'])
                result['geometry'] = {'status': 'INFORMATIONAL', 'model': geometry,
                    'full_annular_capacity_bbl': total, 'client_requested_volumes_bbl': {},
                    'client_volume_comparison': 'NOT_VERIFIABLE', 'placement': []}
                if operator.get('fluids'):
                    fluid_op = {k: operator[k] for k in ('job_type', 'fluids', 'mud_type') if k in operator}
                    fluid_ref = fluid_reference(fluid_op)
                    state['fluids_config'] = {'active': fluid_ref['order'], 'params': operator['fluids']}
                    if any(name in db.PLACEMENT_SLURRIES for name in fluid_ref['order']):
                        placed = chart.resolve_cement_placement(state, geometry)
                        result['geometry']['placement'] = placed
                        result['geometry']['client_requested_volumes_bbl'] = {r['fluid']: r['entered_bbl'] for r in placed}
                        result['geometry']['client_volume_comparison'] = 'INFORMATIONAL'
        except (ValueError, TypeError, KeyError, OverflowError) as error:
            result['geometry'] = {'status': 'NOT_VERIFIABLE', 'source_input_error': True, 'reason': str(error)}
    return result


def render_well_fixture(reference, destination):
    from docxtpl import DocxTemplate
    import phase_10_procedure as report
    context = {'well_data': reference['well']['display'] if reference['well'] else {},
        'hardware': reference['hardware_display'], 'fluids_train': [], 'slurries': [],
        'has_preflush': False, 'has_spacer': False, 'has_scavenger': False,
        'executive_summary': 'SYNTHETIC C06 structural control; no program certification.', 'procedure_steps': []}
    template = DocxTemplate(str(SNAPSHOT/'master_template.docx'))
    template.render(report._escape_xml_special_chars(report._word_quantity_context(context)))
    template.save(destination)


def lab_reference(operator, *, exclude_spacer=False):
    """Independent observations, genuine source fitting/admission, never predicted measurements."""
    import pandas as pd
    import materials_db as db
    import engineering_tools as eng
    import phase_5_cement as phase5
    import phase_7_lab as phase7
    import phase_10_procedure as report
    import project_state as state_source
    import standalone_spacer as spacer_source
    from c02_engine import reference as cement_reference
    from checker_parser import parse_docx, norm
    from comparison_records import tables
    allowed = {'job_type', 'active_fluids', 'measurements', 'conditions', 'cement_operator', 'spacer_operator', 'confirmed', 'mud_type', 'lots'}
    if not isinstance(operator, dict) or set(operator) - allowed or not {'job_type', 'active_fluids', 'measurements'} <= set(operator):
        raise ValueError('Expected job_type, explicit active_fluids and independent measurements only')
    job = operator['job_type']; active = operator['active_fluids']
    if job not in db.JOB_TYPES or not isinstance(active, list) or len(active) != len(set(active)) or set(active) - set(db.FLUID_TYPES):
        raise ValueError('Unknown/duplicate source job or fluid')
    if 'Diesel' in active and operator.get('mud_type') != 'OBM':
        raise ValueError('Source Diesel applicability requires independent OBM mud type')
    eligible = state_source.available_fluid_types({'job_type': job, 'mud_type': operator.get('mud_type', 'WBM')})
    if set(active) - set(eligible):
        raise ValueError('Source job/mud applicability rejects an active fluid')
    observations = operator['measurements']
    if not isinstance(observations, dict) or set(observations) - set(active):
        raise ValueError('Measurements must belong only to explicitly active fluids')
    if not isinstance(operator.get('confirmed', False), bool):
        raise ValueError('Reference confirmation must be an explicit boolean')
    conditions = operator.get('conditions', {})
    if not isinstance(conditions, dict) or set(conditions) - {'bhct', 'bhst', 'bhsp', 'mud_density'}:
        raise ValueError('Only independent source BHCT/BHST/BHSP conditions are supported')
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in conditions.values()):
        raise ValueError('Lab conditions require finite independent numbers')
    temperature_valid = eng.lab_temperature_valid(conditions.get('bhct'), conditions.get('bhst'))
    if {'bhct', 'bhst'} <= set(conditions) and not temperature_valid:
        raise ValueError('Source BHCT/BHST validation failed')
    if 'bhsp' in conditions:
        eng.require_nonnegative_number(conditions['bhsp'], 'BHSP')
    if 'mud_density' in conditions:eng.require_positive_density(conditions['mud_density'])
    lots=operator.get('lots',{})
    if type(lots) is not dict or set(lots)-set(active):raise ValueError('Lots require active role identities')
    cement = None
    if 'cement_operator' in operator:
        cop = operator['cement_operator']
        if cop.get('job_type') != job or set(cop.get('active_fluids', [])) != set(active):
            raise ValueError('Cement reference job/active identities conflict with lab reference')
        outer = sys.gettrace()
        try:
            cement = cement_reference(cop)
        finally:
            sys.settrace(outer)
    qc_fields = {'rheology', 'compressive', 'free_water', 'free_water_45', 'surface_hardened_hours', 'api_fl',
                 *(f for f, _, _ in eng.THICKENING_TEST_FIELDS)}
    result = {'conditions': conditions, 'temperature_valid': temperature_valid,
        'cement_reference': cement, 'fluids': {}, 'spacer': None,
        'confirmation_scope': 'Independent reference observations only; never Word approval or historical App review'}
    def valid_lot(value):
        return isinstance(value,str) and value.strip().casefold() not in ('','-','lab sample','none','n/a','nan')
    grids={};result['recipe_tables']={}
    mud_system=type(operator.get('spacer_operator')) is dict and 'spacer_system_config' in operator['spacer_operator']
    if mud_system and ('Spacer' in observations or 'Spacer' in lots):raise ValueError('Mud System review is dedicated; no conventional Spacer QC or lots')
    if 'spacer_operator' in operator:
        sop=operator['spacer_operator']
        if (type(sop) is not dict or 'Spacer' not in active or sop.get('job_type')!=job
                or sop.get('mud_type','WBM')!=operator.get('mud_type','WBM')
                or type(sop.get('fluids')) is not dict or set(sop['fluids'])-set(active)
                or mud_system and set(sop['fluids'])!=set(active)):
            raise ValueError('Spacer review belongs to another/inactive job, mud or fluid assembly')
        review=sop.get('mud_system_review');review_conditions=review.get('conditions') if isinstance(review,dict) else None
        if mud_system and any(k in conditions and (not isinstance(review_conditions,dict) or conditions[k]!=review_conditions.get(k)) for k in ('bhct','bhst')):
            raise ValueError('Shared independent review temperatures conflict')
    for fluid in active:
        if fluid=='Spacer' and (mud_system or exclude_spacer):continue
        role = ('ordinary_lab' if fluid in db.PLACEMENT_SLURRIES and (job != db.CT_JOB or cement and fluid=='Main') else
                'spacer_lab' if fluid == 'Spacer' else 'WORD_MAPPING_NOT_VERIFIABLE')
        item = {'role': role, 'rheology': {}, 'lab': dict(conditions, rheology={}), 'payload_admitted': False,
            'admission_reason': 'No complete independently confirmed recipe/measurement reference'}
        result['fluids'][fluid] = item
        if cement and fluid in cement['slurries'] and role=='ordinary_lab':
            base=cement['slurries'][fluid];inputs=operator['cement_operator']['slurries'][fluid]
            frame=pd.DataFrame(inputs['additives'],columns=[*phase5.REQUIRED_ADDITIVE_COLUMNS,'Density'])
            grid=phase7.build_lab_df_from_phase5(frame,base_cement=inputs['base_cement'],
                slurry_weight_pcf=inputs['density_pcf'],slurry_volume_bbl=inputs['client_volume_bbl'],
                cmt_sg=inputs['cement_sg'],recalculate_mass=True)
            before=report.separate_lab_tables(grid,frame)
            if [*before[0],*before[1]]!=base['lab']:raise ValueError('C02 Lab recipe invariance failed')
            role_lots=lots.get(fluid,{})
            if type(role_lots) is not dict:raise ValueError('Unique source Code to actual lot text required')
            for code,lot in role_lots.items():
                matches=[row for row in base['lab'] if row['Code']==code and row['Name']]
                if len(matches)!=1 or not valid_lot(lot):raise ValueError('Unknown/nonunique material or placeholder lot')
                indices=grid.index[grid['Material']==matches[0]['Name']]
                if len(indices)!=1:raise ValueError('Nonunique original Lab material')
                grid.loc[indices[0],'Lot No']=lot
            conventional,additives=report.separate_lab_tables(grid,frame)
            result['recipe_tables'][fluid]={'Conventional':conventional,'Additives':additives}
            grids[fluid]=grid
            for key,calc_key in (('base_fluid','base_fluid_gal_sk'),('mix_water','mix_water_gal_sk'),('mix_fluid','mix_fluid_gal_sk')):
                item['lab'][key]=base['calc'][calc_key]
            item['lab']['solution_density']=db.SOLUTION_DENSITY_PCF
        qc=deepcopy(observations.get(fluid,{}))
        if not isinstance(qc, dict) or set(qc) - qc_fields:
            raise ValueError('Unsupported QC input/cached result; only independent observations accepted')
        numeric_observations = {'free_water', 'free_water_45', 'surface_hardened_hours', 'api_fl', 'thickening_cell'}
        if any(type(qc[k]) not in (int, float) or not math.isfinite(qc[k]) for k in numeric_observations & set(qc)):
            raise ValueError('Independent collection/cell/filtrate observations require finite JSON numbers')
        if fluid not in (*db.PHASE7_LAB_FLUIDS, 'Spacer'):
            item['admission_reason'] = 'No source-applicable Lab role; observations retained unverified'
            continue
        if 'rheology' in qc:
            item['rheology'] = eng.validate_lab_rheology(qc, fluid)
            item['lab']['rheology'] = item['rheology']
        full_lab = fluid in db.PLACEMENT_SLURRIES
        full_fields = {'free_water', 'free_water_45', 'surface_hardened_hours'}
        if full_lab:
            if full_fields & set(qc):
                eng.validate_lab_collection_results(qc)
                item['lab'].update({key: qc[key] for key in full_fields})
            if any(f in qc for f, _, _ in eng.THICKENING_TEST_FIELDS):
                item['lab'].update(eng.validate_thickening_test(qc))
            if 'compressive' in qc:
                item['lab']['compressive'] = eng.validate_compressive_test(qc)
            if 'api_fl' in qc:
                if type(qc['api_fl']) not in (int, float) or not math.isfinite(qc['api_fl']):
                    raise ValueError('Independent filtrate must be a finite measured number')
                # Phase VII's Filtrate number_input has min_value=0.0. Reuse its
                # existing scalar validator; never copy the dependent API formula.
                eng.require_nonnegative_number(qc['api_fl'], 'Filtrate @ 30 min')
                item['lab']['api_fl_collected'] = qc['api_fl']
            required = full_fields | {'rheology', 'compressive', 'api_fl'} | {f for f, _, _ in eng.THICKENING_TEST_FIELDS if f != 'thickening_enter_time'}
            if (operator.get('confirmed') is True and temperature_valid and required <= set(qc)
                    and cement and fluid in cement['slurries']):
                reference = cement['slurries'][fluid]; inputs = operator['cement_operator']['slurries'][fluid]
                frame = pd.DataFrame(inputs['additives'], columns=[*phase5.REQUIRED_ADDITIVE_COLUMNS, 'Density'])
                grid=grids[fluid]
                params = {'auto_calc': True, 'base_cement': inputs['base_cement'], 'cmt_sg': inputs['cement_sg'], 'cmt_sg_source': 'manual',
                    **{k:reference['calc'][k] for k in ('base_fluid_gal_sk','mix_water_gal_sk','mix_fluid_gal_sk')}}
                state = {'job_type': job, 'fluids_config': {'active': [fluid]},
                    'fluid_data': {fluid: {'density': reference['density'], 'effective_density': eng.require_positive_density(reference['density'])}},
                    'cement_params': {fluid: params}, 'cement_additives_dfs': {fluid: frame},
                    'lab_grid_dfs': {fluid: grid}, 'lab_qc_params': {fluid: qc}, 'well_data': conditions}
                # Explicit independent confirmation follows construction/validation of this reference.
                # No live session or prior App approval is read, impersonated or bypassed.
                qc['reviewed'] = True
                qc['review_signature'] = eng.lab_review_signature(qc, grid)
                state['lab_source_signatures'] = {fluid: state_source.lab_source_signature(state, fluid)}
                issues = state_source.refresh_lab_payloads(state)
                if issues:
                    raise ValueError('Original Lab admission failed: ' + ' | '.join(issues))
                payload = state['lab_payload_' + fluid]
                item['lab'].update({key: value for key, value in payload.items() if key != 'grid'})
                item['lab']['fluid_loss'] = payload['api_fl']
                item['payload_admitted'] = True
                item['admission_reason'] = 'Original refresh_lab_payloads accepted explicit confirmed independent reference; no measurement prediction'
        for test, prefix in (('uca', 'uca'), ('crush', 'crush')):
            selected = item['lab'].get('compressive', {}).get(test, {}).get('selected', False)
            item['lab'][prefix + '_temp'] = conditions.get('bhst', '-') if selected else '-'
            item['lab'][prefix + '_pressure'] = conditions.get('bhsp', '-') if selected else '-'
        # Run the original Word presentation over a template-only copy.
        item['display'] = report._word_quantity_context({'slurries': [{'name': fluid, 'lab': item['lab']}]})['slurries'][0]['lab']
    if set(lots)-set(result['recipe_tables'])-({'Spacer'} if 'spacer_operator' in operator else set()):raise ValueError('No source-applicable recipe for supplied lots')
    if 'spacer_operator' in operator and not exclude_spacer:
        sop=operator['spacer_operator'];sref=fluid_reference(sop)
        if cement:
            for fluid in set(sref['fluids']) & set(cement['slurries']):
                if (sref['fluids'][fluid]['volume'] != operator['cement_operator']['slurries'][fluid]['client_volume_bbl']
                        or sref['fluids'][fluid]['effective_density'] != float(cement['slurries'][fluid]['density'])):
                    raise ValueError('Conflicting independent cement/Spacer reference inputs')
        if mud_system:
            result['mud_system_review']={'status':'ORIGINAL_SOURCE_REVIEW_ADMITTED','digest':sref['mud_system_spacer']['review_digest']}
        elif sref['spacer'] is None:
            raise ValueError('Explicit configured Standalone Spacer required')
    if exclude_spacer:result['spacer_scope']='WITHHELD_BEFORE_CHEMISTRY'
    if 'spacer_operator' in operator and not mud_system and not exclude_spacer:
        recipe = sref['spacer']['recipe']; sample = spacer_source.lab_sample(recipe)
        state = {'job_type': job, 'fluids_config': {'active': list(sop['fluids']), 'params': sop['fluids']},
            'standalone_spacer_config': sop['standalone_spacer']}
        grid = state_source.spacer_lab_grid(state)
        role_lots=lots.get('Spacer',{})
        if type(role_lots) is not dict:raise ValueError('Unique Spacer source Code to lot required')
        for code,lot in role_lots.items():
            indices=grid.index[grid['Material']==code]
            if len(indices)!=1 or not valid_lot(lot):raise ValueError('Unknown/nonunique Spacer material or placeholder lot')
            grid.loc[indices[0],'Lot No']=lot
        state['lab_grid_dfs']={'Spacer':grid}

        if operator.get('confirmed') is True and temperature_valid and 'rheology' in observations.get('Spacer', {}):
            qc = deepcopy(observations['Spacer'])
            state.update(well_data=conditions,lab_qc_params={'Spacer':qc})
            grid = state_source.refresh_spacer_lab(state)
            qc['reviewed'] = True
            qc['review_signature'] = eng.lab_review_signature(qc, grid)
            admitted = state_source.spacer_lab_payload(state)
            result['fluids']['Spacer']['lab'].update({k:v for k,v in admitted.items() if k!='grid'})
            result['fluids']['Spacer']['payload_admitted'] = True
            result['fluids']['Spacer']['admission_reason'] = 'Original spacer_lab_payload accepted the explicitly confirmed independent cup and measured rheology'
        kinds = {m['name']: m['material_type'] for m in recipe['materials']}
        lab_rows = [dict(r, **{'Material Type': 'Water' if r['Material'] == 'Fresh Water' else kinds[r['Material']],
            'Code': r['Material'], 'Lot Number': r['Lot No'], 'Design Unit': r['Unit']}) for r in grid.to_dict('records')]
        s = dict(sref['spacer'], lab=result['fluids']['Spacer'].get('lab', {'rheology': {}}),
            lab_rows=lab_rows, lab_mass_g=sample['mass_g'], sample=sample)
        s['lab'].setdefault('rheology', {})
        projected = report._word_quantity_context({'has_spacer': True, 'standalone_spacer': s})['standalone_spacer']
        result['fluids']['Spacer']['display'] = projected['lab']
        result['spacer'] = dict(s, display=projected)
    # Read the actual locked template's expressions, unit literals and physical grids.
    parsed_template = parse_docx(SNAPSHOT/'master_template.docx')
    if parsed_template['status'] == 'REJECTED':
        raise ValueError('Locked Lab template unsupported')
    anchors = {'Test Basic Data', 'Rheology Test', 'Free Water Test | Fluid Loss Test',
               'Thickening Time Test', 'Compressive Strength Test', 'Spacer Rheology'}
    contracts = {}
    mass_headers = {}
    canonical_anchors = {norm(a): a for a in anchors}
    for table in tables(parsed_template):
        anchor = table[0]['table_anchor']
        if anchor in ('Conventional', 'Additives', 'Spacer Lab Results'):
            from comparison_records import rows, regular_columns
            headers = [r for r in rows(table) if regular_columns(r) and norm(r[0]['raw_text']) == 'material type']
            # Conventional and Additives are subgroups of one physical source table.
            if headers and len({tuple(norm(c['raw_text']) for c in r) for r in headers}) == 1:
                mass_headers[anchor] = [r['raw_text'] for r in headers[0]]
        if norm(anchor) in canonical_anchors:
            anchor = canonical_anchors[norm(anchor)]
            if anchor in contracts:
                raise ValueError('Ambiguous locked Lab template anchor')
            contracts[anchor] = [{'row': r['locator']['row'], 'column': r['locator']['column'],
                'span': r['locator']['column_span'], 'text': r['raw_text']} for r in table]
    if set(contracts) != anchors:
        raise ValueError('Missing locked Lab template contract')
    result['template_contracts'] = contracts
    result['mass_headers'] = mass_headers
    result['template_sha256'] = hashlib.sha256((SNAPSHOT/'master_template.docx').read_bytes()).hexdigest()
    return result


def render_lab_fixture(reference, destination):
    from docxtpl import DocxTemplate
    import phase_10_procedure as report
    cement = reference['cement_reference']; slurries = []
    for fluid in report.REPORT_SLURRY_ORDER:
        if fluid not in reference['fluids']:continue
        item = reference['fluids'][fluid]
        if item['role'] != 'ordinary_lab':
            continue
        base = cement['slurries'].get(fluid) if cement else None
        row = {'name': fluid, 'lab': item['lab'], 'lab_conventional': [], 'lab_additives': [], 'blends': [], 'additives': []}
        if base:
            calc = base['calc']
            row.update(density_pcf=base['density'], volume_bbl=cement['operator_inputs']['slurries'][fluid]['client_volume_bbl'],
                yield_cuft_sk=calc['yield_ft3_per_sk'], solution=calc['field_solution_bbl'],
                blends=base['blend'], additives=base['additives'])
            row['lab_conventional']=[dict(r,Name=r['Material Type']) for r in reference['recipe_tables'][fluid]['Conventional']]
            row['lab_additives']=[dict(r,Name=r['Material Type']) for r in reference['recipe_tables'][fluid]['Additives']]
        slurries.append(row)
    context = {'slurries': slurries, 'well_data': reference['conditions'], 'hardware': [], 'fluids_train': [],
        'has_preflush': False, 'has_spacer': reference['spacer'] is not None, 'has_scavenger': False,
        'executive_summary': 'SYNTHETIC C07 source-rendered control. Observations independently specified; NOT measured production evidence.',
        'procedure_steps': []}
    if reference['spacer']:
        s = reference['spacer']
        context['standalone_spacer'] = dict(s, volume=s['volume_display'], density=s['density_display'], note_mix=s['note_mix'])
    template = DocxTemplate(str(SNAPSHOT/'master_template.docx'))
    template.render(report._escape_xml_special_chars(report._word_quantity_context(context)))
    template.save(str(destination))


def run(payload):
    from tools.provision import verify_candidate
    verify_candidate(ROOT)
    verify_source()
    sys.path.insert(0, str(SNAPSHOT))
    calls = set(); origins_cache={}
    before_input = json.dumps(payload['operator'], sort_keys=True, allow_nan=False)
    previous_trace = sys.gettrace()
    guard = getattr(previous_trace, '_projection_guard', None) or ProjectionIsolation()

    def trace(frame, event, arg):
        name = frame.f_code.co_filename
        if name not in origins_cache:origins_cache[name]=source_origin(name)
        inside=origins_cache[name] is not None
        if inside or (event == 'call' and frame.f_code.co_name == '_word_fluid_rows'):
            guard.check(frame,event)
        if event == 'call' and inside:
            calls.add(Path(name).name + ':' + frame.f_code.co_name)
        return trace if inside else None

    trace._projection_guard = guard
    trace_frame = sys._getframe()
    previous_opcodes = trace_frame.f_trace_opcodes
    trace_frame.f_trace_opcodes = True
    sys.settrace(trace)
    try:
        if payload['action'] not in ('fluids', 'render_fluids', 'well', 'render_well', 'lab', 'render_lab', 'cement', 'render_cement'):
            raise ValueError('Unsupported source action')
        function = cement_reference if payload['action'] in ('cement', 'render_cement') else lab_reference if payload['action'] in ('lab', 'render_lab') else well_reference if payload['action'] in ('well', 'render_well') else fluid_reference
        reference = function(payload['operator'],exclude_spacer=payload.get('exclude_spacer',False)) if function in (fluid_reference,lab_reference) else function(payload['operator'])
        if reference.get('cement_reference'):
            calls.update(reference['cement_reference']['source_calls'])
        if payload['action'].startswith('render_'):
            destination = Path(payload['docx']).absolute()
            if destination.suffix != '.docx' or not destination.is_relative_to(ROOT / 'tmp') or destination.resolve() != destination or destination.exists():
                raise ValueError('New synthetic DOCX must remain under runtime/tmp without symlinks')
            renderer = render_cement_fixture if payload['action'] == 'render_cement' else render_lab_fixture if payload['action'] == 'render_lab' else render_well_fixture if payload['action'] == 'render_well' else render_fluid_fixture
            renderer(reference, destination)
        origins = {}
        for path in SNAPSHOT.glob('*.py'):
            module = sys.modules.get(path.stem)
            if module is not None:
                if Path(module.__file__).resolve() != path.resolve():
                    raise ValueError('Non-snapshot sibling import: ' + path.stem)
                origins[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        if json.dumps(payload['operator'], sort_keys=True, allow_nan=False) != before_input:
            raise ValueError('Independent operator reference mutated by source')
        if payload['action'] in ('lab', 'render_lab'):
            def omit_excluded(value):
                if isinstance(value, dict):
                    return {k: omit_excluded(v) for k,v in value.items() if k.casefold() != 'iod'}
                if isinstance(value, list):return [omit_excluded(v) for v in value]
                return value
            reference = omit_excluded(reference)
        return {'source_sha': SOURCE_SHA, 'reference': reference, 'source_calls': sorted(calls),
            'source_module_sha256': origins,
            'operator_input_sha256': hashlib.sha256(before_input.encode()).hexdigest()}
    finally:
        active = sys.gettrace() is trace
        trace_frame.f_trace_opcodes = previous_opcodes
        sys.settrace(previous_trace)
        guard.finish(active)


def install_audit():
    def writable(name):
        if isinstance(name, (str, bytes, os.PathLike)):
            path = Path(os.fsdecode(name)).resolve()
            if not any(path.is_relative_to(ROOT / folder) for folder in ('tmp', 'cache')):
                raise RuntimeError('Source write boundary')

    def audit(event, args):
        if event in ('socket.connect', 'socket.getaddrinfo'):
            raise RuntimeError('Network prohibited during source calculation')
        if event == 'open':
            name, mode, flags = args
            write = isinstance(mode, str) and any(x in mode for x in 'wax+') or isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)
            if write and isinstance(name, (str, bytes, os.PathLike)):
                writable(name)
        if event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.truncate'):
            writable(args[0])
        if event in ('os.rename', 'os.link', 'os.symlink'):
            writable(args[0]); writable(args[1])
    sys.addaudithook(audit)


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    install_audit()
    try:
        output = run(read_json(sys.stdin.read()))
    except (ValueError, TypeError, KeyError, RuntimeError, OSError, OverflowError) as error:
        output = {'error': str(error), 'source_sha': SOURCE_SHA}
    print(json.dumps(output, allow_nan=False))
