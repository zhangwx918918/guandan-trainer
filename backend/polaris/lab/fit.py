"""Fit the compact legal-action model. Independent game logs in gather.py format."""
import ctypes as c, time, argparse, pathlib, random, os, json
P=pathlib.Path
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--lib',default='work/fit.dll')
    parser.add_argument('--folder',default='work/data')
    parser.add_argument('--name',default='work/style')
    parser.add_argument('--seed',default=22117,type=int)
    parser.add_argument('--start')
    parser.add_argument('--passes',default=18,type=int)
    parser.add_argument('--limit',default=99999,type=int)
    parser.add_argument('--glob',default='observ*.bin')
    parser.add_argument('--belief',action='store_true')
    parser.add_argument('--snapshot',action='store_true',help='Use the original 7 stream offsets of the behavior model')
    parser.add_argument('--nearby',action='store_true',help='Use 1–3 swaps instead of a uniform alternative')
    a=parser.parse_args()
    lib=c.CDLL(str(P(a.lib).resolve()))
    for f in ('dataset','init_train'):getattr(lib,f).restype=c.c_void_p
    dllptr=c.c_void_p
    d=dllptr(lib.dataset(850 if a.belief else 2500))
    test=[dllptr(lib.dataset(128)) for i in range(2)]
    st=(c.c_int*3)()
    rng=random.Random(a.seed)
    start=time.monotonic()
    size=lib.weights(None,None)
    initial=P(a.start).read_bytes() if a.start else None
    assert not initial or len(initial)==size
    t=dllptr(lib.init_train(a.seed,initial))
    for j,f in enumerate(sorted(P(a.folder).glob(a.glob))):
        raw=f.read_bytes()
        g=[]
        i=0
        while i+2<len(raw):
            end=i+2+int.from_bytes(raw[i:i+2],"little")
            if end>len(raw):break
            g.append(raw[i:end]);i=end
        if a.snapshot:g=g[:[3671,3714,3730,3714,3729,586,600][j]]
        idx=1 if f.stem[-1] in '56' else 0
        val_size=min(len(g)//6,180 if idx==0 else 240)
        val=b''.join(g[:val_size])
        train=b''.join(g[val_size:val_size+a.limit])
        for obj,buf in ((test[idx],val),(d,train)):
            n=lib.evidence_examples(obj,buf,len(buf),1000000,st,rng.randrange(1,2**31),int(a.nearby)) if a.belief else lib.examples(obj,buf,len(buf),1000000,st)
            if st[2] or n<0:raise RuntimeError((f,n,list(st)))
        print(f.name,n,list(st),round(time.monotonic()-start,1),flush=True)
    def run(data,lr):
        s=(c.c_double*8)()
        lib.epoch(t,data,c.c_float(lr),256,s)
        z,h,n,opts,lead,ok,late,right=s
        if n==0:return []
        return [round(x,5) for x in (z/n,h/n,ok/max(1,lead),right/max(1,late),n)]
    def save(where):
        out=c.create_string_buffer(size)
        lib.weights(t,out)
        tmp=P(where+'.tmp')
        tmp.write_bytes(out.raw)
        os.replace(tmp,where)
    best=999
    for epoch in range(a.passes):
        lr=(.0022 if a.start else .007)*max(.1,(1-epoch/a.passes)**.76)
        train=run(d,lr)
        vals=[run(test[i],0) for i in range(2)]
        score=sum(x[0] for x in vals if x)
        if score<best:
            best=score
            save(a.name+'.bin')
        if epoch in (0,3,7) or epoch==a.passes-1:save(a.name+'_'+str(epoch)+'.bin')
        print(epoch,round(time.monotonic()-start,1),train,vals,flush=True)
if __name__=="__main__":main()
