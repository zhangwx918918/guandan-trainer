#include "core.hpp"
using namespace polaris;
API int list_moves(int *in,int *out){
    B a[27];int n=in[0];
    if(n<1||n>27)return -1;
    for(int i=0;i<n;i++)a[i]=in[4+i];
    Hand h; h.init(a,n,in[1]); List m;
    h.gen(h.all,Move{0,B(in[2]),B(in[3]),0,0},m,true);
    for(int i=0;i<m.n;i++){out[3*i]=m.a[i].t;out[3*i+1]=m.a[i].p;out[3*i+2]=m.a[i].m;}
    return m.n;
}
