#pragma once
#include "interface.hpp"
namespace polaris {
// PatternRecognizer consumes every natural card of a rank when bombing.
// For other shapes, a wild is allowed only when the relevant natural cards
// run short. No such restriction is imposed on a freely chosen SINGLE.
struct Exclusions {
    B forbid[54];
    void init(const Position& x){
        std::fill(forbid,forbid+54,B(0));
        for(int k=0;k<x.hist;k++){
            const Event& e=x.seq[k];
            if(!e.who||!e.a.t)continue;
            B player=B(bit(e.who));
            int t=e.a.t,p=e.a.p;
            int seen[16]={};int suit=-1;
            bool consistent=true;
            for(int j=0;j<e.a.n;j++){
                int card=e.slots[j],r=face(card,x.level);
                if(forbid[card]&player)consistent=false;
                if(r<13){seen[r]++;suit=card&3;}
                else if(r==15)seen[15]++;
            }
            if(!consistent)for(B &mask:forbid)mask&=~player;
            if(t==1||t==100)continue;
            auto cannot=[&](int r,int need){
                if(r<0||r>12||seen[r]>=need)return;
                for(int j=0;j<4;j++){
                    if(t==30&&suit!=j)continue;
                    if(r==x.level&&!j)continue;
                    forbid[4*r+j]|=player;
                }
            };
            if(t>=20&&t!=30){
                if(p>=2&&p<=15)cannot(rev(p,x.level),9);
                continue;
            }
            if(!seen[15])continue;
            if(t>=2&&t<=4&&p>=2&&p<=15){
                int r=rev(p,x.level);cannot(r,t==2?2:3);
                if(t==4)for(int j=0;j<13;j++)if(j!=r&&seen[j])cannot(j,2);
            }else if((t==5||t==30)&&p>=5&&p<=14){
                for(int i=p-6;i<=p-2;i++)cannot(i<0?12:i,1);
            }else if(t==6||t==7){
                for(int i=p-(t==6?4:3);i<=p-2;i++)cannot(i,t==6?2:3);
            }
        }
    }
    bool ok(int player,int k)const{return !(forbid[k]&bit(player));}
};
// Conditional uniform sampler for the physical cards, prior to the learned
// likelihood. Store the probability of satisfying the remaining exclusions
// for every reachable vector of seat capacities.
struct Capacity {
    Exclusions legal;
    B restricted[82],free[82];
    int n,limit,slots[4],stride,width;
    std::vector<double> table;
    double mass(int k,int x,int y){
        if(k==limit)return 1;
        double& value=table[(k*stride+x)*width+y];
        if(value>=0)return value;
        int z=n-k-x-y,card=restricted[k];
        double sum=0;
        if(x&&legal.ok(1,card))sum+=x*mass(k+1,x-1,y);
        if(y&&legal.ok(2,card))sum+=y*mass(k+1,x,y-1);
        if(z&&legal.ok(3,card))sum+=z*mass(k+1,x,y);
        value=sum/(n-k);return value;
    }
    bool init(const Position& x){
        legal.init(x);n=x.count;limit=0;
        int unused=0,live=0;
        for(int i=1;i<=3;i++)if((slots[i]=x.board.count(i)))live|=bit(i);
        for(int j=0;j<n;j++){
            int card=x.hidden[j];
            if(legal.forbid[card]&live)restricted[limit++]=card;
            else free[unused++]=card;
        }
        if(!limit)return false;
        stride=slots[1]+1;width=slots[2]+1;
        table.assign(limit*stride*width,-1.);
        return mass(0,slots[1],slots[2])>0;
    }
    void draw(B* cards,RNG& rng){
        int remaining[4]={0,slots[1],slots[2],slots[3]};
        int offset[4]={0,0,slots[1],slots[1]+slots[2]};
        for(int i=0;i<limit;i++){
            int x=remaining[1],y=remaining[2],z=remaining[3];
            int k=restricted[i];
            double u=x&&legal.ok(1,k)?x*mass(i+1,x-1,y):0;
            double v=y&&legal.ok(2,k)?y*mass(i+1,x,y-1):0;
            double w=z&&legal.ok(3,k)?z*mass(i+1,x,y):0;
            double draw=rng.unit()*(u+v+w);
            int which=draw<u?1:draw<u+v?2:3;
            cards[offset[which]++]=k;
            --remaining[which];
        }
        rng.shuffle(free,n-limit);
        for(int i=1,j=0,s=0;i<=3;s+=slots[i],i++){
            for(int k=0;k<remaining[i];k++)cards[offset[i]+k]=free[j++];
            rng.shuffle(cards+s,slots[i]);
        }
    }
};
} // namespace
