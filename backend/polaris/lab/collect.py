"""Generate paired branch outcomes with locally simulated public-information players."""
import ctypes as ct, argparse, os, time, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

def player(path):
    # Format: net.bin,utility.bin:penalty:logit_scale,...
    name,_,mix=path.partition('~')
    parts=name.split(',')
    models=[Path(parts[0]).read_bytes()]
    cfg=[len(parts)-1]
    for part in parts[1:]:
        src,r,f=part.rsplit(':',2)
        models.append(Path(src).read_bytes());cfg.extend((float(r),float(f)))
    lengths=[len(m) for m in models]
    assert len(parts)<=7 and lengths==sorted(lengths) and all(x in (18560,46272) for x in lengths)
    cfg[0]+=9*lengths.count(46272)
    args=(ct.c_float*14)(*cfg)
    args[13]=float(mix or 0)
    if args[13]:assert 0<args[13]<=1 and lengths.count(46272)==3
    return b''.join(models),args

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--lib',default='work/contrast.dll')
    parser.add_argument('--home',default='work/style.bin')
    parser.add_argument('--away',default=None)
    parser.add_argument('--mix',default=None,help='Use another opposing policy for one batch in five')
    parser.add_argument('--mix-percent',type=int,default=20)
    parser.add_argument('--out',default='work/data/branches.dat')
    parser.add_argument('--jobs',type=int,default=6)
    parser.add_argument('--seed',type=int,default=819723242)
    parser.add_argument('--temp',type=float,default=2.5)
    parser.add_argument('--games',type=int,default=180000)
    a=parser.parse_args()
    dll=ct.CDLL(str(Path(a.lib).resolve()))
    sz=dll.pair_size()
    home,ha=player(a.home)
    away,aa=player(a.away or a.home)
    alt,ab=player(a.mix or a.away or a.home)
    start=time.monotonic()
    def batch(i):
        n=min(100,a.games-i)
        buf=ct.create_string_buffer(n*432*sz)
        seed=(a.seed+i)*0x9e3779b97f4a7c15
        amount=a.mix_percent
        swap=i%500==400 if amount==20 else ((i//100*37+11)%100<amount)
        second,params=(alt,ab) if swap else (away,aa)
        k=dll.collect(home,second,ct.c_ulonglong(seed),n,buf,ct.c_float(a.temp),ha,params)
        return buf[:k*sz]
    with open(a.out,'xb') as file,ThreadPoolExecutor(a.jobs) as pool:
        count=0
        for j,chunk in enumerate(pool.map(batch,range(0,a.games,100))):
            file.write(chunk)
            count+=len(chunk)//sz
            if j==0 or (j+1)%50==0:
                file.flush()
                print((j+1)*100,count,round(time.monotonic()-start,2),flush=True)
if __name__=='__main__':main()
