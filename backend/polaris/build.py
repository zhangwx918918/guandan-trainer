"""Build the runtime or a training library. C++17, x86-64 v3 for the Windows release."""
from pathlib import Path
import os,sys,shutil,subprocess,argparse
ROOT=Path(__file__).resolve().parent
SUFFIX='.dll' if sys.platform=='win32' else '.dylib' if sys.platform=='darwin' else '.so'
TARGETS=['polaris','test_core','fit','belief_fit','contrast','advantage','wide','mixed','pressure','pressure_vs','judge']
def build(name,folder,compiler=None,portable=False):
    if name not in TARGETS:raise ValueError(name)
    if compiler is None:compiler=os.environ.get('CXX') or shutil.which('zig') or 'c++'
    cmd=[compiler]
    if Path(compiler).stem.lower()=='zig':
        cmd.append('c++')
        if sys.platform=='win32':
            cmd.extend(['-target','x86_64-windows-gnu','-mcpu='+('x86_64_v2' if portable else 'x86_64_v3')])
    folder=Path(folder).resolve()
    folder.mkdir(parents=True,exist_ok=True)
    lib=folder/(name+SUFFIX)
    cmd += [str(ROOT/'src'/(name+'.cpp')),'-o',str(lib),'-shared','-O3','-std=c++17','-DNDEBUG',
            '-fno-exceptions','-fno-rtti','-ffp-contract=fast','-Wall','-Wextra','-Wno-unused-parameter']
    if sys.platform!='win32':cmd.append('-fPIC')
    print('Building',lib,flush=True)
    subprocess.run(cmd,check=True,cwd=folder)
    return lib

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('name',nargs='?',default='polaris',choices=TARGETS)
    ap.add_argument('--out',type=Path)
    ap.add_argument('--compiler',help='Path to zig or a GCC/Clang-compatible C++ driver')
    ap.add_argument('--portable',action='store_true',help='Use x86-64 v2 for Zig on Windows')
    a=ap.parse_args()
    build(a.name,a.out or (ROOT if a.name=='polaris' else ROOT/'build'),a.compiler,a.portable)
