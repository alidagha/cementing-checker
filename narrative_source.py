"""Locked narrative invocation in Streamlit's isolated ScriptRunner, never live App state."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from engineering_source import ROOT, SNAPSHOT, install_audit
sys.path.insert(0, str(ROOT / 'c02'))
from c02_engine import SOURCE_SHA, read_json, verify_source, source_origin


def request(operator, action='summary', destination=None):
    if not SNAPSHOT.is_dir() or any((p/'.git').exists() for p in (ROOT, *ROOT.parents)):
        raise ValueError('Separate Git-free provisioned runtime required')
    environment=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMPDIR=str(ROOT/'tmp'),
        XDG_CACHE_HOME=str(ROOT/'cache'), XDG_CONFIG_HOME=str(ROOT/'cache/config'),
        MPLCONFIGDIR=str(ROOT/'cache/mpl'))
    process=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve())],
        input=json.dumps({'operator':operator,'action':action,'destination':destination},allow_nan=False),
        capture_output=True,text=True,cwd=ROOT,env=environment,timeout=90)
    if process.returncode:
        raise ValueError('Narrative subprocess failed: '+process.stderr[-400:])
    result=read_json(process.stdout)
    if 'error' in result:raise ValueError(result['error'])
    if result['source_sha']!=SOURCE_SHA:raise ValueError('Narrative source drift')
    return result


def manual_reference(operator):
    if not isinstance(operator,dict) or set(operator)!={'job_type','manual_summary'}:
        raise ValueError('Manual mode accepts only canonical job and independent approved summary reference')
    item=operator['manual_summary']
    if not isinstance(item,dict) or set(item)!={'text','approval_reference','text_sha256'}:
        raise ValueError('Explicit independently approved text, provenance and digest required')
    if not isinstance(item['text'],str) or not item['text'].strip() or not isinstance(item['approval_reference'],str) or not item['approval_reference'].strip():
        raise ValueError('Missing independent manual approval reference')
    if hashlib.sha256(item['text'].encode()).hexdigest()!=item['text_sha256']:
        raise ValueError('Independent approved summary SHA drift')
    # Canonical job validation stays at the verified source boundary.
    from c02_engine import verify_source, SNAPSHOT
    verify_source()
    import sys
    sys.path.insert(0,str(SNAPSHOT))
    import materials_db
    if operator['job_type'] not in materials_db.JOB_TYPES:raise ValueError('Unknown canonical job')
    return {'text':item['text'],'kind':'INDEPENDENT_APPROVED_MANUAL_TEXT',
        'function':'Independent approved text; manual authority project_state.py:sync_report_text (not invoked)',
        'approval_reference':item['approval_reference'],'text_sha256':item['text_sha256'],'cement_calls':[]}



def summary_reference(operator):
    """Independent canonical facts; no approval/cache/signature fields accepted."""
    import pandas as pd
    import materials_db as db
    import engineering_tools as eng
    import placement
    import phase_10_procedure as report
    from engineering_source import fluid_reference, well_reference
    from c02_engine import reference as cement_reference
    if isinstance(operator,dict) and 'manual_summary' in operator:return manual_reference(operator)
    required={'job_type','fluids','hardware','placement_config','cement_operator','tops',
        'executive_summary_config','geo_md'}
    if not isinstance(operator,dict) or not required<=set(operator) or set(operator)-required-{'mud_type','preflush_config','standalone_spacer'}:
        raise ValueError('Explicit independent narrative fields required; no state/approval flags')
    job=operator['job_type']
    if job not in db.JOB_TYPES:raise ValueError('Unknown canonical job')
    if job==db.CT_JOB:raise ValueError('CT source admission requires a complete independent CT project; unsupported here')
    depth=operator['geo_md']
    if isinstance(depth,bool) or not isinstance(depth,(int,float)):
        raise ValueError('Independent measured depth required')
    eng.require_nonnegative_number(depth,'MD')
    # Existing adapters execute genuine validation/calculation authorities.
    f=fluid_reference({k:operator[k] for k in ('job_type','fluids','mud_type','preflush_config','standalone_spacer') if k in operator})
    well=well_reference({k:operator[k] for k in ('job_type','hardware','placement_config')})
    scopes=well['source_hardware_token_scopes']
    pc=operator['placement_config']
    if (pc.get('target_row')!='__manual__' and pc.get('target_row') not in scopes['target']
            or pc.get('host_row') is not None and pc['host_row'] not in scopes['host']
            or 'TIE BACK' in job and pc.get('host_row') not in scopes['host']):
        raise ValueError('Current unique source target/host token required')
    cement=operator['cement_operator']
    if cement.get('job_type')!=job or cement.get('active_fluids')!=f['order']:
        raise ValueError('Independent cement/fluid identities disagree')
    trace=sys.gettrace()
    try:c=cement_reference(cement)
    finally:sys.settrace(trace)
    cement_roles=list(c['slurries'])
    active=[n for n in cement_roles if n in db.PLACEMENT_SLURRIES]
    if not active or set(cement_roles)!=(set(f['order']) & set(db.CEMENT_FORMULATION_FLUIDS)) or set(operator['tops'])!=set(active):
        raise ValueError('Exact active cement recipes and separate placement tops required')
    for name in cement_roles:
        item=cement['slurries'][name];fluid=operator['fluids'][name]
        if json.dumps(item['client_volume_bbl'])!=json.dumps(fluid['volume']) or json.dumps(item['density_pcf'])!=json.dumps(fluid['density']):
            raise ValueError('Crossed independent cement volume/density')
    for name in active:
        item=cement['slurries'][name];fluid=operator['fluids'][name]
        if json.dumps(item['client_volume_bbl'])!=json.dumps(fluid['volume']) or json.dumps(item['density_pcf'])!=json.dumps(fluid['density']):
            raise ValueError('Crossed independent cement volume/density')
        top=operator['tops'][name]
        if not isinstance(top,dict) or set(top)!={'top_job_type','top_mode','top_depth'} or top['top_job_type']!=job:
            raise ValueError('Explicit job-scoped top mode/depth required')
        if top['top_mode'] not in ('Surface','Depth (m MD)'):
            raise ValueError('Unproved top mode')
        if top['top_mode']=='Surface' and top['top_depth']!=0:
            raise ValueError('Contradictory independent surface top')
        if isinstance(top['top_depth'],bool) or not isinstance(top['top_depth'],(int,float)):
            raise ValueError('Explicit numeric top depth required')
        eng.require_nonnegative_number(top['top_depth'],'Top depth')
    hw=pd.DataFrame(operator['hardware']);pc=operator['placement_config']
    target=placement.target_depth(hw,job,pc)
    intervals=placement.slurry_intervals(hw,job,pc,active,operator['tops'],f['fluids'])
    if target is None or set(intervals)!=set(active) or any(v.get('issue') or v['top_depth'] is None or v['bottom_depth'] is None for v in intervals.values()):
        raise ValueError('Independent target/placement incomplete')
    config=operator['executive_summary_config'];placement.validate_executive_summary_config(config)
    if config['job_type']!=job or set(config.get('per_slurry',{}))!=set(active) or 'placement_context_rows' not in config:
        raise ValueError('Explicit current summary metadata and per-slurry basis required')
    for name,record in config['per_slurry'].items():
        if 'volume_basis' not in record:raise ValueError('Independent volume basis required')
        if ('LNR' not in job and any(k in record for k in ('wet_stands','wet_inside_host_row'))
                or ('LNR' not in job or 'TIE BACK' in job) and any(k in record for k in ('liner_lap_m','liner_lap_host_row'))):
            raise ValueError('Qualifier not applicable to current source job')
        for key in ('wet_inside_host_row','liner_lap_host_row'):
            if key in record and record[key] not in scopes['host']:
                raise ValueError('Unproved qualifier hardware token')
        for number,host in (('wet_stands','wet_inside_host_row'),('liner_lap_m','liner_lap_host_row')):
            if (number in record)!=(host in record) or record.get(host) and record.get(number) is None:
                raise ValueError('Qualifier quantity requires its own independent source host')
    if len(config['placement_context_rows'])!=len(set(config['placement_context_rows'])) or any(k not in scopes['summary_context'] for k in config['placement_context_rows']):
        raise ValueError('Unproved summary context row')
    if 'TIE BACK' in job and 'tie_back_origin' not in config:raise ValueError('Independent tie-back origin required')
    if 'SQUEEZE' in job and 'squeeze_scope' not in config:raise ValueError('Independent squeeze scope required')
    if 'SQUEEZE' in job and config['squeeze_scope'] and not config.get('squeeze_context_row') and pc.get('target_row')=='__manual__':
        raise ValueError('Independent squeeze source context required')
    if config.get('squeeze_context_row') and config['squeeze_context_row'] not in scopes['summary_context']:
        raise ValueError('Unproved squeeze hardware token')
    if 'SQUEEZE' in job and config['squeeze_scope']:
        # The original generator otherwise silently falls back to generic text
        # or prints a pandas missing-size label for an explicitly selected scope.
        from installed_geometry import positive_size
        row=(placement.hardware_row_metadata(hw,config['squeeze_context_row'])
            if config.get('squeeze_context_row') else placement.target_row_metadata(hw,job,pc))
        if not row:raise ValueError('Independent selected Squeeze size context required')
        positive_size(row['size'])
    additives={n:pd.DataFrame(c['slurries'][n]['operator_additives']) for n in active}
    text=report.generate_executive_summary(job,f['fluids'],f['order'],additives,hw,depth,
        operator['tops'],pc,config)
    if '[' in text or '....' in text or 'None' in text:
        raise ValueError('Source retains incomplete/unsupported narrative context')
    return {'text':text,'kind':'LOCKED_SOURCE_FROM_INDEPENDENT_INPUTS',
        'function':'phase_10_procedure.py:generate_executive_summary','placement':intervals,
        'target_depth_m':target,'fluid_order':f['order'],'cement_calls':c['source_calls']}


def invoke(payload):
    """AppTest owns the real ScriptRunner context; no source gate/state is patched."""
    from tools.provision import verify_candidate
    verify_candidate(ROOT);verify_source()
    if payload['action'] not in ('summary','render_summary','procedure','render_procedure'):
        raise ValueError('Unknown narrative action')
    before=json.dumps(payload['operator'],sort_keys=True,allow_nan=False)
    from streamlit.testing.v1 import AppTest
    # Streamlit creates a fresh session. The script imports no App UI entrypoint.
    # Input is ordinary independent data, never serialized SessionState/approval caches.
    script='''
import json,sys,threading
from pathlib import Path
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx
from narrative_source import summary_reference, SNAPSHOT
from c02_engine import source_origin
sys.path.insert(0,str(SNAPSHOT))
assert get_script_run_ctx() is not None
assert type(st.session_state).__module__=='streamlit.runtime.state.session_state_proxy'
calls=set();origins_cache={};procedure_roles={}
def trace(frame,event,arg):
    name=frame.f_code.co_filename
    if name not in origins_cache:origins_cache[name]=source_origin(name)
    if event=='call' and origins_cache[name] is not None:
        calls.add(Path(frame.f_code.co_filename).name+':'+frame.f_code.co_name)
    if event=='return' and origins_cache[name]==SNAPSHOT/'phase_10_procedure.py' and frame.f_code.co_name=='generate_official_procedure':
        local=frame.f_locals
        produced={**local.get('slurry_lines',{}),**local.get('spacer_lines',{})}
        produced.update({'Diesel':local.get('diesel_line'),'Pre Flush':local.get('pf_line')})
        for role,body in produced.items():
            if role in local.get('active_fluids',[]) and body and body in local.get('pump_lines',[]):
                procedure_roles[role]=body
    return trace
sys.settrace(trace)
try:
    if PROCEDURE:
        from c09_source import procedure_reference
        result=procedure_reference(json.loads(INPUT))
    else:
        result=summary_reference(json.loads(INPUT))
    result['source_calls']=sorted(calls | set(result.pop('cement_calls')))
    if PROCEDURE:result['procedure_role_bodies']=procedure_roles
    result['session_state_implementation']=type(st.session_state).__module__
    result['approval_flags_supplied']=False
    st.session_state['narrative_result']=result
finally:
    sys.settrace(None)
'''
    # Literal JSON only; no input is interpolated as executable Python.
    script='INPUT='+repr(before)+'\nPROCEDURE='+repr(payload['action'] in ('procedure','render_procedure'))+'\n'+script
    import tempfile
    descriptor, name=tempfile.mkstemp(dir=ROOT/'tmp',prefix='narrative-script-',suffix='.py')
    os.close(descriptor);script_path=Path(name)
    try:
        script_path.write_text(script)
        app=AppTest.from_file(script_path,default_timeout=60).run()
    finally:
        script_path.unlink()

    if app.exception:raise ValueError('Source narrative invocation rejected: '+str(app.exception[0].message))
    result=app.session_state['narrative_result']
    origins={}
    for path in SNAPSHOT.glob('*.py'):
        module=sys.modules.get(path.stem)
        if module is not None:
            if Path(module.__file__).resolve()!=path.resolve():raise ValueError('Non-snapshot source import')
            origins[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
    verify_candidate(ROOT);verify_source()
    if json.dumps(payload['operator'],sort_keys=True,allow_nan=False)!=before:raise ValueError('Operator input mutated')
    output={'source_sha':SOURCE_SHA,'reference':result,'source_module_sha256':origins,
        'template_sha256':hashlib.sha256((SNAPSHOT/'master_template.docx').read_bytes()).hexdigest(),
        'operator_input_sha256':hashlib.sha256(before.encode()).hexdigest()}
    if payload['action'] in ('procedure','render_procedure'):
        import tempfile
        from c09_procedure import render_reference
        folder=Path(tempfile.mkdtemp(dir=ROOT/'tmp',prefix='c09-reference-'))
        destination=Path(payload['destination']) if payload['action']=='render_procedure' else folder/'reference.docx'
        try:
            render_reference(result,destination)
        finally:
            # Absolute paths keep the existing write audit meaningful; shutil's
            # dir_fd-relative unlink would otherwise look outside tmp/cache.
            if payload['action']=='procedure' and destination.exists():destination.unlink()
            folder.rmdir()
    elif payload['action']=='render_summary':
        destination=Path(payload['destination']).absolute()
        if destination.suffix!='.docx' or not destination.is_relative_to(ROOT/'tmp') or destination.resolve()!=destination or destination.exists():
            raise ValueError('New synthetic fixture must stay in runtime/tmp')
        from docxtpl import DocxTemplate
        import phase_10_procedure as report
        template=DocxTemplate(str(SNAPSHOT/'master_template.docx'))
        context={'executive_summary':result['text'],'procedure_steps':[], 'slurries':[],
            'hardware':[],'well_data':{},'fluids_train':[], 'has_preflush':False,
            'has_spacer':False,'has_scavenger':False}
        template.render(report._escape_xml_special_chars(report._word_quantity_context(context)))
        template.save(str(destination))
    elif payload['action']!='summary':raise ValueError('Unknown narrative action')
    return output


if __name__=='__main__':
    sys.dont_write_bytecode=True
    install_audit()
    try:result=invoke(read_json(sys.stdin.read()))
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,OverflowError) as error:
        result={'error':str(error),'source_sha':SOURCE_SHA}
    print(json.dumps(result,allow_nan=False))
