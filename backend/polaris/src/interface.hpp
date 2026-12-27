#pragma once
#include "policy.hpp"
namespace polaris {
struct Event{
    int who;
    Move a;
    B slots[10];
};
struct Position {
    Hand hand;
    Board board;
    List legal;
    B hidden[82];
    int count,level;
    bool complete;
    bool full_open;
    int hist;
    Event seq[434];
    I seed;
    void read(const int *in,const int *moves,const int* cards,const int* log){
        board={};level=in[0];complete=in[13];full_open=in[17]>0;hist=in[14];count=0;
        for(int i=0;i<4;i++){
            board.live[i]=bit(in[1+i])-1;
            if(i)count+=in[1+i];
        }
        board.top={0,B(in[5]),B(in[6]),B(in[7]),0};board.owner=in[8];board.pass=in[9];
        board.done=in[10];board.place[0]=in[11];board.place[1]=in[12];board.exponent=in[15];
        board.total.full(level);
        seed=I(level)+0x8ed381c9703ac5faULL;
        B slots[27];
        for(int i=0;i<in[1];i++)slots[i]=cards[i]%54;
        hand.init(slots,in[1],level);
        if(complete)for(int i=0;i<count;i++)hidden[i]=cards[in[1]+i]%54;
        legal.n=in[16];
        for(int j=0;j<legal.n;j++){
            U m=moves[j*3];
            legal.a[j]={m,B(moves[j*3+1]),B(moves[j*3+2]),B(pc(m)),B(pc(m&hand.rank[15]))};
        }
        int remaining[4]={27,27,27,27},origin=0,idle=0,active=4;
        Move onTable={};
        for(int i=0;i<hist;i++){
            Event& e=seq[i];e.who=*log++;
            int t=*log++,p=*log++,n=*log++;
            e.a={0,B(t),B(p),B(n),0};
            board.record.note(e.who,e.a,onTable,origin,remaining[origin]);
            if(t){
                remaining[e.who]-=n;
                active-=remaining[e.who]==0;
                onTable=e.a;origin=e.who;idle=0;
            }else if(++idle>=active-int(remaining[origin]>0)){idle=0;onTable={};}
            for(int j=0;j<n;j++){
                int k=e.slots[j]=*log++%54;
                if(board.total.s[k])board.total.delta(k,level,-1);
                seed=(seed^I(k+64*e.who))*1099511628211ULL;
            }
        }
        for(int i=0;i<in[1];i++)seed=(seed^I(slots[i]+1))*1099511628211ULL;
        if(!seed)seed=1;
    }
    int finish()const{
        int choice=-1,best=-999;
        for(int i=0;i<legal.n;i++){
            Move a=legal.a[i];
            if(a.m!=hand.all)continue;
            int v=a.exp()*((!board.done||!(board.place[0]&1))?130:-130)+a.t;
            if(v>best){best=v;choice=i;}
        }
        return choice;
    }
};
} // namespace
