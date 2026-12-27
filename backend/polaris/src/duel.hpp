#pragma once
#include "interface.hpp"
namespace polaris {
// Only use this on two active seats. The other hand's multiset is then public.
// Each cache entry describes one exact position (masks, trick, turn, multiplier).
struct Duel {
    struct Item { I key; int value; };
    std::vector<Item> table;
    const Hand *h;
    int rival,leading,visits,limit;
    bool interrupted;
    static int utility(const Board& b){
        int sign=1-2*(b.place[0]&1),base=b.base();
        return sign*(16*base+std::min(24,base<<std::min(b.exponent,5)));
    }
    int visit(Board &b,int low,int high){
        if(b.ended())return utility(b);
        if(++visits>limit){interrupted=true;return 0;}
        int who=b.turn;
        // <= 27 bits per hand. Active top cannot be held by an active current mover.
        I key=I(b.live[0])|(I(b.live[rival])<<27);
        I aux=I(b.top.t)*256+b.top.p+I(65536)*std::min(b.exponent,5)+I(524288)*who+I(b.pass)*2097152+I(b.owner)*8388608;
        key^=aux*0x9e3779b97f4a7c15ULL;
        Item& slot=table[((key*0xd6e8feb86659fd93ULL) >> 32)&(table.size()-1)];
        if(slot.key==key)return slot.value;
        List list;
        h[who].gen(b.live[who],b.top,list,pc(b.live[who])>=6);
        int v=who==0?-1000:1000;
        bool skipped=false;
        int acts=0;
        int keyval[MaxMoves];
        for(int i=0;i<list.n;i++){
            Move m=list.a[i];
            keyval[acts++]=m.m==b.live[who]?10000+m.exp()*((who&1)==leading?1:-1):m.n*20+int(m.bomb())*20+m.p/2;
        }
        int low0=low,high0=high;
        for(int i=0;i<acts;i++){
            int z=i;for(int j=i+1;j<acts;j++)if(keyval[j]>keyval[z])z=j;
            std::swap(keyval[i],keyval[z]);std::swap(list.a[i],list.a[z]);
            Board child=b;child.apply(h[who],list.a[i]);
            int score=visit(child,low,high);
            if(interrupted)return 0;
            if(who==0){v=std::max(v,score);low=std::max(low,v);}
            else {v=std::min(v,score);high=std::min(high,v);}
            if(low>=high){skipped=true;break;}
        }
        if(!skipped&&v>low0&&v<high0){slot.key=key;slot.value=v;}
        return v;
    }
    int choose(const Position& x,const float* prior,int cap,float* out){
        Board root=x.board;
        Hand hs[4];h=hs;hs[0]=x.hand;
        rival=root.next(0);hs[rival].init(x.hidden,x.count,x.level);
        leading=root.place[0]&1;visits=0;limit=cap;interrupted=false;
        table.resize(cap>90000?65536:8192);
        int order[MaxMoves];
        for(int i=0;i<x.legal.n;i++)order[i]=i;
        std::sort(order,order+x.legal.n,[&](int a,int b){return prior[a]>prior[b];});
        int best=-1000,choice=order[0];
        for(int j=0;j<x.legal.n;j++){
            Board b=root;int i=order[j];
            b.apply(hs[0],x.legal.a[i]);
            int z=visit(b,best,1000);
            if(interrupted)return -1;
            out[4*i+1]=z;
            if(z>best){best=z;choice=i;}
        }
        return choice;
    }
};
} // namespace
