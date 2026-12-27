#pragma once
#include "duel.hpp"
#include "actor.hpp"
#include "sampler.hpp"
#include "lock.hpp"
#include "pressure.hpp"
#include "recall.hpp"
namespace polaris {
struct Sample {
    Hand seats[4];
    void assign(const Position& root,const B* pack){
        seats[0]=root.hand;
        for(int i=1;i<4;i++){
            int n=root.board.count(i);
            seats[i].init(pack,n,root.level);pack+=n;
        }
    }
};
struct Config {
    int level,worlds,early,roots;
    float shrink,chip,conf;
    Config(const float* a){
        level=int(a[0]);worlds=int(a[1]);early=int(a[2]);roots=int(a[3]);
        shrink=a[4];chip=a[5];conf=a[6];
    }
};
inline float payoff(const Board& b,int previous,const Config& cfg){
    int win=1-2*(b.place[0]&1);
    if(!b.ended())return float(win);
    int base=b.base(),chips=std::min(24,base<<std::min(5,b.exponent));
    if(previous)return win*(base*.78f+.16f*std::min(chips,9)+.06f*chips);
    return win*(1+cfg.chip*(.095f*(base-2)+.021f*(std::min(chips,10)-2)+.003f*(chips-2)));
}
inline float playout(const Position& x,const Sample& deal,Move rootmove,const Actor *actors,
                     const Config& cfg,bool headOnly,int& steps){
    Board b=x.board;
    b.apply(x.hand,rootmove);
    List list;
    while(!b.ended()&&(!headOnly||!b.done)){
        auto& h=deal.seats[b.turn];
        h.gen(b.live[b.turn],b.top,list);
        int pick=list.n==1?0:actors[b.turn&1].play(b,h,list);
        b.apply(h,list.a[pick]);
        steps++;
    }
    return payoff(b,x.board.done,cfg);
}
struct Arm {
    int id,n;
    float bias,total,delta,squares,win;
    float merit(float c,int phase)const{
        float d=delta/n;
        float err=std::sqrt((std::max(0.f,squares/n-d*d)+.02f)/n);
        return d-bias-c*err*(phase==0?.3f:1.f);
    }
};
inline std::vector<Arm> options(const Position& x,int best,const float* prior,int maxopt,const Config& cfg){
    int order[MaxMoves],n=x.legal.n;
    for(int i=0;i<n;i++)order[i]=i;
    std::sort(order,order+n,[&](int a,int b){return prior[a]>prior[b]||(prior[a]==prior[b]&&a<b);});
    std::vector<Arm> pool;pool.reserve(maxopt+2);
    auto add=[&](int j){
        float cost=bound(prior[best]-prior[j],0,15);
        float adj=std::min(2.4f,std::sqrt(cost*.5f));
        pool.push_back(Arm{j,0,cfg.shrink*adj,0,0,0,0});
    };
    add(best);
    bool bomb=x.legal.a[best].bomb();
    if(x.board.top.t && best!=0 && x.legal.a[0].t==0)add(0);
    for(int i=0;i<n&&int(pool.size())<maxopt;i++){
        int j=order[i];auto m=x.legal.a[j];
        if(j==best||!m.t)continue;
        int dup=0;bool equal=false;
        for(auto& arm:pool){
            auto a=x.legal.a[arm.id];
            if(m.t==a.t&&m.p==a.p){dup++;if(m.m==a.m||(m.t==1&&m.w==a.w))equal=true;}
        }
        if(equal||dup>=2)continue;
        if(!bomb&&int(pool.size())==maxopt-1&&!m.bomb()&&x.board.top.t){
            bool another=false;
            for(int k=i+1;k<n;k++)if(x.legal.a[order[k]].bomb()){another=true;break;}
            if(another)continue;
        }
        add(j);bomb|=m.bomb();
    }
    return pool;
}
inline int search(Position& x,const Net* model,const float *input,float* out){
    Actor agent[2];
    float parameters[14]={input[7]>0.f?1.f:0.f,input[7],input[8],input[13],input[14],input[17],input[18]};
    parameters[13]=input[27];
    if(input[13]>0)parameters[0]=2;
    if(input[17]>0)parameters[0]=3;
    int depth=int(parameters[0]);
    for(int i=0;i<3&&input[21+2*i]>0;i++){
        parameters[0]+=10;
        parameters[1+2*(depth+i)]=input[21+2*i];
        parameters[2+2*(depth+i)]=input[22+2*i];
    }
    agent[0].init(model,parameters);
    float raw[1]={0};
    agent[1].init(model,input[10]>1.5f?parameters:raw);
    Config cfg(input);float *info=out+x.legal.n*4;
    int finish=x.finish();
    if(finish>=0 && !(x.board.done&&(x.board.place[0]&1)&&x.legal.a[finish].exp()))return finish;
    float score[MaxMoves];
    Features root(x.board,x.hand);
    int preferred=agent[0].score(root,x.legal,score,true,info+6);
    if(input[28]>0){
        auto *head=reinterpret_cast<const PressureNet*>(reinterpret_cast<const B*>(model)+int(input[30])+sizeof(Net));
        preferred=Pressure(root).rank(*head,x.legal,score,input[28],input[29]);
    }
    if(input[10]<.5f)agent[0].init(model,raw);
    else if(input[10]<1.f)agent[0].extra=0;
    for(int j=0;j<x.legal.n;j++)out[j*4]=score[j];
    info[0]=preferred;
    if(!cfg.level||!x.complete)return finish>=0?finish:preferred;
    const Board& b=x.board;
    int total=x.count+x.hand.size;
    if(b.done==2 && total<=35){
        Duel duel;
        int id=duel.choose(x,score,cfg.level==2?220000:48000,out);
        info[1]=duel.visits;
        if(id>=0){info[2]=1;return id;}
    }
    if(input[15]){
        Lock solver;
        int lock=solver.choose(x,score,info);
        if(lock>=0){info[14]=1;return lock;}
    }
    int shortest=28;
    for(int i=0;i<4;i++)if(b.count(i))shortest=std::min(shortest,b.count(i));
    if(!b.done){
        if(cfg.early<=0)return preferred;
        if(total>cfg.early&&shortest>int(input[16]))return preferred;
        if(b.top.t&&b.owner==2&&shortest>=4&&input[19]>0)return preferred;
        if(input[19]>0){
            cfg.shrink*=1.75f;
            cfg.conf=input[19];
            cfg.chip*=.48f;
            if(b.top.t&&preferred==0){cfg.shrink*=1.45f;cfg.conf+=.35f;}
        }
    }
    int K=total>64?std::min(5,cfg.roots):cfg.roots;
    auto candidates=options(x,preferred,score,K,cfg);
    if(candidates.size()<=1)return preferred;
    float gap=100.f;
    for(unsigned j=1;j<candidates.size();j++)gap=std::min(gap,score[preferred]-score[candidates[j].id]);
    if(gap>12.f&&shortest>6&&!b.done)return preferred;
    int N=cfg.worlds;
    if(total>66)N=std::max(12,N/3);
    else if(total>45)N=std::max(16,N*2/3);
    if(total<24)N*=2;
    Sampler sampler;
    auto *posterior=reinterpret_cast<const Net*>(reinterpret_cast<const B*>(model)+int(input[30]));
    sampler.init(x,posterior,input[9],int(input[11]),std::min(105,30+x.count),int(input[12]),input[31]>0);
    Recall recall;
    recall.init(x,sampler,model,N,input[20],input[31]>=2?.85f:0.f);
    int steps=0,rollouts=0;
    auto batch=[&](int until){
        for(int s=candidates[0].n;s<until;s++){
            Sample world;world.assign(x,recall.draw(sampler));
            bool quick=!b.done&&total>44&&(s%3==1);
            float anchor=0;
            for(Arm& arm:candidates){
                float u=playout(x,world,x.legal.a[arm.id],agent,cfg,quick,steps);
                if(arm.id==preferred)anchor=u;
                float diff=u-anchor;
                arm.delta+=diff;arm.squares+=diff*diff;
                arm.n++;arm.total+=u;arm.win+=u>0;rollouts++;
                float *v=out+4*arm.id;
                v[1]=arm.total/arm.n;v[2]=arm.win/arm.n;v[3]=float(arm.n);
            }
        }
    };
    auto prune=[&](int limit){
        std::sort(candidates.begin()+1,candidates.end(),[&](const Arm& a,const Arm& z){
            return a.merit(cfg.conf,0)>z.merit(cfg.conf,0);
        });
        if(int(candidates.size())>limit)candidates.resize(limit);
    };
    batch(std::max(5,N/5));prune(4);
    batch(N/2);prune(3);
    batch(N);
    int choice=preferred;float best=0;
    for(Arm& arm:candidates){
        if(arm.id==preferred)continue;
        float v=arm.merit(cfg.conf,1);
        if(v>best){choice=arm.id;best=v;}
    }
    info[3]=rollouts;info[4]=steps;info[5]=best;
    return choice;
}
} // namespace
