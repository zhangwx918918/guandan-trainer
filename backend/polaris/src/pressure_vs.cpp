#include "contrast.cpp"
#include "pressure.hpp"
using namespace polaris;
API void pressure_match(const Net* a,const Net* b,const PressureNet* head,I seed,int pairs,
                        const float* u,const float* v,float rate,int *result){
    RNG rng{seed};Game g;Actor p,q;p.init(a,u);q.init(b,v);
    List list;float scores[MaxMoves];
    for(int i=0;i<pairs;i++){
        g.start(rng);
        for(int side=0;side<2;side++){
            Board s=g.b;
            while(!s.ended()){
                int me=s.turn;const auto& h=g.h[me];
                h.gen(s.live[me],s.top,list);
                int j=0;
                if(list.n>1){
                    if((me&1)==side){
                        j=p.play(s,h,list,scores);
                        if(rate>0&&list.a[j].m!=s.live[me]){
                            Features x(s,h);
                            j=Pressure(x).rank(*head,list,scores,rate,7.f);
                        }
                    }else j=q.play(s,h,list);
                }
                s.apply(h,list.a[j]);
            }
            int sign=1-2*((s.place[0]^side)&1);
            *result++=sign*s.base();*result++=sign*std::min(24,s.base()<<std::min(5,s.exponent));
        }
    }
}
