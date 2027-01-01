"""Owned draft revisions invoking the frozen App; no comparison or export authority.

Reads independent canonical inputs and immutable original/check identities. Writes
only in-memory revision state and private subprocess temporary files. Consumes the
existing source proof, project decoder, native preparation and Lab recipe builders.
No persisted user data, corrected-copy or Word delivery API is owned.
Measured review is issued only by the original source action on current inputs.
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

# Independent source project fields only. Native validators own values and modes.
FIELDS = {'job_type', 'well_data', 'mud_density', 'bhct', 'bhsp',
          'well_geometry', 'geothermal_config', 'fluids_config', 'cement_params',
          'cement_additives_dfs', 'preflush_config', 'lab_qc_params', 'lab_grid_dfs',
          'standalone_spacer_config', 'ct_stage_config', 'hardware_table',
          'placement_config', 'executive_summary_config', 'doc_control', 'well_name',
          'plastic_viscosity', 'yield_point', 'mud_system_spacer_lab_qc',
          'formation_pressure_config', 'spacer_lab_lots', 'cement_lab_lots'}
SCHEMAS = {
    'fluid': {'volume', 'density', 'pump_rate', 'material_name'},
    'cement': {'auto_calc', 'base_cement', 'cmt_sg', 'cmt_sg_source', 'dead_vol',
               'tank_name', 'yield', 'mix_water', 'top_mode', 'top_depth',
               'top_job_type', 'report_bottom_depth'},
    'additive': {'Material Type', 'Name', 'Physical State', 'Mix Method',
                 'User Input', 'Density'},
    'preflush_config': {'type', 'dead_vol', 'nacl_multiplier', 'wash_multiplier'},
    'standalone_spacer_config': {'mode', 'dead_vol', 'tank_name',
        'limestone_available_lb', 'barite_available_lb', 'o_spacer_dose',
        'surfactant_dose', 'defoamer_dose'},
    'spacer_system_config': {'system', 'dead_vol', 'thinner_dose'},
    'placement_config': {'job_type', 'target_row', 'host_row', 'manual_depth_m',
        'chart_excess_mode', 'excess_csg_oh_pct', 'excess_csg_csg_pct',
        'tie_back_liner_lap_m', 'squeeze_depth_m', 'target_string_id'},
    'ct_stage_config': {'job_type', 'main_volume', 'count'},
    'lab_row': {'Material', 'Concentration', 'Unit', 'Mass', 'Lot No'},
}


def encoded(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def fields(value, allowed):
    if type(value) is not dict or set(value) - allowed:
        raise ValueError('Unknown or malformed independent input fields')


def admit(project):
    """Closed independent surface; no source-issued state enters this API."""
    encoded(project)
    fields(project, FIELDS)
    shared = {k: v for k, v in project.items()
              if k not in {'plastic_viscosity', 'yield_point',
                           'mud_system_spacer_lab_qc', 'formation_pressure_config',
                           'spacer_lab_lots', 'cement_lab_lots'}}
    validate_project(shared)
    def forbid(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if (not isinstance(key, str) or key.startswith('_')
                        or 'signature' in key.casefold()
                        or key in ('reviewed', 'calculations_prepared', 'receipt')):
                    raise ValueError('Source review/cache/object input prohibited')
                forbid(child)
        elif isinstance(value, list):
            for child in value:
                forbid(child)
    forbid(project)
    fields(project.get('well_data'), {'mud_type', 'mud_density', 'plastic_viscosity',
        'yield_point', 'bhct', 'bhsp', 'pore_gradient_emw_pcf', 'frac_gradient_emw_pcf'})
    cfg = project.get('fluids_config')
    fields(cfg, {'active', 'params', 'spacer_system_config'})
    active = cfg.get('active')
    if type(active) is not list or not active or not all(type(n) is str for n in active):
        raise ValueError('Explicit active fluid identities required')
    if len(set(active)) != len(active):
        raise ValueError('Duplicate active fluid')
    fields(cfg.get('params'), set(active))
    if set(cfg['params']) != set(active):
        raise ValueError('Exactly current active fluid input records required')
    mud_spacer = cfg.get('spacer_system_config', {}).get('system') == 'Mud System'
    for role, values in cfg['params'].items():
        fields(values, SCHEMAS['fluid'])
        if role == 'Displacement Fluid' or role == 'Spacer' and mud_spacer:
            if 'density' in values:
                raise ValueError('This fluid density is governed by current Mud Weight')
        if role == 'Diesel' or role == 'Spacer' and mud_spacer:
            if 'material_name' in values:
                raise ValueError('This material identity is fixed by the native source')
        if type(values.get('volume')) not in (int, float):
            raise ValueError('Typed independent programmed volume required')
    for key in ('cement_params', 'cement_additives_dfs', 'lab_qc_params', 'lab_grid_dfs'):
        fields(project.get(key, {}), set(active))
    for record in project.get('cement_params', {}).values():
        fields(record, SCHEMAS['cement'])
        if record.get('auto_calc') is not False and {'yield', 'mix_water'} & set(record):
            raise ValueError('Automatic formulation outputs are read-only')
        if type(record.get('dead_vol')) not in (int, float):
            raise ValueError('Explicit independent preparation dead volume required')
    for role, rows in project.get('cement_additives_dfs', {}).items():
        if type(rows) is not list:
            raise ValueError('Independent additive rows required')
        names = []
        for row in rows:
            fields(row, SCHEMAS['additive'])
            if not {'Material Type', 'Name', 'Physical State', 'Mix Method', 'User Input'} <= set(row) or not isinstance(row.get('Name'), str) or not row['Name'].strip():
                raise ValueError('Complete current additive identity and dose required')
            names.append((row.get('Material Type'), row.get('Name')))
        if len(set(names)) != len(names):
            raise ValueError('Duplicate material identity')
    for key in ('preflush_config', 'standalone_spacer_config', 'placement_config', 'ct_stage_config'):
        if key in project:
            fields(project[key], SCHEMAS[key])
    for key in ('placement_config', 'ct_stage_config', 'executive_summary_config', 'doc_control'):
        record = project.get(key, {})
        if 'job_type' in record and record['job_type'] != project.get('job_type'):
            raise ValueError('Reselect current job context for '+key)
    if 'spacer_system_config' in cfg:
        fields(cfg['spacer_system_config'], SCHEMAS['spacer_system_config'])
    if 'Pre Flush' not in active and 'preflush_config' in project:
        raise ValueError('Inactive Pre Flush configuration')
    if 'Pre Flush' in active and type(project.get('preflush_config', {}).get('dead_vol')) not in (int, float):
        raise ValueError('Explicit Pre Flush preparation dead volume required')
    if 'Spacer' not in active and ('standalone_spacer_config' in project or 'spacer_system_config' in cfg):
        raise ValueError('Inactive Spacer configuration')
    if mud_spacer and 'standalone_spacer_config' in project:
        raise ValueError('Exclusive Spacer systems required')
    if 'Spacer' in project.get('lab_grid_dfs', {}) and not mud_spacer:
        raise ValueError('Conventional Spacer sample masses are source-owned; enter Lot No only')
    lots = project.get('spacer_lab_lots', {})
    if type(lots) is not dict or any(type(k) is not str or type(v) is not str for k, v in lots.items()):
        raise ValueError('Exact independent Spacer material Lot No records required')
    if lots and ('Spacer' not in active or mud_spacer):
        raise ValueError('Conventional Spacer Lot No input is inactive')
    if 'Spacer' in active:
        setup = cfg.get('spacer_system_config', {}) if mud_spacer else project.get('standalone_spacer_config', {})
        if type(setup.get('dead_vol')) not in (int, float):
            raise ValueError('Explicit Spacer preparation dead volume required')
    fields(project.get('cement_lab_lots', {}), set(active))
    for role, lot_rows in project.get('cement_lab_lots', {}).items():
        if type(lot_rows) is not list:
            raise ValueError('Independent current cement Lot No rows required')
        names = []
        for row in lot_rows:
            fields(row, {'Material', 'Lot No'})
            if set(row) != {'Material', 'Lot No'} or any(type(v) is not str for v in row.values()):
                raise ValueError('Exact material and independent Lot No text required')
            names.append(row['Material'])
        if len(set(names)) != len(names) or project.get('lab_grid_dfs', {}).get(role):
            raise ValueError('Choose unique Lot No entries or an explicit independent recipe override')
    for rows in project.get('lab_grid_dfs', {}).values():
        if type(rows) is not list:
            raise ValueError('Independent observed Lab rows required')
        for row in rows:
            fields(row, SCHEMAS['lab_row'])


class _NativeWorker:
    """One private source process per owned revision; review state stays there."""
    def __init__(self, current_format=False):
        import tempfile
        if not SNAPSHOT.is_dir() or any((p/'.git').exists() for p in (ROOT, *ROOT.parents)):
            raise ValueError('Separate provisioned Git-free runtime required')
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMPDIR=str(ROOT/'tmp'),
                   XDG_CACHE_HOME=str(ROOT/'cache'), XDG_CONFIG_HOME=str(ROOT/'cache/config'),
                   MPLCONFIGDIR=str(ROOT/'cache/mpl'))
        self.log = tempfile.NamedTemporaryFile(dir=ROOT/'tmp', prefix='revision-worker-',
                                               suffix='.log', delete=False)
        self.process = subprocess.Popen(
            [sys.executable, '-B', str(Path(__file__).resolve()),
             '--worker-native' if current_format else '--worker'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
            text=True, cwd=ROOT, env=env)

    def invoke(self, project, review_role=None):
        import selectors
        admit(project)
        if self.process.poll() is not None:
            raise ValueError('Native revision worker unavailable')
        self.process.stdin.write(encoded({'project': project, 'review_role': review_role})+'\n')
        self.process.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            if not selector.select(120):
                self.close()
                raise ValueError('Native revision worker timed out')
        result = read_json(self.process.stdout.readline())
        if 'error' in result:
            raise ValueError(result['error'])
        if result.get('source_sha') != SOURCE_SHA or result.get('input_sha256') != digest(project):
            raise ValueError('Native revision provenance mismatch')
        return result

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=10)
        for stream in (self.process.stdin, self.process.stdout):
            if stream is not None:
                stream.close()
        self.log.close()

    def __del__(self):
        try:
            self.close()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass


def calculate(project):
    worker = _NativeWorker()
    try:
        return worker.invoke(project)
    finally:
        worker.close()


def revision_options():
    if not SNAPSHOT.is_dir() or any((p/'.git').exists() for p in (ROOT, *ROOT.parents)):
        raise ValueError('Separate provisioned Git-free runtime required')
    result = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--options'],
        input='', text=True, capture_output=True, cwd=ROOT, timeout=30,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMPDIR=str(ROOT/'tmp'),
                 XDG_CACHE_HOME=str(ROOT/'cache'), XDG_CONFIG_HOME=str(ROOT/'cache/config'),
                 MPLCONFIGDIR=str(ROOT/'cache/mpl')))
    if result.returncode:
        raise ValueError('Native revision catalog unavailable')
    data = read_json(result.stdout)
    if data.get('source_sha') != SOURCE_SHA:
        raise ValueError('Native revision catalog identity changed')
    return data


class Revision:
    """Atomic replacement of a complete owned input draft, with optimistic parent."""
    CURRENT_INPUT_FORMAT = False

    def __init__(self, original, independent, check_receipt):
        if type(original) is not bytes or not original:
            raise ValueError('Immutable original document bytes required')
        self._lock = threading.RLock()
        self._owner = secrets.token_hex(32)
        self._original = original
        self._baseline = deepcopy(independent)
        self._check = deepcopy(check_receipt)
        self._current = None
        self._revoked = False
        self._measurement_history = []
        self._worker = _NativeWorker(self.CURRENT_INPUT_FORMAT)
        self._commit(independent, None)

    @property
    def owner(self):
        return self._owner

    @property
    def head(self):
        with self._lock:
            return self._current['revision']

    def _commit(self, project, parent, review_role=None):
        candidate = deepcopy(project)
        result = self._worker.invoke(candidate, review_role)
        if self._current is not None and digest(candidate) != self._current['input_sha256']:
            previous = self._current['inputs']
            if previous.get('lab_qc_params') or previous.get('lab_grid_dfs') or previous.get('mud_system_spacer_lab_qc') or previous.get('cement_lab_lots') or previous.get('spacer_lab_lots'):
                self._measurement_history.append({
                    'revision': self._current['revision'],
                    'input_sha256': self._current['input_sha256'],
                    'job_type': previous['job_type'], 'well_data': deepcopy(previous['well_data']),
                    'conditions': {k: deepcopy(previous.get(k)) for k in ('bhct', 'bhsp', 'geothermal_config')},
                    'observations': deepcopy(previous.get('lab_qc_params', {})),
                    'observed_rows': deepcopy(previous.get('lab_grid_dfs', {})),
                    'cement_lots': deepcopy(previous.get('cement_lab_lots', {})),
                    'spacer_lots': deepcopy(previous.get('spacer_lab_lots', {})),
                    'mud_system_observations': deepcopy(previous.get('mud_system_spacer_lab_qc', {})),
                    'then_current': deepcopy(self._current['source']['review_current'])})
        self._current = {
            'schema': 'fluid-revision.2' if self.CURRENT_INPUT_FORMAT else 'fluid-revision.1',
            'status': 'DRAFT',
            'revision': secrets.token_hex(32), 'parent': parent,
            'source_sha': SOURCE_SHA, 'input_sha256': digest(candidate),
            'original_sha256': hashlib.sha256(self._original).hexdigest(),
            'baseline_sha256': digest(self._baseline),
            'check_receipt_sha256': digest(self._check),
            'inputs': candidate, 'source': result,
            'lab_review': ('NOT_APPLICABLE' if not result['review_current'] else
                           'CURRENT' if all(result['review_current'].values()) else 'REVIEW_REQUIRED'),
            'word_generated': False,
        }
        self._seal = digest(self._current)

    def current(self, owner, revision):
        with self._lock:
            if self._revoked or owner != self._owner or revision != self._current['revision']:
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


    def confirm_measurements(self, owner, parent, role, confirmed):
        with self._lock:
            current = self.current(owner, parent)
            if confirmed is not True or role not in current['inputs']['fluids_config']['active']:
                raise ValueError('Explicit current owner measurement confirmation required')
            self._commit(current['inputs'], parent, role)
            return deepcopy(self._current)

    def measurement_history(self, owner, revision):
        with self._lock:
            self.current(owner, revision)
            return deepcopy(self._measurement_history)

    def close(self):
        with self._lock:
            self._revoked = True
            self._worker.close()


def session_binding(session, path):
    """Authenticate actual original/session state without accepting client receipts."""
    from g07_report import PrivateSession, identities, safe_input
    if not isinstance(session, PrivateSession):
        raise ValueError('Owning private Checker session required')
    session.folder_check()
    path = Path(path)
    if path.parent != session.folder or path.resolve(strict=True) != path or path.is_symlink():
        raise ValueError('Original belongs to another private session')
    raw = safe_input(path)
    original = hashlib.sha256(raw).hexdigest()
    current = session.current()
    if current is not None and current['document_sha256'] != original:
        raise ValueError('Current Check belongs to another original')
    return raw, {'session_id': session.session_id, 'original_sha256': original,
                 'pins': identities(),
                 'check': deepcopy(current['receipt']) if current is not None else {
                     'status': 'NO_CHECK_RUN', 'original_sha256': original}}


class SessionRevision(Revision):
    """UI boundary. Owner credentials and actual Check binding remain server-side."""
    CURRENT_INPUT_FORMAT = True

    @classmethod
    def open(cls, session, name, raw, independent):
        with session._delivery_lock:
            from zipfile import BadZipFile
            try:
                path = session.store(name, raw)
            except BadZipFile as error:
                raise ValueError('A valid admitted original DOCX is required') from error
            original, binding = session_binding(session, path)
            model = cls(original, independent, binding)
            import weakref
            model._session = weakref.ref(session)
            model._path = path
            model._binding = digest(binding)
            previous = getattr(session, '_fluid_revision', lambda: None)()
            session._fluid_revision = weakref.ref(model)
            if previous is not None:
                previous.close()
            return model

    def _authorize(self):
        session = self._session()
        if session is None or getattr(session, '_fluid_revision', lambda: None)() is not self:
            raise ValueError('Revision owner session ended or original replaced')
        _, binding = session_binding(session, self._path)
        if digest(binding) != self._binding:
            self.close()
            raise ValueError('Original Check or session binding changed')
        return session

    def current(self, owner, revision):
        session = self._session()
        if session is None:
            raise ValueError('Revision owner session ended')
        with session._delivery_lock:
            self._authorize()
            return super().current(owner, revision)

    def revise(self, owner, parent, project):
        session = self._session()
        if session is None:
            raise ValueError('Revision owner session ended')
        with session._delivery_lock:
            self._authorize()
            return super().revise(owner, parent, project)

    def confirm_measurements(self, owner, parent, role, confirmed):
        session = self._session()
        if session is None:
            raise ValueError('Revision owner session ended')
        with session._delivery_lock:
            self._authorize()
            return super().confirm_measurements(owner, parent, role, confirmed)

    def measurement_history(self, owner, revision):
        session = self._session()
        if session is None:
            raise ValueError('Revision owner session ended')
        with session._delivery_lock:
            self._authorize()
            return super().measurement_history(owner, revision)


_PREVIOUS_STATE = {}
_PREVIOUS_INPUT = None
_TRIAL = {}
_REQUEST = {}


def native(project, review_role=None, current_format=False):
    """Native project adapter and a trial source session, committed atomically."""
    global _PREVIOUS_STATE, _PREVIOUS_INPUT, _TRIAL, _REQUEST
    from tools.provision import verify_candidate
    from tools.ci import source_proof
    verify_candidate(ROOT)
    proof = source_proof(ROOT)
    sys.path.insert(0, str(SNAPSHOT))
    import pandas as pd
    import materials_db as db
    import project_state as ps
    import project_io
    import phase_5_cement as cement
    import phase_7_lab as lab
    import phase_2_3_well_data as well_ui
    import pumping_simulation
    import engineering_tools as eng
    import well_profile
    from streamlit.testing.v1 import AppTest
    from c02_engine import source_origin
    import tempfile

    calls = set()
    origin_cache = {}
    def profile(frame, event, arg):
        if event != 'call':
            return
        filename = frame.f_code.co_filename
        if filename not in origin_cache:
            origin_cache[filename] = source_origin(filename)
        if origin_cache[filename] is not None:
            calls.add(Path(filename).name + ':' + frame.f_code.co_name)
    sys.setprofile(profile)
    admit(project)
    lab_units = next(c for c in lab.render.__code__.co_consts
                     if isinstance(c, tuple) and 'BWOW' in c and 'VBWOC' in c)
    for material_rows in project.get('lab_grid_dfs', {}).values():
        for row in material_rows:
            if row.get('Unit') not in (None, '', *lab_units):
                raise ValueError('Measured recipe Unit must match a native Phase VII choice')
    if project.get('job_type') not in db.JOB_TYPES:
        raise ValueError('Unknown source job')
    if project['well_data'].get('mud_type') not in well_ui.MUD_TYPES:
        raise ValueError('Explicit source mud type required')
    active = project['fluids_config']['active']
    if set(active) - set(ps.available_fluid_types(project)):
        raise ValueError('Role is ineligible for source job/mud')
    roles = [role for role in db.HYDRAULIC_EXECUTION_ORDER
             if role in active and role in db.CEMENT_FORMULATION_FLUIDS]
    if set(project.get('cement_params', {})) != set(roles) or set(project.get('cement_additives_dfs', {})) != set(roles):
        raise ValueError('Exactly current cement role inputs required')
    fields(project.get('well_geometry', {}), set(well_profile.geometry_defaults()))
    fields(project.get('geothermal_config', {}), set(well_profile.geothermal_defaults()))
    if 'doc_control' in project:
        fields(project['doc_control'], set(ps.DOC_CONTROL_DEFAULTS) | {'date'})
    qc_fields = {'rheology', 'compressive', 'free_water', 'free_water_45',
                 'surface_hardened_hours', 'api_fl'} | {k for k, _, _ in eng.THICKENING_TEST_FIELDS}
    for qc in [*project.get('lab_qc_params', {}).values(), project.get('mud_system_spacer_lab_qc', {})]:
        fields(qc, qc_fields)
        for dataset in qc.get('rheology', {}).values():
            fields(dataset, {'selected', 'readings', 'gel_10_sec', 'gel_10_min'})
            if 'readings' in dataset:
                from rheology import RPM_ORDER
                fields(dataset['readings'], set(map(str, RPM_ORDER)))
        for test, values in qc.get('compressive', {}).items():
            fields({test: values}, {'uca', 'crush'})
            fields(values, {'selected', 'cs_8', 'cs_12', 'cs_24'} if test == 'uca'
                   else {'selected', 'force_1', 'force_2', 'force_3', 'force_4'})
    tables = {'cement_additives_dfs': [*cement.REQUIRED_ADDITIVE_COLUMNS, 'Density'],
              'lab_grid_dfs': lab.LAB_GRID_COLUMNS}
    prepared = deepcopy(project)
    prepared.pop('spacer_lab_lots', None)
    prepared.pop('cement_lab_lots', None)
    if set(project.get('cement_lab_lots', {})) - set(roles):
        raise ValueError('Cement Lot No applies only to current cement formulations')
    for qc in prepared.get('lab_qc_params', {}).values():
        # Source project files omit unfinished non-nullable legacy fields.
        # Keep explicit missing values in the owned observation draft; never
        # replace them with a zero measurement or allow their confirmation.
        for field in ('api_fl', 'free_water'):
            if qc.get(field) is None:
                qc.pop(field, None)
    if current_format:
        # New typed entry has the same source-owned material schema as the
        # original App's current editors. Legacy A inputs retain native migration.
        prepared['material_property_schema'] = ps.MATERIAL_PROPERTY_SCHEMA
        for parameters in prepared.get('cement_params', {}).values():
            if parameters.get('cmt_sg_source') == 'catalog':
                if 'cmt_sg' in parameters:
                    raise ValueError('Catalog cement SG is source-owned; supply its catalog selection only')
                parameters['cmt_sg'] = eng.resolve_cement_sg(parameters)
    for name, columns in tables.items():
        prepared[name] = {role: pd.DataFrame(rows, columns=columns)
                          for role, rows in project.get(name, {}).items()}
    if 'hardware_table' in prepared:
        if type(prepared['hardware_table']) is not list:
            raise ValueError('Independent hardware input rows required')
        for row in prepared['hardware_table']:
            fields(row, set(well_ui.HARDWARE_COLUMNS))
        prepared['hardware_table'] = pd.DataFrame(prepared['hardware_table'],
                                                 columns=well_ui.HARDWARE_COLUMNS)
    if 'survey' in prepared.get('well_geometry', {}):
        for row in prepared['well_geometry']['survey']:
            fields(row, set(well_profile.SURVEY_COLUMNS))
        prepared['well_geometry']['survey'] = pd.DataFrame(
            prepared['well_geometry']['survey'], columns=well_profile.SURVEY_COLUMNS)
    # Native decode validates the reconstructed shapes without accepting tags.
    def wire(value):
        if isinstance(value, pd.DataFrame):
            return {'_revision_table': {'columns': list(value.columns),
                                        'rows': value.astype(object).where(value.notna(), None).to_dict('records')}}
        if isinstance(value, dict):
            return {key: wire(item) for key, item in value.items()}
        return value
    def reconstruct(value):
        if isinstance(value, dict):
            if set(value) == {'_revision_table'}:
                table = value['_revision_table']
                return pd.DataFrame(table['rows'], columns=table['columns'])
            return {key: reconstruct(item) for key, item in value.items()}
        return value
    decoded = project_io.decode_project(encoded(wire(prepared)).encode(), reconstruct)
    project_io._check_finite(decoded)
    project_io._validate_project(decoded)
    ps.restore_canonical_fields(decoded)
    ps.migrate_material_properties(decoded)

    same_context = (_PREVIOUS_INPUT is not None
        and _PREVIOUS_INPUT['job_type'] == project['job_type']
        and _PREVIOUS_INPUT['well_data']['mud_type'] == project['well_data']['mud_type'])
    state = deepcopy(_PREVIOUS_STATE) if same_context else {}
    prior_spacer_grid = deepcopy(state.get('lab_grid_dfs', {}).get('Spacer'))
    for key in FIELDS - {'lab_qc_params'}:
        state.pop(key, None)
    state.update({key: value for key, value in decoded.items() if key != 'lab_qc_params'})
    if 'Spacer' in active and prior_spacer_grid is not None:
        # Native refresh_spacer_lab compares this source-issued grid and its
        # source signature against the current formulation before reuse.
        state.setdefault('lab_grid_dfs', {})['Spacer'] = prior_spacer_grid
    old_qc = state.get('lab_qc_params', {})
    state['lab_qc_params'] = {}
    for role, observations in decoded.get('lab_qc_params', {}).items():
        # Restore source-issued state only from this worker's prior native
        # session. Incoming observations can never contain approval fields.
        record = deepcopy(old_qc.get(role, {}))
        for key in set(record) - {'reviewed', 'review_signature'}:
            record.pop(key)
        record.update(deepcopy(observations))
        state['lab_qc_params'][role] = record
    for key in list(state):
        if key in ('fluid_data', 'total_pump_time_min', 'total_pump_time_hhmm',
                   'preflush_calc', 'inactive_slurry_drafts') or key.startswith(
                       ('cement_calc_', 'cement_blend_', 'cement_note_', 'lab_payload_')):
            state.pop(key)
    state[pumping_simulation.SIMULATION_PREFERENCE] = False
    project_io.replace_project_state(state, deepcopy(state), digest(project))
    if review_role is not None:
        if review_role not in active:
            raise ValueError('Inactive measurement confirmation')
        if review_role not in ps.phase7_lab_fluids(state, include_mud=True):
            raise ValueError('The source has no measured Lab review for this job/fluid context')
        # Native validators may populate optional observation defaults. They
        # must not mutate the independent request or its current action keys.
        qc = deepcopy(project.get('mud_system_spacer_lab_qc', {}) if (
            review_role == 'Spacer' and project['fluids_config'].get(
                'spacer_system_config', {}).get('system') == 'Mud System') else project.get(
                    'lab_qc_params', {}).get(review_role, {}))
        if not qc.get('rheology'):
            raise ValueError('Independent observed rheology required')
        eng.validate_lab_rheology(qc, review_role)
        if review_role in db.PLACEMENT_SLURRIES:
            required = {'api_fl', 'free_water', 'free_water_45', 'surface_hardened_hours'}
            if (not required <= set(qc) or any(type(qc[k]) not in (int, float) for k in required)):
                raise ValueError('Complete independent measurements required')
            if review_role in project.get('lab_grid_dfs', {}) and not project['lab_grid_dfs'][review_role]:
                raise ValueError('Complete the independent recipe override or use the calculated source recipe')
            eng.validate_lab_collection_results(qc)
            eng.validate_thickening_test(qc)
            eng.validate_compressive_test(qc)
            for row in project.get('lab_grid_dfs', {}).get(review_role, []):
                if any(row.get(k) in (None, '') for k in ('Material','Concentration','Unit','Mass')):
                    raise ValueError('Current observed recipe rows are incomplete')

    _TRIAL = state
    _REQUEST = {'project': project, 'review_role': review_role}
    script = """
from copy import deepcopy
import sys
import streamlit as st
from fluid_revision import _TRIAL, _REQUEST, SNAPSHOT
sys.path.insert(0,str(SNAPSHOT))
import project_state as ps
import phase_7_lab as lab
import phase_10_procedure as report
from c02_engine import source_origin
calls=set()
cache={}
def profile(frame,event,arg):
    if event=='call':
        name=frame.f_code.co_filename
        if name not in cache:cache[name]=source_origin(name)
        if cache[name] is not None:calls.add(Path(name).name+':'+frame.f_code.co_name)
from pathlib import Path
sys.setprofile(profile)
if '_revision_loaded' not in st.session_state:
    st.session_state.update(deepcopy(_TRIAL))
    st.session_state['_revision_loaded']=True
st.session_state['_revision_issues']=ps.prepare_calculations(st.session_state)
for role, lots in _REQUEST['project'].get('cement_lab_lots',{}).items():
    p=st.session_state['cement_params'][role]
    grid=lab.build_lab_df_from_phase5(st.session_state['cement_additives_dfs'][role],
        base_cement=p['base_cement'],slurry_weight_pcf=st.session_state['fluid_data'][role]['effective_density'],
        slurry_volume_bbl=st.session_state['fluid_data'][role]['volume'],cmt_sg=p['cmt_sg'],recalculate_mass=True)
    for lot in lots:
        if list(grid['Material']).count(lot['Material'])!=1:
            raise ValueError('Current unique source cement sample material required for Lot No')
        grid.loc[grid['Material'].eq(lot['Material']),'Lot No']=lot['Lot No']
    st.session_state.setdefault('lab_grid_dfs',{})[role]=grid
ps.refresh_lab_payloads(st.session_state)
if 'Spacer' in st.session_state.get('fluids_config',{}).get('active',[]):
    from standalone_spacer import spacer_system
    if spacer_system(st.session_state)!='Mud System':
        grid=ps.spacer_lab_grid(st.session_state)
        lots=_REQUEST['project'].get('spacer_lab_lots',{})
        if any(list(grid['Material']).count(name)!=1 for name in lots):
            raise ValueError('Current unique source Spacer material required for Lot No')
        for index,row in grid.iterrows():
            if row['Material'] in lots:grid.at[index,'Lot No']=lots[row['Material']]
        st.session_state.setdefault('lab_grid_dfs',{})['Spacer']=grid
if _REQUEST['review_role'] is not None:
    lab.render()
try:
    context=report.build_master_context()
    st.session_state['_revision_gate']={'ready':True}
    st.session_state['_revision_context']={k:context.get(k) for k in (
       'executive_summary','procedure_steps','slurries','preflush','standalone_spacer','scavenger')}
except (ValueError,TypeError,KeyError,RuntimeError,ArithmeticError) as error:
    st.session_state['_revision_gate']={'ready':False,'reason':str(error)}
sys.setprofile(None)
st.session_state['_revision_calls']=sorted(calls)
st.session_state['_revision_snapshot']={k:st.session_state[k] for k in st.session_state if k!='_revision_snapshot'}
"""
    folder = Path(tempfile.mkdtemp(dir=ROOT/'tmp', prefix='revision-source-'))
    script_path = folder/'invoke.py'
    script_path.write_text(script)
    try:
        app = AppTest.from_file(str(script_path), default_timeout=90).run()
        if app.exception:
            raise ValueError('Native project session failed: '+str(app.exception[0].message))
        if review_role is not None:
            keep = [b for b in app.button if b.key ==
                    '_keep_lab_'+review_role+'_'+digest(project)]
            if keep:
                app = keep[0].click().run()
            stem = '_confirm_lab_'+lab.get_slurry_key(review_role, 'btn')+'_'+digest(project)
            if review_role == db.MUD_LAB_FLUID:
                stem = '_confirm_mud_lab_'+digest(project)
            confirm = [b for b in app.button if b.key == stem or b.key.startswith(stem+'_mud_system_')]
            if len(confirm) != 1 or confirm[0].disabled:
                raise ValueError('Current native measurement confirmation is unavailable')
            app = confirm[0].click().run()
            if app.exception:
                raise ValueError('Native measured confirmation failed')
        actual = dict(app.session_state['_revision_snapshot'])
    finally:
        script_path.unlink()
    if set(actual.get('fluid_data', {})) != set(active):
        raise ValueError('Native fluid calculation refused: '+str(actual.get('_revision_issues')))
    for role in roles:
        if 'cement_calc_'+role not in actual:
            raise ValueError('Native cement calculation withheld: '+str(actual.get('_revision_issues')))
    slurries = {}
    for role in roles:
        params = actual['cement_params'][role]
        recipe = lab.build_lab_df_from_phase5(actual['cement_additives_dfs'][role],
            base_cement=params['base_cement'],
            slurry_weight_pcf=actual['fluid_data'][role]['effective_density'],
            slurry_volume_bbl=actual['fluid_data'][role]['volume'],
            cmt_sg=params['cmt_sg'], recalculate_mass=True)
        slurries[role] = {'parameters': params,
            'blend': actual['cement_blend_'+role].to_dict('records'),
            'additives': actual['cement_calc_'+role].to_dict('records'),
            'preparation_note': actual.get('cement_note_'+role),
            'lab_recipe': recipe.to_dict('records')}
    reviewed = {}
    lab_roles = ps.phase7_lab_fluids(actual, include_mud=True)
    for role in lab_roles:
        if role in roles:
            reviewed[role] = 'lab_payload_'+role in actual
        elif role == 'Spacer':
            from standalone_spacer import mud_system_spacer_active
            try:
                if mud_system_spacer_active(actual):
                    ps.require_measured_lab_review(actual, role)
                else:
                    ps.spacer_lab_payload(actual)
                reviewed[role] = True
            except ValueError:
                reviewed[role] = False
        elif role in (*db.RHEOLOGY_ONLY_FLUIDS, db.MUD_LAB_FLUID):
            try:
                ps.require_measured_lab_review(actual, role)
                reviewed[role] = True
            except ValueError:
                reviewed[role] = False
    if review_role is not None and not reviewed.get(review_role, False):
        raise ValueError('Native current review proof absent')
    from ct_stages import ct_stage_projection
    stage = None
    stage_choices = None
    stage_issue = None
    if project['job_type'] == db.CT_JOB and 'Main' in active:
        from g07_report import catalog
        stage_choices = catalog(project['fluids_config']['params']['Main']['volume'])
        try:
            stage = ct_stage_projection(actual)
        except ValueError as error:
            stage_issue = str(error)
    spacer = None
    spacer_issue = None
    if 'Spacer' in active:
        from standalone_spacer import spacer_system, mud_system_formulation, formulation_from_state, lab_sample
        try:
            if spacer_system(actual) == 'Mud System':
                spacer = {'system': 'Mud System', 'formulation': mud_system_formulation(actual)}
            else:
                formula = formulation_from_state(actual)
                spacer = {'system': 'Spacer', 'formulation': formula, 'lab_recipe': lab_sample(formula),
                          'lab_rows': ps.spacer_lab_grid(actual).to_dict('records')}
        except ValueError as error:
            spacer_issue = str(error)
    choices = None
    placement = {}
    if 'hardware_table' in project:
        from engineering_source import well_reference
        choices = well_reference({'job_type': project['job_type'],
                                  'hardware': project['hardware_table']})['source_hardware_token_scopes']
        from placement import slurry_intervals
        placement = slurry_intervals(actual['hardware_table'], project['job_type'],
            actual.get('placement_config', {}), [r for r in active if r in db.PLACEMENT_SLURRIES],
            actual.get('cement_params', {}), actual['fluids_config']['params'])
    verify_candidate(ROOT)
    source_proof(ROOT)
    sys.setprofile(None)
    modules = {}
    for path in SNAPSHOT.glob('*.py'):
        module = sys.modules.get(path.stem)
        if module is not None:
            if source_origin(getattr(module, '__file__', '')) != path:
                raise ValueError('Non-snapshot native source module')
            modules[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    effective_context = ps.fingerprint({key: actual[key] for key in
        set(decoded) | {'fluid_data', 'lab_source_signatures', ps.OPERATIONAL_LAB_REVIEWS}
        if key in actual})
    result = {'source_sha': SOURCE_SHA, 'input_sha256': digest(project),
        'effective_context_sha256': effective_context,
        'report_gate_context_sha256': effective_context,
        'template_sha256': hashlib.sha256((SNAPSHOT/'master_template.docx').read_bytes()).hexdigest(),
        'snapshot_manifest_sha256': hashlib.sha256((ROOT/'evidence/snapshot.sha256').read_bytes()).hexdigest(),
        'verified_source_files': proof['verified_files'],
        'issues': [str(x) for x in actual.get('_revision_issues', [])],
        'report_gate': actual['_revision_gate'], 'fluid_data': actual['fluid_data'],
        'slurries': slurries, 'preflush': actual.get('preflush_calc'),
        'measurement_drafts': deepcopy(project.get('lab_qc_params', {})),
        'review_current': reviewed, 'simulation_enabled': False,
        'lab_roles': lab_roles,
        'review_evidence': {role: {
            'lab_source_signature': actual.get('lab_source_signatures', {}).get(role),
            'review_signature': actual.get('lab_qc_params', {}).get(role, {}).get('review_signature'),
            'operational_receipt': actual.get(ps.OPERATIONAL_LAB_REVIEWS, {}).get('receipts', {}).get(role)}
            for role, current in reviewed.items() if current},
        'source_calls': sorted(calls | set(actual.get('_revision_calls', []))),
        'source_module_sha256': modules, 'ct_stages': stage,
        'ct_stage_choices': stage_choices, 'ct_stage_issue': stage_issue,
        'spacer': spacer, 'spacer_issue': spacer_issue,
        'hardware_choices': choices, 'placement': placement,
        'report_context': actual.get('_revision_context')}
    def serialize(value):
        import numpy as np
        import math
        from datetime import date, datetime
        from decimal import Decimal
        if isinstance(value, Decimal) and value.is_finite():
            return str(value)  # Lossless native CT quantities, separate from display.
        if isinstance(value, pd.DataFrame):
            return serialize(value.astype(object).where(value.notna(), None).to_dict('records'))
        if isinstance(value, np.ndarray):
            return serialize(value.tolist())
        if isinstance(value, np.generic):
            return serialize(value.item())
        if isinstance(value, dict):
            return {key: serialize(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [serialize(item) for item in value]
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        if value is None or type(value) in (str, bool, int):
            return value
        if type(value) is float and math.isfinite(value):
            return value
        raise ValueError('Native output contains an unsupported or nonfinite value')
    converted = serialize(result)
    encoded(converted)
    _PREVIOUS_STATE = {key: deepcopy(value) for key, value in actual.items()
                       if ps.is_project_key(key)}
    _PREVIOUS_INPUT = deepcopy(project)
    return converted


if __name__ == '__main__':
    from engineering_source import install_audit
    sys.dont_write_bytecode = True
    install_audit()
    sys.modules['fluid_revision'] = sys.modules[__name__]
    if sys.argv[1:] == ['--options']:
        from tools.provision import verify_candidate
        from tools.ci import source_proof
        verify_candidate(ROOT)
        source_proof(ROOT)
        sys.path.insert(0, str(SNAPSHOT))
        import materials_db as db
        import project_state as ps
        import well_profile
        import phase_7_lab as lab
        print(json.dumps({'source_sha': SOURCE_SHA, 'materials': db.MATERIAL_TAXONOMY,
            'preflush_materials': db.PREFLUSH_MATERIAL_NAMES,
            'document_fields': list(ps.DOC_CONTROL_DEFAULTS),
            'geometry_fields': list(well_profile.geometry_defaults()),
            'survey_columns': list(well_profile.SURVEY_COLUMNS),
            'lab_units': list(next(c for c in lab.render.__code__.co_consts
                                  if isinstance(c,tuple) and 'BWOW' in c and 'VBWOC' in c)),
            'lab_roles': {job: {mud: {system: ps.phase7_lab_fluids({
                'job_type':job, 'well_data':{'mud_type':mud},
                'fluids_config':{'active':ps.available_fluid_types({'job_type':job,'well_data':{'mud_type':mud}}),
                                 'spacer_system_config':{'system':system}}},
                include_mud=True) for system in ('Spacer','Mud System')}
                for mud in ('WBM','OBM')} for job in db.JOB_TYPES}}, allow_nan=False))
    elif sys.argv[1:] in (['--worker'], ['--worker-native']):
        for line in sys.stdin:
            try:
                command = read_json(line)
                fields(command, {'project', 'review_role'})
                output = native(command['project'], command.get('review_role'),
                                current_format=sys.argv[1:] == ['--worker-native'])
            except (ValueError, TypeError, KeyError, RuntimeError, OSError, ArithmeticError) as error:
                output = {'error': str(error)}
            finally:
                sys.setprofile(None)
            print(json.dumps(output, allow_nan=False), flush=True)
    else:
        try:
            output = native(read_json(sys.stdin.read()))
        except (ValueError, TypeError, KeyError, RuntimeError, OSError, ArithmeticError) as error:
            output = {'error': str(error)}
        print(json.dumps(output, allow_nan=False))
