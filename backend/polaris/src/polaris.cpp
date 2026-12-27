#include "verify.cpp"
#include "search.hpp"
using namespace polaris;
API int model_size(){return sizeof(Net);}
API int decide(const int* header,const int* moves,const int* cards,const int* events,const Net* net,const float* config,float* out){
    Position x;
    x.read(header,moves,cards,events);
    return search(x,net,config,out);
}
