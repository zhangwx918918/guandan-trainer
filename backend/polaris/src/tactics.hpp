#pragma once
#include "interface.hpp"
namespace polaris {
constexpr int Scene=96,Width=144,Neurons=48;
template<int Scene,int Width,int Neurons> struct ActionNet {
    float x[Scene+Width][Neurons],v[Neurons];
    void begin(const float* a,float* y)const{
        for(int j=0;j<Neurons;j++)y[j]=x[0][j];
        for(int k=1;k<Scene;k++)if(a[k]!=0)
            for(int j=0;j<Neurons;j++)y[j]+=a[k]*x[k][j];
    }
    float emit(const float* a,const float* base,float* y)const{
        for(int j=0;j<Neurons;j++)y[j]=base[j];
        for(int k=0;k<Width;k++)if(a[k]!=0)
            for(int j=0;j<Neurons;j++)y[j]+=a[k]*x[Scene+k][j];
        float z=0;
        for(int j=0;j<Neurons;j++)z+=std::max(y[j],0.f)*v[j];
        return z;
    }
};
using ValueNet=ActionNet<Scene,Width,Neurons>;
struct Tactics {
    const Features& core;
    float scene[Scene];
    Tactics(const Features& x):core(x){
        const auto& c=x.c;const auto& b=x.b;
        std::copy(x.scene,x.scene+Common,scene);
        float* v=scene+Common;
        for(int j=1;j<=3;j++){
            const auto& r=b.record.trace[(b.turn+j)&3];
            int k=(j-1)*10;
            v[k]=r.leads*.2f;
            v[k+1]=r.bombs*.4f;
            v[k+2]=r.passed*.15f;
            v[k+3]=r.lowPass?(22-r.lowPass)*.07f:0.f;
            v[k+4]=r.passPair?(22-r.passPair)*.07f:0.f;
            v[k+5]=r.declines*.3f;
            v[k+6]=r.surrender*.35f;
            v[k+7]=(r.dollar+r.level)*.25f;
            v[k+8]=r.lastT>=20;
            v[k+9]=r.early*.4f;
        }
        v[30]=c.partner==0?0.f:bound((c.partner-c.n)*.1f,-1,1);
        v[31]=bound((c.fastest-c.n)*.1f,-1,1);
        v[32]=c.left[15]==0;
        v[33]=c.left[14]*.1f;
        v[34]=c.unseen[14]*.5f;
        v[35]=c.nf*.33f;
        v[36]=c.rem[13]+c.rem[14];
        v[37]=c.rem[c.h.level]*.33f;
        v[38]=c.enemy1==0;
        v[39]=b.top.t&&b.owner==((b.turn+3)&3);
    }
    void describe(Move a,float* features)const{
        const auto& c=core.c;const auto& h=c.h;const auto& b=core.b;
        const Plan q=core.describe(a,features);
        float* v=features+Actions;
        std::fill(v,v+(Width-Actions),0.f);
        const Move m=a.t?a:b.top;
        int t=m.t,p=m.p;
        U after=c.live^a.m;
        int n=pc(after),wc=pc(after&h.rank[15]);
        int controls=0,stops=0,weak=0,small=22,smallPair=22,maxSingle=0,maxPair=0;
        int kings=pc(after&(h.rank[13]|h.rank[14]));
        int highestBomb=0,loose=0,connected=0,major=0,kept=0,burst=0,fracture=0;
        int singles=0,pairs=0,trips=0,ns=0;
        for(int i=0;i<15;i++){
            int k=pc(after&h.rank[i]);
            if(c.rem[i]>=4&&k<4&&k>0)fracture++;
            if(!k)continue;
            ns++;
            int high=h.val(i);
            if(k>=4||(k+wc>=4&&i<13)){
                stops++;highestBomb=std::max(highestBomb,high);burst+=k+wc>=6;
            }
            controls+=k>=4||c.strength[i][std::min(3,k)]>=.74f;
            major+=high>=14;
            weak+=high<=9;
            if(k==1){
                small=std::min(small,high);maxSingle=std::max(maxSingle,high);singles++;
                loose+=high<=10;
            }else if(k==2){
                smallPair=std::min(smallPair,high);maxPair=std::max(maxPair,high);pairs++;
            }else if(k==3)trips++;
            if(high>p&&t<=4){
                int need=std::min(t,3);
                if(k==need)kept++;
                if(k>=need&&k<4)connected++;
            }
            if(k>=2&&high>=13&&high>p&&t==2)v[0]+=1.f;
        }
        int flush=0;
        for(int i=0;i<c.nf;i++){
            U mask=c.flush[i]&after;
            int r=0;
            while(mask){mask&=~h.rank[h.f[lo(mask)]];r++;}
            flush+=r+wc>=5;
        }
        v[1]=kept*.4f;v[2]=connected*.33f;
        v[3]=maxSingle*.05f;v[4]=maxPair*.05f;
        v[5]=small*.05f;v[6]=smallPair*.05f;
        v[7]=loose*.4f;v[8]=stops*.5f;v[9]=highestBomb*.067f;
        v[10]=controls*.33f;v[11]=weak*.25f;
        v[12]=major*.33f;v[13]=kings*.5f;v[14]=wc;
        v[15]=flush*.5f;v[16]=flush>0;v[17]=burst;v[18]=fracture;
        v[19]=kept>0;v[20]=singles==0;v[21]=pairs==0;
        v[22]=trips>pairs;v[23]=ns<3;
        v[24]=q.turns-controls<=1;v[25]=q.turns-q.bombs<=2;
        v[26]=(q.turns-q.bombs-q.controls)*.33f;v[27]=(q.bombs-(q.turns-q.bombs))*.33f;
        v[28]=n&&q.turns==1&&q.bombs>0;
        v[29]=n&&q.turns==1&&q.controls>0;
        v[30]=n&&q.turns==1&&q.links>0;
        v[31]=n<=6&&q.turns>=2&&q.controls+q.bombs==0;
        for(int j=1;j<=3;j++){
            int who=(b.turn+j)&3;
            auto& r=b.record.trace[who];
            int low=t==1?r.lowPass:t==2?r.passPair:0;
            int k=32+(j-1)*6;
            v[k]=low&&p>=low;
            v[k+1]=low&&p<low;
            v[k+2]=r.leadT==t;
            v[k+3]=r.lastT==t;
            v[k+4]=b.count(who)==n&&n>0;
            v[k+5]=b.count(who)==m.n&&m.n>0;
        }
        v[50]=t>0&&t<5&&p>=2&&p<=21?c.unseen[rev(p,h.level)]*.33f:0;
        v[51]=m.n>c.fastest;
        v[52]=m.n>c.slowest;
        v[53]=m.n>c.partner&&c.partner;
        v[54]=!a.t&&b.owner==(b.turn^2);
        v[55]=n&&n<=10&&q.turns==1;
    }
};
} // namespace
