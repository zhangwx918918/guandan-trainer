"""Replay the CPU training recipe. Incremental and confined to the given scratch directory."""
import argparse,sys,os,hashlib,zipfile,json,shutil,platform
from pathlib import Path
import subprocess
from build import build,ROOT,SUFFIX

def sha(f):
    with Path(f).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest() if hasattr(hashlib,'file_digest') else hashlib.sha256(stream.read()).hexdigest()

def main():
    pa=argparse.ArgumentParser()
    pa.add_argument('--inputs',type=Path,required=True,help='Zip containing the seven binary record streams')
    pa.add_argument('--scratch',type=Path,required=True)
    pa.add_argument('--compiler')
    pa.add_argument('--jobs',type=int,default=5)
    pa.add_argument('--smoke',action='store_true',help='Check training stages on short samples without shipping the result')
    pa.add_argument('--keep',action='store_true',help='Retain pair datasets after training')
    cfg=pa.parse_args()
    out=cfg.scratch.resolve()/('sample' if cfg.smoke else 'polaris-training')
    out.mkdir(exist_ok=True,parents=True)
    manifest=json.loads((ROOT/'training.json').read_text(encoding='utf8'))
    def call(script,*args):
        cmd=[sys.executable,'-B','-u',str(ROOT/'lab'/(script+'.py')),*map(str,args)]
        subprocess.run(cmd,cwd=out,check=True)
    def compile_one(name):
        lib=out/(name+SUFFIX)
        if not lib.exists():build(name,out,cfg.compiler)
        return lib
    def report(name):
        digest=sha(out/(name+'.bin'))
        print(name,digest,'identical' if digest==manifest["reference"].get(name) else 'different build or sample',flush=True)
    if not cfg.smoke and shutil.disk_usage(out).free<7*1024**3:
        print('Low free space. Full training requires several GB per generated dataset.',flush=True)
    with zipfile.ZipFile(cfg.inputs.resolve()) as z:
        for name,digest in manifest['observations'].items():
            data=z.read(name)
            if hashlib.sha256(data).hexdigest()!=digest:raise ValueError(name)
            (out/name).write_bytes(data)
    for name,backend,epochs,flag in [('style','fit',14,'--snapshot'),('belief','belief_fit',12,'--belief')]:
        if not (out/(name+'.finished')).exists():
            call("fit","--lib",compile_one(backend),"--folder",out,'--name',name,'--passes',1 if cfg.smoke else epochs,flag,
                 '--limit',15 if cfg.smoke else 99999)
            (out/(name+'.finished')).touch()
        report(name)
    for row in manifest['training']:
        name=row['name']
        if not (out/(name+'.finished')).exists():
            data=out/(name+'.dat')
            if not (out/(name+'.generated')).exists():
                if data.exists():raise FileExistsError(f'Incomplete scratch file {data}. Use a new scratch folder or move it aside.')
                call('collect','--lib',compile_one(row['lib']),'--home',row['home'],'--out',data,
                     '--jobs',cfg.jobs,'--seed',row['seed'],'--games',100 if cfg.smoke else row['games'],
                     '--temp',row['temp'],*row.get('other',[]))
                (out/(name+'.generated')).touch()
            call('advantage','--lib',compile_one(row.get('fit',row['lib'])),'--data',data,'--out',name,
                 '--epochs',1 if cfg.smoke else row['epochs'],'--ratio',row['ratio'],'--lr',row['lr'],'--seed',row['fitseed'])
            (out/(name+'.finished')).touch()
            if not cfg.keep and data.resolve().parent==out:data.unlink()
        report(name)
    dest=out/'weights'
    dest.mkdir(exist_ok=True)
    for model,file in manifest['runtime'].items():shutil.copy2(out/(model+'.bin'),dest/file)
    print('New weights stored separately in',dest)
if __name__=='__main__':main()
