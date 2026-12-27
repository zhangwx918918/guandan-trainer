#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif
namespace polaris {
using U=uint32_t;
using B=uint8_t;
using I=uint64_t;
inline int pc(U m) {return __builtin_popcount(m);}
inline int lo(U m) {return __builtin_ctz(m);}
inline U bit(int i) {return 1u<<i;}
inline U first(U m) {return m & (0u-m);}
inline U take(U m,int n){U a=m;while(n-- && a)a&=a-1;return m^a;}
inline int clip(int n,int a,int b){return n<a?a:n>b?b:n;}
inline float bound(float x,float a,float b){return x<a?a:x>b?b:x;}
struct RNG {
    I s;
    U get(){s^=s<<13;s^=s>>7;s^=s<<17;return U(s>>16);}
    int pick(int n){return (I(get())*n)>>32;}
    float unit(){return (get()>>8)*5.960464477539063e-8f;}
    template<class T> void shuffle(T *a,int n){while(n>1){int k=pick(n);--n;std::swap(a[k],a[n]);}}
};
// Each deck has 54 slots. Faces run from 2 to A, then two jokers. Face 15 is wild.
inline int face(int slot,int level){return slot==4*level?15:slot<52?slot/4:slot-39;}
inline int power(int f,int level){return (f==15||f==level)?15:f<13?f+2:f+7;}
inline int rev(int p,int level){return p==15?level:p>=20?p-7:p-2;}
inline int bt(int n){return n<6?n+16:n+34;}
struct Move {
    U m;
    B t,p,n,w;
    bool bomb()const{return t>=20;}
    int exp()const{return t==100?3:(t>=40?n-5:0);}
    bool beats(const Move& top)const{
        if(!top.t)return t!=0;
        if(!t)return false;
        if(t!=top.t)return t>=20 && t>top.t;
        return p>top.p;
    }
};
constexpr int MaxMoves=336;
struct List {
    int n;
    Move a[MaxMoves];
    void add(U m, int t,int p,int w=0){a[n++]={m,B(t),B(p),B(pc(m)),B(w)};}
};
struct Counts {
    B r[16], s[54];
    void delta(int k,int level,int d){s[k]+=d;r[face(k,level)]+=d;}
    void full(int level){memset(this,0,sizeof(*this));for(int i=0;i<54;i++)delta(i,level,2);}
};
struct Hand {
    U rank[16], suit[4];
    B slot[28],f[28],level,size;
    U all;
    void init(const B *deck,int n,int lv){
        level=lv; size=n;all=bit(n)-1;
        memset(rank,0,sizeof(rank));memset(suit,0,sizeof(suit));
        for(int i=0;i<n;i++){
            int k=slot[i]=deck[i]%54;
            f[i]=face(k,lv);
            rank[f[i]]|=bit(i); if(k<52 && f[i]!=15)suit[k&3]|=bit(i);
        }
    }
    int val(int r)const{return power(r,level);}
    // The trainer uses the first eligible physical copy in the current hand.
    void gen(U m,Move top,List& out,bool exact=false)const{
        out.n=0;
        int t=top.t;
        if(t)out.add(0,0,0);
        U k=(rank[13]|rank[14])&m;
        if(pc(k)==4 && t<100)out.add(k,100,255);
        if(t==100)return;
        U wild=m&rank[15], rr[16];
        int wc=pc(wild),c[16];
        U ones=0,twos=0,threes=0;
        for(int i=0;i<15;i++){
            U a=rr[i]=rank[i]&m; int n=c[i]=pc(a);
            if(!n)continue;
            int p=val(i);
            if(!t || (t==1 && p>top.p)){
                U x=a;
                do{out.add(first(x),1,p);x&=x-1;}while(x&&exact);
            }
            if(i>=13){if(n==2&&(!t||(t==2&&p>top.p)))out.add(a,2,p);continue;}
            ones|=bit(i); if(n>=2)twos|=bit(i);if(n>=3)threes|=bit(i);
            if(n+wc>=4){
                for(int j=std::max(0,4-n);j<=wc;j++){
                    int kind=bt(n+j);
                    if(kind>t||(t==kind&&p>top.p))out.add(a|take(wild,j),kind,p,j);
                }
            }
            if((!t||(t==2&&p>top.p)) && n+wc>=2)
                out.add(n>=2?take(a,2):a|first(wild),2,p,n==1);
            if((!t||(t==3&&p>top.p)) && n>=2 && n+wc>=3)
                out.add(n>=3?take(a,3):a|first(wild),3,p,n==2);
        }
        if(wc&&(!t||(t==1&&top.p<15))){
            out.add(first(wild),1,15,1);
            if(exact&&wc==2)out.add(wild^first(wild),1,15,1);
        }
        if(t>30||pc(m)<5)return;
        // A-2-3-4-5 is the unique wrapping run. 2 belongs to neither ladder.
        U ext=(ones<<1)|(ones>>12);
        for(int i=t==30?std::max(0,int(top.p)-4):0;i<10;i++){
            if(pc((ext>>i)&31u)+wc<5)continue;
            U masks[5]={rr[i?i-1:12],rr[i],rr[i+1],rr[i+2],rr[i+3]};
            if(!t||(t==5 && i+5>top.p)){
                U a=0;for(U b:masks)a|=first(b);
                int missing=5-pc(a);out.add(a|take(wild,missing),5,i+5,missing);
            }
            for(int j=0;j<4;j++){
                U s=suit[j]&m;if(pc(s)+wc<5)continue;
                U a=0;for(U b:masks)a|=first(s&b);
                int missing=5-pc(a);
                if(missing<=wc)out.add(a|take(wild,missing),30,i+5,missing);
            }
        }
        if(t>=20)return;
        if(!t||t==4){
            for(U z=wc?twos:threes;z;z&=z-1){
                int i=lo(z),p=val(i);
                if(t && p<=top.p)continue;
                int w=c[i]==2;
                U a=take(rr[i],3);
                for(U y=(wc&&!w?ones:twos)&~bit(i);y;y&=y-1){
                    int j=lo(y),need=w+(c[j]==1);
                    out.add(a|take(rr[j],2)|(need?first(wild):0),4,p,need);
                }
            }
        }
        if(pc(m)<6)return;
        if(!t||t==6){
            for(int i=t?std::max(1,int(top.p)-3):1;i<=10;i++){
                U pattern=7u<<i;
                int missing=6-pc(pattern&ones)-pc(pattern&twos);
                if(missing<=wc)out.add(take(rr[i],2)|take(rr[i+1],2)|take(rr[i+2],2)|take(wild,missing),6,i+4,missing);
            }
        }
        if(!t||t==7){
            for(int i=t?std::max(1,int(top.p)-2):1;i<=11;i++){
                U pattern=3u<<i;
                int missing=6-pc(pattern&ones)-pc(pattern&twos)-pc(pattern&threes);
                if(missing<=wc)out.add(take(rr[i],3)|take(rr[i+1],3)|take(wild,missing),7,i+3,missing);
            }
        }
    }
};
struct Reading {
    struct Seat {
        B leads,followed,intercepted,lowPass,passPair,bombs,passed,surrender;
        B dollar,level,declines,lastT,lastP,leadT,leadP,early;
    } trace[4];
    void note(int who,Move a,Move top,int owner,int ownerCards){
        Seat& z=trace[who];
        if(!a.t){
            if((who^owner)&1){
                if(top.t==1)z.lowPass=z.lowPass?std::min(z.lowPass,top.p):top.p;
                if(top.t==2)z.passPair=z.passPair?std::min(z.passPair,top.p):top.p;
                z.passed++;
                z.surrender+=ownerCards<6;
                if(top.t<=2&&top.p<=11)z.declines++;
            }
            return;
        }
        if(!top.t){z.leads++;z.leadT=a.t;z.leadP=a.p;z.early+=(a.t<=2&&a.p>=13);}
        else {z.followed++;z.intercepted+=!((who^owner)&1);}
        z.bombs+=a.bomb();z.lastT=a.t;z.lastP=a.p;
        if(a.t<=4){
            if(a.p>=20)z.dollar+=a.n;
            if(a.p==15)z.level+=a.n;
        }
    }
};
struct Board {
    U live[4];
    Counts total;
    Move top;
    int turn,owner,pass,done,place[3],exponent;
    Reading record;
    bool ended()const{return done>=3||(done==2 && (place[0]&1)==(place[1]&1));}
    int active()const{return 4-done;}
    int count(int p)const{return pc(live[p&3]);}
    int next(int p)const{do{p=(p+1)&3;}while(!live[p]);return p;}
    int base()const{return ((place[0]^place[1])&1)==0?3:((place[0]^place[2])&1)==0?2:1;}
    void apply(const Hand& h,Move a){
        record.note(turn,a,top,owner,count(owner));
        if(!a.t){
            if(++pass>=active()-int(bool(live[owner]))){
                top={};turn=live[owner]?owner:owner^2;pass=0;
            }else turn=next(turn);
            return;
        }
        exponent+=a.exp();top=a;owner=turn;pass=0;
        live[turn]^=a.m;
        for(U x=a.m;x;x&=x-1)total.delta(h.slot[lo(x)],h.level,-1);
        if(!live[turn]){
            place[done++]=turn;
            if(ended())return;
        }
        turn=next(turn);
    }
};
} // namespace
