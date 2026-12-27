#include "records.hpp"
#include "actor.hpp"
#include "tactics.hpp"
#ifdef POLARIS_PRESSURE
#include "pressure.hpp"
#endif
namespace polaris {
#if defined(POLARIS_PRESSURE)
constexpr int InC=Situations,InA=Responses,InH=Units;
using LearnNet=PressureNet;
#elif defined(POLARIS_WIDE)
constexpr int InC=Scene,InA=Width,InH=Neurons;
using LearnNet=ValueNet;
#else
constexpr int InC=Common,InA=Actions;
[[maybe_unused]] constexpr int InH=Hidden;
using LearnNet=Net;
#endif
struct PairRow {
    int8_t ctx[InC],action[2][InA];
    int8_t team[2],exp[2],seat,done,gap,flags;
};
struct Game {
    Hand h[4];Board b;
    void start(RNG& rng){
        B deck[108];
        for(int k=0;k<108;k++)deck[k]=k;
        rng.shuffle(deck,108);
        int lv=rng.pick(13);
        b={};b.total.full(lv);
        b.turn=4;
        for(int i=0;i<4;i++){
            B* cards=deck+27*i;
            h[i].init(cards,27,lv);b.live[i]=h[i].all;
            for(int k=0;k<27;k++)if(cards[k]%54==5)b.turn=std::min(i,b.turn);
        }
    }
    void advance(Board& state,const Actor *nets[2])const{
        List l;
        while(!state.ended()){
            int me=state.turn;
            h[me].gen(state.live[me],state.top,l);
            int j=l.n==1?0:nets[me&1]->play(state,h[me],l);
            state.apply(h[me],l.a[j]);
        }
    }
    static void mark(PairRow& p,int j,const Board& state,int me){
        int sign=1-2*((me^state.place[0])&1);
        p.team[j]=sign*state.base();
        p.exp[j]=std::min(5,state.exponent);
    }
    int compare(const Actor *nets[2],PairRow *p,RNG& rng,float temp,const Actor* focus=nullptr){
        List list;int count=0;
        float z[MaxMoves],weight[MaxMoves];
        while(!b.ended()){
            int i=b.turn;const Hand& hand=h[i];const Actor& net=*nets[i&1];
            hand.gen(b.live[i],b.top,list);
            bool finish=false;
            for(int j=0;j<list.n;j++)finish|=list.a[j].m==b.live[i];
            if(list.n<=1||finish){
                int j=list.n<=1?0:net.play(b,hand,list);
                b.apply(hand,list.a[j]);
                continue;
            }
            int k=net.play(b,hand,list,z);
            float sum=0,temp0=temp;
            if(rng.unit()<.2f)temp0*=3;
            for(int j=0;j<list.n;j++){
                float gap=z[k]-z[j];
                float w=j==k?0:std::exp(-std::min(gap/temp0,18.f));
                if(j!=k&&!list.a[j].t)w=std::max(w,.13f);
                weight[j]=w;sum+=w;
            }
            float sample=rng.unit()*sum;
            int alt=0;
            while(alt<list.n-1 && sample>=weight[alt])sample-=weight[alt++];
            float gap=z[k]-z[alt];
            float keep=gap<3?.99f:gap<8?.7f:gap<16?.28f:.085f;
            if(b.done)keep*=.8f;
            if(alt!=k&&(!focus||focus==&net)&&rng.unit()<keep){
                PairRow& pair=p[count++];
                pair.seat=i;pair.done=b.done;pair.gap=int8_t(std::min(gap*4,127.f));
                pair.flags=0;
                Features basic(b,hand);float f[InA];
#if defined(POLARIS_PRESSURE)
                Pressure feat(basic);
#elif defined(POLARIS_WIDE)
                Tactics feat(basic);
#else
                const auto& feat=basic;
#endif
                pack(feat.scene,InC,pair.ctx);
                for(int j=0;j<2;j++){
                    feat.describe(list.a[j?alt:k],f);
                    pack(f,InA,pair.action[j]);
                }
                Board branching=b;
                branching.apply(hand,list.a[alt]);advance(branching,nets);
                mark(pair,1,branching,i);
            }
            b.apply(hand,list.a[k]);
        }
        for(int i=0;i<count;i++)mark(p[i],0,b,p[i].seat);
        return count;
    }
};
} // namespace
using namespace polaris;
API int pair_size(){return sizeof(PairRow);}
API int collect(const Net* a,const Net* c,I seed,int games,PairRow* rows,float temp,const float* pa,const float* pb){
    RNG rng{seed};Game g;Actor aa,bb;aa.init(a,pa);bb.init(c,pb);
    int n=0;
    for(int i=0;i<games;i++){
        g.start(rng);
        const Actor *nets[2]={&aa,&bb};
        if(i&1)std::swap(nets[0],nets[1]);
#ifdef ONE_SIDE
        n+=g.compare(nets,rows+n,rng,temp,&aa);
#else
        n+=g.compare(nets,rows+n,rng,temp);
#endif
    }
    return n;
}
API void series(const Net *a,const Net* c,I seed,int pairs,const float* pa,const float* pb,int *result){
    RNG rng{seed};Game g;Actor aa,bb;aa.init(a,pa);bb.init(c,pb);
    for(int i=0;i<pairs;i++){
        g.start(rng);
        const Actor *nets[2]={&aa,&bb};
        for(int side=0;side<2;side++){
            Board b=g.b;
            g.advance(b,nets);
            int sign=1-2*((b.place[0]^side)&1);
            *result++=sign*b.base();*result++=sign*std::min(24,b.base()<<std::min(5,b.exponent));
            std::swap(nets[0],nets[1]);
        }
    }
}

