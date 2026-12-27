"""Polaris public-information Guandan agent, native C++ core with a Python adapter."""
from __future__ import annotations
from pathlib import Path
import ctypes as ct
import os, sys, json, math
from functools import lru_cache

ROOT=Path(__file__).resolve().parent
ROLES=['User','RightBot','PartnerBot','LeftBot']
RANKS=(15,*range(3,15),20,21)
PACK=[f'{s}{r}-{d}' for d in (0,1) for r in RANKS for s in ('HDCS' if r<=15 else 'J')]
INDEX={x:i for i,x in enumerate(PACK)}
LIB=ct.CDLL(str(ROOT/('polaris.dll' if os.name=='nt' else 'polaris.dylib' if sys.platform=='darwin' else 'polaris.so')))
MODEL=(ROOT/'policy.bin').read_bytes()
if len(MODEL)!=LIB.model_size():raise RuntimeError("model size mismatch")
ADV=(ROOT/'value.weights').read_bytes()
if len(ADV)!=len(MODEL):raise RuntimeError('value size mismatch')
LAYERS=[MODEL,ADV]+[p.read_bytes() for p in sorted(ROOT.glob('round*.weights'))]
BELIEF=(ROOT/'belief.weights').read_bytes()
if not all(len(x)==len(MODEL) for x in [*LAYERS,BELIEF]):raise RuntimeError("weights mismatch")
WIDE=[p.read_bytes() for p in sorted(ROOT.glob('tactic*.weights'))]
if any(len(x)!=46272 for x in WIDE):raise RuntimeError("tactical weights mismatch")
STACK=b''.join(LAYERS+WIDE)
PRESSURE=(ROOT/'pressure.weights').read_bytes() if (ROOT/'pressure.weights').exists() else b''
NET=ct.create_string_buffer(STACK+BELIEF+PRESSURE)
SETTINGS=ROOT/'presets.json'
PRESETS={k:tuple(v) for k,v in json.loads(SETTINGS.read_text(encoding="utf-8")).items()}
A=ct.POINTER(ct.c_int)
F=ct.POINTER(ct.c_float)
LIB.decide.argtypes=[A,A,A,A,ct.c_void_p,F,F]
LIB.decide.restype=ct.c_int
def ids(move):
    return move.get('card_ids') or [str(getattr(x,'id',x)) for x in move.get('cards',())]

def level_of(valid,last,history,hand):
    for m in [last or {},*valid]:
        if m.get('level_rank'):return int(m['level_rank'])
        if m.get('type')==1 and m.get('rank')==15:
            return int(ids(m)[0][1:-2])
    for rec in reversed(history):
        if rec.get('level_rank'):return int(rec['level_rank'])
    for m in [last or {},*valid]:
        t=int(m.get('type') or 0)
        if t in (2,3,4,20,21,40,41,42,43,44) and int(m.get('rank',0))==15:
            return int(ids(m)[0][1:-2])
    return 15

@lru_cache(maxsize=65536)
def kind(desc,cards,level):
    n=len(cards)
    if not n:return 0,0
    nat=[int(k[1:-2]) for k in cards if not k.startswith('H'+str(level)+'-')]
    def power(v):return 15 if v==level else 2 if v==15 else v
    if n==1:return 1,power(int(cards[0][1:-2]))
    if n==2:return 2,power(nat[0] if nat else level)
    if n==3:return 3,power(nat[0] if nat else level)
    if '四大天王' in desc or all(r>15 for r in nat):return 100,255
    for prefix,t in [('同花顺',30),('顺子',5),('钢板',7),('连对',6)]:
        if desc.startswith(prefix):
            end=desc.split('-')[-1].strip()
            p={'A':14,'K':13,'Q':12,'J':11}.get(end)
            if p is None:p=int(end) if end.isdigit() else max([2 if r==15 else r for r in nat] or [5])
            return t,p
    if n==5 and ('带' in desc or len(set(nat))>=2):
        if '带' in desc or len(set(nat))<=2:return 4,power(nat[0])
        return 5,max(power(x) for x in nat)
    if n==6 and len(set(nat))>=2:
        return (7 if len(set(nat))==2 else 6),max(nat)
    return (n+16 if n<6 else n+34),power(nat[0])

def encode(role,valid,last,counts,hand,history,finished,level,full_open=False,known_hands=None):
    k=ROLES.index(role)
    rel={p:(j-k)%4 for j,p in enumerate(ROLES)}
    sizes=[int(counts.get(ROLES[(k+j)%4],27)) for j in range(4)]
    sizes[0]=len(hand)
    if not all(0<=s<=27 for s in sizes):raise ValueError('invalid remaining_counts')
    done=[rel[x] for x in finished]
    if len(done)>2 or len(done)!=len(set(done)) or 0 in done:
        raise ValueError('invalid finish order for the active seat')
    if len(hand)!=len(set(hand)) or any(k not in INDEX for k in hand):
        raise ValueError("Expected distinct physical IDs such as D3-0")
    used=set(hand)
    events=[]
    passes=exponent=records=0
    consistent=True
    for rec in history:
        action=rec.get("action")
        if action=="ROUND_END":
            passes=0
            continue
        if action not in ("PLAY","PASS"):continue
        who=rel[rec["player"]]
        cards=tuple(ids(rec)) if action=='PLAY' else ()
        if cards:
            if rec.get('type') and rec.get('rank'):
                t,p=int(rec['type']),min(255,int(rec['rank']))
            else:t,p=kind(rec.get('desc',''),cards,level)
            if len(cards)>10 or len(set(cards))!=len(cards) or any(c in used for c in cards):consistent=False
            used.update(cards)
            if t==100:exponent+=3
            elif t>=40:exponent+=len(cards)-5
            passes=0
        else:t=p=0;passes+=1
        events.extend((who,t,p,len(cards)))
        events.extend(INDEX[x] for x in cards)
        records+=1
    top=last or {}
    if top and not top.get('type') and ids(top):
        t,p=kind(top.get('desc',''),tuple(ids(top)),level)
    else:t,p=int(top.get("type") or 0),min(255,int(top.get("rank") or 0))
    owner=rel.get(top.get('player'),0)
    if t in (1,2,3,4) and p not in (*range(2,16),20,21):
        raise ValueError('invalid trick rank')
    if full_open:
        if known_hands is None:
            raise ValueError("known_hands required for full_open")
        pool=[]
        for j in range(1,4):
            who=ROLES[(k+j)%4]
            cards=[str(getattr(c,'id',c)) for c in known_hands.get(who,())]
            if len(cards)!=sizes[j]:
                raise ValueError(f"known_hands[{who}] size {len(cards)} != remaining {sizes[j]}")
            if len(cards)!=len(set(cards)) or any(c not in INDEX for c in cards):
                raise ValueError(f"invalid known_hands[{who}]")
            if any(c in used for c in cards):
                consistent=False
            pool.extend(INDEX[c] for c in cards)
        if len(pool)!=sum(sizes[1:]):
            raise ValueError("known_hands total mismatch")
    else:
        pool=[i for i,c in enumerate(PACK) if c not in used]
    complete=(consistent and len(pool)==sum(sizes[1:]) and len(done)==sizes.count(0)
              and all(not sizes[i] for i in done) and len(done)<=2
              and (len(done)<2 or (done[0]^done[1])&1) and (full_open or not t or owner!=0))
    if len(hand)>27 or not hand or records>432 or len(valid)>336 or not consistent:
        raise ValueError('invalid cards or history')
    header=[RANKS.index(level),*sizes,t,p,len(ids(top)),owner,passes if t else 0,
            len(done),*(done+[0,0])[:2],int(complete),records,exponent,len(valid),int(full_open)]
    pos={x:1<<i for i,x in enumerate(hand)}
    choices=[]
    for m in valid:
        cards=ids(m)
        ct_type=int(m['type'])
        power=min(255,int(m['rank']))
        if (ct_type not in (0,1,2,3,4,5,6,7,20,21,30,40,41,42,43,44,100)
                or (ct_type in (1,2,3,4) and not (2<=power<=15 or power in (20,21)))
                or bool(cards)!=bool(ct_type) or len(cards)!=len(set(cards)) or len(cards)>10):
            raise ValueError('invalid legal move')
        choices.extend((sum(pos[c] for c in cards),ct_type,power))
    deck=[INDEX[c] for c in hand]+pool
    return tuple((ct.c_int*len(arr))(*arr) for arr in [header,choices,deck,events])

def choose_move(role, valid_moves, last_move=None, remaining_counts=None, hand_cards=None,
                history=None, finished_players=None, *, strength="strong", level_rank=None,
                explain=None, config=None, known_hands=None, full_open=False):
    """Return the exact ID from valid_moves. Supply physical card IDs and the numeric level."""
    if not valid_moves:raise ValueError("empty legal list")
    if len(valid_moves)==1:return int(valid_moves[0]['id'])
    if strength not in PRESETS:raise ValueError(strength)
    hand=[str(getattr(c,'id',c)) for c in (hand_cards or ())]
    if not hand:raise ValueError("hand_cards required")
    history=history or ()
    level=int(level_rank or level_of(valid_moves,last_move,history,hand))
    if level==2:level=15
    full_open=bool(full_open or known_hands is not None)
    args=encode(role,valid_moves,last_move,remaining_counts or {},hand,history,finished_players or (),level,
                full_open=full_open,known_hands=known_hands)
    out=(ct.c_float*(len(valid_moves)*4+32))()
    cfg=(ct.c_float*32)(*(PRESETS[strength] if config is None else config))
    cfg[30]=len(STACK)
    if cfg[28]>0 and len(PRESSURE)!=88320:raise ValueError('missing pressure model')
    if cfg[21]>0:
        if len(LAYERS)!=1+int(cfg[7]>0)+int(cfg[13]>0)+int(cfg[17]>0) or len(WIDE)<sum(cfg[k]>0 for k in [21,23,25]):
            raise ValueError('missing policy layer')
    if cfg[0] not in (0,1,2) or not all(math.isfinite(z) for z in cfg) or (cfg[0] and not 1<=cfg[1]<=4096):
        raise ValueError('invalid search settings')
    if (cfg[13]>0 and len(LAYERS)<3) or (cfg[17]>0 and len(LAYERS)<4):raise ValueError('not enough networks')
    if (cfg[17]>0 and cfg[13]<=0) or (cfg[13]>0 and cfg[7]<=0) or (cfg[23]>0 and cfg[21]<=0) or (cfg[25]>0 and cfg[23]<=0):
        raise ValueError('missing policy layer')
    j=LIB.decide(*args,NET,cfg,out)
    if j<0 or j>=len(valid_moves):raise RuntimeError(f'native index {j}')
    if explain is not None:
        explain.update(level=level,complete=bool(args[0][13]),chosen=j,
                       full_open=full_open,
                       choices=[list(out[i*4:i*4+4]) for i in range(len(valid_moves))],
                       diagnostics=list(out[4*len(valid_moves):]))
    return int(valid_moves[j]['id'])
