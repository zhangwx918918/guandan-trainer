#pragma once
#include "core.hpp"

namespace polaris {
// A partition is compared by the number of leads it consumes and the
// strength it keeps. Unmatched low pairs can ride on triples.
struct Plan {
    float cost;
    int turns,bombs,controls,solo,pairs,trips,small,links;
    bool close()const{return turns<=bombs+1;}
};
struct Context {
    const Hand& h;
    U live;
    int rem[16],unseen[16],left[22],over2[22],over3[22];
    int n,partner,enemy1,enemy2,fastest,slowest,sum,unwild,maxbomb;
    float strength[16][4],unit[16][5];
    U flush[40], potential;
    int nf;
    Context(const Hand& hand,const Board& b):h(hand){
        int me=b.turn;
        live=b.live[me];n=pc(live);
        partner=b.count(me+2);enemy1=b.count(me+1);enemy2=b.count(me+3);
        fastest=(!enemy1||!enemy2)?enemy1+enemy2:std::min(enemy1,enemy2);
        slowest=std::max(enemy1,enemy2);sum=n+enemy1+enemy2+partner;
        for(int r=0;r<16;r++){rem[r]=pc(h.rank[r]&live);unseen[r]=int(b.total.r[r])-rem[r];}
        int a=0,p=0,t=0;
        unwild=unseen[15];maxbomb=(unseen[13]+unseen[14]==4&&slowest>=4)?11:0;
        left[16]=left[17]=left[18]=left[19]=0;
        for(int i=21;i>=2;i--){
            if(i>15&&i<20)continue;
            left[i]=a;over2[i]=p;over3[i]=t;
            int r=rev(i,h.level),u=unseen[r];
            float q=std::min(1.f,a*.18f);
            strength[r][1]=a==0?1.f:a==1?.74f:a==2?.54f:std::max(.02f,.44f-.087f*(a-3));
            strength[r][2]=p==0?1.f:p==1?.74f:p==2?.51f:p<=4?.31f:std::max(.04f,.19f-.02f*(p-5));
            strength[r][3]=t==0?1.f:t==1?.81f:t==2?.61f:t<=4?.43f:std::max(.07f,.32f-.02f*(t-4));
            float high=std::min(i,15)*.018f;
            unit[r][1]=1.19f-high-.94f*strength[r][1]+.03f*q;
            unit[r][2]=.99f-high-.87f*strength[r][2];
            unit[r][3]=.88f-high-.79f*strength[r][3];
            unit[r][4]=-.71f-.65f*high;
            a+=u+(i==15?unwild:0);
            if(u){
                if(r<13){
                    int eff=u+unwild;
                    if(eff>=4)maxbomb=std::max(maxbomb,std::min(eff,slowest));
                    if(eff>=2)p+=std::max(1,u-1);
                    if(eff>=3&&u>=2)t+=std::max(1,u-2);
                }else if(u==2)p++;
            }
        }
        nf=0;potential=0;
        if(n>=5)for(int j=0;j<4;j++){
            U s=h.suit[j]&live;
            if(pc(s)+rem[15]<5)continue;
            U z=0;
            for(U x=s;x;x&=x-1) z|=bit(h.f[lo(x)]);
            U ext=(z<<1)|(z>>12);
            for(int i=0;i<10;i++)if(pc((ext>>i)&31)+rem[15]>=5){
                U all=0;
                for(int k=i-1;k<i+4;k++)all|=s&h.rank[k<0?12:k];
                flush[nf++]=all;potential|=all;
            }
        }
    }
    float boss(Move m)const{
        int t=m.t;
        if(t>=20)return t==100?1.f:t==30?(maxbomb>=6?.91f:.98f):bound(.78f+.11f*(m.n-4)+.012f*(m.p-8),.56f,1.f);
        if(!t)return 0;
        if(t<5)return strength[rev(m.p,h.level)][std::min(3,t)];
        return m.p==14?1.f:bound((m.p-5)*.077f+(t==5?.08f:.31f),0.f,.99f);
    }
    int singleChoice(int r)const{
        U a=h.rank[r]&live;
        if(pc(a)==1||!(a&potential))return lo(a);
        int best=100,idx=-1;
        for(U x=a;x;x&=x-1){
            int k=lo(x),v=0;
            for(int j=0;j<nf;j++)v+=bool(flush[j]&bit(k))&&pc(flush[j]&a)==1;
            if(v<best){idx=k;best=v;}
        }
        return idx;
    }
    // One allocation per natural rank, then distribute the remaining wildcards.
    Plan groups(U m)const{
        Plan g{};
        int hefty=0;U pairs=0,trip=0,singles=0;
        int wc=pc(m&h.rank[15]);
        if(pc(m&(h.rank[13]|h.rank[14]))==4){
            m&=~(h.rank[13]|h.rank[14]);g.bombs++;g.turns++;g.cost-=1.03f;
        }
        for(int r=0;r<15;r++){
            int z=pc(m&h.rank[r]);if(!z)continue;
            int k=std::min(4,z);g.cost+=unit[r][k];++g.turns;
            if(k==4){++g.bombs;g.cost-=.065f*(z-4);continue;}
            bool ctrl=strength[r][k]>=.74f;
            g.controls+=ctrl;
            if(k==3){g.trips++;trip|=bit(r);}
            if(k==2){
                if(r<13){g.pairs++;pairs|=bit(r);hefty+=ctrl;}
            }
            if(k==1){g.solo++;g.small+=(strength[r][1]<.50f);if(r<13)singles|=bit(r);}
        }
        while(wc){
            if(trip){
                int r=lo(trip);trip&=trip-1;
                g.cost+=unit[r][4]-unit[r][3];g.trips--;g.bombs++;
                g.controls-=strength[r][3]>=.74f;
            }else if(wc==2 && pairs){
                int r=lo(pairs);pairs&=pairs-1;
                g.cost+=unit[r][4]-unit[r][2];g.pairs--;g.bombs++;wc--;
                g.controls-=strength[r][2]>=.74f;hefty-=strength[r][2]>=.74f;
            }else if(pc(pairs)>=2){
                int r=lo(pairs);if(r==h.level)r=lo(pairs^bit(r));
                pairs^=bit(r);trip|=bit(r);g.pairs--;g.trips++;
                g.cost+=unit[r][3]-unit[r][2];
                g.controls+=int(strength[r][3]>=.74f)-int(strength[r][2]>=.74f);hefty-=strength[r][2]>=.74f;
            }else if(singles){
                int r=lo(singles);singles&=singles-1;
                pairs|=bit(r);g.solo--;g.pairs++;
                g.cost+=unit[r][2]-unit[r][1];
                g.small-=strength[r][1]<.50f;
                g.controls+=int(strength[r][2]>=.74f)-int(strength[r][1]>=.74f);hefty+=strength[r][2]>=.74f;
            }else if(pairs){
                int r=lo(pairs);pairs&=pairs-1;
                trip|=bit(r);g.pairs--;g.trips++;
                g.cost+=unit[r][3]-unit[r][2];g.controls+=int(strength[r][3]>=.74f)-int(strength[r][2]>=.74f);hefty-=strength[r][2]>=.74f;
            }else if(!g.bombs||wc>1){
                g.cost+=unit[h.level][1];g.solo++;g.turns++;g.controls+=strength[h.level][1]>=.74f;
            }else g.cost-=.08f;
            --wc;
        }
        int carry=std::min(g.trips,g.pairs),easy=std::min(carry,g.pairs-hefty);
        g.cost-=.77f*easy+.09f*(carry-easy);g.turns-=carry;g.pairs-=carry;g.trips-=carry;
        return g;
    }
    // Compare useful links with their cost in the residual hand. Reconsider
    // after every removal, including links made available by a changed wild count.
    Plan plan(U m,int limit=3)const{
        Plan g=groups(m);
        if(pc(m)<5 || limit<=0)return g;
        U once=0,twice=0,triple=0;
        int wc=pc(h.rank[15]&m);
        for(int i=0;i<13;i++){
            int a=pc(h.rank[i]&m);
            once|=U(a>0)<<i;twice|=U(a>1)<<i;triple|=U(a>2)<<i;
        }
        U best=0;float bx=0,add=0;int bk=0;
        auto consider=[&](U mask,int missing,int t,int p){
            mask|=take(h.rank[15]&m,missing);
            float v=t==30?-.96f-.008f*p:(t==5?.92f:.74f)-.028f*p-(p==14?.32f:0);
            float gain=-v-.70f*missing;
            U natural=mask&~h.rank[15];
            while(natural){
                int r=h.f[lo(natural)];U sel=h.rank[r]&natural;
                int a=pc(h.rank[r]&m),after=a-pc(sel);
                float loss=unit[r][std::min(4,a)]-(after?unit[r][std::min(4,after)]:0.f);
                if(a==2&&g.trips)loss-=.35f;
                if(a==3&&g.pairs)loss-=.40f;
                gain+=loss;natural^=sel;
            }
            if(gain>bx){best=mask;bx=gain;add=v;bk=t;}
        };
        for(int j=0;j<nf;j++){
            U z=flush[j]&m,mask=0;
            while(z){mask|=first(z);z&=~h.rank[h.f[lo(z)]];}
            if(pc(mask)+wc>=5)consider(mask,5-pc(mask),30,10);
        }
        U ext=(once<<1)|(once>>12);
        for(int i=0;i<10;i++){
            int miss=5-pc((ext>>i)&31);
            if(miss>wc)continue;
            U mask=0;
            for(int z=i-1;z<i+4;z++)mask|=first(h.rank[z<0?12:z]&m);
            consider(mask,miss,5,i+5);
        }
        if(pc(m)>=6){
            for(int i=1;i<=10;i++){
                U a=7u<<i;
                int miss=6-pc(once&a)-pc(twice&a);if(miss>wc)continue;
                consider(take(h.rank[i]&m,2)|take(h.rank[i+1]&m,2)|take(h.rank[i+2]&m,2),miss,6,i+4);
            }
            for(int i=1;i<=11;i++){
                U a=3u<<i;
                int miss=6-pc(once&a)-pc(twice&a)-pc(triple&a);if(miss>wc)continue;
                consider(take(h.rank[i]&m,3)|take(h.rank[i+1]&m,3),miss,7,i+3);
            }
        }
        if(best){
            Plan r=plan(m^best,limit-1);
            r.cost+=add;r.turns++;r.bombs+=bk==30;r.links++;
            if(r.cost<=g.cost+.01f)g=r;
        }
        return g;
    }
};
} // namespace
