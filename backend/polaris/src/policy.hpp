#pragma once
#include "plan.hpp"
namespace polaris {
constexpr int Common=56, Actions=88, Hidden=32;
struct Net {
    float x[Common+Actions][Hidden],v[Hidden];
    void begin(const float *a,float *y)const{
        for(int j=0;j<Hidden;j++)y[j]=x[0][j];
        for(int i=1;i<Common;i++)if(a[i]!=0)
            for(int j=0;j<Hidden;j++)y[j]+=a[i]*x[i][j];
    }
    float emit(const float *a,const float *base,float *y)const{
        for(int j=0;j<Hidden;j++)y[j]=base[j];
        for(int i=0;i<Actions;i++)if(a[i]!=0)
            for(int j=0;j<Hidden;j++)y[j]+=a[i]*x[Common+i][j];
        float acc=0;
        for(int j=0;j<Hidden;j++)acc+=v[j]*std::max(0.f,y[j]);
        return acc;
    }
};
struct Features {
    const Board& b;
    Context c;
    Plan before;
    float scene[Common];
    Features(const Board& state,const Hand& hand):b(state),c(hand,state){
        int me=b.turn;
        before=c.plan(c.live);
        int i=c.n,f=c.fastest,s=c.slowest,d=c.partner;
        bool lead=!b.top.t,mate=!lead && b.owner==(me^2);
        float *v=scene;
        v[0]=1;v[1]=lead;v[2]=mate;v[3]=!lead&&!mate;
        v[4]=b.pass*.5f;v[5]=!lead&&!b.live[b.owner];v[6]=!lead&&b.pass+int(bool(b.live[b.owner]))+1>=b.active();
        v[7]=!lead&&b.owner==(me^1);
        v[8]=i/20.f;v[9]=f/20.f;v[10]=d/20.f;v[11]=s/20.f;
        v[12]=d==0;v[13]=d==1;v[14]=d==2;v[15]=d==3;v[16]=d>0&&d<=5;v[17]=d>0&&d<=9;
        v[18]=f==1;v[19]=f==2;v[20]=f==3;v[21]=f<=5;v[22]=f<=9;
        v[23]=c.enemy1>0&&c.enemy1<=5;v[24]=c.enemy1==f;
        v[25]=i<=5;v[26]=i<=10;v[27]=s<=7;
        v[28]=b.done==0;v[29]=b.done!=0&&(b.place[0]&1)==(me&1);v[30]=b.done==2;
        v[31]=b.top.t==1;v[32]=b.top.t==2;v[33]=b.top.t>=3&&b.top.t<20;v[34]=b.top.bomb();
        v[35]=lead?0:c.boss(b.top);v[36]=b.top.p>=14;v[37]=lead?0:std::min(21,int(b.top.p))*.06f;
        v[38]=!lead&&b.top.n==d;v[39]=!lead&&b.top.n==f;v[40]=before.bombs*.5f;v[41]=before.controls*.5f;
        v[42]=before.cost*.25f;v[43]=before.turns*.2f;v[44]=before.solo*.25f;
        v[45]=before.turns<=2;v[46]=before.turns<=3;v[47]=before.close();v[48]=before.pairs*.4f;
        v[49]=before.trips*.5f;v[50]=c.rem[15]*.5f;v[51]=c.unwild*.5f;
        v[52]=c.left[15]*.25f;v[53]=c.maxbomb>=4;v[54]=std::min(3,b.exponent)/3.f;
        v[55]=!lead&&b.owner==((me+1)&3);
    }
    Plan describe(Move a,float *v)const{
        std::fill(v,v+Actions,0.f);
        if(!a.t){v[0]=1;return before;}
        int t=a.t,p=a.p,n=a.n,w=a.w;
        U left=c.live^a.m;
        int i=pc(left);
        Plan q=c.plan(left);
        const Hand& h=c.h;
        float boss=c.boss(a);
        int splitBomb=0,splitTrip=0,splitPair=0,crack=0,big=0,level=0,jokers=0,freed=0;
        int p2=0,weight=0,alone=0,breaking=0;
        for(U x=a.m&~h.rank[15];x;){
            int r=h.f[lo(x)],l=pc(x&h.rank[r]),z=c.rem[r],after=z-l,rank=h.val(r);
            x&=~h.rank[r];
            if(t==4&&rank!=p)p2=rank;
            if(z>=4&&after)++splitBomb;
            if(z==3&&after)++splitTrip;
            if(z==2&&after)++splitPair;
            if(z>=3&&z+c.rem[15]>=4&&after<3)++crack;
            if(z==1)alone++;
            if(rank>=14)big+=l;
            if(rank==15)level+=l;
            if(rank>=20)jokers+=l;
            if(!after)freed++;
            if(z>=2&&after==1)breaking++;
            weight+=l*rank;
        }
        int f=c.fastest,d=c.partner;
        bool run=t>=5&&t<=7;
        int hi=std::min(p,21);
        int main=t<=4?rev(p,h.level):-1;
        bool lead=!b.top.t;
        v[t<8?t:(t==20?8:t==21?9:t==30?10:11)]=1;
        v[12]=a.bomb();v[13]=run;v[14]=n*.2f;v[15]=p<100?(p-9)*.125f:1.f;
        v[16]=p>=12;v[17]=p>=14;v[18]=p==15;v[19]=p==20;v[20]=p==21;
        v[21]=w>0;v[22]=w*.5f;v[23]=level*.5f;v[24]=jokers*.5f;v[25]=big*.4f;
        v[26]=p2*.067f;v[27]=p2>=13;
        v[28]=splitBomb;v[29]=splitTrip;v[30]=splitPair;v[31]=crack;
        v[32]=freed*.33f;v[33]=alone*.33f;v[34]=breaking*.5f;v[35]=weight*.02f;
        v[36]=boss;v[37]=boss>=.99f;v[38]=boss>=.70f;
        v[39]=main>=0?std::min(12,c.left[hi])*.1f:0;
        v[40]=main>=0?std::min(10,c.over2[hi])*.1f:0;
        v[41]=main>=0?std::min(8,c.over3[hi])*.125f:0;
        v[42]=main>=0?c.rem[main]*.33f:0;
        v[43]=main>=0&&c.rem[main]==1;
        v[44]=main>=0&&c.rem[main]==2;
        v[45]=main>=0&&c.rem[main]==3;
        v[46]=main>=0&&c.rem[main]>=4;
        v[47]=before.cost-q.cost;v[48]=before.turns-q.turns;v[49]=q.bombs-before.bombs;
        v[50]=q.controls-before.controls;v[51]=before.solo-q.solo;v[52]=before.small-q.small;
        v[53]=before.pairs-q.pairs;v[54]=before.trips-q.trips;v[55]=q.links-before.links;
        v[56]=q.cost*.25f;v[57]=q.turns*.2f;v[58]=q.bombs*.5f;v[59]=q.controls*.5f;
        v[60]=q.turns==1;v[61]=q.turns==2;v[62]=q.turns<=3;v[63]=q.close();v[64]=q.bombs!=0&&q.bombs==q.turns;
        v[65]=i==0;v[66]=i==1;v[67]=i==2;v[68]=i<=5;
        v[69]=!lead&&!a.bomb()?(hi-b.top.p)*.125f:0;
        v[70]=a.exp()*.5f;v[71]=a.bomb()&&q.bombs==0;v[72]=t==30;
        v[73]=n==d;v[74]=n==f;v[75]=n==c.enemy1;v[76]=n==c.slowest;
        v[77]=t==1&&p<=9;v[78]=t==2&&p<=9;
        v[79]=t==1&&p>=15;v[80]=t==2&&p>=14;
        v[81]=bool(a.m&c.potential);v[82]=t==1&&w>0;
        v[83]=t==4&&p2>p;v[84]=c.n>0?float(n)/c.n:0;
        v[85]=!a.bomb()&&q.cost<.1f;v[86]=c.maxbomb<4&&boss>.99f;
        v[87]=i>0&&q.solo==0;
        return q;
    }
};
inline int simple(const Net& net,const Board& b,const Hand& h,List& moves,float *logits=nullptr){
    auto& list=moves.a;
    if(!logits){
        if(moves.n==1)return 0;
        int finish=-1,best=-100;
        for(int i=0;i<moves.n;i++)if(list[i].m==b.live[b.turn]){
            auto a=list[i];
            int s=(!b.done||(b.place[0]&1)==(b.turn&1)?20:-20)*a.exp()+int(a.bomb())*5+int(a.t);
            if(s>best){best=s;finish=i;}
        }
        if(finish>=0)return finish;
    }
    Features x(b,h);
    float base[Hidden],u[Hidden],v[Actions];
    net.begin(x.scene,base);
    int chosen=0;float best=-1e9f;
    for(int j=0;j<moves.n;j++){
        if(list[j].t==1&&!list[j].w){
            int r=h.f[lo(list[j].m)];
            if(h.rank[r]&x.c.potential)list[j].m=bit(x.c.singleChoice(r));
        }
        x.describe(list[j],v);
        float z=net.emit(v,base,u);
        if(logits)logits[j]=z;
        if(z>best){best=z;chosen=j;}
    }
    return chosen;
}
} // namespace
