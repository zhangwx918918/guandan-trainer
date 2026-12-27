"""Pair entire 2-to-A matches on identical pre-tribute decks. No modification of either AI."""
from __future__ import annotations
import json,time,argparse,statistics
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import arena

def round_game(raw,carry):
    from backend.upgrade import level_rank_for_index
    from backend.tribute import resolve_tribute
    result,level=carry
    g=arena.start(level['current_level'],raw)
    g.level_state=level
    assert g.level_rank==level_rank_for_index(level['current_level'])
    if result:
        # Same functions and ordering as start_game(), with the paired deck
        # selected before tribute. The two promotion histories remain separate.
        g.tribute_info=resolve_tribute(g.hands,result,level_rank=g.level_rank)
        first=g.tribute_info['first_player']
        if first in g.players:g.current_turn_index=g.players.index(first)
        g.initial_hands={p:[c.id for c in g.hands[p]] for p in g.players}
    return g

def one_pair(i,previous=None):
    from backend.upgrade import compute_upgrade
    rounds=[]
    carry=[(None,compute_upgrade(None)),(None,compute_upgrade(None))]
    for number in range(100):
        initial=previous['rounds'][number]['raw'] if previous else arena.layout(arena.start(0))
        games=[None,None]
        for side in [i%2,1-i%2]:
            result,state=carry[side]
            if state['match_over']:continue
            g=round_game(initial,carry[side])
            actions=previous['rounds'][number]['games'][side]['actions'] if previous else None
            data=arena.play(g,side,actions=actions)
            del data['us']
            st=compute_upgrade(g.final_result,g.level_state)
            data.update(level=int(g.level_rank),levels=state['levels'],first=g.players.index(next(
                x['player'] for x in g.history if x.get('action')=='PLAY')),
                tribute=json.loads(json.dumps(g.tribute_info)),next_levels=st['levels'],over=st['match_over'])
            if previous and data!=previous['rounds'][number]['games'][side]:
                raise ValueError((i,number,side))
            games[side]=data
            carry[side]=(g.final_result,st)
        rounds.append({'raw':initial,'games':games})
        if all(x[1]['match_over'] for x in carry):break
    if not all(x[1]['match_over'] for x in carry):raise RuntimeError('100 rounds without two results')
    wins=[int(z[1]['match_winner']=='AB'[s]) for s,z in enumerate(carry)]
    return dict(i=i,rounds=rounds,wins=wins)

def replay(r):
    res=one_pair(r['i'],r)
    if res!=r:raise ValueError(r['i'])
    return True

def summary(data):
    n=len(data)
    assert len({r['i'] for r in data})==n
    decks=[arena.digest(row['raw']['hands']) for r in data for row in r['rounds']]
    assert len(decks)==len(set(decks))
    flat=[g for r in data for rnd in r['rounds'] for g in rnd['games'] if g]
    def estimate(v,percent=False):
        m=statistics.mean(v);d=1.96*statistics.stdev(v)/(n**.5) if n>1 else 0
        return [round(min(100.,max(0.,x)) if percent else x,5) for x in (m,m-d,m+d)]
    return dict(pairs=n,matches=2*n,wins=sum(sum(x['wins']) for x in data),
                match_win_pct=estimate([50*sum(x['wins']) for x in data],True),
                games=len(flat),raw_decks=len(decks),firsts=sum(g['net']>0 for g in flat),
                total_net=sum(g['net'] for g in flat),
                mean_net_per_match=estimate([sum(g['net'] for rnd in r['rounds'] for g in rnd['games'] if g)/2 for r in data]),
                tribute_single=sum(g['tribute'] is not None and g['tribute']['mode']=='single' for g in flat),
                tribute_double=sum(g['tribute'] is not None and g['tribute']['mode']=='double' for g in flat),
                anti=sum(bool(g['tribute'] and g['tribute']['anti']) for g in flat))

def main():
    pa=argparse.ArgumentParser()
    pa.add_argument('--base',required=True)
    pa.add_argument('--bot',default=str(arena.ROOT))
    pa.add_argument('--gem')
    pa.add_argument('--strength',default='max')
    pa.add_argument('--against',default='max')
    pa.add_argument('--pairs',type=int,default=20)
    pa.add_argument('--jobs',type=int,default=2)
    pa.add_argument('--out',required=True)
    pa.add_argument('--verify',action='store_true')
    pa.add_argument('--resume',action='store_true')
    a=pa.parse_args();a.alt=None
    if not a.verify and not a.gem:pa.error('--gem required to run new games')
    target=Path(a.out)
    if a.verify:
        data=arena.read(target)
        with ProcessPoolExecutor(a.jobs,initializer=arena.setup,initargs=(a,)) as pool:
            if not all(pool.map(replay,data)):raise RuntimeError('match replay failed')
        print('verified',summary(data));return
    cfg=dict(fingerprint=arena.fingerprint(a),strength=a.strength,against=a.against,pairs=a.pairs)
    path=target.with_suffix('.config.json')
    if a.resume:
        assert json.loads(path.read_text())==cfg
        data=arena.read(target)
    else:
        if target.exists() or path.exists():raise FileExistsError(target)
        path.write_text(json.dumps(cfg,indent=2))
        data=[]
    begin=time.monotonic()
    completed={r['i'] for r in data}
    with open(target,'a',encoding='utf8',buffering=1) as f,ProcessPoolExecutor(a.jobs,initializer=arena.setup,initargs=(a,)) as pool:
        for result in pool.map(one_pair,[i for i in range(a.pairs) if i not in completed]):
            f.write(json.dumps(result,ensure_ascii=False,separators=(',',':'))+'\n')
            data.append(result)
            print(len(data),round(time.monotonic()-begin,2),sum(sum(r['wins']) for r in data),flush=True)
    assert arena.fingerprint(a)==cfg['fingerprint']
    stats=summary(data)
    target.with_suffix('.stats.json').write_text(json.dumps(stats,indent=2))
    print(stats)
if __name__=='__main__':main()
