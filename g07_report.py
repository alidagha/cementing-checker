"""Private session intake and presentation of accepted Checker evidence; no formulas."""
from collections import OrderedDict
from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from io import BytesIO
import subprocess
import sys
import tempfile
from threading import RLock
import uuid
from zipfile import BadZipFile

from c10_corrections import ROOT, Refusal, digest, identities, literal, private_path
from c10_delivery import locked, revoke
from docx import Document
from checker_parser import safe_input, parse_docx

sys.path.insert(0, str(ROOT/'c04'))
import c04_runtime

LIMIT = 32 * 1024 * 1024
BLOCKED = {
    'C09': 'NOT_RUN / NOT_VERIFIABLE: optional independent Procedure/NOTES context is not selected or complete.',
    'G06-A/B': 'NOT_RUN in this baseline check. G06-A and G06-B proposals use separate explicit previews. Inferred DV is not a measured heel.',
    'C10': 'NOT_RUN in this baseline check. Optional selective-copy transactions have separate receipts; no dependent program correction is credited.',
    'Advanced domains': 'NOT_VERIFIABLE: unadmitted Summary/Procedure contexts, complete measured Lab/rheology, special-fluid NOTES and CT stage cascades require further independent context.'}


def exclusive_create(path):
    """Ordinary exclusive creation; existing files are never overwritten."""
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)


def cement_admission(inputs, source_catalog):
    """Submission/schema admission only; accepted C02 still owns numeric validation."""
    job=inputs.get('job_type');mud=inputs.get('mud_type');active=inputs.get('active_fluids')
    if job not in source_catalog['jobs'] or mud not in ('WBM','OBM') or not isinstance(active,list) or not active:
        return {'status':'INPUT_INCOMPLETE','reason':'Explicit source job, mud and active selection required','roles':[]}
    if len(active)!=len(set(active)) or set(active)-set(source_catalog['eligible'][job][mud]):
        return {'status':'INPUT_REJECTED','reason':'Source eligibility rejects the active selection','roles':[]}
    roles=[f for f in active if f in source_catalog['cement_roles']]
    if not roles:
        return {'status':'NOT_APPLICABLE','reason':'No independently active cement formulation','roles':[]}
    cop=inputs.get('cement')
    if cop is None:
        return {'status':'INPUT_INCOMPLETE','reason':'Active cement formulation has not been completely submitted','roles':roles}
    if (type(cop) is not dict or set(cop)!={'job_type','active_fluids','slurries'} or cop['job_type']!=job
            or cop['active_fluids']!=active or type(cop['slurries']) is not dict or set(cop['slurries'])!=set(roles)):
        return {'status':'INPUT_REJECTED','reason':'C02 schema or selected job/fluid identity mismatch','roles':roles}
    for name in roles:
        item=cop['slurries'][name]
        if type(item) is not dict or set(item)!={'client_volume_bbl','density_pcf','base_cement','cement_sg','additives'}:
            return {'status':'INPUT_INCOMPLETE','reason':'Complete C02 formulation fields required for '+name,'roles':roles}
        if any(item[k] is None for k in item) or not item['base_cement'] or not isinstance(item['additives'],list):
            return {'status':'INPUT_INCOMPLETE','reason':'Missing independent C02 value for '+name,'roles':roles}
        if any(type(item[k]) not in (int,float) or not math.isfinite(item[k]) for k in ('client_volume_bbl','density_pcf','cement_sg')):
            return {'status':'INPUT_REJECTED','reason':'Finite typed independent C02 numbers required for '+name,'roles':roles}
    return {'status':'STRUCTURALLY_COMPLETE','reason':'Accepted source validation will run on explicit submission','roles':roles}


def report_identity(report):
    value=json.loads(json.dumps(report,allow_nan=False))
    value.pop('report_id',None);value['receipt'].pop('report_id',None)
    return digest(value)


def submission_revision(raw,name,inputs,draft):
    return digest({'document_sha256':sha256(raw).hexdigest(),'name':name,'inputs':inputs,'draft':draft})


def ascii_text(value):
    if value is None: return ''
    if isinstance(value, str): return value.encode('ascii', 'backslashreplace').decode()
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False)


def clean_rows(rows):
    """UI empty cells remain absent, including pandas' empty numeric representation."""
    result = []
    for row in rows:
        item = {k: v for k, v in row.items() if v is not None and not
            (isinstance(v, float) and math.isnan(v)) and not (isinstance(v, str) and not v.strip())}
        if item: result.append(item)
    return result


def standalone_spacer_input(inputs, context, source_catalog):
    """Schema/choice admission only; the original C05 source owns the solve."""
    def outcome(status, reason):
        return None, {'status': status, 'reason': reason}
    if type(context) is not dict or type(context.get('selected')) is not bool:
        return outcome('INPUT_REJECTED', 'Explicit configured-Spacer selection required')
    if not context['selected']:
        return outcome('NOT_RUN', 'Configured Standalone Spacer not selected')
    if context.get('system')=='Mud System':
        if set(context)!={'selected','system','dead_vol','thinner_dose'} or 'Spacer' not in inputs.get('active_fluids',[]):
            return outcome('INPUT_REJECTED','Exact active independent Mud System fields required')
        if any(context[k] is None for k in ('dead_vol','thinner_dose')):
            return outcome('INPUT_INCOMPLETE','Independent Mud System DV and thinner dose required; null is not zero')
        if any(type(context[k]) not in (int,float) or not math.isfinite(context[k]) for k in ('dead_vol','thinner_dose')):
            return outcome('INPUT_REJECTED','Finite typed Mud System numbers required')
        return {k:v for k,v in context.items() if k!='selected'}, {'status':'STRUCTURALLY_COMPLETE','reason':'Original system validation and current measured review run on explicit check'}
    dose_fields=set(source_catalog['standalone_spacer']['dose_defaults'])
    fields = {'mode', 'dead_vol', 'tank_name', 'limestone_available_lb', 'barite_available_lb'} | dose_fields
    if set(context) - fields - {'selected'}:
        return outcome('INPUT_REJECTED', 'Only original Standalone Spacer fields are permitted')
    job = inputs.get('job_type'); mud = inputs.get('mud_type'); active = inputs.get('active_fluids')
    if (job not in source_catalog['jobs'] or mud not in ('WBM', 'OBM') or type(active) is not list
            or 'Spacer' not in active or len(active) != len(set(active))
            or set(active) - set(source_catalog['eligible'][job][mud])):
        return outcome('INPUT_REJECTED', 'Configured Spacer requires a source-eligible active Spacer')
    if any(context.get(k) is None for k in ('mode', 'dead_vol', 'tank_name')):
        return outcome('INPUT_INCOMPLETE', 'Independent mode, Dead Volume and source tank required')
    if (context['mode'] not in source_catalog['standalone_spacer']['modes']
            or context['tank_name'] not in source_catalog['standalone_spacer']['tanks'][job]):
        return outcome('INPUT_REJECTED', 'Source mode or job-specific tank choice rejected')
    numbers = ['dead_vol', *(k for k in dose_fields if k in context)]
    if context['mode'] == 'Limestone + Barite':
        numbers += ['limestone_available_lb', 'barite_available_lb']
    if any(context.get(k) is None for k in numbers):
        return outcome('INPUT_INCOMPLETE', 'Both independent Mix inventories are required')
    supplied_numbers = [k for k in fields-{'mode','tank_name'} if context.get(k) is not None]
    if any(type(context[k]) not in (int, float) or not math.isfinite(context[k]) for k in supplied_numbers):
        return outcome('INPUT_REJECTED', 'Finite typed independent Spacer numbers required')
    config = {k: v for k, v in context.items() if k != 'selected'}
    return config, {'status': 'STRUCTURALLY_COMPLETE',
                    'reason': 'Original C05 validation runs on explicit Run Check; no formulation credited yet'}


def well_input(inputs, hardware, context, source_catalog, choices=None):
    """Bind optional source schemas; source C06 still owns validation/calculation."""
    status = {}
    if (not inputs.get('job_type') or not hardware or any('Description' not in r or 'MD (m)' not in r for r in hardware)):
        return None, {'hardware':'INPUT_INCOMPLETE'}
    job=inputs['job_type']; hop={'job_type':job,'hardware':hardware}; options=source_catalog['well']
    if context.get('geothermal_selected'):
        geo=context.get('well_geometry',{}); temp=context.get('geothermal_config',{})
        if (set(geo)-{'version','type','td_m'} or set(temp)-{'version','source','surface_temp','value'}
                or geo.get('type') not in (None,*options['types'])):
            status['geothermal']='NOT_VERIFIABLE: only explicit Vertical inputs; Survey excluded'
        elif any(v is None for v in (geo.get('type'),geo.get('td_m'),temp.get('source'),temp.get('surface_temp'),temp.get('value'))):
            status['geothermal']='INPUT_INCOMPLETE'
        elif (geo.get('version')!=options['geometry_version'] or temp.get('version')!=options['geothermal_version']
                or temp['source'] not in options['temperature_sources']
                or any(type(v) not in (int,float) or not math.isfinite(v) for v in (geo['td_m'],temp['surface_temp'],temp['value']))):
            status['geothermal']='INPUT_REJECTED'
        else:
            hop.update(well_geometry=geo,geothermal_config=temp);status['geothermal']='SOURCE_VALIDATION_REQUIRED'
    if context.get('placement_selected'):
        config=context.get('placement_config',{}); target=config.get('target_row'); kind=options['chart_jobs'].get(job)
        scopes=choices['source']['reference']['source_hardware_token_scopes'] if choices else {'target':{},'host':{}}
        candidates=scopes['target']
        if kind is None:status['placement']='NOT_VERIFIABLE: source chart excludes this job'
        elif context.get('well_geometry',{}).get('type')!='Vertical' or 'survey' in context.get('well_geometry',{}):
            status['placement']='NOT_VERIFIABLE: explicit independent Vertical designation required; Survey excluded'
        elif config.get('job_type')!=job or set(config)-set(options['placement_fields']):status['placement']='INPUT_REJECTED'
        elif target is None or config.get('chart_excess_mode') is None or target==source_catalog['procedure']['manual_target'] and config.get('manual_depth_m') is None or kind=='tieback' and config.get('host_row') is None:
            status['placement']='INPUT_INCOMPLETE'
        elif (config['chart_excess_mode'] not in source_catalog['procedure']['excess_modes']
                or target!=source_catalog['procedure']['manual_target'] and (target not in candidates or candidates[target]['description'] not in options['target_descriptions'][job])
                or config.get('host_row') is not None and config['host_row'] not in scopes['host']):
            status['placement']='INPUT_REJECTED: current source-issued target/host required'
        else:hop['placement_config']=config;status['placement']='SOURCE_VALIDATION_REQUIRED / INFORMATIONAL ONLY'
    if context.get('fluids_selected'):
        fop=inputs.get('fluids')
        if fop is None:status['fluids']='INPUT_INCOMPLETE'
        else:hop.update(fluids=fop['fluids'],mud_type=inputs['mud_type']);status['fluids']='CURRENT_C05_ADMISSION_REQUIRED'
    return hop,status


def narrative_tokens(program, choices, manual):
    """A current owning-session receipt proves each token only for its purpose."""
    pc=program['placement_config'];metadata=program['executive_summary_config']
    selected={'target':[] if pc.get('target_row')==manual else [pc.get('target_row')],
        'host':[pc['host_row']] if 'host_row' in pc else [],
        'summary_context':list(metadata.get('placement_context_rows',[]))}
    if metadata.get('squeeze_context_row'):selected['summary_context'].append(metadata['squeeze_context_row'])
    for record in metadata['per_slurry'].values():
        selected['host'] += [record[k] for k in ('wet_inside_host_row','liner_lap_host_row') if k in record]
    if not any(selected.values()):return True
    if not choices:return False
    scopes=choices['source']['reference']['source_hardware_token_scopes']
    return all(token in scopes[purpose] for purpose,tokens in selected.items() for token in tokens)


def procedure_input(inputs, context, source_catalog, *, summary_only=False, choices=None):
    """One independent program; source role partitions own placement and prep."""
    selection='automatic_summary' if summary_only else 'selected'
    unavailable='NOT_RUN / NOT_VERIFIABLE: current independent narrative context is incomplete or inapplicable.'
    if type(context) is not dict or type(context.get(selection,False)) is not bool or not context.get(selection):
        return None, BLOCKED['C09']
    options=source_catalog['procedure'];job=inputs.get('job_type');active=inputs.get('active_fluids',[])
    ct=job=='CMT PLUG WITH CT';requested_summary=summary_only
    if ct:summary_only=False  # The original CT Summary also requires full readiness.
    if job not in options['jobs'] or not active or set(active)-set(source_catalog['eligible'].get(job,{}).get(inputs.get('mud_type'),[])):
        return None,unavailable
    if context.get('well_type')!='Vertical':return None,unavailable
    cop,fop,hop=(inputs.get(k) for k in ('cement','fluids','hardware'))
    if not cop or not fop or not hop:return None,unavailable
    none=context.get('no_additional_context')
    if type(none) is not bool or not none and context.get('additional_context_selected') is not True:return None,unavailable
    if any(context.get(k) is None for k in ('geo_md','target_mode','excess_mode')) or not summary_only and context.get('td_m') is None:
        return None,unavailable
    if context['target_mode']==options['manual_target'] and context.get('target_depth_m') is None:return None,unavailable
    placements=[n for n in active if n in options['roles']]
    if not placements or set(context.get('roles',{}))!=set(placements) or context['excess_mode'] not in options['excess_modes']:
        return None,unavailable
    excess=context.get('excess',{})
    if type(excess) is not dict or set(excess)-{k for k,_ in options['excess_fields']} or context['excess_mode']=='ignore' and excess:
        return None,unavailable
    if context['excess_mode']=='apply' and any(excess.get(k) is None for k,_ in options['excess_fields']):return None,unavailable
    pc={'job_type':job,'target_row':context['target_mode'],'chart_excess_mode':context['excess_mode'],**excess}
    if context['target_mode']==options['manual_target']:pc['manual_depth_m']=context['target_depth_m']
    if 'TIE BACK' in job:
        if context.get('host_row') is None or context.get('tie_back_origin') not in options['tie_back_origins']:return None,unavailable
        pc['host_row']=context['host_row']
        if context.get('tie_back_liner_lap_m') is not None:pc['tie_back_liner_lap_m']=context['tie_back_liner_lap_m']
    metadata={'version':options['summary_version'],'job_type':job,
        'placement_context_rows':[] if none else context.get('placement_context_rows',[]),'per_slurry':{}}
    if 'TIE BACK' in job:metadata['tie_back_origin']=context['tie_back_origin']
    if 'SQUEEZE' in job:
        if context.get('squeeze_scope') not in options['squeeze_scopes']:return None,unavailable
        metadata['squeeze_scope']=context['squeeze_scope']
        if context.get('squeeze_context_row') is not None:metadata['squeeze_context_row']=context['squeeze_context_row']
        if context['squeeze_scope'] and 'squeeze_context_row' not in metadata and pc['target_row']==options['manual_target']:return None,unavailable
    lab=None if summary_only else inputs.get('lab')
    if lab is not None and type(lab) is not dict:return None,unavailable
    observed=(lab or {}).get('measurements',{})
    if type(observed) is not dict or any(type(qc) is not dict for qc in observed.values()):return None,unavailable
    tops={};preparation={}
    for role,item in context['roles'].items():
        if (item.get('top_mode') not in options['top_modes'] or item.get('volume_basis') not in options['volume_bases']
                or item.get('top_mode')!='Surface' and item.get('top_depth') is None):return None,unavailable
        tops[role]={'top_job_type':job,'top_mode':item['top_mode'],
            'top_depth':0 if item['top_mode']=='Surface' and item.get('top_depth') is None else item['top_depth']}
        if item.get('report_bottom_depth') is not None:tops[role]['report_bottom_depth']=item['report_bottom_depth']
        allowed={'volume_basis',*(f for f,_ in options['excess_fields'])}
        if job in options['overlap_jobs']:allowed.add('overlap_m')
        if 'LNR' in job:allowed|={'wet_stands','wet_inside_host_row'}
        if 'LNR' in job and 'TIE BACK' not in job:allowed|={'liner_lap_m','liner_lap_host_row'}
        qualifiers=item.get('qualifiers',{})
        if type(qualifiers) is not dict or set(qualifiers)-allowed or any(v is None for v in qualifiers.values()):return None,unavailable
        metadata['per_slurry'][role]={'volume_basis':item['volume_basis'],**qualifiers}
        if not summary_only:
            lab_hours=observed.get(role,{}).get('surface_hardened_hours')
            if lab_hours is not None:
                if item.get('surface_hardened_hours') is not None and digest(item['surface_hardened_hours'])!=digest(lab_hours):return None,unavailable
                item={**item,'surface_hardened_hours':lab_hours}
            shared=inputs.get('preparation',{}).get(role) if 'preparation' in inputs else None
            if shared is not None:
                if any(k in item and item[k]!=shared.get(k) for k in ('tank_name','dead_volume_bbl')):return None,unavailable
                item={**item,**shared}
            if item.get('tank_name') not in options['tanks'][job] or any(item.get(k) is None for k in ('dead_volume_bbl','surface_hardened_hours')):return None,unavailable
            preparation[role]={k:item[k] for k in ('tank_name','dead_volume_bbl','surface_hardened_hours')}
    if not summary_only and 'Scavenger' in active:
        scav=inputs.get('preparation',{}).get('Scavenger',{}) if 'preparation' in inputs else context.get('scavenger_preparation',{})
        if set(scav)!={'tank_name','dead_volume_bbl'} or scav.get('tank_name') not in options['tanks'][job] or scav.get('dead_volume_bbl') is None:return None,unavailable
        preparation['Scavenger']=scav
    program={'job_type':job,'geo_md':context['geo_md'],'hardware':hop['hardware'],'fluids':fop['fluids'],
        'cement_operator':cop,'placement_config':pc,'tops':tops,'executive_summary_config':metadata}
    for key in ('mud_type','preflush_config','standalone_spacer','spacer_system_config','mud_density','mud_system_review'):
        if key in fop:program[key]=fop[key]
    # Old ordinary callers retain their exact eight-key program schema.
    if not ct and 'Diesel' not in active and set(active)<=set(options['roles']):program.pop('mud_type',None)
    if not summary_only and ('Pre Flush' in active and 'preflush_config' not in program or 'Spacer' in active and not set(program)&{'standalone_spacer','spacer_system_config'}):return None,unavailable
    if not narrative_tokens(program,choices,options['manual_target']):return None,unavailable
    operator=program if summary_only else {'program':program,'preparation':preparation,
        'well_geometry':{'version':options['well_version'],'type':context['well_type'],'td_m':context.get('td_m')}}
    if ct:
        stage=(choices or {}).get('ct_stage_choice',{});volume=cop['slurries'].get('Main',{}).get('client_volume_bbl')
        if (not lab or lab.get('confirmed') is not True or 'geothermal_config' not in hop
                or stage.get('job_type')!=job or stage.get('volume_input_sha256')!=digest(volume)
                or stage.get('implicit') and context.get('ct_stage_count') is not None
                or not stage.get('implicit') and (type(context.get('ct_stage_count')) is not int or context['ct_stage_count'] not in stage.get('counts',[]))):return None,unavailable
        operator['ct_context']={'lab':lab,'geothermal_config':hop['geothermal_config']}
        if not stage['implicit']:operator['ct_context']['ct_stage_config']={'job_type':job,'main_volume':stage['main_volume'],'count':context['ct_stage_count']}
    if not procedure_identity(inputs,operator,source_catalog,summary_only=requested_summary):return None,unavailable
    return operator,'READY: selected narrative source validation will run only on Run Check.'


def procedure_identity(inputs, operator, source_catalog, *, summary_only=False):
    """Canonical JSON digests retain bool/int and int/float identity distinctions."""
    try:
        job=inputs['job_type'];active=inputs['active_fluids'];ct=job=='CMT PLUG WITH CT'
        if ct:summary_only=False
        p=operator if summary_only else operator['program']
        lab=None if summary_only else inputs.get('lab')
        if lab is not None and type(lab) is not dict:return False
        observed=(lab or {}).get('measurements',{})
        if type(observed) is not dict or any(type(qc) is not dict for qc in observed.values()):return False
        cement=set(active)&set(source_catalog['cement_roles']);placement=set(active)&set(source_catalog['procedure']['roles'])
        same=lambda a,b:digest(a)==digest(b)
        ct_valid=(not ct or set(operator)=={'program','preparation','well_geometry','ct_context'}
            and type(operator['ct_context']) is dict
            and {'lab','geothermal_config'}<=set(operator['ct_context'])
            and not set(operator['ct_context'])-{'lab','geothermal_config','ct_stage_config'}
            and same(operator['ct_context']['lab'],inputs.get('lab')) and inputs['lab'].get('confirmed') is True
            and same(operator['ct_context']['geothermal_config'],inputs['hardware'].get('geothermal_config'))
            and same(operator['well_geometry'],inputs['hardware'].get('well_geometry'))
            and operator['well_geometry']['td_m']==p['geo_md'])
        return (ct_valid and (summary_only or set(operator)=={'program','preparation','well_geometry'} or ct)
            and job in source_catalog['procedure']['jobs'] and len(active)==len(set(active))
            and active==[n for n in source_catalog['order'] if n in active]
            and not set(active)-set(source_catalog['eligible'][job][inputs['mud_type']])
            and p['job_type']==job==inputs['cement']['job_type']==inputs['fluids']['job_type']==inputs['hardware']['job_type']
            and inputs['fluids'].get('mud_type','WBM')==inputs['mud_type']
            and p.get('mud_type',inputs['mud_type'])==inputs['mud_type']
            and same(p['cement_operator'],inputs['cement']) and inputs['cement']['active_fluids']==active
            and set(inputs['cement']['slurries'])==cement and set(p['fluids'])==set(active)
            and same(p['fluids'],inputs['fluids']['fluids']) and same(p['hardware'],inputs['hardware']['hardware'])
            and all(same(p.get(k),inputs['fluids'].get(k)) for k in ('preflush_config','standalone_spacer','spacer_system_config','mud_density','mud_system_review'))
            and p['placement_config']['job_type']==job and p['executive_summary_config']['job_type']==job
            and set(p['tops'])==set(p['executive_summary_config']['per_slurry'])==placement
            and all(p['tops'][n]['top_job_type']==job for n in placement)
            and (summary_only or set(operator['preparation'])==cement and operator['well_geometry']['type']=='Vertical'
                and ('preparation' not in inputs or set(inputs['preparation'])==cement and all(
                    same({k:operator['preparation'][n][k] for k in ('tank_name','dead_volume_bbl')},inputs['preparation'][n]) for n in cement)))
            and (summary_only or all(same(operator['preparation'][n]['surface_hardened_hours'],hours)
                for n,qc in observed.items() if n in placement
                and (hours:=qc.get('surface_hardened_hours')) is not None))
            and all(same(p['fluids'][n]['volume'],inputs['cement']['slurries'][n]['client_volume_bbl'])
                and same(p['fluids'][n]['density'],inputs['cement']['slurries'][n]['density_pcf']) for n in cement))
    except (KeyError,TypeError,ValueError):return False


def catalog(ct_main_volume=None):
    identities()
    process = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--catalog'],
        input=json.dumps(ct_main_volume,allow_nan=False),capture_output=True, text=True, cwd=ROOT, timeout=60,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMPDIR=str(ROOT/'tmp'),
            XDG_CACHE_HOME=str(ROOT/'cache'), XDG_CONFIG_HOME=str(ROOT/'cache/config'), MPLCONFIGDIR=str(ROOT/'cache/mpl')))
    if process.returncode: raise Refusal('Pinned source catalog unavailable')
    return json.loads(process.stdout)


class PrivateSession:
    def __init__(self):
        self._delivery_lock = RLock()
        self.audit_output=None
        self._audit_seal=None
        identities()
        self.folder = Path(tempfile.mkdtemp(prefix='g07-', dir=ROOT/'c04/tmp'))
        self.session_id=uuid.uuid4().hex
        self.source_catalog=catalog()
        self.revision = None
        self.result = None
        self.document = None
        self.volume_preview = None
        self.volume_request_sha = None
        self.dv_preview = None
        self.dv_request_sha = None
        self.well_choices = None
        self._clear_copy()

    @locked
    def _clear_copy(self):
        audit=getattr(self,'audit_output',None)
        if audit is not None and (audit['receipt']['context']['copy_id'] is not None or audit['receipt']['context']['proposal_id'] is not None):self._clear_audit()
        revoke(self)
        self.copy_proposal = None
        self.copy_output = None
        self.copy_choice_sha = None

    def folder_check(self):
        if (self.folder.resolve(strict=True) != self.folder or self.folder.parent != ROOT/'c04/tmp'
                or self.folder.is_symlink() or not self.folder.is_dir()):
            raise Refusal('Private session directory unavailable')
        identities()

    @locked
    def inspect_hardware_choices(self, job, hardware, ct_main_volume=None):
        self.folder_check();self.well_choices=None
        from engineering_source import request
        operator=json.loads(json.dumps({'job_type':job,'hardware':hardware},allow_nan=False))
        pins=identities();source=request('well',operator)
        if (source['source_sha']!=pins['source_sha'] or source['operator_input_sha256']!=digest(operator)
                or digest(source['reference']['hardware'])!=digest(operator['hardware']) or identities()!=pins):
            raise Refusal('Hardware choice source identity rejected')
        value={'session_id':self.session_id,'operator':operator,'pins':pins,'source':source}
        if job=='CMT PLUG WITH CT' and ct_main_volume is not None:
            value['ct_stage_choice']={**catalog(ct_main_volume),'volume_input_sha256':digest(ct_main_volume)}
        value['choice_id']=digest(value)
        file=self.folder/('well-choices-'+value['choice_id']+'.json')
        if not file.exists():
            fd=exclusive_create(file)
            with os.fdopen(fd,'w') as out:json.dump(value,out,allow_nan=False)
        self.well_choices=value
        return self.current_hardware_choices(job,hardware)

    @locked
    def current_hardware_choices(self, job, hardware):
        self.folder_check();value=self.well_choices
        if value is None:return None
        key=value.get('choice_id');expected={k:v for k,v in value.items() if k!='choice_id'}
        if (type(key) is not str or len(key)!=64 or any(c not in '0123456789abcdef' for c in key)
                or value['session_id']!=self.session_id or value['pins']!=identities()
                or digest(value['operator'])!=digest({'job_type':job,'hardware':hardware})
                or digest(expected)!=key):
            self.well_choices=None;return None
        file=self.folder/('well-choices-'+key+'.json')
        if file.is_symlink() or not file.is_file() or json.loads(file.read_text())!=value:
            self.well_choices=None;raise Refusal('Hardware choice receipt rejected')
        return value

    @locked
    def invalidate(self, revision):
        changed = revision != self.revision
        if changed:
            self._clear_audit()
            self.result = None
            self.volume_preview = None
            self.volume_request_sha = None
            self.dv_preview = None
            self.dv_request_sha = None
            self._clear_copy()
        self.revision = revision
        return changed

    @locked
    def current(self):
        if self.result is None:
            self.volume_preview = None
            self.dv_preview = None
            self._clear_copy()
            return None
        r=self.result;receipt=r['receipt']
        if (receipt['session_id']!=self.session_id or receipt['revision']!=self.revision
                or report_identity(r)!=r['report_id'] or identities()!=r['pins']
                or self.document is None or self.document.resolve()!=self.document
                or sha256(safe_input(self.document)).hexdigest()!=r['document_sha256']):
            self.result=None
            self.volume_preview=None
            self.dv_preview=None
            self._clear_copy()
            raise Refusal('Run/session/document receipt is stale or forged')
        return r

    def _preview_context(self, slurry):
        self.folder_check(); baseline = self.current()
        if baseline is None or baseline['run_outcome'] != 'PARTIAL_FINDINGS_ONLY':
            raise Refusal('CURRENT_ADMITTED_BASELINE_REQUIRED')
        if self.document.parent != self.folder or self.document.is_symlink() or not self.document.is_file():
            raise Refusal('OWNING_PRIVATE_BASELINE_DOCUMENT_REQUIRED')
        receipt = baseline['receipt']; operator = receipt['inputs_snapshot'].get('cement')
        c03 = baseline['results']['C03']; c02 = c03['c02']
        if (receipt['session_id'] != self.session_id or receipt['revision'] != self.revision
                or receipt['report_id'] != baseline['report_id']
                or receipt['document_sha256'] != baseline['document_sha256']
                or receipt['submission_sha256'] != baseline['operator_sha256']
                or digest(receipt['inputs_snapshot']) != receipt['submission_sha256']
                or receipt['cement_admission']['status'] != 'SOURCE_ADMITTED'
                or not {'C02', 'C03'} <= set(baseline['completed_adapters'])
                or receipt['C02_status'] != 'PARTIAL_FINDINGS_ONLY' or receipt['C03_status'] != 'PARTIAL_FINDINGS_ONLY'
                or c03['status'] != 'PARTIAL_FINDINGS_ONLY' or c02['status'] != 'PARTIAL_FINDINGS_ONLY'
                or c03['source_document_sha256'] != baseline['document_sha256']
                or c02['source_document_sha256'] != baseline['document_sha256']
                or c03['source_sha'] != baseline['pins']['source_sha']
                or c02['reference']['operator_input_sha256'] != receipt['cement_operator_sha256']
                or c02['reference']['operator_inputs'] != operator
                or operator is None or digest(operator) != receipt['cement_operator_sha256']):
            raise Refusal('CURRENT_ADMITTED_CEMENT_RECEIPT_REQUIRED')
        if (type(slurry) is not str or slurry not in self.source_catalog['procedure']['roles']
                or slurry not in operator['slurries'] or operator['active_fluids'].count(slurry) != 1):
            raise Refusal('EXACT_ACTIVE_ORDINARY_SLURRY_REQUIRED')
        return baseline, {'baseline_report_id': baseline['report_id'], 'session_id': self.session_id,
            'revision': self.revision, 'original_document_sha256': baseline['document_sha256'],
            'original_operator_sha256': receipt['cement_operator_sha256'], 'source_pins': baseline['pins'],
            'slurry': slurry}

    @locked
    def _clear_audit(self):
        from c10_delivery import revoke_audit
        revoke_audit(self)
        self.audit_output=None
        self._audit_seal=None

    def _audit_context(self, include_proposal=True):
        baseline=self.current()
        if baseline is None:raise Refusal('CURRENT_CHECKED_RUN_REQUIRED')
        inspection=self.current_copy_proposals() if self.copy_proposal is not None and (include_proposal or self.copy_output is not None) else None
        copy=None
        if self.copy_output is not None:
            choice=self.copy_output['receipt']['choice']
            if digest(choice)!=self.copy_choice_sha:raise Refusal('CURRENT_COPY_CHOICE_REQUIRED')
            copy=self.current_created_copy(choice['selected_ids'],choice['confirmed'])
            if copy is None:raise Refusal('CURRENT_VERIFIED_COPY_REQUIRED')
        context={'session_id':self.session_id,'revision':self.revision,'report_id':baseline['report_id'],
            'run_id':baseline['receipt']['run_id'],'original_sha256':baseline['document_sha256'],
            'input_sha256':baseline['operator_sha256'],'pins':baseline['pins'],
            'proposal_id':inspection['proposal_id'] if inspection else None,
            'copy_id':copy['copy_id'] if copy else None,'copy_receipt_sha256':digest(copy['receipt']) if copy else None,
            'mode':'BEFORE_AFTER' if copy else 'BASELINE'}
        return context,baseline,inspection,copy

    @locked
    def generate_audit(self):
        from datetime import datetime,timezone
        from audit_report import projection,render,SCHEMA
        self._clear_audit()
        try:
            context,baseline,inspection,copy=self._audit_context()
            unchanged=digest([baseline,self.volume_preview,self.dv_preview,inspection,{k:v for k,v in copy.items() if k!='bytes'} if copy else None])
            generated=datetime.now(timezone.utc).isoformat()
            model=projection(baseline,inspection,copy,generated);raw=render(model)
            following=self._audit_context()
            if following[0]!=context or digest([following[1],self.volume_preview,self.dv_preview,following[2],{k:v for k,v in following[3].items() if k!='bytes'} if following[3] else None])!=unchanged:
                raise Refusal('AUDIT_SOURCE_OR_SIBLING_DRIFT')
            receipt={'schema':SCHEMA,'context':context,'generated_utc':generated,'projection_sha256':digest(model),
                'output_sha256':sha256(raw).hexdigest(),'size':len(raw)}
            self._audit_seal=digest(receipt)
            self.audit_output={'schema':SCHEMA,'receipt':receipt,'audit_id':self._audit_seal,'bytes':raw}
            return self.current_audit()
        except Exception:
            self._clear_audit();raise

    @locked
    def current_audit(self):
        from audit_report import projection,validate,SCHEMA
        value=self.audit_output
        if value is None:return None
        try:
            receipt=value['receipt']
            context,baseline,inspection,copy=self._audit_context(include_proposal=receipt['context']['proposal_id'] is not None)
            if (set(value)!={'schema','receipt','audit_id','bytes'} or value['schema']!=SCHEMA
                    or set(receipt)!={'schema','context','generated_utc','projection_sha256','output_sha256','size'}
                    or receipt['schema']!=SCHEMA or receipt['context']!=context or value['audit_id']!=digest(receipt) or value['audit_id']!=self._audit_seal
                    or receipt['output_sha256']!=sha256(value['bytes']).hexdigest() or receipt['size']!=len(value['bytes'])):
                raise Refusal('AUDIT_RECEIPT_OR_CURRENT_STATE_DRIFT')
            model=projection(baseline,inspection,copy,receipt['generated_utc'])
            if digest(model)!=receipt['projection_sha256']:raise Refusal('AUDIT_PROJECTION_DRIFT')
            validate(value['bytes'],model)
            return value
        except Exception:
            self._clear_audit();raise

    def _volume_context(self, slurry, volume):
        baseline, request = self._preview_context(slurry)
        if type(volume) not in (int, float) or not math.isfinite(volume) or volume <= 0:
            raise Refusal('FINITE_POSITIVE_PROPOSED_VOLUME_REQUIRED')
        return baseline, dict(request, proposed_client_volume_bbl=volume)

    def _copy_context(self):
        baseline = self.current()
        operator = baseline['receipt']['inputs_snapshot'].get('cement') if baseline else None
        roles = [n for n in self.source_catalog['order'] if n in (operator or {}).get('slurries', {})
            and n in self.source_catalog['procedure']['roles']]
        if not roles: raise Refusal('CURRENT_ADMITTED_ORDINARY_CEMENT_REQUIRED')
        baseline, request = self._preview_context(roles[0])
        # This chooses no correction: every proposal still needs individual consent.
        request.pop('slurry')
        request=dict(request,ordinary_slurries=roles)
        if 'preparation' in baseline['receipt']['inputs_snapshot'] and baseline['results'].get('Cementing Program',{}).get('status')=='PARTIAL_FINDINGS_ONLY':
            request['preparation_sha256']=digest(baseline['receipt']['inputs_snapshot']['preparation'])
        return baseline, request

    def _copy_group_context(self, baseline, request):
        return {'request':request,'preparation':json.loads(json.dumps(baseline['receipt']['inputs_snapshot']['preparation'],allow_nan=False))}

    @contextmanager
    def _copy_bridge(self, original):
        folder = Path(tempfile.mkdtemp(prefix='g07-c10-', dir=ROOT/'tmp'))
        identity = (folder.stat().st_dev, folder.stat().st_ino)
        source, output = folder/'input.docx', folder/'selected-copy.docx'
        try:
            if folder.resolve() != folder or folder.is_symlink() or not folder.is_dir():
                raise Refusal('PRIVATE_C10_DIRECTORY_REQUIRED')
            private_path(source, existing=False)
            descriptor = exclusive_create(source)
            with os.fdopen(descriptor, 'wb') as out: out.write(original)
            if safe_input(private_path(source)) != original: raise Refusal('C10_INPUT_COPY_DRIFT')
            yield source, output
        finally:
            if folder.resolve() != folder or (folder.stat().st_dev, folder.stat().st_ino) != identity:
                raise Refusal('C10_CLEANUP_IDENTITY_DRIFT')
            for path in (source, output):
                if path.exists() or path.is_symlink(): path.unlink()
            folder.rmdir()  # Unexpected leftovers/cleanup faults must prevent download.

    def _copy_proof(self, proposal, baseline, request):
        from c10_corrections import EDITABLE_FIELDS, GROUP_SCHEMA, group_column, program_equal
        grouped='preparation_sha256' in request
        bindings=dict(request['source_pins'],original_document_sha256=request['original_document_sha256'],operator_sha256=request['original_operator_sha256'])
        if grouped:bindings.update(preparation_sha256=request['preparation_sha256'],session_request_sha256=digest(request))
        if (proposal['schema'] != (GROUP_SCHEMA if grouped else 'c10.1') or proposal['status'] != 'PARTIAL_FINDINGS_ONLY'
                or proposal['transaction_status'] != 'PREVIEW_ONLY'
                or proposal['bindings'] != bindings
                or proposal['comparison_before'] != baseline['results']['C03']['c02']):
            raise Refusal('C10_SOURCE_COMPARISON_OR_BINDING_DRIFT')
        if grouped and (proposal['group_context']!=self._copy_group_context(baseline,request)
                or not program_equal(proposal['program_before'],baseline['results']['Cementing Program'])):
            raise Refusal('C10_CURRENT_B4_BASELINE_REQUIRED')
        ids = [p['finding_id'] for p in proposal['proposals']]
        if len(ids) != len(set(ids)) or any(type(i) is not str or not i for i in ids):
            raise Refusal('C10_PROPOSAL_IDENTITY_NOT_PROVED')
        for item in proposal['proposals']:
            if (item['finding_id'] != digest({'bindings': proposal['bindings'],
                    'finding': {k:v for k,v in item.items() if k != 'finding_id'}})
                    or item['action'] == 'SELECTABLE' and (item['field'] not in EDITABLE_FIELDS and not (grouped and group_column(item) and item.get('row_group_id') in {g['group_id'] for g in proposal['row_groups']})
                        or item['slurry'] not in request['ordinary_slurries'])):
                raise Refusal('C10_PROPOSAL_DRIFT')

    @locked
    def current_copy_proposals(self):
        try:
            baseline, request = self._copy_context(); value = self.copy_proposal
            if value is not None:
                if (value['receipt']['request'] != request or value['receipt']['request_sha256'] != digest(request)
                        or value['receipt']['proposal_sha256'] != digest(value['proposal'])
                        or value['proposal_id'] != digest({k:v for k,v in value.items() if k != 'proposal_id'})):
                    raise Refusal('C10_PROPOSAL_RECEIPT_DRIFT')
                self._copy_proof(value['proposal'], baseline, request)
            return value
        except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
            self._clear_copy()
            raise Refusal('C10_PROPOSAL_NOT_VERIFIABLE') from None

    @locked
    def inspect_copy_proposals(self):
        self._clear_copy()
        try:
            baseline, request = self._copy_context(); before = digest(baseline)
            original = safe_input(self.document)
            operator = json.loads(json.dumps(baseline['receipt']['inputs_snapshot']['cement'], allow_nan=False))
            siblings = digest([self.volume_preview, self.dv_preview])
            from c10_corrections import propose
            with self._copy_bridge(original) as (source, _):
                if 'preparation_sha256' in request:
                    from c10_corrections import _session_propose
                    proposal=_session_propose(source,operator,self._copy_group_context(baseline,request))
                else:proposal = propose(source, operator)
                self._copy_proof(proposal, baseline, request)
                if safe_input(private_path(source)) != original: raise Refusal('C10_INPUT_COPY_DRIFT')
            if (self._copy_context()[1] != request or digest(self.current()) != before
                    or safe_input(self.document) != original or digest(operator) != request['original_operator_sha256']
                    or digest([self.volume_preview, self.dv_preview]) != siblings):
                raise Refusal('C10_BASELINE_OR_SIBLING_DRIFT')
            value = {'status':'PARTIAL_FINDINGS_ONLY', 'receipt':{'inspection_run_id':uuid.uuid4().hex,
                'request':request, 'request_sha256':digest(request), 'proposal_sha256':digest(proposal)}, 'proposal':proposal}
            value['proposal_id'] = digest(value)
            receipt_path = self.folder/('c10-proposal-'+value['receipt']['inspection_run_id']+'.json')
            descriptor = exclusive_create(receipt_path)
            with os.fdopen(descriptor, 'w') as out: json.dump(value, out, allow_nan=False)
            self.copy_proposal = value
            return self.current_copy_proposals()
        except subprocess.TimeoutExpired:
            self._clear_copy(); raise Refusal('C10_SOURCE_UNAVAILABLE') from None
        except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
            self._clear_copy(); raise Refusal('C10_PROPOSAL_NOT_VERIFIABLE') from None

    def _copy_choice(self, selected_ids, confirmed):
        inspection = self.current_copy_proposals()
        if (inspection is None or type(selected_ids) is not list or not selected_ids
                or any(type(i) is not str for i in selected_ids)
                or len(selected_ids) != len(set(selected_ids)) or confirmed is not True):
            raise Refusal('EXPLICIT_C10_SELECTION_AND_CONSENT_REQUIRED')
        offers = inspection['proposal']['proposals']
        selected = [p for i in selected_ids for p in offers if p['finding_id'] == i and p['action'] == 'SELECTABLE']
        if len(selected) != len(selected_ids): raise Refusal('C10_SELECTION_NOT_PROVED')
        if inspection['proposal']['schema']=='c10.2':
            from c10_corrections import group_selection
            group_selection(inspection['proposal'],selected)
        choice = {'proposal_id':inspection['proposal_id'], 'selected_ids':selected_ids, 'confirmed':True}
        return inspection, selected, choice

    @locked
    def current_created_copy(self, selected_ids, confirmed):
        try:
            inspection, selected, choice = self._copy_choice(selected_ids, confirmed)
            choice_sha = digest(choice)
            if choice_sha != self.copy_choice_sha:
                if self.copy_output is not None:self._clear_audit()
                revoke(self)
                self.copy_output = None
            self.copy_choice_sha = choice_sha
            value = self.copy_output
            if value is not None and (value['receipt']['request'] != inspection['receipt']['request']
                    or value['receipt']['choice'] != choice
                    or value['receipt']['choice_sha256'] != choice_sha
                    or value['receipt']['output_sha256'] != sha256(value['bytes']).hexdigest()
                    or value['receipt']['transaction_sha256'] != digest(value['transaction'])
                    or value['transaction']['status'] != 'PARTIAL_FINDINGS_ONLY'
                    or value['transaction']['transaction_status'] != 'COPY_CREATED'
                    or value['transaction']['dependency_group_complete'] is not False
                    or value['transaction']['bindings'] != inspection['proposal']['bindings']
                    or value['transaction']['comparison_before'] != inspection['proposal']['comparison_before']
                    or value['transaction']['new_document_sha256'] != value['receipt']['output_sha256']
                    or value['transaction']['comparison_after']['source_document_sha256'] != value['receipt']['output_sha256']
                    or value['transaction']['selected'] != selected
                    or value['copy_id'] != digest({k:v for k,v in value.items() if k not in ('bytes','copy_id')})):
                raise Refusal('C10_COPY_RECEIPT_DRIFT')
            if value is not None and inspection['proposal']['schema']=='c10.2':
                from c10_corrections import verify_group_recheck
                if any(value['transaction'][k]!=inspection['proposal'][k] for k in ('program_before','group_context','row_groups')):raise Refusal('C10_CURRENT_GROUP_BINDING_DRIFT')
                verified=verify_group_recheck(inspection['proposal'],value['transaction']['comparison_after'],value['transaction']['program_after'],selected)
                if value['transaction']['completed_additives_rows']!=verified:raise Refusal('C10_CURRENT_ROW_PROOF_DRIFT')
            return value
        except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
            if self.copy_output is not None:self._clear_audit()
            revoke(self)
            self.copy_output = None; self.copy_choice_sha = None
            raise Refusal('C10_COPY_NOT_VERIFIABLE') from None

    @locked
    def create_selected_copy(self, selected_ids, confirmed):
        self._clear_audit()
        revoke(self)
        self.copy_output = None
        try:
            self.current_created_copy(selected_ids, confirmed)
            inspection, selected, choice = self._copy_choice(selected_ids, confirmed)
            baseline, request = self._copy_context(); before = digest(baseline)
            original = safe_input(self.document)
            operator = json.loads(json.dumps(baseline['receipt']['inputs_snapshot']['cement'], allow_nan=False))
            siblings = digest([self.volume_preview, self.dv_preview])
            selection = {'schema':inspection['proposal']['schema'], 'bindings':inspection['proposal']['bindings'], 'selected':selected}
            from c10_corrections import apply, key
            with self._copy_bridge(original) as (source, output):
                private_path(output, existing=False)
                if 'preparation_sha256' in request:
                    from c10_corrections import _session_apply
                    result=_session_apply(source,operator,selection,output,self._copy_group_context(baseline,request))
                else:result = apply(source, operator, selection, output)
                if (result['status'] != 'PARTIAL_FINDINGS_ONLY' or result['transaction_status'] != 'COPY_CREATED'
                        or result['dependency_group_complete'] is not False or result['unchanged_package_parts'] is not True
                        or result['selected'] != selected or result['output_path'] != str(output)
                        or any(result[k] != v for k,v in inspection['proposal'].items() if k != 'transaction_status')
                        or result['unselected'] != [p for p in result['proposals'] if p not in selected]
                        or result['original_document_sha256'] != request['original_document_sha256']):
                    raise Refusal('C10_TRANSACTION_NOT_PROVED')
                data = safe_input(private_path(output))
                after = result['comparison_after']; old = result['comparison_before']
                if (sha256(data).hexdigest() != result['new_document_sha256']
                        or after['status'] != 'PARTIAL_FINDINGS_ONLY'
                        or after['source_document_sha256'] != result['new_document_sha256']
                        # C10 retains both call traces: the first includes cold imports.
                        # Every source identity/input/value must still be identical.
                        or {k:v for k,v in after['reference'].items() if k != 'source_calls'} != {
                            k:v for k,v in old['reference'].items() if k != 'source_calls'}
                        or not set(after['reference']['source_calls']) <= set(old['reference']['source_calls'])
                        or not {'engineering_tools.py:calculate_slurry_from_components',
                            'phase_5_cement.py:build_cement_tables', 'phase_10_procedure.py:_word_program_quantities',
                            'phase_7_lab.py:build_lab_df_from_phase5'} <= set(after['reference']['source_calls'])
                        or len(after['findings']) != len(old['findings'])):
                    raise Refusal('C10_RECHECK_IDENTITY_DRIFT')
                if inspection['proposal']['schema']=='c10.2':
                    from c10_corrections import verify_group_recheck, program_comparison, program_equal
                    fresh_program=program_comparison(output,operator,after,baseline['receipt']['inputs_snapshot']['preparation'])
                    if not program_equal(result['program_after'],fresh_program):raise Refusal('C10_FRESH_B4_CANDIDATE_REQUIRED')
                    verified=verify_group_recheck(inspection['proposal'],after,fresh_program,selected)
                    if result['completed_additives_rows']!=verified:raise Refusal('C10_ROW_COMPLETION_DRIFT')
                else:
                    wanted = {digest(key(p)):p for p in selected}
                    for a,b in zip(old['findings'], after['findings']):
                        chosen = wanted.get(digest(key(a)))
                        if (key(a) != key(b) or chosen is not None and (a['result'] != 'DISCREPANCY'
                                or b['result'] != 'MATCH' or b['raw_reported_text'] != chosen['replacement'])
                                or chosen is None and {k:v for k,v in a.items() if k != 'source_document_sha256'} != {
                                    k:v for k,v in b.items() if k != 'source_document_sha256'}):
                            raise Refusal('C10_SELECTED_OR_UNSELECTED_RECHECK_FAILED')
                if safe_input(private_path(source)) != original: raise Refusal('C10_INPUT_COPY_DRIFT')
            if (self._copy_context()[1] != request or digest(self.current()) != before
                    or self._copy_choice(selected_ids, confirmed)[2] != choice or safe_input(self.document) != original
                    or digest(operator) != request['original_operator_sha256']
                    or digest([self.volume_preview, self.dv_preview]) != siblings):
                raise Refusal('C10_BASELINE_OR_SIBLING_DRIFT')
            # C10's transient output path is verified above and never disclosed.
            transaction = {k:v for k,v in result.items() if k != 'output_path'}
            value = {'status':'PARTIAL_FINDINGS_ONLY', 'receipt':{'copy_run_id':uuid.uuid4().hex,
                'request':request, 'choice':choice, 'choice_sha256':digest(choice),
                'transaction_sha256':digest(transaction), 'output_sha256':sha256(data).hexdigest()}, 'transaction':transaction}
            value['copy_id'] = digest(value)
            receipt_path = self.folder/('c10-copy-'+value['receipt']['copy_run_id']+'.json')
            descriptor = exclusive_create(receipt_path)
            with os.fdopen(descriptor, 'w') as out: json.dump(value, out, allow_nan=False)
            self.copy_output = dict(value, bytes=data)
            return self.current_created_copy(selected_ids, confirmed)
        except subprocess.TimeoutExpired:
            if self.copy_output is not None:self._clear_audit()
            revoke(self)
            self.copy_output = None; self.copy_choice_sha = None
            raise Refusal('C10_SOURCE_UNAVAILABLE') from None
        except (BadZipFile, ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
            if self.copy_output is not None:self._clear_audit()
            revoke(self)
            self.copy_output = None; self.copy_choice_sha = None
            raise Refusal('C10_COPY_NOT_VERIFIABLE') from None

    def _dv_context(self, slurry, value):
        baseline, request = self._preview_context(slurry)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise Refusal('FINITE_NONNEGATIVE_EXPLICIT_DV_REQUIRED')
        return baseline, dict(request, corrected_dead_volume_bbl=value)

    def current_dead_volume_preview(self, slurry, value):
        try:
            _, request = self._dv_context(slurry, value)
            request_sha = digest(request)
            if request_sha != self.dv_request_sha:
                self.dv_preview = None
            self.dv_request_sha = request_sha
            preview = self.dv_preview
            if preview is not None and (preview['receipt']['request'] != request
                    or preview['receipt']['request_sha256'] != request_sha
                    or preview['receipt']['impact_sha256'] != digest(preview['impact'])
                    or preview['receipt']['g06b_bindings'] != preview['impact']['bindings']
                    or preview['preview_id'] != digest({k: v for k, v in preview.items() if k != 'preview_id'})):
                raise Refusal('STALE_OR_FORGED_DV_PREVIEW')
            return preview
        except (ValueError, OSError, KeyError, TypeError, ArithmeticError):
            self.dv_preview = None; self.dv_request_sha = None
            raise Refusal('DV_PREVIEW_NOT_VERIFIABLE') from None

    def preview_dead_volume(self, slurry, value):
        """Fresh G06-B proof on the owning original; no copy, formula or Word edit."""
        self.dv_preview = None
        try:
            self.current_dead_volume_preview(slurry, value)
            baseline, request = self._dv_context(slurry, value)
            baseline_sha = digest(baseline)
            operator = json.loads(json.dumps(baseline['receipt']['inputs_snapshot']['cement'], allow_nan=False))
            original = safe_input(self.document); pins = identities()
            volume_sha = digest(self.volume_preview)
            from g06b_dead_volume import inspect_selection, dead_volume_impact, private_path as dv_path
            path = dv_path(self.document, '.docx')
            inspection = inspect_selection(path, operator, slurry)
            if (inspection.get('schema') != 'g06b.1' or inspection.get('status') != 'PARTIAL_FINDINGS_ONLY'
                    or inspection.get('operation') != 'SELECTION_INSPECTION'
                    or inspection['original_c03'] != baseline['results']['C03']
                    or inspection['docx_written'] is not False or inspection['word_modified'] is not False):
                raise Refusal('G06B_SELECTION_NOT_VERIFIABLE')
            bindings = inspection['bindings']
            expected = dict(pins, original_document_sha256=request['original_document_sha256'],
                operator_sha256=request['original_operator_sha256'], selected_slurry=slurry,
                c03_sha256=digest(baseline['results']['C03']), selected_claims_sha256=digest(inspection['selected_claims']))
            if bindings != expected:
                raise Refusal('G06B_SELECTION_BINDING_DRIFT')
            edit = {'schema': 'g06b.1', 'bindings': bindings, 'slurry': slurry, 'corrected_dead_volume_bbl': value}
            impact = dead_volume_impact(path, operator, edit)
            if (impact.get('schema') != 'g06b.1' or impact.get('status') != 'PARTIAL_FINDINGS_ONLY'
                    or impact.get('operation') != 'EXPLICIT_DV_IMPACT' or impact['bindings'] != bindings
                    or impact['original_c03'] != baseline['results']['C03']
                    or impact['selected_claims'] != inspection['selected_claims']
                    or impact['docx_written'] is not False or impact['word_modified'] is not False
                    or impact['unresolved_dependencies'] != inspection['unresolved_dependencies']):
                raise Refusal('G06B_IMPACT_BINDING_DRIFT')
            c04 = impact['c04']; selected = c04['selected_dead_volume_preview']; ledger = impact['impact_ledger']
            if (c04['status'] != 'PARTIAL_FINDINGS_ONLY' or c04['schema'] != 'c04.1'
                    or c04['c03'] != baseline['results']['C03'] or c04['docx_written'] is not False
                    or c04['source_sha'] != pins['source_sha'] or c04['accepted_parent_sha256'] != c04_runtime.PINS
                    or c04['hashes']['original_document_sha256'] != request['original_document_sha256']
                    or c04['hashes']['new_document_sha256'] != request['original_document_sha256']
                    or c04['hashes']['original_operator_sha256'] != digest(operator)
                    or c04['hashes']['new_operator_sha256'] != digest(operator)
                    or c04['hashes']['edit_request_sha256'] != digest({'slurry': slurry, 'corrected_dead_volume_bbl': value})
                    or selected['slurry'] != slurry or selected['proposed_dead_volume_bbl'] != value
                    or selected['unaffected']['source_invariants_preserved'] is not True
                    or selected['unaffected']['base_reference'] != baseline['results']['C03']['c02']['reference']['slurries'][slurry]
                    or selected['unaffected']['unselected_slurry_references'] != {
                        k: v for k, v in baseline['results']['C03']['c02']['reference']['slurries'].items() if k != slurry}
                    or selected['unaffected']['raw_lab_findings_sha256_before'] != selected['unaffected']['raw_lab_findings_sha256_after']
                    or ledger['historical_exact_delta'] is not None or ledger['historical_change'] != 'NOT_VERIFIABLE'
                    or ledger['explicit_dead_volume_bbl'] != value
                    or ledger['before_dv_interval'] != selected['original_inferred_dead_volume']
                    or ledger['pure_mix_water_full_precision_bbl'] != selected['pure_mix_water_full_precision_bbl']
                    or ledger['source_after_total_preparation_water_full_precision_bbl'] != selected['new_preparation_water_full_precision_bbl']
                    or ledger['source_after_NOTE_display_bbl'] != selected['new_preparation_water_note_display_bbl']
                    or ledger['source_after_tables'] != selected['after_source_tables']
                    or ledger['source_invariants_and_unselected_slurries'] != selected['unaffected']
                    or len(ledger['gross_additives']) != len(selected['gross_additive_preview'])
                    or any(row['source_after_full_precision'] is not None or row['historical_exact_delta'] is not None
                        or row['source_after_display'] != source['after_source_display']
                        or row['original_Word_records'] != source['word_records']
                        for row, source in zip(ledger['gross_additives'], selected['gross_additive_preview']))):
                raise Refusal('G06B_SOURCE_OR_UNCERTAINTY_DRIFT')
            if (safe_input(dv_path(path, '.docx')) != original or identities() != pins
                    or digest(operator) != request['original_operator_sha256']
                    or self._dv_context(slurry, value)[1] != request or digest(self.current()) != baseline_sha
                    or digest(self.volume_preview) != volume_sha):
                raise Refusal('DV_PREVIEW_OR_BASELINE_CHANGED')
            preview = {'status': 'PARTIAL_FINDINGS_ONLY', 'receipt': {'preview_run_id': uuid.uuid4().hex,
                'request': request, 'request_sha256': digest(request), 'g06b_bindings': bindings,
                'impact_sha256': digest(impact)}, 'impact': impact}
            preview['preview_id'] = digest(preview)
            receipt_path = self.folder/('dv-preview-'+preview['receipt']['preview_run_id']+'.json')
            descriptor = exclusive_create(receipt_path)
            with os.fdopen(descriptor, 'w') as out: json.dump(preview, out, allow_nan=False)
            self.dv_preview = preview
            return self.current_dead_volume_preview(slurry, value)
        except subprocess.TimeoutExpired:
            self.dv_preview = None; self.dv_request_sha = None
            raise Refusal('DV_SOURCE_UNAVAILABLE') from None
        except (ValueError, RuntimeError, OSError, KeyError, TypeError, ArithmeticError):
            self.dv_preview = None; self.dv_request_sha = None
            raise Refusal('DV_PREVIEW_NOT_VERIFIABLE') from None

    def current_volume_preview(self, slurry, volume):
        try:
            _, request = self._volume_context(slurry, volume)
            request_sha = digest(request)
            if request_sha != self.volume_request_sha:
                self.volume_preview = None
            self.volume_request_sha = request_sha
            preview = self.volume_preview
            if preview is not None and (preview['receipt']['request'] != request
                    or preview['receipt']['request_sha256'] != request_sha
                    or preview['receipt']['impact_sha256'] != digest(preview['impact'])
                    or preview['receipt']['g06a_bindings'] != preview['impact']['bindings']
                    or preview['preview_id'] != digest({k: v for k, v in preview.items() if k != 'preview_id'})):
                raise Refusal('STALE_OR_FORGED_VOLUME_PREVIEW')
            return preview
        except (ValueError, OSError, KeyError, TypeError):
            self.volume_preview = None; self.volume_request_sha = None
            raise Refusal('VOLUME_PREVIEW_NOT_VERIFIABLE') from None

    def preview_volume(self, slurry, volume):
        """Fresh G06-A inspection through an identical, short-lived private copy."""
        self.volume_preview = None
        self.current_volume_preview(slurry, volume)
        baseline, request = self._volume_context(slurry, volume)
        baseline_sha = digest(baseline)
        operator = json.loads(json.dumps(baseline['receipt']['inputs_snapshot']['cement'], allow_nan=False))
        original = safe_input(self.document); pins = identities()
        if sha256(original).hexdigest() != request['original_document_sha256']:
            raise Refusal('ORIGINAL_DOCUMENT_IDENTITY_DRIFT')
        folder = Path(tempfile.mkdtemp(prefix='g07-volume-', dir=ROOT/'tmp'))
        folder_identity = (folder.stat().st_dev, folder.stat().st_ino)
        copy_path = folder/'input.docx'
        try:
            if folder.resolve() != folder or not folder.is_dir():
                raise Refusal('PRIVATE_PREVIEW_DIRECTORY_REQUIRED')
            private_path(copy_path, existing=False)
            descriptor = exclusive_create(copy_path)
            with os.fdopen(descriptor, 'wb') as out: out.write(original)
            if safe_input(private_path(copy_path)) != original:
                raise Refusal('PREVIEW_COPY_IDENTITY_DRIFT')
            from g06a_client_volume import inspect_reference, volume_impact
            inspection = inspect_reference(copy_path, operator, slurry)
            if (inspection.get('schema') != 'g06a.1' or inspection.get('status') != 'PARTIAL_FINDINGS_ONLY'
                    or inspection.get('operation') != 'REFERENCE_INSPECTION_ONLY'):
                raise Refusal('G06A_PHYSICAL_REFERENCE_NOT_VERIFIABLE')
            bindings = inspection['bindings']
            if (any(bindings.get(k) != v for k, v in pins.items())
                    or bindings['original_document_sha256'] != request['original_document_sha256']
                    or bindings['original_operator_sha256'] != request['original_operator_sha256']
                    or bindings['original_reference_sha256'] != digest(baseline['results']['C03']['c02']['reference']['slurries'])
                    or bindings['selected_slurry'] != slurry):
                raise Refusal('G06A_INSPECTION_BINDING_DRIFT')
            edit = {'schema': 'g06a.1', 'bindings': bindings, 'slurry': slurry, 'client_volume_bbl': volume}
            impact = volume_impact(copy_path, operator, edit)
            expected = json.loads(json.dumps(operator)); expected['slurries'][slurry]['client_volume_bbl'] = volume
            if (impact.get('schema') != 'g06a.1' or impact.get('status') != 'PARTIAL_FINDINGS_ONLY'
                    or impact.get('operation') != 'CLIENT_VOLUME_REFERENCE_IMPACT'
                    or impact['bindings'] != bindings or impact['edit_request_sha256'] != digest(edit)
                    or impact['edited_operator_reference'] != expected or impact['edited_operator_sha256'] != digest(expected)
                    or impact['edited_comparison']['reference']['operator_input_sha256'] != digest(expected)
                    or impact['original_comparison']['reference']['operator_input_sha256'] != request['original_operator_sha256']
                    or impact['original_document_sha256'] != request['original_document_sha256']
                    or impact['unchanged_document_sha256'] != request['original_document_sha256']
                    or impact['docx_written'] is not False or impact['word_modified'] is not False
                    or impact['invariants'] != {'yield_and_calculated_600ml_recipe': True, 'other_slurries': True, 'measured_results_refreshed': False}):
                raise Refusal('G06A_IMPACT_IDENTITY_OR_INVARIANT_DRIFT')
            if (safe_input(private_path(copy_path)) != original or safe_input(self.document) != original
                    or identities() != pins or digest(operator) != request['original_operator_sha256']
                    or self._volume_context(slurry, volume)[1] != request or digest(self.current()) != baseline_sha):
                raise Refusal('BASELINE_OR_PREVIEW_COPY_CHANGED')
        finally:
            if folder.resolve() != folder or (folder.stat().st_dev, folder.stat().st_ino) != folder_identity:
                raise Refusal('PREVIEW_DIRECTORY_IDENTITY_DRIFT')
            if copy_path.exists() or copy_path.is_symlink(): copy_path.unlink()
            folder.rmdir()
        preview = {'status': 'PARTIAL_FINDINGS_ONLY', 'receipt': {'preview_run_id': uuid.uuid4().hex,
            'request': request, 'request_sha256': digest(request), 'g06a_bindings': bindings,
            'impact_sha256': digest(impact)}, 'impact': impact}
        preview['preview_id'] = digest(preview)
        path = self.folder/('volume-preview-'+preview['receipt']['preview_run_id']+'.json')
        descriptor = exclusive_create(path)
        with os.fdopen(descriptor, 'w') as out: json.dump(preview, out, allow_nan=False)
        self.volume_preview = preview
        return self.current_volume_preview(slurry, volume)

    def store(self, name, raw):
        self.folder_check()
        if (not isinstance(name, str) or '/' in name or '\\' in name or '\x00' in name
                or Path(name).suffix.lower() != '.docx' or not isinstance(raw, bytes)
                or not raw or len(raw) > LIMIT):
            raise Refusal('A regular DOCX of at most 32 MiB is required')
        path = self.folder/(sha256(raw).hexdigest()+'.docx')
        if path.is_symlink(): raise Refusal('Symlink input refused')
        if not path.exists():
            descriptor = exclusive_create(path)
            with os.fdopen(descriptor, 'wb') as out: out.write(raw)
        if path.resolve() != path or safe_input(path) != raw:
            raise Refusal('Original DOCX identity changed')
        parsed = parse_docx(path)
        if parsed['status'] != 'EXTRACTED_UNVERIFIED': raise Refusal('Malformed or unsupported DOCX structure')
        return path

    @locked
    def check(self, path, inputs, revision=None, draft=None):
        self.folder_check(); path = Path(path)
        if path.parent != self.folder or path.resolve(strict=True) != path or path.is_symlink():
            raise Refusal('Input belongs to another session or escapes private storage')
        self._clear_audit()
        self.result=None
        self.volume_preview=None
        self.dv_preview=None
        self.dv_request_sha=None
        self._clear_copy()
        if revision is not None and revision!=self.revision: raise Refusal('Submission revision is stale')
        original = safe_input(path); pins = identities(); input_sha = digest(inputs)
        submitted=json.loads(json.dumps(inputs,sort_keys=True,allow_nan=False))
        widget_snapshot=json.loads(json.dumps(draft,sort_keys=True,allow_nan=False)) if draft is not None else None
        summary_operator=submitted.get('summary')
        summary_automatic=summary_operator is not None and 'manual_summary' not in summary_operator
        if widget_snapshot is not None:
            context=widget_snapshot.get('procedure',{})
            if type(context.get('automatic_summary',False)) is not bool:
                raise Refusal('Explicit automatic Summary selection required')
            if context.get('automatic_summary'):
                if widget_snapshot.get('confirmed') or summary_operator is not None and not summary_automatic:
                    raise Refusal('Resolve automatic Summary and independent manual approval conflict')
                expected,_=procedure_input(submitted,context,self.source_catalog,summary_only=True,choices=self.current_hardware_choices(submitted['job_type'],(submitted.get('hardware') or {}).get('hardware',[])))
                if digest(expected)!=digest(summary_operator):
                    raise Refusal('C08 submitted operator does not match the committed independent draft')
            elif summary_automatic:
                raise Refusal('Automatic Summary was not selected in the committed independent draft')
            elif 'summary_text' in widget_snapshot:
                text=widget_snapshot['summary_text'];approval=widget_snapshot.get('approval','')
                expected={'job_type':submitted['job_type'],'manual_summary':{'text':text,
                    'approval_reference':approval,'text_sha256':sha256(text.encode()).hexdigest()}} if (
                    text.strip() and approval.strip() and widget_snapshot.get('confirmed') is True) else None
                if digest(expected)!=digest(summary_operator):raise Refusal('C08 manual authority does not match the committed independent draft')
            if summary_automatic or submitted.get('procedure') is not None:
                for field,key in (('job','job_type'),('mud','mud_type'),('active','active_fluids'),('fluid_inputs','fluids'),('slurries','cement')):
                    value=submitted.get(key)
                    if field=='fluid_inputs':value=value.get('fluids') if value else None
                    if field=='slurries':value=value.get('slurries') if value else None
                    if field in widget_snapshot and digest(widget_snapshot[field])!=digest(value):
                        raise Refusal('Narrative inputs do not match the committed independent draft')
        if widget_snapshot is not None and 'preparation' in widget_snapshot and digest(widget_snapshot['preparation'])!=digest(submitted.get('preparation')):
            raise Refusal('Shared preparation does not match the committed independent draft')
        spacer_admission = None;ct_projection=None
        fop = submitted.get('fluids')
        spacer_context = widget_snapshot.get('standalone_spacer') if widget_snapshot is not None else None
        spacer_key='spacer_system_config' if type(fop) is dict and 'spacer_system_config' in fop else 'standalone_spacer'
        if spacer_context is None and type(fop) is dict and type(fop.get(spacer_key)) is dict:
            spacer_context = dict(fop[spacer_key], selected=True)
        if spacer_context is not None:
            config, spacer_admission = standalone_spacer_input(submitted, spacer_context, self.source_catalog)
            if fop is not None and type(fop) is not dict:
                raise Refusal('C05 requires an independent fluid operator')
            if fop is not None and digest(fop.get(spacer_key)) != digest(config):
                raise Refusal('C05 configuration does not match the committed independent draft')
            if spacer_context.get('selected') and fop is not None:
                if (fop['job_type'] != submitted['job_type'] or fop.get('mud_type', submitted['mud_type']) != submitted['mud_type']
                        or set(fop['fluids']) != set(submitted['active_fluids'])
                        or widget_snapshot is not None and 'fluid_inputs' in widget_snapshot
                        and digest(fop['fluids']) != digest(widget_snapshot['fluid_inputs'])):
                    raise Refusal('C05 fluid identities do not match the independent selection/draft')
            if config is not None and fop is None:
                spacer_admission = {'status': 'INPUT_INCOMPLETE', 'reason': 'Independent general fluid inputs are incomplete'}
            if spacer_admission['status'] == 'NOT_RUN': spacer_admission = None
        admission=cement_admission(submitted,self.source_catalog)
        parsed = parse_docx(path)
        if parsed['status'] != 'EXTRACTED_UNVERIFIED': raise Refusal('DOCX structure rejected')
        results = {}; availability = dict(BLOCKED)
        cop = submitted.get('cement');completed=[];source_attempted=False
        if admission['status']=='STRUCTURALLY_COMPLETE':
            source_attempted=True
            try:
                baseline = c04_runtime.call({'action': 'baseline', 'docx': str(path), 'operator': cop})
            except ValueError:
                admission=dict(admission,status='INPUT_REJECTED',reason='Accepted C02/C03 source validation rejected the submitted formulation')
                availability['C02/C03']='INPUT_REJECTED'
            else:
                from c04_preview import bind
                bind(baseline,cop,sha256(original).hexdigest())
                results['C03'] = baseline
                availability['C02/C03'] = baseline['status']
                completed.extend(['C02','C03']);admission=dict(admission,status='SOURCE_ADMITTED')
                from cement_program import compare_document as cement_program
                try:
                    results['Cementing Program']=cement_program(path,cop,baseline,submitted.get('preparation'))
                except (ValueError,TypeError,KeyError) as error:
                    results['Cementing Program']={'status':'NOT_VERIFIABLE','reason':str(error),'findings':[]}
                program_result=results['Cementing Program']
                if (program_result['status']=='PARTIAL_FINDINGS_ONLY' and any(
                        f['result'] in ('MATCH','DISCREPANCY') for f in program_result['findings'])):
                    completed.append('Cementing Program')
                availability['Cementing Program']=program_result['status']

        else: availability['C02/C03'] = admission['status']+': '+admission['reason']
        from c05_fluids import compare_document as fluids
        from c06_well import compare_document as well
        from c07_lab import compare_document as lab
        from c08_summary import compare_document as summary
        for name, key, compare in (('C05', 'fluids', fluids), ('C06', 'hardware', well),
                ('C07', 'lab', lab), ('C08', 'summary', summary)):
            if submitted.get(key) is None:
                availability[name] = 'NOT_RUN / NOT_VERIFIABLE: independent section inputs incomplete or not selected.'
                continue
            lab_reason = None
            if name == 'C08' and summary_automatic:
                if (admission['status']!='SOURCE_ADMITTED'
                        or not procedure_identity(submitted,summary_operator,self.source_catalog,summary_only=True)):
                    lab_reason='Automatic Summary requires matching source-admitted independent cement, fluid and Hardware identities'
                for dependency,dependency_key in (('C05','fluids'),('C06','hardware')):
                    previous=results.get(dependency,{})
                    reference=previous.get('reference',{})
                    if (previous.get('status')!='PARTIAL_FINDINGS_ONLY' or reference.get('source_sha')!=pins['source_sha']
                            or reference.get('operator_input_sha256')!=digest(submitted.get(dependency_key))):
                        lab_reason='Automatic Summary requires current source-admitted C02/C05/C06 references'
                if not lab_reason:
                    summary_program=summary_operator.get('program',summary_operator)
                    choice=self.current_hardware_choices(submitted['job_type'],summary_program['hardware'])
                    if submitted['job_type']=='CMT PLUG WITH CT':
                        prior=results.get('C07',{});ref=prior.get('reference',{})
                        if ('C07' not in completed or prior.get('status')!='PARTIAL_FINDINGS_ONLY'
                                or ref.get('source_sha')!=pins['source_sha'] or ref.get('operator_input_sha256')!=digest(submitted.get('lab'))):
                            lab_reason='CT Summary requires the exact current qualified C07 reference and independent confirmation'
                    if not narrative_tokens(summary_program,choice,self.source_catalog['procedure']['manual_target']):
                        lab_reason='Automatic Summary requires current purpose-scoped source-issued Hardware choice receipt'
            if name == 'C06':
                hop=submitted[key]
                if type(hop) is not dict or hop.get('job_type')!=submitted['job_type']:
                    lab_reason='C06 job must match the current independent selection'
                elif 'well_geometry' in hop and (hop['well_geometry'].get('type')!='Vertical' or 'survey' in hop['well_geometry']):
                    lab_reason='C06 intake is Vertical only; Survey and directional geometry are excluded'
                elif 'placement_config' in hop and self.source_catalog['well']['chart_jobs'].get(submitted['job_type']) is None:
                    lab_reason='No source chart mapping for this job; no casing substitution'
                elif 'placement_config' in hop and (hop.get('well_geometry',{}).get('type')!='Vertical'
                        and (widget_snapshot or {}).get('well_context',{}).get('well_geometry',{}).get('type')!='Vertical'):
                    lab_reason='Explicit independent Vertical designation required for placement; no directional assumption'
                elif 'fluids' in hop:
                    c05=results.get('C05',{});ref=c05.get('reference',{})
                    if (c05.get('status')!='PARTIAL_FINDINGS_ONLY' or type(fop) is not dict
                            or fop.get('job_type')!=submitted['job_type'] or fop.get('mud_type','WBM')!=submitted['mud_type']
                            or hop.get('mud_type','WBM')!=submitted['mud_type'] or set(fop['fluids'])!=set(submitted['active_fluids'])
                            or digest(hop['fluids'])!=digest(fop['fluids']) or ref.get('source_sha')!=pins['source_sha']
                            or ref.get('operator_input_sha256')!=digest(fop)):
                        lab_reason='C06 volume projection requires the exact current source-admitted C05 fluids'
                if not lab_reason and type(hop) is dict and 'placement_config' in hop:
                    config=hop['placement_config'];token=config.get('target_row');host=config.get('host_row')
                    if token not in (None,self.source_catalog['procedure']['manual_target']) or host is not None:
                        choice=self.current_hardware_choices(submitted['job_type'],hop['hardware'])
                        allowed=choice['source']['reference']['source_hardware_token_scopes'] if choice else {'target':{},'host':{}}
                        if (token!=self.source_catalog['procedure']['manual_target'] and token not in allowed['target'] or host is not None and host not in allowed['host']):
                            lab_reason='Current source-issued Hardware target/host inspection required'
                if not lab_reason and widget_snapshot is not None and 'well_context' in widget_snapshot:
                    rows=widget_snapshot.get('hardware',[]);choice=self.current_hardware_choices(submitted['job_type'],rows)
                    expected,_=well_input(submitted,rows,widget_snapshot['well_context'],self.source_catalog,choice)
                    if widget_snapshot.get('hardware_on') is not True or digest(hop)!=digest(expected):
                        lab_reason='C06 operator must match the complete committed Hardware/Well draft'
            if name == 'C07':
                lop = submitted[key]
                if (type(lop) is not dict or lop.get('job_type') != submitted['job_type']
                        or lop.get('mud_type', 'WBM') != submitted['mud_type']
                        or lop.get('active_fluids') != submitted['active_fluids']):
                    lab_reason = 'Lab job, mud and active identities must match this run'
                elif 'cement_operator' in lop and (admission['status'] != 'SOURCE_ADMITTED'
                        or digest(lop['cement_operator']) != digest(cop)):
                    lab_reason = 'Lab recipe requires the exact current source-admitted C02 operator'
                elif 'spacer_operator' in lop and (not spacer_admission
                        or spacer_admission['status'] != 'SOURCE_ADMITTED'
                        or digest(lop['spacer_operator']) != digest(fop)):
                    lab_reason = 'Spacer sample requires the exact current source-admitted configured C05 operator'
                elif widget_snapshot is not None and 'lab_confirmed' in widget_snapshot:
                    if (widget_snapshot.get('lab_on') is not True
                            or digest(lop.get('measurements')) != digest(widget_snapshot.get('measurements'))
                            or digest(lop.get('conditions', {})) != digest(widget_snapshot.get('conditions'))
                            or type(lop.get('confirmed', False)) is not bool
                            or lop.get('confirmed', False) != widget_snapshot['lab_confirmed']
                            or set(lop.get('measurements', {})) != set(widget_snapshot.get('measured_fluids', []))
                            or 'lab_lots' in widget_snapshot and digest(lop.get('lots',{}))!=digest(widget_snapshot['lab_lots'])):
                        lab_reason = 'Lab observations and confirmation must match the committed independent draft'
            try:
                if not lab_reason and name=='C08' and submitted['job_type']=='CMT PLUG WITH CT':
                    from narrative_source import request as narrative_request
                    ct_projection=narrative_request(submitted[key],'procedure')
                    result=compare(path,submitted[key],_current_reference=ct_projection)
                else:
                    result = ({'status':'INPUT_REJECTED','reason':lab_reason,'findings':[]} if lab_reason
                              else compare(path, submitted[key]))
            except (subprocess.TimeoutExpired, ValueError, OSError, KeyError, TypeError):
                if name!='C08':raise
                result={'status':'NOT_VERIFIABLE','findings':[],
                    'reason':'C08 source reference unavailable; no Summary comparison completed.'}
            results[name] = result
            if name == 'C06' and result['status']=='PARTIAL_FINDINGS_ONLY':
                source=result['reference'];geometry=source['reference']['geometry']
                claims=[f for f in result['findings'] if f['field']=='geometry.reference']
                if (source['source_sha']!=pins['source_sha'] or source['operator_input_sha256']!=digest(submitted[key])
                        or digest(source['reference']['hardware'])!=digest(submitted[key]['hardware'])
                        or len(claims)!=1 or claims[0]['result']!=geometry['status']
                        or geometry['status'] not in ('INFORMATIONAL','NOT_VERIFIABLE')):
                    raise Refusal('C06 source/input identity or informational geometry is unproved')
            if name == 'C07' and result['status'] == 'PARTIAL_FINDINGS_ONLY':
                source = result['reference']
                if (source['source_sha'] != pins['source_sha'] or source['operator_input_sha256'] != digest(submitted[key])
                        or source['reference']['template_sha256'] != pins['template_sha256']):
                    raise Refusal('C07 source/operator/template identity is unproved')
            if name == 'C05' and type(fop) is dict and fop.get(spacer_key) is not None:
                if result['status'] == 'PARTIAL_FINDINGS_ONLY' and not result['reference']['reference'].get('spacer_scope'):
                    source = result['reference']
                    if (source['source_sha'] != pins['source_sha'] or source['operator_input_sha256'] != digest(fop)
                            or not (source['reference'].get('spacer') or source['reference'].get('mud_system_spacer'))):
                        raise Refusal('C05 configured source identity is unproved')
                    spacer_admission = {'status': 'SOURCE_ADMITTED', 'reason': 'Original source accepted the exclusive Spacer configuration and applicable current review; physical comparison is separate',
                                        'operator_sha256': digest(fop)}
                else:
                    spacer_admission = {'status': 'INPUT_REJECTED', 'reason': 'Original C05 source rejected the configured formulation'}
            if result.get('source_document_sha256', sha256(original).hexdigest()) != sha256(original).hexdigest():
                raise Refusal('Adapter returned stale document evidence')
            availability[name] = result['status']
            if name=='C08':
                qualified=(result.get('reference') and result['status']=='PARTIAL_FINDINGS_ONLY' and any(
                    f.get('locator') is not None and f.get('result') in ('MATCH','DISCREPANCY') for f in result.get('findings',[])))
                if qualified:
                    source=result['reference']
                    if (source.get('source_sha')!=pins['source_sha'] or source.get('operator_input_sha256')!=digest(summary_operator)
                            or source.get('template_sha256')!=pins['template_sha256']):
                        raise Refusal('C08 source/operator/template identity drift')
                    completed.append(name)
                elif result['status']!='INPUT_REJECTED':availability[name]='NOT_VERIFIABLE: no source-backed Summary comparison completed.'
            elif name in ('C05','C06','C07') and result['status']=='PARTIAL_FINDINGS_ONLY':
                if any(f.get('locator') is not None and f.get('result') in ('MATCH','DISCREPANCY') for f in result.get('findings',[])):completed.append(name)
                else:availability[name]='NOT_VERIFIABLE: source reference admitted; no qualified '+('Lab' if name=='C07' else 'well' if name=='C06' else 'fluid')+' comparisons.'
            elif result['status']=='PARTIAL_FINDINGS_ONLY':completed.append(name)
        procedure = submitted.get('procedure')
        c09_status = BLOCKED['C09']; c09_operator_sha = None
        if widget_snapshot is not None and 'procedure' in widget_snapshot:
            expected, c09_status = procedure_input(submitted, widget_snapshot['procedure'], self.source_catalog,choices=self.current_hardware_choices(submitted['job_type'],(submitted.get('hardware') or {}).get('hardware',[])))
            if digest(expected) != digest(procedure):
                raise Refusal('C09 submitted operator does not match the committed independent draft')
        if procedure is not None:
            dependencies=[('C05','fluids'),('C06','hardware')]+([('C07','lab')] if submitted.get('lab') is not None else [])
            current=all(results.get(name,{}).get('status')=='PARTIAL_FINDINGS_ONLY'
                and results[name].get('reference',{}).get('source_sha')==pins['source_sha']
                and results[name]['reference'].get('operator_input_sha256')==digest(submitted.get(key))
                and not results[name]['reference'].get('reference',{}).get('spacer_scope')
                and (name!='C07' or name in completed or results[name]['reference']['reference'].get('mud_system_review',{}).get('status')=='ORIGINAL_SOURCE_REVIEW_ADMITTED') for name,key in dependencies)
            identity=admission['status']=='SOURCE_ADMITTED' and procedure_identity(submitted,procedure,self.source_catalog)
            choice=self.current_hardware_choices(submitted['job_type'],procedure['program']['hardware']) if identity else None
            if not identity:
                c09_status = 'NOT_RUN / NOT_VERIFIABLE: C09 requires matching, source-admitted independent cement/fluid/hardware inputs.'
            elif not current or not narrative_tokens(procedure['program'],choice,self.source_catalog['procedure']['manual_target']):
                c09_status='NOT_RUN / NOT_VERIFIABLE: C09 requires current source-admitted C05/C06/relevant C07 and purpose-scoped Hardware receipts.'
            else:
                from c09_procedure import compare_document as procedure_compare, stage_availability
                c09_operator_sha = digest(procedure)
                try:
                    if ct_projection is not None and digest(procedure)==ct_projection['operator_input_sha256']:
                        result=procedure_compare(path,procedure,_current_reference=ct_projection)
                    else:result = procedure_compare(path, procedure)
                except (subprocess.TimeoutExpired, ValueError, OSError, KeyError, TypeError):
                    result = {'status': 'NOT_VERIFIABLE', 'availability':stage_availability(procedure,{},[]),
                        'findings': [{'field': 'procedure_and_notes',
                        'locator': None, 'result': 'NOT_VERIFIABLE',
                        'reason': 'C09 source reference timed out, was unavailable or rejected; no Procedure/NOTES comparison is credited.'}]}
                for finding in result.get('findings', []):
                    if finding.get('field') == 'procedure_and_notes' and not finding.get('source_function'):
                        finding['reason'] = 'C09 source reference or physical narrative association is unproved; manual review required.'
                source = result.get('reference', {})
                if source and (source.get('source_sha') != pins['source_sha'] or source.get('operator_input_sha256') != c09_operator_sha):
                    raise Refusal('C09 source/operator identity drift')
                if result.get('source_document_sha256', sha256(original).hexdigest()) != sha256(original).hexdigest():
                    raise Refusal('C09 document identity drift')
                results['C09'] = result
                qualified = source and result['status']=='PARTIAL_FINDINGS_ONLY' and any(
                    f.get('locator') is not None and f.get('result') in ('MATCH', 'DISCREPANCY') for f in result.get('findings', []))
                c09_status = 'PARTIAL_FINDINGS_ONLY' if qualified else 'NOT_VERIFIABLE: no source-backed Procedure/NOTES comparison completed.'
                if qualified: completed.append('C09')
        availability['C09'] = c09_status
        if spacer_admission is not None:
            availability['Configured Standalone Spacer'] = spacer_admission['status'] + ': ' + spacer_admission['reason']
        if identities() != pins or safe_input(path) != original or digest(inputs) != input_sha:
            raise Refusal('Document, independent inputs or source changed during checking')
        # Optional unverified C09 does not erase independently valid adapters.
        rejected=any(r['status']!='PARTIAL_FINDINGS_ONLY' for name,r in results.items()
            if not(name in ('C08','C09','Cementing Program') and r['status']=='NOT_VERIFIABLE'))
        outcome=admission['status'] if admission['status'] in ('INPUT_INCOMPLETE','INPUT_REJECTED') else 'INPUT_REJECTED' if rejected else 'PARTIAL_FINDINGS_ONLY' if completed else 'CHECK_NOT_RUN'
        report = {'status': 'PARTIAL_FINDINGS_ONLY', 'run_outcome':outcome,'completed_adapters':completed,'document_sha256': sha256(original).hexdigest(),
            'operator_sha256': input_sha, 'pins': pins, 'results': results, 'availability': availability,
            'original_records': parsed['records'], 'docx_written': False, 'word_modified': False}
        report['rows'] = findings_table(results, parsed['records'])
        document = Document(BytesIO(original))
        for row in report['rows']:
            row['Message eligible'] = False
            loc = row['Judgments'][0]['finding'].get('locator')
            if loc is not None:
                try:
                    literal(document.element.body[loc['body_block']], document)
                except (ValueError, KeyError, IndexError):
                    row['Status'] += ' | UI: NOT_VERIFIABLE'
                    row['Reason/locator'] += ' Physical visibility is unproved; manual review required.'
                else: row['Message eligible'] = True
        report['receipt']={'run_id':uuid.uuid4().hex,'session_id':self.session_id,'revision':self.revision,
            'document_sha256':report['document_sha256'],'submission_sha256':input_sha,
            'inputs_snapshot':submitted,'widget_snapshot':widget_snapshot,
            'cement_operator_sha256':digest(cop) if cop is not None else None,
            'source_sha':pins['source_sha'],'cement_admission':admission,'cement_source_attempted':source_attempted,
            'C02_status':results.get('C03',{}).get('c02',{}).get('status','INPUT_REJECTED' if source_attempted else 'NOT_RUN'),
            'C03_status':results.get('C03',{}).get('status','INPUT_REJECTED' if source_attempted else 'NOT_RUN'),
            'C09_operator_sha256':c09_operator_sha, 'C09_status':c09_status,
            'C08_operator_sha256':digest(summary_operator) if summary_operator is not None else None,
            'C08_mode':('AUTOMATIC_SOURCE' if summary_automatic else 'INDEPENDENT_APPROVED_MANUAL_TEXT') if summary_operator is not None else 'NOT_SELECTED',
            'C08_status':availability.get('C08'),
            'C09_stage_availability':results.get('C09',{}).get('availability'),
            'sacks_findings':[f for f in results.get('C03',{}).get('c02',{}).get('findings',[]) if f['field']=='sacks']}
        if spacer_admission is not None:
            report['receipt']['standalone_spacer_admission'] = spacer_admission
        if 'C07' in results:
            lab_result = results['C07']
            report['receipt']['lab_admission'] = {
                'status': 'SOURCE_ADMITTED_PARTIAL_REFERENCE' if lab_result['status'] == 'PARTIAL_FINDINGS_ONLY' else 'INPUT_REJECTED',
                'operator_sha256': digest(submitted['lab']),
                'comparison_status':'QUALIFIED_PARTIAL_FINDINGS' if 'C07' in completed else 'NOT_VERIFIABLE',
                'payload_admitted_by_fluid': {fluid: item['payload_admitted'] for fluid, item in
                    lab_result.get('reference', {}).get('reference', {}).get('fluids', {}).items()}}
        if 'C06' in results:
            result=results['C06']
            report['receipt']['well_admission']={'status':'SOURCE_ADMITTED_PARTIAL_REFERENCE' if result['status']=='PARTIAL_FINDINGS_ONLY' else 'INPUT_REJECTED',
                'operator_sha256':digest(submitted['hardware']),
                'geometry_status':result.get('reference',{}).get('reference',{}).get('geometry',{}).get('status','NOT_RUN')}
        if submitted['job_type']=='CMT PLUG WITH CT':
            admitted=[(name,item.get('reference',{})) for name,item in results.items() if name in ('C08','C09')
                and (name!='C08' or item.get('source_reference_admitted') is True)
                and item.get('reference',{}).get('reference',{}).get('ct_admission',{}).get('state')=='ORIGINAL_SOURCE_GATE_ADMITTED']
            operational={'source_state':'NOT_VERIFIABLE','comparison_state':'NOT_VERIFIABLE',
                'reason':'Current confirmed independent CT report reference and qualified physical comparisons have not completed.'}
            if admitted:
                name,envelope=admitted[-1]
                operational={'source_state':'ORIGINAL_SOURCE_GATE_ADMITTED',
                    'comparison_state':'QUALIFIED_PARTIAL_FINDINGS' if name in completed else 'NOT_VERIFIABLE',
                    'operator_sha256':envelope['operator_input_sha256'],**envelope['reference']['ct_admission']}
            report['receipt']['ct_operational_admission']=operational
        report['message']=engineer_message(report)
        context=(widget_snapshot or {}).get('procedure',{})
        if (submitted['job_type']=='CMT PLUG WITH CT' and (context.get('selected') or context.get('automatic_summary')
                or submitted.get('procedure') is not None or summary_automatic)
                and report['receipt']['ct_operational_admission']['comparison_state']=='NOT_VERIFIABLE'):
            report['message']='CT operational report NOT_VERIFIABLE; current source admission and physical comparison remain incomplete.\n'+report['message']
        report['report_id']=report_identity(report);report['receipt']['report_id']=report['report_id']
        receipt_path=self.folder/('run-'+report['receipt']['run_id']+'.json')
        descriptor=exclusive_create(receipt_path)
        with os.fdopen(descriptor,'w') as out:json.dump(report,out,allow_nan=False)
        self.document=path
        self.result = report
        return report


def findings_table(results, records=()):
    """One physical claim row; retain all overlapping judgments and full originals."""
    findings = []
    for adapter, result in results.items():
        if adapter == 'C03':
            findings.extend(('C02', f) for f in result['c02']['findings'])
            for f in result['water_findings']:
                findings.append(('C03', dict(f, field='preparation_water_and_inferred_DV', result=f['status'],
                    raw_reported_text=f.get('raw_text'), source_rounded_expected={k: f.get(k) for k in
                        ('Pure Mix Water Required', 'Total Preparation Water Reported in Word', 'Dead Volume Included by Engineer')})))
            for f in result['gross_additive_findings']:
                findings.append(('C03', dict(f, field='gross_additive.'+f['material'], result=f['status'],
                    raw_reported_text=f.get('raw_text'), source_rounded_expected=f.get('conservative_source_display_range'))))
        else: findings.extend((adapter, f) for f in result.get('findings', []))
        if result.get('status') != 'PARTIAL_FINDINGS_ONLY':
            findings.append((adapter, {'field': 'adapter_admission', 'result': result.get('status', 'NOT_VERIFIABLE'),
                'reason': result.get('reason', 'Adapter did not produce supported findings')}))
    groups = OrderedDict(); signatures = set()
    from comparison_records import owner_excluded_hardware
    equipment_locators={digest(record['locator']) for record in records if owner_excluded_hardware(record)}
    def excluded(f):
        return owner_excluded_hardware(f) or digest(f.get('locator')) in equipment_locators or f.get('section') == 'excluded' or str(f.get('reported_state', '')).startswith('EXCLUDED') or 'iod' in str(f.get('field', '')).lower().split('.')
    for adapter, f in findings:
        if excluded(f): continue
        signature = digest([adapter, f])
        if signature in signatures: continue
        signatures.add(signature)
        loc = f.get('locator')
        # The enclosing report is bound to one immutable document. Some accepted
        # findings carry the document SHA only on their parent result.
        key = digest(loc) if loc is not None else digest([adapter, f.get('field'), signature])
        groups.setdefault(key, []).append({'adapter': adapter, 'finding': f})
    mapped = {digest(j['finding'].get('locator')) for judgments in groups.values() for j in judgments if j['finding'].get('locator') is not None}
    for record in records:
        if excluded(record) or digest(record['locator']) in mapped: continue
        groups['raw:'+str(record['source_order'])] = [{'adapter': 'C01R', 'finding': dict(record,
            field=record.get('printed_label') or 'unmapped_claim', result='UNIMPLEMENTED',
            raw_reported_text=record['raw_text'], reason='Unmapped original structural claim; no executed adapter verified it')}]
    rows = []
    for judgments in groups.values():
        def values(key): return ' | '.join(dict.fromkeys(ascii_text(j['finding'].get(key)) for j in judgments))
        first = judgments[0]['finding']
        provenance=[{'adapter':j['adapter'],'source_function':j['finding'].get('source_function'),
            'source_sha':j['finding'].get('source_sha'),'document_sha256':j['finding'].get('source_document_sha256'),
            'independent_reference_sha256':j['finding'].get('independent_reference_sha256'),
            'job_type':j['finding'].get('job_type'),'unit':j['finding'].get('unit'),
            'full_precision_expected':j['finding'].get('full_precision_expected'),
            'granularity':'READ_ONLY_SOURCE_PARAGRAPH' if j['adapter']=='C08' and j['finding'].get('block_proof') else
                'READ_ONLY_SOURCE_PLACEMENT' if j['finding'].get('reference_kind')=='SOURCE_REPORT_PLACEMENT' else
                'READ_ONLY_LITERAL_ATOM' if j['finding'].get('atom_proof') else
                'UNPROVED_LITERAL_ATOM' if j['finding'].get('read_only') else 'WHOLE_PARAGRAPH_OR_SEQUENCE',
            'atom_proof':j['finding'].get('atom_proof'),
            'block_proof':j['finding'].get('block_proof')} for j in judgments if j['adapter'] in ('C08','C09')]
        rows.append({'Section': values('section'), 'Fluid/Slurry': ' | '.join(dict.fromkeys(ascii_text(j['finding'].get('fluid') or j['finding'].get('slurry') or j['finding'].get('association')) for j in judgments)),
            'Field': values('field'), 'Word value': values('raw_reported_text'),
            'Expected/source value': ' | '.join(dict.fromkeys(ascii_text(j['finding'].get('source_rounded_expected', j['finding'].get('source_wording'))) for j in judgments)),
            'Delta/tolerance': ' | '.join(dict.fromkeys(ascii_text({'delta': j['finding'].get('delta'), 'tolerance': j['finding'].get('tolerance')}) for j in judgments)),
            'Status': ' | '.join(j['adapter']+': '+str(j['finding'].get('result', 'NOT_VERIFIABLE')) for j in judgments),
            'Reason/locator': values('reason')+' '+ascii_text(first.get('locator'))+(
                ' Source/physical evidence: '+ascii_text(provenance) if provenance else ''), 'Judgments': judgments})
    return rows


def engineer_message(report):
    if not isinstance(report,dict):
        return 'NOT_VERIFIABLE: a run-bound report is required; review unverified/manual findings.'
    from comparison_records import owner_excluded_hardware
    rows=[row for row in report['rows'] if not any(owner_excluded_hardware(j['finding']) for j in row['Judgments'])];outcome=report['run_outcome']
    if outcome=='CHECK_NOT_RUN':
        return 'CHECK_NOT_RUN: no comparison adapter completed. Supply independent inputs and run the check. Unverified items remain.'
    if outcome=='INPUT_INCOMPLETE':
        return 'INPUT_INCOMPLETE: active cement was not checked. Complete the independent formulation and resubmit. Findings from any unrelated completed checks remain partial.'
    if outcome=='INPUT_REJECTED':
        return 'INPUT_REJECTED: one or more submitted references were rejected. Correct independent inputs and resubmit. Any completed findings remain partial.'
    completed=set(report.get('completed_adapters',[]))
    if not completed:
        return 'CHECK_NOT_RUN: no comparison adapter completed. Supply independent inputs and run the check. Unverified items remain.'
    flagged=[row for row in rows if any(j['adapter'] in completed and
        j['finding'].get('result')=='DISCREPANCY' for j in row['Judgments'])]
    proven = []
    for row in flagged:
        if not row.get('Message eligible', False): continue
        judgments = row['Judgments']; findings = [j['finding'] for j in judgments]
        if any(j['adapter'] in ('C08','C09') or j['finding'].get('read_only') for j in judgments):continue
        if not all(f.get('result') == 'DISCREPANCY' and f.get('locator') is not None
                and f.get('source_rounded_expected') is not None for f in findings): continue
        expected = {ascii_text(f['source_rounded_expected']) for f in findings}
        if len(expected) != 1 or any(j['adapter'] in ('C03', 'C01R') for j in judgments): continue
        value = next(iter(expected)); unit = ascii_text(findings[0].get('unit'))
        proven.append(f"- {row['Fluid/Slurry']} {row['Field']}: expected {value} {unit}.".strip())
    if not proven:
        if flagged:
            return 'The findings table flags discrepancies requiring manual review.\nNo exact replacement is suggested; confirm physical visibility, source evidence and overlapping judgments in the table. Unverified items remain. This is a partial check.'
        if 'C07' in report.get('results',{}) and 'C07' not in completed:
            return 'Lab comparison NOT_VERIFIABLE: no qualified Lab claims were checked. Other completed findings remain partial; review the findings table.'
        return 'No discrepancies detected in checks completed.\nUnverified and manual-review items remain; review the findings table. This is a partial check.'
    return 'Your program contains the following discrepancies:\n'+'\n'.join(proven[:5])+(
        '\nAdditional discrepancies are listed in the findings table.' if len(proven) > 5 else '')+(
        '\nAdditional table-flagged discrepancies require manual review; no exact replacements are suggested for those items.' if len(flagged)>len(proven) else '')+'\nUnverified and manual-review items are listed separately in the table. This is a partial check.'


if __name__ == '__main__' and sys.argv[1:] == ['--catalog']:
    identities()
    from engineering_source import install_audit, HARDWARE_FIELDS
    from c02_engine import verify_source, SNAPSHOT
    install_audit(); verify_source(); sys.path.insert(0, str(SNAPSHOT))
    import materials_db as db
    import project_state
    import standalone_spacer
    import engineering_tools, rheology
    import placement, well_profile, cement_chart_model
    from narrative_source import summary_reference
    stage_volume=json.loads(sys.stdin.read() or 'null')
    if stage_volume is not None:
        import ct_stages
        total=ct_stages.main_volume({'fluids_config':{'params':{'Main':{'volume':stage_volume}}}})
        implicit=False;counts=[]
        try:ct_stages.allocate_stages(total);implicit=True
        except ValueError:
            for count in (2,3):
                try:ct_stages.allocate_stages(total,count)
                except ValueError:continue
                counts.append(count)
        print(json.dumps({'job_type':db.CT_JOB,'main_volume':ct_stages.decimal_text(total),'implicit':implicit,'counts':counts},allow_nan=False));sys.exit(0)
    # These validators expose no public enum constants; read their locked literals.
    def choices(function, member):
        return next(list(c) for c in function.__code__.co_consts if isinstance(c, tuple) and member in c)
    print(json.dumps({'jobs': db.JOB_TYPES, 'order': db.HYDRAULIC_EXECUTION_ORDER,
        'cement_roles': db.CEMENT_FORMULATION_FLUIDS, 'cement_names': [name for name in db.CEMENT_SG_REFERENCE],
        'hardware_fields': HARDWARE_FIELDS, 'hardware_descriptions': db.HARDWARE_DESCRIPTIONS,
        'well': {'types':[v for v in choices(well_profile.validate_well_inputs,'Vertical') if v=='Vertical'],
            'geometry_version':well_profile.geometry_defaults()['version'], 'geothermal_version':well_profile.geothermal_defaults()['version'],
            'temperature_sources':[v for v in choices(well_profile.validate_well_inputs,'BHST') if v is not None],
            'chart_jobs':cement_chart_model.CHART_JOBS,
            'target_descriptions':{job:sorted(placement.target_descriptions(job)) for job in db.JOB_TYPES},
            'descriptions_by_job':{job:list(db.HARDWARE_DESCRIPTIONS)+sorted(placement.target_descriptions(job)-set(db.HARDWARE_DESCRIPTIONS)) if job==db.CT_JOB else list(db.HARDWARE_DESCRIPTIONS) for job in db.JOB_TYPES},
            'placement_fields':['job_type','target_row','manual_depth_m','chart_excess_mode',*(f for f,_,_ in placement.EXCESS_FIELDS),'host_row','tie_back_liner_lap_m']},
        'eligible': {job: {mud: project_state.available_fluid_types({'job_type': job, 'mud_type': mud}) for mud in ('WBM', 'OBM')} for job in db.JOB_TYPES},
        'spacer_systems':list(standalone_spacer.SPACER_SYSTEMS),
        'standalone_spacer': {'modes': list(standalone_spacer.MODES), 'dose_defaults':standalone_spacer.DEFAULT_DOSES,
            'tanks': {job: db.get_available_tanks(job) for job in db.JOB_TYPES}},
        'lab': {'roles': [*db.PHASE7_LAB_FLUIDS, 'Spacer'], 'ordinary_roles': list(db.PLACEMENT_SLURRIES),
            'datasets': list(rheology.RHEOLOGY_DATASETS), 'rpm_order': list(rheology.RPM_ORDER),
            'thickening_fields': list(engineering_tools.THICKENING_TEST_FIELDS),
            'compressive_fields': engineering_tools.COMPRESSIVE_TEST_FIELDS},
        'procedure': {'jobs': [job for job in db.JOB_TYPES if cement_chart_model.CHART_JOBS.get(job) in ('casing','liner','tieback') or job in ('CMT PLUG','CMT SQUEEZE',db.CT_JOB)],
            'overlap_jobs':[job for job in db.JOB_TYPES if placement.summary_overlap_applies(job)],
            'roles': db.PLACEMENT_SLURRIES, 'tie_back_origins':placement.TIE_BACK_ORIGINS, 'squeeze_scopes':placement.SQUEEZE_SCOPES,
            'preflush_types':sorted(next(c for c in project_state.preflush_payload.__code__.co_consts if isinstance(c,frozenset) and 'Fresh Water Only' in c)), 'tanks': {job: db.get_available_tanks(job) for job in db.JOB_TYPES},
            'well_types': [v for v in choices(well_profile.validate_well_inputs, 'Vertical') if v is not None],
            'well_version': well_profile.geometry_defaults()['version'], 'summary_version': placement.SUMMARY_VERSION,
            'volume_bases': placement.VOLUME_BASES, 'top_modes': choices(summary_reference, 'Surface'),
            'manual_target': next(c for c in placement.target_depth.__code__.co_consts if c == '__manual__'),
            'excess_modes': choices(cement_chart_model.validate_chart_inputs, 'ignore'),
            'excess_fields': [(key, label) for key, label, _ in placement.EXCESS_FIELDS]}}, allow_nan=False))
