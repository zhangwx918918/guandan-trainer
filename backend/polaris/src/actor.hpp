#pragma once
#include "interface.hpp"
#include "tactics.hpp"
namespace polaris {
// A player never receives the other three Hand objects. In self-play as in
// competition, its scores depend on its own hand and the public board only.
struct Actor {
    const Net *nets;
    const ValueNet *wide;
    int depth,extra;
    float rate[6],factor[6],mix;
    void init(const Net* weights,const float* c){
        nets=weights;depth=int(c[0])%10;extra=int(c[0])/10;
        wide=reinterpret_cast<const ValueNet*>(weights+depth+1);
        mix=extra==3?c[13]:0;
        for(int i=0;i<depth+extra;i++){rate[i]=c[1+2*i];factor[i]=c[2+2*i];}
    }
    int score(const Features& x,List& list,float* final,bool preserve=false,float* diag=nullptr)const{
        float bases[7][Hidden],u[Hidden],v[Width],q[7][MaxMoves];
        float largeBase[3][Neurons],hidden[Neurons];
        Tactics features(x);
        for(int k=0;k<extra;k++)wide[k].begin(features.scene,largeBase[k]);
        for(int l=0;l<=depth;l++)nets[l].begin(x.scene,bases[l]);
        const Hand& h=x.c.h;
        int leader=0;float best=-1e20f;
        for(int i=0;i<list.n;i++){
            Move a=list.a[i];
            float discount=0;
            if(a.t==1&&!a.w){
                int r=h.f[lo(a.m)];
                if(pc(h.rank[r]&x.c.live)>=2){
                    U preferred=bit(x.c.singleChoice(r));
                    if(preserve&&preferred!=a.m)discount=35.f;
                    if(!preserve)a.m=list.a[i].m=preferred;
                }
            }
            if(extra)features.describe(a,v);
            else x.describe(a,v);
            float s=nets[0].emit(v,bases[0],u)-discount;
            if(s>best){leader=i;best=s;}
            q[0][i]=s;
            for(int l=1;l<=depth;l++)q[l][i]=nets[l].emit(v,bases[l],u);
            for(int l=0;l<extra;l++)
                q[depth+1+l][i]=wide[l].emit(v,largeBase[l],hidden);
        }
        if(diag)diag[0]=leader;
        float basePeak=best;
        for(int l=0;l<depth+extra;l++){
            float peak=-1e20f;
            if(l==depth)basePeak=best;
            bool combine=mix>0&&l==depth+2;
            for(int j=0;j<list.n;j++){
                float diff=combine?basePeak-q[depth][j]:best-q[l][j];
                diff=std::max(0.f,diff);
                float z=diff>(l<depth?20.f:18.f)?-100.f:(q[l+1][j]-rate[l]*std::sqrt(diff)-.012f*std::max(0.f,diff-5.f))*factor[l];
                if(combine)z=(1-mix)*q[l][j]+mix*z;
                if(z>peak){peak=z;leader=j;}
                q[l+1][j]=z;
            }
            if(diag)diag[l+1]=leader;
            best=peak;
        }
        for(int j=0;j<list.n;j++)final[j]=q[depth+extra][j];
        return leader;
    }
    int play(const Board& b,const Hand& h,List& list,float *output=nullptr)const{
        if(list.n==1)return 0;
        int end=-1,best=-1000;
        for(int i=0;i<list.n;i++)if(list.a[i].m==b.live[b.turn]){
            Move a=list.a[i];
            int s=(!b.done||!((b.place[0]^b.turn)&1)?130:-130)*a.exp()+a.t;
            if(s>best){best=s;end=i;}
        }
        if(end>=0)return end;
        float z[MaxMoves];
        return score(Features(b,h),list,output?output:z);
    }
};
} // namespace
