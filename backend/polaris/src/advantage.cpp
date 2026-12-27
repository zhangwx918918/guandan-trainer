#include "contrast.cpp"
namespace polaris {
struct Metric {
    double n,loss,weight,change,rate,net,base,heads,after;
};
inline float gain(const PairRow& p,int k,float chip){
    int mark=p.team[k],sign=mark>0?1:-1;
    int base=std::abs(mark),points=std::min(base<<p.exp[k],24);
    if(p.done)return sign*(.64f*base+.2f*std::min(8,points)+.11f*points);
    return sign*(1+chip*(.085f*(base-2)+.018f*(std::min(10,points)-2)+.003f*(points-2)));
}
inline void reward(Metric& s,const PairRow& p,float change,float w,float loss){
    s.n++;s.loss+=loss;s.weight+=w;
    if(change<=0)return;
    int a=p.team[0],b=p.team[1];
    s.change++;s.rate+=(b>0)-(a>0);s.base+=b-a;
    s.net+=(b>0?1:-1)*std::min(24,std::abs(b)<<p.exp[1])-(a>0?1:-1)*std::min(24,std::abs(a)<<p.exp[0]);
    if(p.done)s.after++;else s.heads++;
}
struct Learn:Optimizer<LearnNet,InC+InA,InH> {
    float compare(const PairRow& r,LearnNet *grad,float ratio,float reg,int style,Metric* stats){
        float ctx[InC],base[InH],v[2][InA],z[2][InH],out[2];
        unpack(r.ctx,InC,ctx);weights.begin(ctx,base);
        for(int a=0;a<2;a++){
            unpack(r.action[a],InA,v[a]);
            out[a]=weights.emit(v[a],base,z[a]);
        }
        float d=out[0]-out[1];
        float target=(gain(r,0,ratio)-gain(r,1,ratio))*.5f;
        float w=std::abs(target);
        float slope,loss;
        if(style==0){
            float s=target>=0?1.f:-1.f;
            float exp=std::exp(bound(-d*s,-50,50));
            loss=w*std::log(1.f+exp)+.5f*reg*d*d;
            slope=-w*s*exp/(1.f+exp)+reg*d;
        }else{
            float err=d-target*5.f;
            loss=err*err*.5f;
            slope=std::max(-3.f,std::min(3.f,err));
        }
        if(!grad){
            for(int i=0;i<8;i++){
                float thr=i==0?0:.0125f*(1<<(i-1));
                reward(stats[i],r,-d-thr*std::sqrt(r.gap*.25f),w,loss);
            }
            return d;
        }
        float shared[InH]={},g[InH];
        for(int a=0;a<2;a++){
            float err=a?-slope:slope;
            for(int j=0;j<InH;j++){
                grad->v[j]+=err*std::max(0.f,z[a][j]);
                g[j]=z[a][j]>0?err*weights.v[j]:0.f;
                shared[j]+=g[j];
            }
            for(int k=0;k<InA;k++)if(v[a][k]!=0)
                for(int j=0;j<InH;j++)grad->x[InC+k][j]+=v[a][k]*g[j];
        }
        for(int k=0;k<InC;k++)if(ctx[k]!=0)
            for(int j=0;j<InH;j++)grad->x[k][j]+=ctx[k]*shared[j];
        return d;
    }
};
} // namespace
API int output_size(){return sizeof(LearnNet);}
API Learn* create_model(int seed,const B *w){
    Learn* d=new Learn;d->init(seed);
    if(w)memcpy(&d->weights,w,sizeof(LearnNet));
    return d;
}
API void get_model(const Learn* l,B *dst){memcpy(dst,&l->weights,sizeof(LearnNet));}
API void pair_epoch(Learn* l,const PairRow* r,int count,int batch,float lr,float ratio,float penalty,int style,Metric* s){
    if(lr<=0){
        for(int j=0;j<count;j++)l->compare(r[j],nullptr,ratio,penalty,style,s);
        return;
    }
    // Block shuffle keeps the training set on disk when necessary.
    std::vector<int> blocks;
    for(int i=0;i<count;i+=16384)blocks.push_back(i);
    l->rng.shuffle(blocks.data(),int(blocks.size()));
    int idx[16384];
    for(int i:blocks){
        int n=std::min(count-i,16384);
        for(int j=0;j<n;j++)idx[j]=j;
        l->rng.shuffle(idx,n);
        for(int j=0;j<n;j+=batch){
            LearnNet g={};
            int end=std::min(n,j+batch);
            for(int k=j;k<end;k++)l->compare(r[i+idx[k]],&g,ratio,penalty,style,s);
            if(end-j>=64)l->update(g,lr,end-j,.0007f);
        }
    }
}
