"""Launch an isolated instance of the trainer with Polaris in selected local-script seats."""
import argparse,os,sys
from pathlib import Path
from polaris import choose_move,ROLES

def create_app(base,roles=('RightBot','LeftBot'),strength='max'):
    base=Path(base).resolve()
    if not (base/'backend/game_engine.py').is_file():raise FileNotFoundError(base/'backend/game_engine.py')
    if not set(roles).issubset(set(ROLES[1:])):raise ValueError(roles)
    sys.path.insert(0,str(base))
    os.environ['GAME_STORE_BACKEND']='memory'
    import main as server
    from backend import ai_client
    from backend.llm_config import is_script_bot
    from backend.game_engine import GuandanGame
    original=ai_client.local_fallback_move
    class Menu(list):
        pass
    class LocalGame(GuandanGame):
        def get_legal_moves_for_current_player(self):
            options=super().get_legal_moves_for_current_player()
            if self.players[self.current_turn_index] in roles:
                options=Menu(options)
                options.level_rank=int(self.level_rank)
            return options
    def route(role,valid_moves,last_move=None,remaining_counts=None,hand_cards=None,history=None,finished_players=None):
        if (role in roles and is_script_bot(role) and hand_cards and hasattr(valid_moves,'level_rank')):
            return choose_move(role,valid_moves,last_move,remaining_counts,hand_cards,history,finished_players,
                               strength=strength,level_rank=valid_moves.level_rank)
        return original(role,valid_moves,last_move,remaining_counts,hand_cards,history,finished_players)
    # Only this child process is bound to the new seat selector.
    server.GuandanGame=LocalGame
    ai_client.local_fallback_move=route
    return server.app

if __name__=='__main__':
    pa=argparse.ArgumentParser()
    pa.add_argument('--base',required=True,help='Path of guandan-trainer containing main.py')
    pa.add_argument('--roles',nargs='+',default=['RightBot','LeftBot'],choices=ROLES[1:])
    pa.add_argument('--strength',default='max',choices=('fast','strong','max'))
    pa.add_argument('--port',type=int,default=8016)
    a=pa.parse_args()
    import uvicorn
    uvicorn.run(create_app(a.base,a.roles,a.strength),host='127.0.0.1',port=a.port,access_log=False)
