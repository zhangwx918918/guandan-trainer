"""Independently compute score signs, check all physical decks and aggregate by pair."""
from __future__ import annotations
from pathlib import Path
import json, csv, argparse, gzip, statistics
from itertools import chain
import arena
import match

CARD_IDS={f'{s}{v}-{p}' for p in range(2) for v in [*range(3,16),20,21]
          for s in ('HDCS' if v<=15 else 'J')}
LABELS=['2','3','4','5','6','7','8','9','10','J','Q','K','A']
ROLES=['User','RightBot','PartnerBot','LeftBot']
def require(ok,where):
    if not ok:raise ValueError(f'Check failed at {where}')
def normalize(hands):
    return arena.digest([sorted(k.split('-')[0] for k in hand) for hand in hands])
def check_deck(d):
    hands=d['hands']
    require(len(hands)==4 and all(len(h)==27 for h in hands),'four complete hands')
    require(set(chain.from_iterable(hands))==CARD_IDS,'108 unique physical cards')
    first=next(k for k,h in enumerate(hands) if any(i.startswith('D3-') for i in h))
    require(d['first']==first,'starter')
    return normalize(hands)
def check_score(g,side):
    ranks=g['order']
    require(sorted(ranks)==list(range(4)),'finish order')
    base=(4-ranks.index(ranks[0]^2))*100
    mult=g['mult']
    require(mult>0 and mult&(mult-1)==0,'multiplier')
    sign=1-2*((ranks[0]^side)&1)
    require(g['base']==base*sign,'promotion')
    require(g['net']==min(2400,mult*base)*sign,'score with cap')
    return g['net']
def metric(r):
    wins=sum(g['net']>0 for g in r['games'])
    return [wins*.5,sum(g['net'] for g in r['games'])*.5]
def paired_delta(a,b):
    by_id={r["sha256"]:r for r in a}
    common=[(by_id[z['sha256']],z) for z in b if z['sha256'] in by_id]
    require(len(common)>=2,'shared layouts')
    def estimate(z):
        d=1.96*statistics.stdev(z)/(len(z)**.5);s=statistics.mean(z)
        return [round(x,5) for x in (s,s-d,s+d)]
    d0=[100*(metric(y)[0]-metric(x)[0]) for x,y in common]
    d1=[metric(y)[1]-metric(x)[1] for x,y in common]
    flips=[(a['net'],b['net']) for x,y in common for a,b in zip(x['games'],y['games'])]
    return dict(pairs=len(common),gain=sum(x<0<y for x,y in flips),loss=sum(x>0>y for x,y in flips),
                win_pp=estimate(d0),net=estimate(d1))
def singles(rows,seen,csv_file):
    groups=[[] for l in LABELS];m=[0,0];starts=[0,0]
    rotations=[0,0]
    with csv_file.open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f)
        out.writerow(['pair','level','starter','deal_sha256','even_order','even_base','even_x','even_net',
                      'odd_order','odd_base','odd_x','odd_net','pair_wins','pair_net'])
        for row in rows:
            h=row['deal']
            key=check_deck(h);require(key not in seen,'deal reuse');seen.add(key)
            require(arena.digest(h)==row['sha256'],'layout checksum')
            require(h['level']==(15 if row['l']==0 else row['l']+2),'level')
            require(len(row['games'])==2,'side swap')
            groups[row['l']].append(row)
            line=[row['i'],LABELS[row['l']],ROLES[h['first']],row['sha256']]
            for side,g in enumerate(row['games']):
                require(g['layout']==row['sha256'],'layout mismatch')
                score=check_score(g,side)
                rotations[side]+=score>0
                i=(h['first']^side)&1;m[i]+=score>0;starts[i]+=score
                line.extend([''.join(str(i) for i in g['order']),g['base'],g['mult'],score])
            out.writerow(line+[int(2*z) for z in metric(row)])
    info=arena.summary(rows)
    info['wins_by_side']=rotations
    info['won_when_starting_or_not']=m
    info['net_when_starting_or_not']=starts
    info['levels']={}
    for level,batch in zip(LABELS,groups):
        if batch:
            info['levels'][level]=dict(games=2*len(batch),wins=sum(g['net']>0 for r in batch for g in r['games']),
                net=sum(g['net'] for r in batch for g in r['games']))
    return info
def matches(rows,seen,csv_file):
    with csv_file.open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f)
        out.writerow(['pair','round','raw_sha256','side','level','starter','tribute','anti','order','base','mult','net','match_over'])
        for row in rows:
            ended=[False,False]
            for j,r in enumerate(row['rounds']):
                k=check_deck(r['raw']);require(k not in seen,'raw deal reuse');seen.add(k)
                for side,g in enumerate(r['games']):
                    require((g is None)==ended[side],'match length')
                    if not g:continue
                    check_score(g,side)
                    who='AB'[g['order'][0]%2]
                    expected=g['levels'][who]==12 and abs(g['base'])>=200
                    require(expected==g['over'],'passing A')
                    if expected:
                        require(int(g['net']>0)==row['wins'][side],'overall winner')
                        ended[side]=True
                    t=g.get('tribute') or {}
                    out.writerow([row['i'],j+1,arena.digest(r['raw']),side,
                          LABELS[0 if g['level']==15 else g['level']-2],ROLES[g['first']],t.get('mode','none'),t.get('anti',False),
                          ''.join(str(i) for i in g['order']),g['base'],g['mult'],g['net'],int(expected)])
            require(all(ended),'incomplete match')
    return match.summary(rows)
def reference_layouts(paths):
    layouts=set()
    for p in paths:
        with (gzip.open if str(p).endswith('.gz') else open)(p,'rt',encoding='utf8') as f:
            for line in f:
                if not line.strip():continue
                r=json.loads(line)
                if 'deal' in r:layouts.add(normalize(r['deal']['hands']))
                elif 'rounds' in r:
                    for rnd in r['rounds']:layouts.add(normalize(rnd['raw']['hands']))
    return layouts
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('logs',nargs='+',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--exclude',nargs='*',type=Path,default=[])
    a=parser.parse_args()
    a.output.mkdir(exist_ok=True,parents=True)
    seen=reference_layouts(a.exclude)
    count=len(seen)
    result={'prior_layouts':count,'runs':{}}
    for path in a.logs:
        data=arena.read(path)
        name=path.name.split('.')[0]
        func=matches if 'rounds' in data[0] else singles
        result['runs'][name]=func(data,seen,a.output/(name+'.csv'))
    result['new_layouts']=len(seen)-count
    result['duplicates']=0
    (a.output/'audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print('Verified',len(seen)-count,'new layouts;',count,'reference layouts')
if __name__=='__main__':main()
