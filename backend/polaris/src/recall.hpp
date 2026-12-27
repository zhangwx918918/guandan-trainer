#pragma once
#include "sampler.hpp"
#include "actor.hpp"
namespace polaris {
struct Observation {
    Board before;
    Event event;
    bool known;
    // likelihood of the most recent action under the proposed current hand
    float likelihood(const Net& prior,const B* slots,int n,int level)const{
        if(!known||n<=0)return 0;
        int used=event.a.n;
        if(used+n>27||before.count(event.who)!=used+n)return 0;
        B cards[27];
        memcpy(cards,event.slots,used);memcpy(cards+used,slots,n);
        Hand h;h.init(cards,n+used,level);
        Board b=before;b.live[event.who]=h.all;
        List l;h.gen(h.all,b.top,l);
        int match=-1;bool finish=false;
        for(int i=0;i<l.n;i++){
            Move a=l.a[i];
            if(a.m==h.all)finish=true;
            if(a.t==event.a.t&&a.p==event.a.p&&a.m==bit(used)-1)match=i;
        }
        if(match<0)return -5;
        if(finish)return -6;
        if(l.n==1)return 0;
        float z[MaxMoves];
        int best=simple(prior,b,h,l,z);
        float other=0;
        for(int i=0;i<l.n;i++)other+=std::exp(std::max(-16.f,z[i]-z[best]));
        float logp=z[match]-z[best]-std::log(other);
        return std::log(.035f+std::exp(std::max(-12.f,logp)));
    }
};
struct Recall {
    Observation last[4],earlier[4];
    B *data;
    std::vector<B> pack;
    int cursor,n;
    bool enabled;
    void observe(const Position& root){
        for(auto& l:last)l.known=false;
        for(auto& l:earlier)l.known=false;
        Board state={};
        state.total.full(root.level);
        for(int p=0;p<4;p++)state.live[p]=bit(27)-1;
        state.turn=root.hist?root.seq[0].who:0;
        for(int j=0;j<root.hist;j++){
            const Event& e=root.seq[j];
            int p=e.who;
            if(state.turn!=p||state.ended()||e.a.n>state.count(p)||(!e.a.n&&!state.top.t)){
                for(auto& l:last)l.known=false;
                return;
            }
            if(p&&root.board.count(p)){
                earlier[p]=last[p];
                last[p]={state,e,true};
            }
            Hand h;h.init(e.slots,e.a.n,root.level);
            Move a=e.a;
            // Use the move's first physical slots as a compact local hand.
            state.live[p]=bit(state.count(p))-1;
            a.m=h.all;
            a.w=pc(h.rank[15]);
            state.apply(h,a);
        }
    }
    void init(const Position& root,Sampler& sampler,const Net* prior,int trials,float temperature,float older=.0f){
        if(root.full_open){enabled=false;return;}
        enabled=temperature>0&&root.hist>=6&&sampler.count>=2&&trials>0;
        if(!enabled)return;
        observe(root);
        n=sampler.n;cursor=0;
        int m=(trials*3+1)/2;
        std::vector<B> candidates(m*n);
        std::vector<float> prob(m);
        float peak=-1e20f;
        for(int j=0;j<m;j++){
            const B* pool=sampler.draw();
            memcpy(candidates.data()+j*n,pool,n);
            float z=0;
            for(int i=1;i<4;i++)if(sampler.size[i]){
                z+=last[i].likelihood(*prior,pool+sampler.off[i],sampler.size[i],root.level);
                if(older>0&&last[i].known&&earlier[i].known){
                    B hand[38];int added=last[i].event.a.n;
                    memcpy(hand,last[i].event.slots,added);
                    memcpy(hand+added,pool+sampler.off[i],sampler.size[i]);
                    z+=older*earlier[i].likelihood(*prior,hand,sampler.size[i]+added,root.level);
                }
            }
            prob[j]=z*temperature;peak=std::max(peak,prob[j]);
        }
        // Stratified resampling with clipped ratios, then shuffle so each
        // stage of elimination gets a representative set of sampled deals.
        double sum=0;
        for(float &q:prob){q=std::exp(std::max(-4.f,q-peak));sum+=q;}
        double x=sampler.rng.unit(),w=prob[0];
        int j=0;
        std::vector<int> selected(trials);
        for(int k=0;k<trials;k++){
            while(j+1<m&&w<(x+k)*sum/trials)w+=prob[++j];
            selected[k]=j;
        }
        sampler.rng.shuffle(selected.data(),trials);
        pack.resize(n*trials);
        for(int k=0;k<trials;k++)memcpy(pack.data()+k*n,candidates.data()+selected[k]*n,n);
        data=pack.data();
    }
    const B* draw(Sampler& sampler){
        if(!enabled||cursor>=int(pack.size()))return sampler.draw();
        cursor+=n;return data+cursor-n;
    }
};
} // namespace
