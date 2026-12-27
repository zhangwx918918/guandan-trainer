#pragma once
#include "tactics.hpp"
#include "lock.hpp"
namespace polaris {
constexpr int Situations=128,Responses=216,Units=64;
using PressureNet=ActionNet<Situations,Responses,Units>;
// Root-only estimates. Only use public counts, visible history and the active
// hand. Do not access any private deal, including in counterfactual training.
struct Pressure {
    Tactics ctx;
    Ceiling ceiling;
    float scene[Situations];
    float block[3][4][22]={};
    int enemy,partner,remaining,holders[3];
    explicit Pressure(const Features& x):ctx(x){
        const auto& c=x.c;const auto& b=x.b;
        std::copy(ctx.scene,ctx.scene+Scene,scene);
        float *s=scene+Scene;std::fill(s,s+32,0.f);
        enemy=c.slowest;partner=c.partner;remaining=c.sum-c.n;
        Counts other=b.total;B buf[108];int len=0;
        for(U m=c.live;m;m&=m-1)other.delta(c.h.slot[lo(m)],c.h.level,-1);
        for(int k=0;k<54;k++)for(int j=0;j<other.s[k];j++)buf[len++]=k;
        ceiling.init(buf,len,c.h.level,enemy);
        for(int j=0;j<3;j++){
            int pos=(b.turn+j+1)&3,n=holders[j]=b.count(pos);
            const auto& r=b.record.trace[pos];int idx=j*6;
            float share=float(n)/std::max(1,remaining);
            s[idx]=share;s[idx+1]=n&&n<=3;s[idx+2]=r.bombs==0&&r.surrender==0;
            s[idx+3]=r.lastT==1;s[idx+4]=r.lastT==2;s[idx+5]=std::min(16,int(r.lastP))*.0625f;
            // With uniformly allocated unknown cards the first expression is
            // hypergeometric. Higher multiplicities use a pair/triple approximation.
            float noSingle=1,noPair=1,noTriple=1;
            int seen=0;
            for(int p=21;p>=2;p--){
                if(p>15&&p<20)continue;
                int rank=rev(p,c.h.level),u=c.unseen[rank];
                block[j][1][p]=1-noSingle;block[j][2][p]=1-noPair;block[j][3][p]=1-noTriple;
                float h1=share, h2=n>1?h1*float(n-1)/std::max(1,remaining-1):0;
                float h3=n>2?h2*float(n-2)/std::max(1,remaining-2):0;
                int wild=rank<13?c.unwild:0;
                noPair*=1-std::min(1.f,(u*(u-1)*.5f+u*wild)*h2);
                noTriple*=1-std::min(1.f,(u*(u-1)*(u-2)/6.f+u*(u-1)*wild*.5f)*h3);
                for(int k=0;k<u+(p==15?c.unwild:0);k++,seen++)
                    noSingle*=std::max(0.f,1.f-float(n)/std::max(1,remaining-seen));
            }
        }
        s[18]=ceiling.bomb==0;s[19]=ceiling.bomb>=30;s[20]=ceiling.bomb>=40;
        s[21]=ceiling.ordinary[1]*.05f;s[22]=ceiling.ordinary[2]*.05f;
        s[23]=b.top.t&&ceiling.safe(b.top);
        s[24]=c.unseen[13]*.5f;s[25]=c.unseen[c.h.level]*.33f;
        s[26]=c.n<=c.fastest;s[27]=c.partner&&c.partner<c.fastest;
        s[28]=c.enemy1<c.enemy2;s[29]=c.enemy1==c.n;s[30]=c.h.level;
        s[30]*=.083333f;s[31]=c.nf>0&&c.rem[15]>0;
    }
    void describe(Move a,float *f)const{
        ctx.describe(a,f);
        const auto& c=ctx.core.c;const Hand& h=c.h;const Board& b=ctx.core.b;
        Move table=a.t?a:b.top;
        int t=table.t,p=table.p;
        float *v=f+Width;std::fill(v,v+72,0.f);
        bool safe=ceiling.safe(table);
        v[0]=safe;v[1]=!a.t&&safe&&b.owner==(b.turn^2);
        v[2]=t>0&&t<8&&p>=ceiling.ordinary[t];
        v[3]=t>0&&t<8&&table.n>c.fastest;
        for(int j=0;j<3;j++){
            int k=4+j*5;
            int n=holders[j];
            auto& read=b.record.trace[(b.turn+j+1)&3];
            float q=0;
            if(t>0&&t<5&&p<=21&&n>=table.n)q=block[j][std::min(t,3)][p];
            v[k]=q;v[k+1]=n==table.n?q:0;
            v[k+2]=n<=5?q:0;
            v[k+3]=q*((t==1&&read.lowPass&&read.lowPass<=p)||(t==2&&read.passPair&&read.passPair<=p));
            v[k+4]=(n>0&&n<table.n&&n<4);
        }
        U after=c.live^a.m;
        int left=pc(after);
        if(!left)return;
        List replies;h.gen(after,{},replies);
        int bombs=0,stoppers=0,highest=0,lowest=100,finalType=0,finalRank=0,maxCards=0,canReply=0;
        int strong=0,crushers=0,minimal=0,possible=0,unbeaten=0;
        U kinds=0,qualified=0;
        float bestFinish=0,bestMatch=0,largest=0;
        bool lastBomb=false;
        for(int j=0;j<replies.n;j++){
            auto r=replies.a[j];int kind=r.bomb()?8:r.t;
            bool wins=ceiling.safe(r);
            float strength=c.boss(r);
            int gap=left-r.n;
            maxCards=std::max(maxCards,int(r.n));largest=std::max(largest,strength);
            kinds|=bit(kind);
            if(wins)qualified|=bit(kind);
            if(r.bomb()){bombs++;if(wins)crushers++;if(gap>0&&gap<=3)minimal++;}
            if(r.exp())stoppers++;
            if(gap==0){
                if(strength>=bestFinish){bestFinish=strength;finalType=kind;finalRank=r.p;}
                lastBomb|=r.bomb();
                v[19]=1;
                if(wins)v[20]=1;
            }
            if(t==r.t&&r.p>p){
                highest=std::max(highest,int(r.p));lowest=std::min(lowest,int(r.p));
                canReply++;bestMatch=std::max(bestMatch,strength);
                if(!r.w)v[21]=1;
                if(gap==0)v[22]=1;
                if(wins)v[23]=1;
            }
            if(wins)unbeaten++;
            if(strength>=.74f)strong++;
            if(gap<=3&&gap>0&&r.n>=3)possible++;
        }
        v[24]=pc(kinds)*.25f;v[25]=pc(qualified)*.333f;v[26]=unbeaten>0;
        v[27]=lastBomb;v[28]=finalType==1;v[29]=finalType==2;v[30]=finalType>=3&&finalType<=7;
        v[31]=bestFinish;v[32]=finalRank>=15;v[33]=v[19]&&safe;v[34]=bestFinish>.7f&&!safe;
        v[35]=maxCards*.2f;v[36]=float(maxCards)/left;v[37]=left-maxCards==1;v[38]=left-maxCards==2;
        v[39]=bombs*.33f;v[40]=crushers>0;v[41]=stoppers>0;v[42]=minimal>0;
        v[43]=strong*.2f;v[44]=possible>0;v[45]=largest;
        v[46]=bestMatch;v[47]=canReply>0;v[48]=canReply*.333f;
        v[49]=highest>=15;v[50]=highest>=13;v[51]=lowest<=11;v[52]=!canReply&&!bombs;
        v[53]=c.unwild==0&&safe;v[54]=v[19]&&a.t;
        v[55]=(a.t&&c.partner<=3&&c.partner>0&&c.boss(a)<.5f);
        v[56]=a.t&&c.fastest<=3&&a.n>c.fastest;
        v[57]=a.t&&c.fastest<=3&&a.n==c.fastest;
        v[58]=a.t&&a.n==partner&&partner<=3;
        v[59]=a.t&&v[20]&&a.bomb();
        v[60]=c.h.level==0&&a.w;v[61]=left<=7&&safe;
        v[62]=t==1&&p==15&&c.left[15]==0;
        v[63]=t==2&&c.over2[p]==0;
        if(left<=13){
            float ready=0;int oneMore=0,safes=0,pressure=0;
            for(int j=0;j<replies.n;j++){
                Move r=replies.a[j];
                U rest=after^r.m;
                if(!rest||pc(rest)>10)continue;
                List ends;h.gen(rest,{},ends);
                for(int k=0;k<ends.n;k++)if(ends.a[k].m==rest){
                    ++oneMore;
                    if(ceiling.safe(r))safes++;
                    if(r.bomb())pressure++;
                    ready=std::max(ready,c.boss(r)+.32f*c.boss(ends.a[k]));
                    break;
                }
            }
            v[64]=oneMore>0;v[65]=oneMore>=2;v[66]=safes>0;v[67]=pressure>0;
            v[68]=ready;v[69]=a.t&&safe&&safes;v[70]=a.t&&v[64]&&bombs;
        }
        v[71]=left<=6&&v[19]==0&&v[64]==0;
        for(int j=0;j<72;j++)v[j]=bound(v[j],-5.29f,5.29f);
    }
    int rank(const PressureNet& net,const List& list,float* scores,float rate,float scale)const{
        float base[Units],y[Units],v[Responses];
        net.begin(scene,base);
        float peak=*std::max_element(scores,scores+list.n),high=-1e30f;
        int pick=0;
        for(int i=0;i<list.n;i++){
            float gap=std::max(0.f,peak-scores[i]);
            if(gap>17.f){scores[i]=-100.f;continue;}
            describe(list.a[i],v);
            float q=net.emit(v,base,y);
            float z=(q-rate*std::sqrt(gap)-.012f*std::max(0.f,gap-5.f))*scale;
            scores[i]=z;
            if(z>high){high=z;pick=i;}
        }
        return pick;
    }
};
} // namespace
