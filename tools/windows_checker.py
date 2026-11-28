"""One-time Windows setup and offline launch; never changes the Cementing App."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import uuid
import venv
import webbrowser

ROOT=Path(__file__).resolve().parents[1]
PORT=8502


def source_files(root):
    from tools.provision import candidate_paths
    return {path.relative_to(root).as_posix():hashlib.sha256(path.read_bytes()).hexdigest()
            for path in candidate_paths(root)}


def location():
    files=source_files(ROOT)
    identity=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()[:20]
    base=Path(os.environ['LOCALAPPDATA'])/'CementingCheckerW2'
    return base,base/identity,files


def product_env(runtime):
    return dict(os.environ,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',
        TMPDIR=str(runtime/'tmp'),TEMP=str(runtime/'tmp'),TMP=str(runtime/'tmp'),
        XDG_CACHE_HOME=str(runtime/'cache'),XDG_CONFIG_HOME=str(runtime/'cache/config'),
        MPLCONFIGDIR=str(runtime/'cache/mpl'),STREAMLIT_BROWSER_GATHER_USAGE_STATS='false')


def run_checked(args,code,**kwargs):
    # Captured details stay in the private install/runtime, never in console/Git.
    try:
        result=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,**kwargs)
    except subprocess.TimeoutExpired as error:
        failure_diagnostic(code,'TIMEOUT',error.output,kwargs['cwd'])
    if result.returncode:
        failure_diagnostic(code,str(result.returncode),result.stdout,kwargs['cwd'])
    return result


def failure_diagnostic(phase,status,output,directory):
    log=Path(directory)/('setup-diagnostic-'+uuid.uuid4().hex+'.log')
    raw=output.encode('utf-8',errors='replace') if isinstance(output,str) else output or b''
    with log.open('xb') as handle:
        handle.write((phase+'; exit='+status+'\n').encode('ascii')+raw[-65536:])
    raise ValueError(phase+'; exit='+status+'; private diagnostic: '+str(log)
                     +'; inspect locally, then rerun Setup; preserve existing files')


def setup(wheelhouse=None):
    from tools.provision import verify_candidate,bundled_source
    verify_candidate(ROOT);lock=json.loads((ROOT/'upstream.lock.json').read_text());bundled_source(ROOT,lock)
    base,install,files=location()
    if (not install.is_absolute() or install.is_relative_to(ROOT) or ROOT.is_relative_to(install)
            or any((parent/'.git').exists() for parent in (install,*install.parents))):
        raise ValueError('PRIVATE_INSTALL_OUTSIDE_CHECKOUTS_REQUIRED')
    if (install/'installation.json').exists():
        preflight(install,files)
        print('SETUP_ALREADY_COMPLETE; use Run_Checker_Windows.cmd.')
        return
    install.mkdir(parents=True,exist_ok=True)
    environment=install/'python'
    python=environment/'Scripts/python.exe'
    if not python.is_file():venv.EnvBuilder(with_pip=True).create(environment)
    args=[str(python),'-m','pip','install','--disable-pip-version-check','--only-binary=:all:','-r',str(ROOT/'requirements.txt')]
    if wheelhouse:args[4:4]=['--no-index','--find-links',str(Path(wheelhouse).resolve(strict=True))]
    run_checked(args,'MISSING_DEPENDENCY_WHEEL_OR_PACKAGE',cwd=install,timeout=900)
    # A failed setup may already contain documents. Preserve it and provision a
    # fresh runtime; publish installation metadata only after every check passes.
    runtime=install/('runtime-'+uuid.uuid4().hex)
    run_checked([str(python),'-B',str(ROOT/'tools/provision.py'),'--destination',str(runtime)],'PROVISION_IDENTITY_OR_ISOLATION_FAILURE',cwd=install,timeout=150)
    run_checked([str(python),'-B','tools/provision.py','--seed'],'SOURCE_SEED_FAILED',cwd=runtime,env=product_env(runtime),timeout=270)
    candidate={k:v for k,v in files.items() if Path(k).parts[0]!='checker_engine'}
    verify_runtime(python,runtime,candidate)
    state={'schema':'w2.2','source_files':files,'runtime_files':candidate,'runtime':str(runtime),'python':str(python)}
    with (install/'installation.json').open('x',encoding='utf-8',newline='\n') as out:json.dump(state,out,sort_keys=True)
    print('SETUP_COMPLETE — WINDOWS_NATIVE_NOT_VERIFIED; Owner-machine UAT required.')


def verify_runtime(python,runtime,files):
    for name,expected in files.items():
        path=runtime/name
        if path.is_symlink() or path.resolve()!=path or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('RUNTIME_CODE_DRIFT')
    script='from tools.provision import verify_candidate;from tools.ci import source_proof,environment_proof;verify_candidate(__import__("pathlib").Path.cwd());source_proof();environment_proof()'
    run_checked([str(python),'-B','-c',script],'RUNTIME_SOURCE_OR_DEPENDENCY_DRIFT',cwd=runtime,env=product_env(runtime),timeout=60)


def preflight(install,files):
    try:state=json.loads((install/'installation.json').read_text(encoding='utf-8'))
    except FileNotFoundError:raise ValueError('SETUP_INCOMPLETE_RUN_SETUP_AGAIN') from None
    if state['schema']!='w2.2' or state['source_files']!=files:raise ValueError('INSTALLATION_SOURCE_DRIFT')
    runtime=Path(state['runtime']);python=install/'python/Scripts/python.exe'
    if (runtime.parent!=install or not runtime.name.startswith('runtime-') or runtime.resolve()!=runtime
            or Path(state['python'])!=python):
        raise ValueError('INSTALLATION_PATH_DRIFT')
    candidate={k:v for k,v in files.items() if Path(k).parts[0]!='checker_engine'}
    if state['runtime_files']!=candidate:raise ValueError('INSTALLATION_SOURCE_DRIFT')
    verify_runtime(python,runtime,candidate)
    return python,runtime


def launch():
    base,install,files=location();python,runtime=preflight(install,files)
    with socket.socket() as sock:
        try:sock.bind(('127.0.0.1',PORT))
        except OSError:raise ValueError('PORT_8502_IN_USE; close the existing Checker, not Cementing App')
    args=[str(python),'-B','-m','streamlit','run','c10_delivery.py','--server.address','127.0.0.1',
        '--server.port',str(PORT),'--server.headless','true','--server.maxUploadSize','32','--browser.gatherUsageStats','false']
    import signal
    process=subprocess.Popen(args,cwd=runtime,env=product_env(runtime),creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        import urllib.request
        deadline=time.monotonic()+45
        while process.poll() is None:
            try:
                # Deliberately local, with no inherited external HTTP proxy.
                opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open('http://127.0.0.1:8502/_stcore/health',timeout=1) as response:
                    if response.read()!=b'ok':raise ValueError('LOCAL_SERVER_HEALTH_REJECTED')
                webbrowser.open('http://127.0.0.1:8502');print('Checker running locally. Ctrl+C stops this Checker instance.');break
            except OSError:
                if time.monotonic()>=deadline:raise ValueError('LOCAL_SERVER_START_FAILED')
                time.sleep(.2)
        if process.poll() is not None:raise ValueError('LOCAL_SERVER_EXITED')
        process.wait()
    finally:
        if process.poll() is None:
            process.send_signal(signal.CTRL_BREAK_EVENT)
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)


def main():
    if os.name!='nt' or sys.version_info[:2]!=(3,12):raise ValueError('NATIVE_WINDOWS_PYTHON_312_REQUIRED')
    if len(sys.argv)<2 or sys.argv[1] not in ('setup','run'):raise ValueError('USE_SETUP_OR_RUN_LAUNCHER')
    if sys.argv[1]=='setup':setup(sys.argv[2] if len(sys.argv)>2 else None)
    else:launch()


if __name__=='__main__':
    # Parent is only a Python bootstrap/import location; no App/engine import occurs here.
    sys.path.insert(0,str(ROOT))
    try:main()
    except KeyboardInterrupt:print('Checker stopped.')
    except Exception as error:
        reason=str(error) if isinstance(error,ValueError) else 'SETUP_OR_LAUNCH_FILESYSTEM_ERROR' if isinstance(error,OSError) else 'SETUP_OR_LAUNCH_FAILED'
        print(reason);raise SystemExit(1)
