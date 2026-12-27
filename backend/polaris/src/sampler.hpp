#pragma once
#include "evidence.hpp"
#include "deduction.hpp"
namespace polaris {
// Metropolis exchanges keep every public count and individual card intact.
// Each chain starts with a fresh permutation. No game ID or deal seed enters.
struct Sampler {
    struct Chain { B pool[82]; float scores[4];int age; };
    Chain samples[4];
    RNG rng;
    Evidence seat[4];
    int off[4],size[4],active[3],count,used,n,chains,burn,thin,level;
    bool fixed;
    float weight,vec[4][Hidden];
    const Net *model;
    Capacity capacity;
    bool restrict;
    float score(const B* cards,int i)const{
        float a[Actions],h[Hidden];
        seat[i].describe(cards+off[i],a);
        for(int j=0;j<Actions;j++)a[j]=std::min(5.291667f,a[j]);
        return model->emit(a,vec[i],h);
    }
    void init(const Position& x,const Net* net,float beta,int groups,int warming,int interval,bool useClues=false){
        rng.s=x.seed;model=net;n=x.count;level=x.level;fixed=false;
        used=count=0;weight=beta;burn=warming;thin=interval;chains=clip(groups,1,4);
        int offset=0;
        for(int j=1;j<4;j++){
            off[j]=offset;size[j]=x.board.count(j);offset+=size[j];
            if(!size[j])continue;
            active[count++]=j;
            if(model&&weight>0){
                seat[j].init(x.seq,x.hist,j,level);
                if(seat[j].n!=size[j]){weight=0;continue;}
                model->begin(seat[j].v,vec[j]);
            }
        }
        if(count<2||x.hist<6||!model)weight=0;
        restrict=useClues&&capacity.init(x);
        if(x.full_open){
            fixed=true;weight=0;restrict=false;chains=1;
            for(int k=0;k<chains;k++){
                memcpy(samples[k].pool,x.hidden,n);
                samples[k].age=0;
            }
            return;
        }
        for(int k=0;k<chains;k++){
            auto& s=samples[k];
            if(restrict)capacity.draw(s.pool,rng);
            else {memcpy(s.pool,x.hidden,n);rng.shuffle(s.pool,n);}
            s.age=0;
            if(weight>0)for(int i=0;i<count;i++)s.scores[active[i]]=score(s.pool,active[i]);
        }
    }
    void step(Chain& s,float beta){
        int a=rng.pick(count),b=(a+1+rng.pick(count-1))%count;
        int i=active[a],j=active[b];
        int l=off[i]+rng.pick(size[i]),r=off[j]+rng.pick(size[j]);
        if(s.pool[l]==s.pool[r])return;
        if(restrict&&(!capacity.legal.ok(i,s.pool[r])||!capacity.legal.ok(j,s.pool[l])))return;
        std::swap(s.pool[l],s.pool[r]);
        int l2=l,r2=r;bool two=false;
        if((rng.get()&7)==0&&size[i]>1&&size[j]>1){
            l2=off[i]+rng.pick(size[i]);r2=off[j]+rng.pick(size[j]);
            two=l2!=l&&r2!=r;
            if(two&&restrict)two=capacity.legal.ok(i,s.pool[r2])&&capacity.legal.ok(j,s.pool[l2]);
            if(two)std::swap(s.pool[l2],s.pool[r2]);
        }
        float x=score(s.pool,i),y=score(s.pool,j);
        float delta=(x+y-s.scores[i]-s.scores[j])*beta;
        if(delta>=0||rng.unit()<std::exp(std::max(-32.f,delta))){
            s.scores[i]=x;s.scores[j]=y;
        }else{
            if(two)std::swap(s.pool[l2],s.pool[r2]);
            std::swap(s.pool[l],s.pool[r]);
        }
    }
    const B* draw(){
        if(fixed)return samples[0].pool;
        Chain& s=samples[used++%chains];
        if(weight==0){
            if(restrict)capacity.draw(s.pool,rng);else rng.shuffle(s.pool,n);
            return s.pool;
        }
        if(s.age++==0)
            for(int k=0;k<burn;k++)step(s,k<burn/3?.59f*weight:weight);
        for(int k=0;k<thin;k++)step(s,weight);
        return s.pool;
    }
};
} // namespace
