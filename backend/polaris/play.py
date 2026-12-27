"""Play the User seat through the stock trainer HTTP API, with no server patch."""
import argparse,json,time,uuid
from urllib.request import Request,urlopen
from urllib.parse import quote,urlsplit
from urllib.error import HTTPError,URLError
from polaris import choose_move,kind,ROLES

class Tracker:
    def __init__(self):
        self.log={}
    def update(self,state):
        for item in state.get('recent_history',()):
            key=int(item['_hid'])
            if key not in self.log:
                self.log[key]={k:item[k] for k in ['player','action','cards','desc','winner','finished'] if k in item}
    def arguments(self,state,moves):
        self.update(state)
        log=[self.log[i] for i in sorted(self.log)]
        completed=[]
        counts={r:27 for r in ROLES}
        last=None
        level=int(state['level_rank'])
        for a in log:
            if a['action']=='ROUND_END':
                last=None
                if a.get('finished'):completed=list(a['finished'])
            elif a['action']=='PLAY':
                who=a['player'];cards=a['cards']
                t,p=kind(a.get("desc",""),tuple(cards),level)
                last={'player':who,'type':t,'rank':p,'card_ids':cards,'desc':a.get('desc','')}
                counts[who]-=len(cards)
                if counts[who]==0 and who not in completed:completed.append(who)
        counts={'User':len(state['my_hand']),**state['bot_cards_count']}
        if not state.get('last_player'):last=None
        if state.get('last_player') and (last is None or last['player']!=state['last_player']):
            raise ValueError('Unable to recover the current trick')
        return dict(role='User',valid_moves=moves,last_move=last,remaining_counts=counts,
            hand_cards=state['my_hand'],history=log,finished_players=completed,level_rank=level)

def request(url,post=None):
    data=json.dumps(post).encode() if post is not None else None
    req=Request(url,data,headers={'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=20) as response:return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f'HTTP {exc.code} while contacting the trainer') from None
    except URLError:
        raise RuntimeError('Trainer unavailable') from None

def play(url,strength,full_match,verbose):
    url=url.rstrip('/')
    if urlsplit(url).hostname not in ('localhost','127.0.0.1','::1'):
        raise ValueError('This launcher is for a local trainer')
    previous={}
    for round_index in range(100):
        opened=request(url+'/api/start',previous)
        gid,token=opened['game_id'],opened['token']
        api=url+'/api/'+quote(gid,safe='')
        query='?token='+quote(token,safe='')
        tracking=Tracker()
        last_seen=time.monotonic()
        seq=-1
        while True:
            state=request(api+'/state'+query)
            tracking.update(state)
            if seq!=state['seq']:last_seen=time.monotonic();seq=state['seq']
            if state.get('state')=='finished':
                result=state['result']
                print(round_index+1, state['level_state']['current_label'],
                      result['scores']['User'],result['rank_order'],flush=True)
                if not full_match:return result
                from_match=state['level_state']
                winner='A' if result['rank_order'][0] in ('User','PartnerBot') else 'B'
                if from_match['levels'][winner]==12 and result['info']['base']>=200:
                    print('Match winner',winner)
                    return result
                previous={'prev_game_id':gid,'prev_token':token}
                break
            if time.monotonic()-last_seen>120:raise TimeoutError('The game stopped advancing for 120 seconds')
            if state.get('turn')!='User':
                time.sleep(.35);continue
            moves=request(api+'/moves'+query)['moves']
            if not moves:
                time.sleep(.25);continue
            args=tracking.arguments(state,moves)
            idx=choose_move(**args,strength=strength)
            if verbose:print(seq,next(m['desc'] for m in moves if m['id']==idx),flush=True)
            req={'game_id':gid,'move_id':idx,'token':token,'request_id':uuid.uuid4().hex}
            reply=request(url+'/api/play',req)
            if 'error' in reply:raise RuntimeError(reply['error'])
    raise RuntimeError('No match result after 100 rounds')

if __name__=='__main__':
    pa=argparse.ArgumentParser()
    pa.add_argument('--url',default='http://127.0.0.1:8002')
    pa.add_argument('--strength',choices=('fast','strong','max'),default='max')
    pa.add_argument('--full-match',action='store_true')
    pa.add_argument('--verbose',action='store_true')
    play(**vars(pa.parse_args()))
