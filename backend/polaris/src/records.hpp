#pragma once
#include "policy.hpp"
namespace polaris {
struct Replay {
    Board b;
    Hand seats[4];
    B cards[4][27];
    U where[108];
    int level;
    const B* init(const B* p){
        b={};level=*p++;b.turn=*p++;b.total.full(level);
        for(int i=0;i<4;i++){
            for(int j=0;j<27;j++){
                int v=*p++;
                cards[i][j]=v;where[v]=bit(j);
            }
            seats[i].init(cards[i],27,level);b.live[i]=seats[i].all;
        }
        return p;
    }
    template<class Fn> bool read(const B* p,Fn f){
        p=init(p);
        while(*p!=255){
            int me=*p++,t=*p++,a=*p++,n=*p++;
            if(b.turn!=me||n>10)return false;
            U takeMask=0;for(int j=0;j<n;j++)takeMask|=where[*p++];
            Move actual={takeMask,B(t),B(a),B(n),B(pc(takeMask&seats[me].rank[15]))};
            if((takeMask&b.live[me])!=takeMask)return false;
            f(*this,actual);
            b.apply(seats[me],actual);
        }
        if(!b.ended())return false;
        for(int i=0;i<b.done;i++)if(b.place[i]!=p[i+1])return false;
        return true;
    }
};
inline bool same(const Move& a,const Move& b){
    return a.t==b.t&&a.p==b.p&&(a.m==b.m||(a.t==1&&a.w==b.w));
}
struct Row {
    uint16_t n,label;
    int8_t context[Common];
    // n action arrays follow
};
using Packed=std::vector<int8_t>;
inline void pack(const float *v,int n,int8_t *out){
    for(int k=0;k<n;k++)out[k]=int8_t(bound(std::nearbyintf(v[k]*24),-127,127));
}
inline void unpack(const int8_t *v,int n,float *out){
    for(int k=0;k<n;k++)out[k]=v[k]*(1.f/24);
}
struct Dataset {
    Packed bytes;
    std::vector<U> start;
    int error=0;
    void record(const Board& b,const Hand& h,Move actual){
        List list;
        h.gen(b.live[b.turn],b.top,list);
        if(list.n<=1)return;
        int label=-1;
        for(int j=0;j<list.n;j++) if(same(list.a[j],actual))label=j;
        if(label<0){error++;return;}
        Features x(b,h);
        int size=list.n*Actions+sizeof(Row);
        size_t pos=bytes.size();
        start.push_back(U(pos));bytes.resize(pos+size);
        Row *r=(Row*)(bytes.data()+pos);
        r->n=list.n;r->label=label;pack(x.scene,Common,r->context);
        int8_t* act=(int8_t*)(r+1);
        for(int j=0;j<list.n;j++){
            float v[Actions];
            x.describe(list.a[j],v);
            pack(v,Actions,act+j*Actions);
        }
    }
    int load(const B *p,int len,int limit=1000000){
        Replay r;int n=0;
        while(len>2&&n<limit){
            int size=p[0]+256*p[1];
            if(size+2>len)break;
            auto fn=[&](const Replay& play,Move a){record(play.b,play.seats[play.b.turn],a);};
            if(size<=110||size>=2000||!r.read(p+2,fn))return -2;
            p+=size+2;len-=size+2;n++;
        }
        return n;
    }
};
template<class Model,int Inputs,int Nodes> struct Optimizer {
    Model weights,velocity,variance;
    int steps;
    RNG rng;
    void init(int seed){
        memset(this,0,sizeof(*this));rng.s=seed;
        for(auto& a:weights.x)for(float& v:a)v=(rng.unit()-.5f)*.38f;
        for(float& v:weights.v)v=(rng.unit()-.5f)*.8f;
    }
    void update(Model& g,float lr,int size,float decay){
        ++steps;
        float lrhat=lr*std::sqrt(1-std::pow(.999f,float(steps)))/(1-std::pow(.9f,float(steps)));
        auto adj=[&](float *w,float *z,float *v,float *a){
            for(int j=0;j<Nodes;j++){
                float x=z[j]/size;
                v[j]=.9f*v[j]+.1f*x;a[j]=.999f*a[j]+.001f*x*x;
                w[j]=w[j]*(1-lr*decay)-lrhat*v[j]/(std::sqrt(a[j])+1e-7f);
            }
        };
        for(int k=0;k<Inputs;k++)adj(weights.x[k],g.x[k],velocity.x[k],variance.x[k]);
        adj(weights.v,g.v,velocity.v,variance.v);
    }
};
struct Trainer:Optimizer<Net,Common+Actions,Hidden> {
    // One denominator per legal action list, including PASS.
    float step(const Row *r, Net* gradient, double *metrics,int nmetrics=8)const{
        float ctx[Common],v[Actions],y[Hidden],h[MaxMoves][Hidden],scores[MaxMoves],best=-1e9f;
        int idx=-1;
        unpack(r->context,Common,ctx);weights.begin(ctx,y);
        auto feats=(const int8_t*)(r+1);
        for(int l=0;l<r->n;l++){
            unpack(feats+l*Actions,Actions,v);
            scores[l]=weights.emit(v,y,h[l]);
            if(scores[l]>best){best=scores[l];idx=l;}
        }
        float sum=0,loss=best-scores[r->label];
        for(int l=0;l<r->n;l++)sum+=scores[l]=std::exp(std::max(-50.f,scores[l]-best));
        loss+=std::log(sum);
        metrics[0]+=loss;metrics[1]+=idx==r->label;metrics[2]++;
        metrics[3]+=r->n;
        if(nmetrics>=8){
            metrics[4]+=ctx[1];metrics[5]+=ctx[1]*(idx==r->label);
            metrics[6]+=1-ctx[28];metrics[7]+=(1-ctx[28])*(idx==r->label);
        }
        if(!gradient)return loss;
        float d[Hidden]={},g[Hidden];
        for(int l=0;l<r->n;l++){
            float err=scores[l]/sum-(l==r->label);
            if(std::abs(err)<.000001f)continue;
            for(int j=0;j<Hidden;j++){
                float val=h[l][j];
                gradient->v[j]+=err*std::max(0.f,val);
                g[j]=val>0?err*weights.v[j]:0.f;
                d[j]+=g[j];
            }
            unpack(feats+l*Actions,Actions,v);
            for(int k=0;k<Actions;k++)if(v[k]!=0)
                for(int j=0;j<Hidden;j++)gradient->x[Common+k][j]+=g[j]*v[k];
        }
        for(int k=0;k<Common;k++)if(ctx[k]!=0)
            for(int j=0;j<Hidden;j++)gradient->x[k][j]+=d[j]*ctx[k];
        return loss;
    }
    void epoch(Dataset& d,float lr,int batch,double *metrics){
        const int n=int(d.start.size());
        if(lr>0)rng.shuffle(d.start.data(),n);
        for(int i=0;i<n;i+=batch){
            Net g={};int end=std::min(n,i+batch);
            for(int l=i;l<end;l++)step((Row*)(d.bytes.data()+d.start[l]),lr>0?&g:nullptr,metrics);
            if(lr>0)update(g,lr,end-i,.002f);
        }
    }
};
} // namespace
