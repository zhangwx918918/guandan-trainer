"""Fit a pairwise utility model to counterfactual self-play. CPU only."""
from pathlib import Path
import argparse,ctypes as c,time,os
import numpy as np
def main():
    pa=argparse.ArgumentParser()
    pa.add_argument('--lib',default='work/advantage.dll')
    pa.add_argument('--data',default='work/data/branches.dat')
    pa.add_argument('--out',default='work/adv')
    pa.add_argument('--start')
    pa.add_argument('--seed',type=int,default=3461)
    pa.add_argument('--lr',type=float,default=.006)
    pa.add_argument('--ratio',type=float,default=1.)
    pa.add_argument('--reg',type=float,default=.002)
    pa.add_argument('--style',type=int,default=0)
    pa.add_argument('--epochs',type=int,default=14)
    pa.add_argument('--max',type=int,default=20000000)
    a=pa.parse_args()
    lib=c.CDLL(str(Path(a.lib).resolve()))
    lib.create_model.restype=c.c_void_p
    size=lib.pair_size()
    model_bytes=lib.output_size() if hasattr(lib,"output_size") else 18560
    n=min(a.max,os.stat(a.data).st_size//size)
    table=np.memmap(a.data,mode='r',dtype='i1',shape=(n,size))
    val=table[:n//9]
    train=table[n//9:]
    print('rows',len(train),len(val))
    initial=Path(a.start).read_bytes() if a.start else None
    assert not initial or len(initial)==model_bytes
    t=c.c_void_p(lib.create_model(a.seed,initial))
    def run(table,lr):
        metrics=np.zeros((8,9),dtype='d')
        lib.pair_epoch(t,c.c_void_p(table.ctypes.data),len(table),512,c.c_float(lr),c.c_float(a.ratio),c.c_float(a.reg),a.style,c.c_void_p(metrics.ctypes.data))
        return metrics
    def write(where):
        s=c.create_string_buffer(model_bytes)
        lib.get_model(t,s)
        tmp=Path(where+'.tmp')
        tmp.write_bytes(s.raw)
        os.replace(tmp,where)
    start=time.monotonic()
    best=100.
    for i in range(a.epochs):
        lr=a.lr*max(.08,(1-i/a.epochs)**.8)
        run(train,lr)
        m=run(val,0)
        loss=m[0,1]/m[0,2]
        print(i,round(time.monotonic()-start,1),round(loss,6),
            'changes',(100*m[:,3]/len(val)).round(1).tolist(),
            'wins',m[:,4].astype(int).tolist(),'score',m[:,5].astype(int).tolist(),flush=True)
        if loss<best:
            best=loss;write(a.out+'.bin')
        if i in (0,3,8) or i==a.epochs-1:write(a.out+'_'+str(i)+'.bin')
if __name__=='__main__':main()
