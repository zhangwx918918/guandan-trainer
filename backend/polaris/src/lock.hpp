#pragma once
#include "interface.hpp"
namespace polaris {
// Conservative upper bound: even if any single seat could choose which cards to
// take from the unseen pool, how high could it play? No inference is required.
struct Ceiling {
    int ordinary[8],bomb,powerbomb;
    void init(const B* pool,int n,int level,int cap){
        std::fill(ordinary,ordinary+8,0);bomb=powerbomb=0;
        int count[16]={};U suits[4]={},ones=0,twos=0,threes=0;
        for(int j=0;j<n;j++){
            int k=pool[j],r=face(k,level);count[r]++;
            if(r<13)suits[k%4]|=bit(r);
        }
        int wc=count[15];if(wc)ordinary[1]=15;
        auto high=[&](int type,int p){ordinary[type]=std::max(ordinary[type],p);};
        auto hit=[&](int t,int p){
            if(t>bomb||(t==bomb&&p>powerbomb)){bomb=t;powerbomb=p;}
        };
        if(cap>=4&&count[13]+count[14]==4)hit(100,255);
        for(int r=0;r<15;r++){
            int c=count[r];if(!c)continue;
            int p=power(r,level);high(1,p);
            if(c>=2||(r<13&&wc))high(2,p);
            if(r>=13)continue;
            if(c>=3||(c==2&&wc)){
                high(3,p);
                for(int i=0;i<13;i++)if(r!=i&&count[i]&&(count[i]>=2||(wc&&c>=3)))high(4,p);
            }
            ones|=bit(r);if(c>=2)twos|=bit(r);if(c>=3)threes|=bit(r);
            int z=std::min(cap,c+wc);
            if(z>=4)hit(bt(z),p);
        }
        if(cap>=5)for(int i=0;i<10;i++){
            U z=i?31u<<(i-1):0x100f;
            if(pc(z&ones)+wc>=5)high(5,i+5);
            for(U s:suits)if(pc(z&s)+wc>=5)hit(30,i+5);
        }
        if(cap>=6){
            for(int i=1;i<=10;i++){
                U z=7u<<i;if(pc(z&ones)+pc(z&twos)+wc>=6)high(6,i+4);
            }
            for(int i=1;i<=11;i++){
                U z=3u<<i;if(pc(z&ones)+pc(z&twos)+pc(z&threes)+wc>=6)high(7,i+3);
            }
        }
        static const int length[]={0,1,2,3,5,5,6,6};
        for(int t=1;t<8;t++)if(cap<length[t])ordinary[t]=0;
    }
    bool safe(Move a)const{
        if(!a.t)return false;
        if(a.bomb())return a.t>bomb||(a.t==bomb&&a.p>=powerbomb);
        return bomb==0&&a.p>=ordinary[a.t];
    }
};
struct Lock {
    const Hand* h;
    Ceiling bound;
    int nodes,limit;
    bool losing;
    struct Result { U mask; int rank; };
    Result seen[1024];
    static constexpr int fail=-1000000;
    int solve(U m){
        if(++nodes>limit)return fail;
        auto &cache=seen[(m*2654435769u)>>22];
        if(cache.mask==m)return cache.rank;
        List list;h->gen(m,{},list,true);
        int best=fail;
        for(int i=0;i<list.n;i++){
            Move a=list.a[i];
            if(losing&&a.exp())continue;
            if(a.m==m){
                int quality=a.exp()*130+(bound.safe(a)?65:0)+(a.bomb()?18:0)+a.t/4+std::min(21,int(a.p));
                best=std::max(best,quality);
            }
        }
        if(best==fail){
            for(int i=0;i<list.n;i++){
                Move a=list.a[i];
                if(!bound.safe(a)||(losing&&a.exp()))continue;
                int z=solve(m^a.m);
                if(z!=fail)best=std::max(best,z-12+a.exp()*130);
                if(nodes>=limit)break;
            }
        }
        cache={m,best};
        return best;
    }
    int choose(const Position& x,const float *prior,float* info){
        if(x.hand.size>16||!x.complete)return -1;
        const Board& b=x.board;
        losing=b.done&&(b.place[0]&1);
        int cap=std::max(b.count(1),std::max(b.count(2),b.count(3)));
        bound.init(x.hidden,x.count,x.level,cap);
        nodes=0;limit=1024;
        std::fill(seen,seen+1024,Result{});
        h=&x.hand;
        int best=fail,id=-1;
        for(int i=0;i<x.legal.n;i++){
            Move a=x.legal.a[i];
            if(a.m==h->all||!bound.safe(a)||(losing&&a.exp()))continue;
            int z=solve(h->all^a.m);
            if(z==fail)continue;
            z+=a.exp()*130;
            if(z>best||(z==best&&prior[i]>prior[id])){id=i;best=z;}
        }
        info[12]=nodes;
        if(id>=0)info[13]=best;
        return id;
    }
};
} // namespace
