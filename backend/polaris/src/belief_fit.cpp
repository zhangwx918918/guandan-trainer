#include "fit.cpp"
#include "evidence.hpp"
using namespace polaris;
API int evidence_examples(Dataset* d,const B* p,int len,int limit,int* stat,int seed,int nearby){
    RNG rng{I(seed)};Replay r;int games=0;
    Event log[434];int cnt;
    while(len>2&&games<limit){
        int size=p[0]+256*p[1];if(size+2>len)break;
        cnt=0;
        auto fn=[&](const Replay& state,Move a){
            const Board& b=state.b;
            int me=b.turn;
            if(b.done<=1&&cnt>=8&&rng.pick(4)==0){
                int target=rng.pick(4);
                if(!b.live[target])target=(target+1)&3;
                int n=b.count(target);
                if(n<=24){
                    Evidence h;
                    h.init(log,cnt,target,state.level);
                    if(h.n!=n)d->error++;
                    B deck[108];int m=0;
                    for(int i=0;i<4;i++){
                        int seat=(target+i)&3;
                        for(U x=b.live[seat];x;x&=x-1)deck[m++]=state.seats[seat].slot[lo(x)];
                    }
                    size_t pos=d->bytes.size();
                    constexpr int width=7;
                    d->start.push_back(U(pos));d->bytes.resize(pos+sizeof(Row)+Actions*width);
                    auto row=(Row*)(d->bytes.data()+pos);
                    row->n=width;row->label=rng.pick(width);
                    pack(h.v,Common,row->context);
                    for(int j=0;j<width;j++){
                        B f[108];memcpy(f,deck,m);
                        if(j!=row->label&&!nearby)rng.shuffle(f,m);
                        if(j!=row->label&&nearby){
                            int swaps=std::min(std::min(n,m-n),1+rng.pick(3));
                            for(int k=0;k<swaps;k++){
                                std::swap(f[k],f[k+rng.pick(n-k)]);
                                std::swap(f[n+k],f[n+k+rng.pick(m-n-k)]);
                                std::swap(f[k],f[n+k]);
                            }
                        }
                        float z[Actions];h.describe(f,z);pack(z,Actions,(int8_t*)(row+1)+j*Actions);
                    }
                }
            }
            Event& e=log[cnt++];e.who=me;e.a=a;
            int j=0;
            for(U k=a.m;k;k&=k-1)e.slots[j++]=state.seats[me].slot[lo(k)];
        };
        if(!r.read(p+2,fn))return -2;
        p+=size+2;len-=size+2;games++;
    }
    stat[0]=d->start.size();stat[1]=d->bytes.size()>>20;stat[2]=d->error;
    return games;
}
