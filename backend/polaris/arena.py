"""Blind mirror-pair arena. Each line is one indivisible pair, with all actions for replay."""
from __future__ import annotations
from pathlib import Path
import sys, os, time, hashlib, argparse, json, importlib.util, random, gzip
from concurrent.futures import ProcessPoolExecutor
from statistics import mean,stdev

ROOT=Path(__file__).resolve().parent
BASE_FILES=['backend/'+x+'.py' for x in ('rules','game_engine','scoring','models','upgrade','tribute')]
GEM_FILES=['guandan_master_bot.py', 'guandan_engine.dll']
def dig(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def digest(x):
    return hashlib.sha256(json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def module(file,name):
    spec=importlib.util.spec_from_file_location(name,str(file))
    m=importlib.util.module_from_spec(spec)
    sys.modules[name]=m
    spec.loader.exec_module(m)
    return m

def setup(conf):
    global A,Game,Card,LEVEL_LABELS,gemini,bot,alt
    A=conf
    os.environ['GUANDAN_LOG_LEVEL']='ERROR'
    sys.path.insert(0,A.base)
    sys.dont_write_bytecode=True
    from backend.game_engine import GuandanGame as Game
    from backend.models import Card
    from backend.upgrade import LEVEL_LABELS
    if getattr(A,'verify',False):return
    if A.gem:
        path=Path(A.gem)
        gemini=module(path/GEM_FILES[0],'competition_original')
        if gemini.backend_name()!='C++ search':raise RuntimeError('Gemini native engine unavailable')
    bot=module(Path(A.bot)/'polaris.py','home_bot')
    alt=module(Path(A.alt)/'polaris.py','other_bot') if A.alt else None

def start(level,record=None,previous=None):
    g=Game("paired")
    if previous:g.start_game(*previous)
    else:g.start_game(previous_level_state={'levels':{'A':level,'B':level},
                  'current_level':level,'current_label':LEVEL_LABELS[level]})
    if record is not None:
        if previous:raise ValueError("cannot replace tribute deals")
        assert len(set(sum(record['hands'],[])))==108
        pack={x.id:x for h in g.hands.values() for x in h}
        g.hands={r:[pack[x] for x in ids] for r,ids in zip(g.players,record['hands'])}
        g.initial_hands={r:[x.id for x in h] for r,h in g.hands.items()}
        g.current_turn_index=g._find_starter_idx()
        assert g.current_turn_index==record['first']
    # Replace only the optional disk replay sink. All decisions and rules stay upstream.
    g.save_history=lambda:None
    return g

def layout(g):
    hands=[[c.id for c in g.hands[p]] for p in g.players]
    assert all(hands[i]==g.initial_hands[p] for i,p in enumerate(g.players))
    return {'hands':hands,'first':g.current_turn_index,'level':int(g.level_rank)}

def play(g,side,expected=None,actions=None):
    startpos=layout(g)
    if expected is not None:assert startpos==expected
    indices=[];times=[[],[]]
    while g.state=='playing':
        who=g.current_turn_index
        p=g.players[who]
        moves=g.get_legal_moves_for_current_player()
        own=who%2==side
        if actions is not None:idx=actions[len(indices)]
        elif len(moves)==1:idx=moves[0]['id']
        else:
            player=bot if own else (alt or gemini)
            strength=A.strength if own else A.against
            params=(p,moves,g.last_move,{r:len(h) for r,h in g.hands.items()},
                    [x.id for x in g.hands[p]],g.history,g.finished_players)
            tick=time.perf_counter_ns()
            idx=player.choose_move(*params,strength=strength,level_rank=int(g.level_rank))
            times[0 if own else 1].append((time.perf_counter_ns()-tick)//1000)
        if type(idx) is not int or not 0<=idx<len(moves) or moves[idx]['id']!=idx:
            raise ValueError((p,idx,len(moves)))
        result=g.execute_move(p,idx,moves)
        if 'error' in result:raise RuntimeError(result)
        indices.append(idx)
        if len(indices)>432:raise RuntimeError('unbounded game')
    result=g.final_result
    ranks=[g.players.index(p) for p in result['rank_order']]
    score=result['scores'][g.players[side]]
    assert (ranks[0]%2==side)==(score>0)
    info=result['info']
    first_action=next(e for e in g.history if e.get('action')=='PLAY')
    assert g.players.index(first_action['player'])==startpos['first']
    return dict(order=ranks,base=info['base']*(1 if score>0 else -1),mult=info['mult'],
              net=score,actions=indices,us=times,layout=digest(startpos))

def run_pair(item):
    i,level,rec=item
    g=start(level,rec)
    startpos=layout(g)
    if rec:assert startpos==rec
    g2=start(level,startpos)
    if i%2:
        y=play(g2,1,startpos);x=play(g,0,startpos)
    else:
        x=play(g,0,startpos);y=play(g2,1,startpos)
    return dict(i=i,l=level,deal=startpos,sha256=digest(startpos),games=[x,y])

def verify_pair(r):
    for side,st in enumerate(r['games']):
        g=start(r['l'],r['deal'])
        trial=play(g,side,r['deal'],st['actions'])
        for k in ('base','mult','net','order','actions','layout'):
            if trial[k]!=st[k]:raise RuntimeError((r['i'],k))
        assert len(st['actions'])==len(trial['actions']) and trial['layout']==r['sha256']
    return True

def read(path):
    opener=gzip.open if str(path).endswith('.gz') else open
    with opener(path,'rt',encoding='utf-8') as file:
        return [json.loads(s) for s in file if s.strip()]

def summary(data):
    n=len(data)
    assert n and len({x['i'] for x in data})==n
    assert len({digest(x['deal']['hands']) for x in data})==n
    for row in data:
        assert len(row['games'])==2
        assert row['sha256']==digest(row['deal'])==row['games'][0]['layout']==row['games'][1]['layout']
    games=[g for r in data for g in r["games"]]
    def estimate(f):
        v=[sum(f(g) for g in r['games'])/2 for r in data]
        a=mean(v);e=1.96*stdev(v)/n**.5 if n>1 else 0
        return [round(y,5) for y in [a,a-e,a+e]]
    def timing(k):
        y=sorted(t for g in games for t in g['us'][k])
        return [len(y),round(mean(y)/1000,4),y[len(y)//2]/1000,y[int(len(y)*.95)]/1000,y[-1]/1000] if y else []
    wins=[sum(g['net']>0 for g in r['games']) for r in data]
    return dict(pairs=n,games=2*n,wins=sum(wins),win_pct=estimate(lambda g:100*(g['net']>0)),
                average_net=estimate(lambda g:g['net']),total_net=sum(g['net'] for g in games),
                average_base=estimate(lambda g:g['base']),both_split_neither=[wins.count(j) for j in (2,1,0)],
                outcomes=[sum(g['base']==i for g in games) for i in [300,200,100,-100,-200,-300]],
                home_ms=timing(0),away_ms=timing(1))

def fingerprint(a):
    m=dict(base={f:dig(Path(a.base)/f) for f in BASE_FILES})
    for label,folder in [('home',a.bot),('away',a.alt or a.gem)]:
        path=Path(folder)
        files=GEM_FILES if label=='away' and not a.alt else ['polaris.py','polaris.dll','policy.bin']+sorted(f.name for f in path.glob("*.weights"))
        if 'polaris.py' in files and (path/'presets.json').is_file():files.append('presets.json')
        m[label]={f:dig(path/f) for f in files}
    return m

def main():
    pa=argparse.ArgumentParser()
    pa.add_argument('--base',required=True)
    pa.add_argument('--bot',default=str(ROOT))
    pa.add_argument('--gem')
    pa.add_argument('--alt')
    pa.add_argument('--strength',default='strong')
    pa.add_argument('--against',default='max')
    pa.add_argument('--jobs',type=int,default=4)
    pa.add_argument('--pairs',type=int,default=130)
    pa.add_argument('--level',type=int,default=-1,help='0 for 2 through 12 for A, -1 balanced')
    pa.add_argument('--out',required=True)
    pa.add_argument('--deals')
    pa.add_argument('--verify',action='store_true')
    pa.add_argument('--resume',action='store_true')
    a=pa.parse_args()
    if not(a.verify or a.alt or a.gem):pa.error('--gem or --alt required to run new games')
    out=Path(a.out)
    if a.verify:
        data=read(out)
        with ProcessPoolExecutor(a.jobs,initializer=setup,initargs=(a,)) as pool:
            if not all(pool.map(verify_pair,data,chunksize=5)):raise RuntimeError('replay failed')
        print('Replayed',len(data)*2,summary(data))
        return
    cfg=dict(fingerprint=fingerprint(a),strength=a.strength,against=a.against,
             pairs=a.pairs,level=a.level,deals=dig(a.deals) if a.deals else None)
    config=out.with_suffix('.config.json')
    if a.resume:
        assert json.loads(config.read_text())==cfg
        data=read(out)
    else:
        if out.exists() or config.exists():raise FileExistsError(out)
        config.write_text(json.dumps(cfg,indent=2))
        data=[]
    completed={x['i'] for x in data}
    levels=[(j%13 if a.level<0 else a.level) for j in range(a.pairs)]
    random.Random(172859).shuffle(levels)
    items=[(i,level,None) for i,level in enumerate(levels)]
    if a.deals:
        items=[(d['i'],d['l'],d['deal']) for d in read(a.deals)[:a.pairs]]
    assert len(items)==a.pairs
    items=[row for row in items if row[0] not in completed]
    starttime=time.monotonic()
    with open(out,'a',encoding='utf-8',buffering=1) as file, ProcessPoolExecutor(a.jobs,initializer=setup,initargs=(a,)) as pool:
        for d in pool.map(run_pair,items):
            file.write(json.dumps(d,separators=(',',':'))+'\n')
            data.append(d)
            n=len(data)
            if n in (1,5,10) or n%50==0:
                print(n,round(time.monotonic()-starttime,1),round(sum(g['net']>0 for r in data for g in r['games'])*50/n,2),
                      round(sum(g['net'] for r in data for g in r['games'])/(2*n),2),flush=True)
    assert fingerprint(a)==cfg['fingerprint']
    s=summary(data)
    print(json.dumps(s,indent=1))
    out.with_suffix('.stats.json').write_text(json.dumps(s,indent=2))
if __name__=="__main__":main()
