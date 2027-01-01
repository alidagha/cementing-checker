"""Owned draft revisions invoking the frozen App; no comparison or export authority.

Reads independent canonical inputs and immutable original/check identities. Writes
only in-memory revision state and private subprocess temporary files. Consumes the
existing source proof, project decoder, native preparation and Lab recipe builders.
No persistence, UI, corrected-copy, measured-review or Word delivery API is owned.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading

from comparison_records import ROOT
from engineering_source import SNAPSHOT
from c02_engine import SOURCE_SHA, read_json
from golden_source import validate_project

# A admits the ordinary native slice. Other source modes require B's admission.
FIELDS = {'job_type', 'well_data', 'mud_density', 'bhct', 'well_geometry',
          'geothermal_config', 'fluids_config', 'cement_params',
          'cement_additives_dfs', 'preflush_config', 'lab_qc_params'}
SCHEMAS = {
    'fluids_config': {'active', 'params'},
    'fluid': {'volume', 'density', 'pump_rate', 'material_name'},
    'cement': {'auto_calc', 'base_cement', 'cmt_sg', 'cmt_sg_source',
               'dead_vol', 'tank_name'},
    'additive': {'Material Type', 'Name', 'Physical State', 'Mix Method',
                 'User Input', 'Density'},
    'preflush_config': {'type', 'dead_vol'},
}


def encoded(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def fields(value, allowed):
    if type(value) is not dict or set(value) - allowed:
        raise ValueError('Unknown or malformed independent input fields')


def admit(project):
    """Closed input surface; original App validates values and applicability."""
    encoded(project)  # Reject nonfinite or non-JSON values before subprocess.
    fields(project, FIELDS)
    validate_project(project)
    fields(project.get('well_data'), {'mud_type'})
    if 'well_geometry' in project:
        fields(project['well_geometry'], {'version', 'type', 'td_m'})
    if 'geothermal_config' in project:
        fields(project['geothermal_config'], {'version', 'source', 'surface_temp', 'value'})
    measurements = project.get('lab_qc_params', {})
    if type(measurements) is not dict:
        raise ValueError('Measurement drafts must be role records')
    for measurement in measurements.values():
        fields(measurement, {'free_water', 'free_water_45', 'api_fl', 'surface_hardened_hours'})
    for name in ('fluids_config', 'cement_params', 'cement_additives_dfs'):
        if name not in project:
            raise ValueError('Explicit fluid train and cement input maps required')
    fields(project['fluids_config'], SCHEMAS['fluids_config'])
    active = project['fluids_config'].get('active')
    if type(active) is not list or not active or len(set(active)) != len(active):
        raise ValueError('Unique explicit active fluid identities required')
    if set(project['fluids_config'].get('params', {})) != set(active):
        raise ValueError('Exactly current active fluid input records required')
    fields(project['fluids_config']['params'], set(active))
    fields(project['cement_params'], set(active))
    fields(project['cement_additives_dfs'], set(active))
    for values in project['fluids_config']['params'].values():
        fields(values, SCHEMAS['fluid'])
        for key in ('volume', 'density'):
            if type(values.get(key)) not in (int, float):
                raise ValueError('Typed independent volume and target density required')
    for values in project['cement_params'].values():
        fields(values, SCHEMAS['cement'])
        if values.get('auto_calc') is not True:
            raise ValueError('Revision A requires native automatic formulation')
        if type(values.get('dead_vol')) not in (int, float):
            raise ValueError('Explicit independent preparation dead volume required')
    for rows in project['cement_additives_dfs'].values():
        if type(rows) is not list:
            raise ValueError('Independent additive rows required')
        names = []
        for row in rows:
            fields(row, SCHEMAS['additive'])
            names.append((row.get('Material Type'), row.get('Name')))
        if len(set(names)) != len(names):
            raise ValueError('Duplicate material identity')
    if 'preflush_config' in project:
        fields(project['preflush_config'], SCHEMAS['preflush_config'])
        if type(project['preflush_config'].get('dead_vol')) not in (int, float):
            raise ValueError('Explicit independent Pre Flush dead volume required')


def calculate(project):
    admit(project)
    if not SNAPSHOT.is_dir() or any((p/'.git').exists() for p in (ROOT, *ROOT.parents)):
        raise ValueError('Separate provisioned Git-free runtime required')
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMPDIR=str(ROOT/'tmp'),
               XDG_CACHE_HOME=str(ROOT/'cache'), XDG_CONFIG_HOME=str(ROOT/'cache/config'),
               MPLCONFIGDIR=str(ROOT/'cache/mpl'))
    result = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve())],
                            input=encoded(project), capture_output=True, text=True,
                            cwd=ROOT, env=env, timeout=120)
    if result.returncode:
        raise ValueError('Native revision worker failed')
    output = read_json(result.stdout)
    if 'error' in output:
        raise ValueError(output['error'])
    if output.get('source_sha') != SOURCE_SHA or output.get('input_sha256') != digest(project):
        raise ValueError('Native revision provenance mismatch')
    return output


class Revision:
    """Atomic replacement of a complete owned input draft, with optimistic parent."""
    def __init__(self, original, independent, check_receipt):
        if type(original) is not bytes or not original:
            raise ValueError('Immutable original document bytes required')
        self._lock = threading.RLock()
        self._owner = secrets.token_hex(32)
        self._original = original
        self._baseline = deepcopy(independent)
        self._check = deepcopy(check_receipt)
        self._current = None
        self._commit(independent, None)

    @property
    def owner(self):
        return self._owner

    @property
    def head(self):
        with self._lock:
            return self._current['revision']

    def _commit(self, project, parent):
        candidate = deepcopy(project)
        result = calculate(candidate)
        self._current = {
            'schema': 'fluid-revision.1', 'status': 'DRAFT',
            'revision': secrets.token_hex(32), 'parent': parent,
            'source_sha': SOURCE_SHA, 'input_sha256': digest(candidate),
            'original_sha256': hashlib.sha256(self._original).hexdigest(),
            'baseline_sha256': digest(self._baseline),
            'check_receipt_sha256': digest(self._check),
            'inputs': candidate, 'source': result,
            'lab_review': 'REVIEW_REQUIRED', 'word_generated': False,
        }
        self._seal = digest(self._current)

    def current(self, owner, revision):
        with self._lock:
            if owner != self._owner or revision != self._current['revision']:
                raise ValueError('Foreign owner or stale revision')
            if (digest(self._current) != self._seal
                    or digest(self._baseline) != self._current['baseline_sha256']
                    or digest(self._check) != self._current['check_receipt_sha256']
                    or hashlib.sha256(self._original).hexdigest() != self._current['original_sha256']):
                raise ValueError('Revision or immutable baseline drift')
            return deepcopy(self._current)

    def revise(self, owner, parent, project):
        with self._lock:
            self.current(owner, parent)
            self._commit(project, parent)
            return deepcopy(self._current)


def native(project):
    """Only subprocess entry uses App imports and real preparation dependencies."""
    from tools.provision import verify_candidate
    from tools.ci import source_proof
    verify_candidate(ROOT)
    proof = source_proof(ROOT)
    sys.path.insert(0, str(SNAPSHOT))
    import pandas as pd
    import materials_db as db
    import project_io
    import project_state as ps
    import phase_5_cement as cement
    import phase_7_lab as lab
    import pumping_simulation
    from phase_2_3_well_data import MUD_TYPES
    from streamlit.testing.v1 import AppTest
    import tempfile
    from c02_engine import source_origin

    calls = set()
    origins = {}
    def profile(frame, event, arg):
        if event != 'call':
            return
        filename = frame.f_code.co_filename
        if filename not in origins:
            origins[filename] = source_origin(filename)
        if origins[filename] is not None:
            calls.add(Path(filename).name + ':' + frame.f_code.co_name)
    sys.setprofile(profile)

    admit(project)
    if project.get('job_type') not in db.JOB_TYPES:
        raise ValueError('Unknown source job')
    if project['well_data'].get('mud_type') not in MUD_TYPES:
        raise ValueError('Explicit source mud type required')
    # Explicit scope until B supplies all-mode native input/review admission.
    if not project['job_type'].startswith('CSG '):
        raise ValueError('Revision A admits ordinary casing only')
    allowed = ps.available_fluid_types(project)
    active = project['fluids_config']['active']
    if any(name not in allowed or name not in (*db.PLACEMENT_SLURRIES, 'Pre Flush', 'Diesel')
           for name in active):
        raise ValueError('Role or mode outside admitted revision A slice')
    cement_roles = {name for name in active if name in db.PLACEMENT_SLURRIES}
    if set(project['cement_params']) != cement_roles or set(project['cement_additives_dfs']) != cement_roles:
        raise ValueError('Exact active cement inputs required')
    if 'Pre Flush' in active and 'preflush_config' not in project:
        raise ValueError('Independent Pre Flush configuration required')
    if 'Pre Flush' not in active and 'preflush_config' in project:
        raise ValueError('Inactive Pre Flush input')
    if set(project.get('lab_qc_params', {})) - set(active):
        raise ValueError('Inactive measurement draft')
    def decode(value):
        if isinstance(value, dict):
            if set(value) == {'revision_input_rows'}:
                return pd.DataFrame(value['revision_input_rows'],
                                    columns=[*cement.REQUIRED_ADDITIVE_COLUMNS, 'Density'])
            return {key: decode(item) for key, item in value.items()}
        return value
    serialized = deepcopy(project)
    serialized['cement_additives_dfs'] = {
        role: {'revision_input_rows': rows}
        for role, rows in serialized['cement_additives_dfs'].items()}
    state = project_io.decode_project(encoded(serialized).encode(), decode)
    project_io._validate_project(state)
    project_io.replace_project_state(state, deepcopy(state), digest(project))
    state[pumping_simulation.SIMULATION_PREFERENCE] = False
    # Native preparation owns dependency order; its incomplete issues are retained.
    issues = ps.prepare_calculations(state)
    if set(state.get('fluid_data', {})) != set(active):
        raise ValueError('Source fluid train could not be calculated: '+str(issues))
    if 'Pre Flush' in active and state.get('preflush_calc') is None:
        raise ValueError('Source Pre Flush formulation could not be calculated: '+str(issues))
    slurries = {}
    for role in cement_roles:
        if 'cement_calc_'+role not in state:
            raise ValueError('Source formulation could not be calculated: '+str(issues))
        p = state['cement_params'][role]
        grid = lab.build_lab_df_from_phase5(
            state['cement_additives_dfs'][role], base_cement=p['base_cement'],
            slurry_weight_pcf=state['fluid_data'][role]['effective_density'],
            slurry_volume_bbl=state['fluid_data'][role]['volume'],
            cmt_sg=p['cmt_sg'], recalculate_mass=True)
        slurries[role] = {'parameters': p,
            'blend': state['cement_blend_'+role].to_dict('records'),
            'additives': state['cement_calc_'+role].to_dict('records'),
            'preparation_note': state['cement_note_'+role],
            'lab_recipe': grid.to_dict('records')}
    # Real default report gate, without calling a renderer or writing a Word.
    folder = Path(tempfile.mkdtemp(dir=ROOT/'tmp', prefix='revision-gate-'))
    script = folder/'invoke.py'
    script.write_text(
        'import sys,json\nimport streamlit as st\n'
        'from fluid_revision import SNAPSHOT\nsys.path.insert(0,str(SNAPSHOT))\n'
        'import pandas as pd\nimport phase_5_cement as cement\n'
        'import pumping_simulation\nimport phase_10_procedure as report\n'
        'data=json.loads('+repr(encoded(project))+')\n'
        'data["cement_additives_dfs"]={k:pd.DataFrame(v,columns=[*cement.REQUIRED_ADDITIVE_COLUMNS,"Density"]) for k,v in data["cement_additives_dfs"].items()}\n'
        'st.session_state.update(data)\n'
        'st.session_state[pumping_simulation.SIMULATION_PREFERENCE]=False\n'
        'try:\n report.build_master_context()\n st.session_state["revision_gate"]={"ready":True}\n'
        'except (ValueError,TypeError,KeyError,RuntimeError,ArithmeticError) as e:\n'
        ' st.session_state["revision_gate"]={"ready":False,"reason":str(e)}\n')
    try:
        app = AppTest.from_file(str(script), default_timeout=90).run()
        if app.exception:
            raise ValueError('Default native report gate invocation failed')
        gate = dict(app.session_state['revision_gate'])
    finally:
        script.unlink()
    verify_candidate(ROOT)
    source_proof(ROOT)
    sys.setprofile(None)
    module_hashes = {}
    for path in SNAPSHOT.glob('*.py'):
        module = sys.modules.get(path.stem)
        if module is not None:
            if source_origin(getattr(module, '__file__', '')) != path:
                raise ValueError('Non-snapshot native source module')
            module_hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return {'source_sha': SOURCE_SHA, 'input_sha256': digest(project),
            'verified_source_files': proof['verified_files'],
            'issues': [str(issue) for issue in issues], 'report_gate': gate,
            'fluid_data': state['fluid_data'], 'slurries': slurries,
            'preflush': state.get('preflush_calc'),
            'source_calls': sorted(calls), 'source_module_sha256': module_hashes,
            'measurement_drafts': deepcopy(project.get('lab_qc_params', {})),
            'review_current': False, 'simulation_enabled': False}


if __name__ == '__main__':
    from engineering_source import install_audit
    sys.dont_write_bytecode = True
    install_audit()
    try:
        output = native(read_json(sys.stdin.read()))
    except (ValueError, TypeError, KeyError, RuntimeError, OSError, ArithmeticError) as error:
        output = {'error': str(error)}
    print(json.dumps(output, allow_nan=False))
