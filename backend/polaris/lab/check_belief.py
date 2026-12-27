import numpy as np
import ctypes as c,time,argparse
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
def main():
    pa=argparse.ArgumentParser()
    pa.add_argument('--lib',default='work/judge.dll')
    pa.add_argument('--seats',type=int,default=100)
    pa.add_argument('--jobs',type=int,default=3)
    pa.add_argument('--constraints',action='store_true')
    pa.add_argument('--recall',action='store_true')
    pa.add_argument('--older',type=float,default=0)
    args=pa.parse_args()
    dll=c.CDLL(str(Path(args.lib).resolve()))
    datasets=[Path(f'work/data/observ{i}.bin').read_bytes() for i in range(7)]
    prior=Path('work/style.bin').read_bytes()
    def trial(item):
        arr,data=item
        metric=np.zeros(75,dtype='d')
        z=dll.test_samples(data,len(data),args.seats,29814+arr,net,prior,config,c.c_void_p(metric.ctypes.data))
        assert z==args.seats
        assert not (metric[72:74]>0).any(),metric[72:]
        return metric[:72].reshape(3,24)
    st=time.monotonic()
    with ThreadPoolExecutor(args.jobs) as pool:
        for name in (['belief'] if args.recall else ['close','belief']):
            net=Path(f'work/{name}.bin').read_bytes()
            grid=[(t,a) for t in [.48,.625] for a in [0,.35,.65,1.]] if args.recall else [(t,0) for t in ([0,.35,.55,.75,1.] if name=='close' else [.35,.55,.75,1.])]
            for beta,recall in grid:
                config=(c.c_float*8)(beta,2,74,8,48,int(args.constraints),recall,args.older)
                res=np.stack(list(pool.map(trial,enumerate(datasets))))
                m=res.sum(0);m/=m[:,23:24];s=res[-2:].sum(0);s/=s[:,23:24]
                print(name,beta,recall,'rank',m[:,:16].sum(1).round(3).tolist(),
                      'big pair bomb finish low pair run errors',m[:,16:23].sum(0).round(4).tolist(),
                      'strong',s[:,:16].sum(1).round(3).tolist(),round(time.monotonic()-st,1),flush=True)
if __name__=='__main__':main()
