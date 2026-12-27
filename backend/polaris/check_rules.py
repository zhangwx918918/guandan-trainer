"""Compare native simulation to a clean checkout, including exactly which copies are consumed."""
import argparse, random, ctypes as ct, sys, os
from pathlib import Path
from collections import Counter

def check(base,lib,n):
    sys.path.insert(0,str(Path(base).resolve()))
    os.environ["GUANDAN_LOG_LEVEL"]="ERROR"
    from backend.models import Card, Suit, Rank
    from backend.rules import PatternRecognizer, Comparator
    from backend.upgrade import LEVEL_RANKS
    call=ct.CDLL(str(Path(lib).resolve())).list_moves
    deck=[Card(Suit(s),Rank(r),f"{s}{r}-{d}") for d in range(2)
          for r in [15,*range(3,15),20,21] for s in ('HDCS' if r<=15 else 'J')]
    ix={c.id:i for i,c in enumerate(deck)}
    rng=random.Random(24926811)
    out=(ct.c_int*1024)()
    trials,actions=0,0
    for lv,level in enumerate(LEVEL_RANKS):
        for j in range(n):
            rng.shuffle(deck)
            cards=deck[:rng.randint(1,27) if j%3==1 else 27]
            if j%3==2:
                cards=[x for x in deck if x.rank==level and x.suit==Suit.HEARTS]+[x for x in deck if x.rank!=level or x.suit!=Suit.HEARTS][:25]
            if j%3==0 and j%2==0:
                r=rng.choice(LEVEL_RANKS)
                cards=sorted(deck,key=lambda c:c.rank not in (Rank.R_BIG,Rank.R_SMALL,r,level))[:27]
            choices=PatternRecognizer.get_legal_moves(cards,level)
            position={x.id:1<<i for i,x in enumerate(cards)}
            for top in [None,rng.choice(choices),rng.choice(choices)]:
                ok=Counter((int(a["type"]),min(255,int(a["rank"])),sum(position[x] for x in a["card_ids"])) for a in choices if Comparator.can_beat(top,a))
                if top:ok[0,0,0]+=1
                inp=(ct.c_int*31)(len(cards),lv,int(top["type"]) if top else 0,min(255,int(top["rank"])) if top else 0,*[ix[x.id] for x in cards])
                k=call(inp,out)
                assert 0<=k<=336
                got=Counter(tuple(out[z:z+3]) for z in range(0,3*k,3))
                if ok!=got:raise ValueError((lv,j,top,cards,ok-got,got-ok))
                trials+=1;actions+=k
    print(f"OK {n*13} hands, {trials} lists, {actions} moves, 13 levels")
if __name__=="__main__":
    a=argparse.ArgumentParser()
    a.add_argument('base')
    a.add_argument('--lib',default=Path(__file__).with_name("polaris.dll"))
    a.add_argument('-n',type=int,default=200)
    check(**vars(a.parse_args()))
