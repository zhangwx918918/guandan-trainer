#include "duel.hpp"
#include "lock.hpp"
using namespace polaris;
static int exhaustive(Board& b,const Hand* h,int& steps){
    if(b.ended())return Duel::utility(b);
    if(++steps>=300000)return 0;
    List l;int i=b.turn;
    h[i].gen(b.live[i],b.top,l,true);
    int result=i?-1000:1000;
    for(int j=0;j<l.n;j++){
        Board c=b;c.apply(h[i],l.a[j]);
        int score=exhaustive(c,h,steps);
        result=i?std::min(j?result:1000,score):std::max(j?result:-1000,score);
    }
    return result;
}
API int checks(int n,int* stat){
    RNG rng{58411231ULL};
    std::fill(stat,stat+8,0);
    for(int j=0;j<n;j++){
        B all[108];
        for(int a=0;a<108;a++)all[a]=a%54;
        rng.shuffle(all,108);
        int lv=j%13,me=1+rng.pick(14),others=1+rng.pick(40);
        Hand h;h.init(all,me,lv);
        List mine;h.gen(h.all,{},mine,true);
        int cap=std::min(others,1+rng.pick(24));
        Ceiling bound;bound.init(all+me,others,lv,cap);
        for(int k=0;k<5;k++){
            int size=1+rng.pick(cap);if(!k)size=cap;
            rng.shuffle(all+me,others);
            Hand other;other.init(all+me,size,lv);
            List l;other.gen(other.all,{},l,true);
            for(int u=0;u<mine.n;u++){
                if(!bound.safe(mine.a[u]))continue;
                stat[0]++;
                for(int r=0;r<l.n;r++)if(l.a[r].beats(mine.a[u]))return -1;
            }
        }
        if(j%5)continue;
        Position root{};
        Board& b=root.board;
        root.level=lv;root.count=1+rng.pick(6);root.hand.init(all,1+rng.pick(6),lv);
        memcpy(root.hidden,all+root.hand.size,root.count);
        Hand seats[4];seats[0]=root.hand;seats[1].init(root.hidden,root.count,lv);
        b.live[0]=seats[0].all;b.live[1]=seats[1].all;
        b.done=2;b.place[0]=2+rng.pick(2);b.place[1]=b.place[0]^1;b.turn=0;
        b.exponent=rng.pick(3);
        for(int d=0;d<root.hand.size+root.count;d++)b.total.delta(all[d],lv,1);
        if(rng.pick(2)){
            b.top={1,1,B(2+rng.pick(14)),1,0};b.owner=1;
        }
        seats[0].gen(b.live[0],b.top,root.legal,true);
        float prior[MaxMoves]={},out[4*MaxMoves]={};
        Duel duel;
        int best=duel.choose(root,prior,50000,out);
        if(best<0){stat[1]++;continue;}
        int steps=0;
        int value=exhaustive(b,seats,steps);
        if(steps>=300000){stat[2]++;continue;}
        Board c=b;c.apply(seats[0],root.legal.a[best]);steps=0;
        int actual=exhaustive(c,seats,steps);
        if(value!=actual){stat[4]=j;stat[5]=value;stat[6]=actual;return -2;}
        stat[3]++;
    }
    return 0;
}
