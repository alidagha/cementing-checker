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
    ct=isinstance(operator,dict) and isinstance(operator.get('program'),dict) and operator['program'].get('job_type')=='CMT PLUG WITH CT'
    process=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve())],
        input=json.dumps({'operator':operator,'action':action,'destination':destination},allow_nan=False),
        capture_output=True,text=True,cwd=ROOT,env=environment,timeout=180 if ct else 90)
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
    if isinstance(operator,dict) and operator.get('program',{}).get('job_type')==db.CT_JOB:
        from c09_source import ct_reference
        return ct_reference(operator,summary_only=True)
    if isinstance(operator,dict) and 'manual_summary' in operator:return manual_reference(operator)
    required={'job_type','fluids','hardware','placement_config','cement_operator','tops',
        'executive_summary_config','geo_md'}
    if not isinstance(operator,dict) or not required<=set(operator) or set(operator)-required-{'mud_type','preflush_config','standalone_spacer','spacer_system_config','mud_density','mud_system_review'}:
        raise ValueError('Explicit independent narrative fields required; no state/approval flags')
    job=operator['job_type']
    if job not in db.JOB_TYPES:raise ValueError('Unknown canonical job')
    if job==db.CT_JOB:
        import streamlit as st
        import project_state
        project_state.require_ct_report_implementation(st.session_state,job)
    depth=operator['geo_md']
    if isinstance(depth,bool) or not isinstance(depth,(int,float)):
        raise ValueError('Independent measured depth required')
    eng.require_nonnegative_number(depth,'MD')
    # Existing adapters execute genuine validation/calculation authorities.
    f=fluid_reference({k:operator[k] for k in ('job_type','fluids','mud_type','preflush_config','standalone_spacer','spacer_system_config','mud_density','mud_system_review') if k in operator})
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
        if not isinstance(top,dict) or not {'top_job_type','top_mode','top_depth'}<=set(top) or set(top)-{'top_job_type','top_mode','top_depth','report_bottom_depth'} or top['top_job_type']!=job:
            raise ValueError('Explicit job-scoped top mode/depth required')
        if top['top_mode'] not in ('Surface','Depth (m MD)'):
            raise ValueError('Unproved top mode')
        if top['top_mode']=='Surface' and top['top_depth']!=0:
            raise ValueError('Contradictory independent surface top')
        if isinstance(top['top_depth'],bool) or not isinstance(top['top_depth'],(int,float)):
            raise ValueError('Explicit numeric top depth required')
        eng.require_nonnegative_number(top['top_depth'],'Top depth')
        if 'report_bottom_depth' in top:
            if type(top['report_bottom_depth']) not in (int,float):raise ValueError('Independent numeric Word Bottom override required')
            eng.require_nonnegative_number(top['report_bottom_depth'],'Word Bottom override')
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
        if 'overlap_m' in record and not placement.summary_overlap_applies(job):
            raise ValueError('Overlap not applicable to current source job')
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
    printed={}
    for role,interval in intervals.items():
        fields=report._attach_placement_fields({'name':role},operator['tops'][role],hw,job,pc,interval=interval,summary_config=config)
        printed[role]={k:fields[k] for k in ('top','bottom','excess_oh','excess_csg')}
    return {'text':text,'kind':'LOCKED_SOURCE_FROM_INDEPENDENT_INPUTS','printed_placement':printed,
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
import json,sys,threading,ast
from pathlib import Path
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx
from narrative_source import summary_reference, SNAPSHOT
from c02_engine import source_origin
sys.path.insert(0,str(SNAPSHOT))
assert get_script_run_ctx() is not None
assert type(st.session_state).__module__=='streamlit.runtime.state.session_state_proxy'
calls=set();origins_cache={};procedure_roles={};note_values={};placement_values={}
ct_node=next(n for n in ast.parse((SNAPSHOT/'phase_10_procedure.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='_ct_procedure')
ct_pump_line=next(n.lineno for n in ast.walk(ct_node) if isinstance(n,ast.Expr) and ast.unparse(n)=='lines.append(sc.next(instruction))')
note_node=next(n for n in ast.parse((SNAPSHOT/'phase_10_procedure.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='build_ordered_notes')
pump_rounding_line=next(n.lineno for n in ast.walk(note_node) if isinstance(n,ast.Assign) and isinstance(n.value,ast.JoinedStr) and any(isinstance(t,ast.Name) and t.id=='reported_pump_time' for t in n.targets))
def trace(frame,event,arg):
    name=frame.f_code.co_filename
    if name not in origins_cache:origins_cache[name]=source_origin(name)
    if origins_cache[name] is None:return None
    if event=='call':
        calls.add(Path(frame.f_code.co_filename).name+':'+frame.f_code.co_name)
        # Only the original CT instruction append needs a line event. Keep
        # original source call/return evidence without tracing library lines.
        frame.f_trace_lines=(origins_cache[name]==SNAPSHOT/'phase_10_procedure.py' and frame.f_code.co_name=='_ct_procedure')
    if (event=='call' and origins_cache[name]==SNAPSHOT/'engineering_tools.py' and frame.f_code.co_name=='round_half_up'
            and frame.f_back.f_code.co_name=='build_ordered_notes' and frame.f_back.f_lineno==pump_rounding_line):
        note_values['max_pumping_time']=frame.f_locals['val']
    if event=='line' and origins_cache[name]==SNAPSHOT/'phase_10_procedure.py' and frame.f_code.co_name=='_ct_procedure' and frame.f_lineno==ct_pump_line:
        procedure_roles[frame.f_locals['name']]=frame.f_locals['instruction']
    if event=='return' and origins_cache[name]==SNAPSHOT/'phase_10_procedure.py' and frame.f_code.co_name=='build_ordered_notes':
        note_values.setdefault('max_pumping_time',frame.f_locals.get('reported_pump_time'))
        note_values['roles']={r['name']:{'preparation_water':r.get('total_water_bbl'),'mixing_tank':r.get('mixing_tank'),
            'surface_hardened_hours':r.get('lab',{}).get('surface_hardened_hours')} for r in frame.f_locals['slurries_payload']}
    if event=='return' and origins_cache[name]==SNAPSHOT/'phase_10_procedure.py' and frame.f_code.co_name=='_attach_placement_fields':
        local=frame.f_locals;placement_values.setdefault(local['payload']['name'],{}).update(top=local['interval']['top_depth'],bottom=local['bottom_depth'])
    if event=='return' and origins_cache[name]==SNAPSHOT/'placement.py' and frame.f_code.co_name=='resolve_report_excess' and frame.f_locals.get('slurry') is not None:
        placement_values.setdefault(frame.f_locals['slurry'],{}).update(arg)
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
    result['source_calls']=sorted(calls | set(result.pop('cement_calls')) | set(st.session_state.get('_checker_narrative_calls',[])))
    if PROCEDURE:result['procedure_role_bodies']=procedure_roles
    result['note_source_values']=note_values
    result['placement_source_values']=placement_values
    result['session_state_implementation']=type(st.session_state).__module__
    result['approval_flags_supplied']=False
    st.session_state['narrative_result']=result
finally:
    sys.settrace(None)
    if '_checker_ct_input' in st.session_state:st.session_state['_checker_narrative_calls']=sorted(calls | set(st.session_state.get('_checker_narrative_calls',[])))
'''
    # Literal JSON only; no input is interpolated as executable Python.
    script='INPUT='+repr(before)+'\nPROCEDURE='+repr(payload['action'] in ('procedure','render_procedure'))+'\n'+script
    import tempfile
    descriptor, name=tempfile.mkstemp(dir=ROOT/'tmp',prefix='narrative-script-',suffix='.py')
    os.close(descriptor);script_path=Path(name)
    try:
        script_path.write_text(script)
        ct=payload['operator'].get('program',{}).get('job_type')=='CMT PLUG WITH CT'
        app=AppTest.from_file(script_path,default_timeout=120 if ct else 60).run()
        if payload['operator'].get('program',{}).get('job_type')=='CMT PLUG WITH CT':
            if payload['operator'].get('ct_context',{}).get('lab',{}).get('confirmed') is not True:
                raise ValueError('CT requires explicit independent current Lab confirmation')
            mud_system='spacer_system_config' in payload['operator']['program']
            synced=False
            for transition in range(5 if mud_system else 3):
                if app.exception or 'narrative_result' in app.session_state:break
                if mud_system:
                    main_reviewed=app.session_state['lab_qc_params']['Main'].get('reviewed') is True
                    sync=[b for b in app.button if b.label=='Sync With Phase V' and not b.disabled]
                    confirm=[b for b in app.button if b.label=='Confirm Measured Lab Results' and not b.disabled
                        and ('_mud_system_' in b.key)==main_reviewed]
                    if not main_reviewed and sync and not synced:
                        if len(sync)!=1:raise ValueError('Unique original CT Main synchronization required')
                        synced=True;app=sync[0].click().run()
                    else:
                        if len(confirm)!=1:raise ValueError('Unique current original CT Main/Mud System confirmation required')
                        app=confirm[0].click().run()
                    continue
                confirm=[b for b in app.button if b.label=='Confirm Measured Lab Results']
                if len(confirm)!=1:raise ValueError('Original CT Phase VII confirmation control unavailable')
                if confirm[0].disabled:
                    sync=[b for b in app.button if b.label=='Sync With Phase V' and not b.disabled]
                    if len(sync)!=1:raise ValueError('Original CT Phase VII confirmation is disabled')
                    app=sync[0].click().run()
                else:app=confirm[0].click().run()
            if not app.exception and 'narrative_result' not in app.session_state:
                raise ValueError('Original CT Phase VII transition did not produce a current source reference')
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
        if result.get('context_is_escaped'):
            template.render(report._word_quantity_context(result.pop('context')))
        else:template.render(report._escape_xml_special_chars(report._word_quantity_context(context)))
        template.save(str(destination))
    elif payload['action']=='summary':result.pop('context',None)
    else:raise ValueError('Unknown narrative action')
    return output


if __name__=='__main__':
    sys.dont_write_bytecode=True
    install_audit()
    try:result=invoke(read_json(sys.stdin.read()))
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,OverflowError) as error:
        result={'error':str(error),'source_sha':SOURCE_SHA}
    print(json.dumps(result,allow_nan=False))
