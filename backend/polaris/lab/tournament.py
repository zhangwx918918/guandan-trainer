"""Fast, simulated same-deal comparisons for development only. See arena.py for official games."""
from collect import player
from concurrent.futures import ThreadPoolExecutor
import ctypes as ct, time, argparse
import numpy as np
from pathlib import Path
def main():
    pa=argparse.ArgumentParser()
    pa.add_argument('--lib',default='work/contrast2.dll')
    pa.add_argument('--home',required=True)
    pa.add_argument('--away',default='work/style.bin')
    pa.add_argument('--rates',default='0.03,0.08,0.14,0.22,0.4')
    pa.add_argument('--pairs',type=int,default=4000)
    pa.add_argument('--jobs',type=int,default=6)
    pa.add_argument('--seed',type=int,default=510237)
    pa.add_argument('--pressure')
    a=pa.parse_args()
    dll=ct.CDLL(str(Path(a.lib).resolve()))
    away,opp=player(a.away)
    pressure=Path(a.pressure).read_bytes() if a.pressure else None
    if pressure:assert len(pressure)==88320
    start=time.monotonic()
    def run(i):
        n=min(a.pairs-i,128)
        result=np.empty((n,2,2),dtype=np.int32)
        seed=ct.c_ulonglong((a.seed+i)*0xd6e8feb86659fd93)
        if pressure:
            dll.pressure_match(home,away,pressure,seed,n,me,opp,ct.c_float(float(rate)),ct.c_void_p(result.ctypes.data))
        else:dll.series(home,away,seed,n,me,opp,ct.c_void_p(result.ctypes.data))
        return result
    last=None
    def stat(y):
        s=y.mean(axis=1)
        return np.round([s.mean(),s.std()/np.sqrt(len(s))],3).tolist()
    with ThreadPoolExecutor(a.jobs) as pool:
        for rate in a.rates.split(','):
            home,me=player(a.home.replace('@',rate))
            r=np.concatenate(list(pool.map(run,range(0,a.pairs,128))))
            win=(r[:,:,0]>0)*100.
            print(rate,'pct',stat(win),'net',stat(r[:,:,1]*100.),'base',stat(r[:,:,0]*100.),
                  'delta',stat(win-last) if last is not None else None,round(time.monotonic()-start,1),flush=True)
            last=win
if __name__=='__main__':main()
