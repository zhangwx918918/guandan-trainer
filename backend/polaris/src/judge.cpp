#include "sampler.hpp"
#include "recall.hpp"
#include "records.hpp"
namespace polaris {
void measures(const B* cards,int n,int level,float* z){
    Hand h;h.init(cards,n,level);
    List l;h.gen(h.all,{},l);
    for(int i=0;i<16;i++)z[i]=pc(h.rank[i]);
    for(int i=16;i<23;i++)z[i]=0;
    for(int i=0;i<l.n;i++){
        Move a=l.a[i];
        if(a.t==1&&a.p>=15)z[16]=1;
        if(a.t==2&&a.p>=13)z[17]=1;
        if(a.bomb())z[18]=1;
        if(a.m==h.all)z[19]=1;
        if(a.t==1&&a.p<10&&pc(h.rank[h.f[lo(a.m)]])==1)z[20]=1;
        if(a.t==2)z[21]=1;
        if(a.t>=3&&a.t<=7)z[22]=1;
    }
}
void test_position(const Replay &r,const Event *events,int hist,const Net* net,const Net* prior,const float* cfg,double* metric){
    Position root{};int me=r.b.turn;
    root.hist=hist;root.level=r.level;root.seed=0x4f6c31a92673d2f1ULL;
    for(int k=0;k<hist;k++){
        root.seq[k]=events[k];root.seq[k].who=(events[k].who+4-me)&3;
        root.seed=(root.seed^I(events[k].a.t+7*root.seq[k].who))*1099511628211ULL;
    }
    B own[27];int m=0;
    Counts pool=r.b.total;
    for(U x=r.b.live[me];x;x&=x-1){
        own[m++]=r.seats[me].slot[lo(x)];pool.delta(own[m-1],r.level,-1);
    }
    root.hand.init(own,m,r.level);
    for(int i=0;i<54;i++)for(int j=0;j<pool.s[i];j++)root.hidden[root.count++]=i;
    for(int i=0;i<4;i++)root.board.live[i]=bit(r.b.count(me+i))-1;
    Sampler sample;sample.init(root,net,cfg[0],int(cfg[1]),int(cfg[2]),int(cfg[3]),cfg[5]>0);
    int n=int(cfg[4]);float pred[4][23]={};
    Recall recall;recall.init(root,sample,prior,n,cfg[6],cfg[7]);
    for(int j=0;j<n;j++){
        const B* cards=recall.draw(sample);
        for(int p=1;p<4;p++)if(sample.size[p]){
            if(sample.restrict)for(int z=0;z<sample.size[p];z++)if(!sample.capacity.legal.ok(p,cards[sample.off[p]+z]))metric[72]++;
            float z[23];measures(cards+sample.off[p],sample.size[p],r.level,z);
            for(int k=0;k<23;k++)pred[p][k]+=z[k]/n;
        }
    }
    // Ground truth is looked up only after the estimates have been made.
    for(int p=1;p<4;p++)if(sample.size[p]){
        int idx=(me+p)&3,nc=0;B truth[27];
        for(U x=r.b.live[idx];x;x&=x-1)truth[nc++]=r.seats[idx].slot[lo(x)];
        if(cfg[5]>0)for(int z=0;z<nc;z++){
            metric[74]++;
            if(!sample.capacity.legal.ok(p,truth[z]))metric[73]++;
        }
        float z[23];measures(truth,nc,r.level,z);
        double* dest=metric+24*(nc<=6?0:nc<=14?1:2);
        for(int j=0;j<23;j++)dest[j]+=(z[j]-pred[p][j])*(z[j]-pred[p][j]);
        dest[23]++;
    }
}
} // namespace
using namespace polaris;
API int test_samples(const B* p,int len,int limit,int seed,const Net* net,const Net* prior,const float* cfg,double* stats){
    RNG rng{I(seed)};Replay r;int games=0;Event log[434];int count;
    while(len>2&&games<limit){
        int size=p[0]+256*p[1];if(size+2>len)break;
        count=0;int point=20+rng.pick(60);
        auto fn=[&](const Replay& state,Move a){
            if(state.b.done<=1&&(count==point||count==point+20||count==point+40))
                test_position(state,log,count,net,prior,cfg,stats);
            int me=state.b.turn;
            Event& e=log[count++];e.who=me;e.a=a;
            int j=0;
            for(U k=a.m;k;k&=k-1)e.slots[j++]=state.seats[me].slot[lo(k)];
        };
        if(!r.read(p+2,fn))return -2;
        p+=size+2;len-=size+2;games++;
    }
    return games;
}
