#include "records.hpp"
using namespace polaris;
API Dataset* dataset(int mb){
    Dataset* d=new Dataset;
    d->bytes.reserve(size_t(mb)<<20);return d;
}
API int examples(Dataset* d,const B *p,int len,int limit,int *stat){
    int n=d->load(p,len,limit);
    stat[0]=d->start.size();stat[1]=d->bytes.size()>>20;stat[2]=d->error;
    return n;
}
API Trainer* init_train(int seed,const B* w){
    Trainer* t=new Trainer;t->init(seed);
    if(w)memcpy(&t->weights,w,sizeof(Net));
    return t;
}
API int weights(Trainer* t,B* w){
    if(w)memcpy(w,&t->weights,sizeof(Net));
    return sizeof(Net);
}
API void epoch(Trainer* t,Dataset* d,float lr,int bs,double *m){
    t->epoch(*d,lr,bs,m);
}
