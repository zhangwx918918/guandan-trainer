#pragma once
#include "interface.hpp"
namespace polaris {
// One record per observed action by the subject. No information about
// unplayed cards is read here, including those of the acting observer.
struct Clue {
    Move play,top;
    bool ally;
    int danger,remaining;
    B dropped[16];
};
struct Evidence {
    float v[Common];
    int seat,n,lv,played[16],single[16],pair[16],run[16],groups[16];
    int singleFloor,pairFloor;
    float cost[16][9][14];
    int severe,highPass,passBomb;
    void init(const Event *ev,int length,int player,int level){
        memset(this,0,sizeof(*this));
        seat=player;lv=level;n=27;
        int remain[4]={27,27,27,27};
        Clue clues[128];
        int owner=0,passes=0,active=4,cnt=0;
        singleFloor=22;pairFloor=22;
        Move top={};
        for(int j=0;j<length;j++){
            const Event& e=ev[j];
            int a=e.who;Move m=e.a;
            if(a==seat&&cnt<128){
                auto &c=clues[cnt++];
                c.play=m;c.top=top;c.ally=top.t&&((owner^a)==2);
                c.danger=28; c.remaining=remain[seat];
                for(int k=1;k<=3;k+=2)if(remain[a^k])c.danger=std::min(c.danger,remain[a^k]);
                memset(c.dropped,0,16);
                for(int k=0;k<m.n;k++){
                    int r=face(e.slots[k],lv);
                    c.dropped[r]++;played[r]++;
                    if(m.t==1)single[r]++;
                    else if(m.t==2)pair[r]++;
                    else if(m.t==30||(m.t>=5&&m.t<=7))run[r]++;
                    else groups[r]++;
                }
                if(!top.t&&m.t==1)singleFloor=std::min(singleFloor,int(m.p));
                if(!top.t&&m.t==2)pairFloor=std::min(pairFloor,int(m.p));
            }
            if(m.t){
                remain[a]-=m.n;
                if(remain[a]==0)active--;
                owner=a;top=m;passes=0;
            }else if(++passes>=active-int(remain[owner]>0)){top={};passes=0;}
        }
        n=remain[seat];int playedCount=27-n;
        v[0]=1;v[1]=n*.05f;v[2]=n<=12;v[3]=n<=7;v[4]=n<=5;v[5]=n==1;v[6]=n==2;
        v[7]=n==3;v[8]=n==4;v[9]=n==5;v[10]=n==6;
        v[11]=remain[seat^2]*.05f;v[12]=remain[seat^2]==0;v[13]=active==3;
        v[14]=std::min(remain[seat^1],remain[seat^3])*.05f;v[15]=cnt*.05f;
        int since=0;
        for(int a=0;a<cnt;a++){
            auto &c=clues[a];int t=c.play.t;bool lead=!c.top.t;
            if(!t){
                v[16]+=.1f;
                if(!c.ally){
                    v[17]+=.2f;
                    v[18]+=.2f*(c.top.t==1);v[19]+=.2f*(c.top.t==2);
                    v[20]+=.3f*c.top.bomb();v[21]+=.25f*(c.danger<=5);
                    v[22]+=.25f*(c.top.t==1&&c.top.p<14);
                    v[23]+=.25f*(c.top.t==2&&c.top.p<14);
                    if(c.top.t==1&&c.top.p<15)highPass++;
                    if(c.danger<=4)severe++;
                    if(c.top.bomb())passBomb++;
                }
                since++;continue;
            }
            since=0;
            v[24]+=.2f*lead;v[25]+=.2f*(t==1);v[26]+=.2f*(t==2);
            v[27]+=.3f*(t>=3&&t<20);v[28]+=.4f*c.play.bomb();
            v[29]+=.3f*(t==1&&c.play.p>=15);v[30]+=.33f*(t==2&&c.play.p>=14);
            v[31]+=.3f*(lead&&t==1);v[32]+=.3f*(lead&&t==2);v[33]+=.3f*c.ally;
            v[34]=lead;v[35]=t==1;v[36]=t==2;v[37]=t==3||t==4;
            v[38]=c.play.bomb();v[39]=std::min(21,int(c.play.p))*.05f;
            v[40]=c.danger<=6;v[41]=c.ally;v[42]=c.play.n*.2f;
        }
        v[43]=std::min(5,since)*.3f;
        v[44]=played[15]*.5f;v[45]=(played[13]+played[14])*.5f;
        v[46]=played[lv]*.3f;v[47]=playedCount*.05f;
        v[48]=singleFloor<=21;v[49]=pairFloor<=21;
        v[50]=cnt&&clues[cnt-1].ally;
        v[51]=cnt&&clues[cnt-1].danger<=3;
        v[52]=cnt&&clues[cnt-1].top.t==1;v[53]=cnt&&clues[cnt-1].top.t==2;
        v[54]=level==0;v[55]=cnt&&clues[cnt-1].play.t==0;
        // How often would this exact residual rank multiplicity have offered
        // another response? Add back later plays when reconstructing that turn.
        for(int r=0;r<16;r++){
            int already=0,p=power(r,lv);
            for(int a=cnt-1;a>=0;a--){
                auto& c=clues[a];
                int playedHere=c.dropped[r];
                already+=playedHere;
                bool under=c.top.t==0||c.top.p<p;
                int maxK=r>=13?2:8;
                for(int k=1;k<=maxK;k++){
                    float* d=cost[r][k];
                    int copies=k+already;
                    if(!c.play.t&&!c.ally){
                        if(under && c.top.t==1){
                            d[0]+=copies==1;
                            d[1]+=p>=15;
                            d[2]+=copies==2;
                            if(c.danger<=5)d[3]+=1;
                            if(c.remaining==1)d[4]+=1;
                        }
                        if(under&&c.top.t==2&&r!=15&&copies>=2){
                            d[5]+=copies==2;d[6]+=p>=13;
                            if(c.remaining==2)d[4]+=1;
                        }
                        if(copies>=4 && (c.top.t<bt(copies)||(c.top.t==bt(copies)&&p>c.top.p))){
                            d[7]+=.5f;if(c.danger<=4)d[8]+=1;
                        }
                    }else if(!playedHere&&under&&c.play.p>p){
                        if(c.play.t==1&&copies==1){
                            d[9]+=1;d[10]+=!c.top.t;
                        }
                        if(c.play.t==2&&copies==2&&r<15)d[11]+=1;
                    }
                    if(playedHere){
                        d[12]+=c.play.t==1&&copies==2;
                        d[13]+=c.play.t==2&&copies==3;
                    }
                }
            }
        }
    }
    // All features below are functions of a proposed hand and the same
    // public record. The true allocation is only used as a label during fitting.
    void describe(const B *cards,float* x)const{
        std::fill(x,x+Actions,0.f);
        int counts[16]={};U suits[4]={};
        for(int i=0;i<n;i++){
            int k=cards[i],r=face(k,lv);
            counts[r]++;if(r<13)suits[k&3]|=bit(r);
        }
        int wc=counts[15],jokers=counts[13]+counts[14];
        int hi=0,loP=24,distinct=0,nat2=0,nat3=0,bombs=0,sub=0,levels=0;
        U ones=0,twos=0,threes=0;
        for(int r=0;r<16;r++){
            int k=counts[r];if(!k)continue;
            int p=power(r,lv);
            hi=std::max(hi,p);loP=std::min(loP,p);distinct++;
            if(r<13){
                nat2+=k>=2;nat3+=k>=3;bombs+=k+wc>=4;
                ones|=bit(r);if(k>=2)twos|=bit(r);if(k>=3)threes|=bit(r);
            }
            x[0]+=(k==1)*.25f;x[1]+=(k==2)*.33f;x[2]+=(k==3)*.4f;
            x[3]+=(k>=4)*.5f;x[4]+=(p>=14)*k*.25f;
            x[5]+=(p>=12)*k*.2f;x[6]+=k*p*.01f;
            x[7]+=(p<=8&&k==1)*.33f;x[8]+=(p>=14&&k==1)*.5f;
            x[9]+=(p<=9&&k==2)*.33f;x[10]+=(p>=13&&k==2)*.5f;
            x[11]+=(p>=13&&k>=3)*.5f;
            x[12]+=played[r]>0?.33f:0.f;x[13]+=(played[r]+k>=4&&r<13)*.5f;
            x[14]+=(played[r]>=2&&r<13)*.5f;
            x[15]+=(single[r]>0)*.5f;x[16]+=(pair[r]>0)*.5f;
            x[17]+=(run[r]>0)*.5f;x[18]+=(groups[r]>0)*.5f;
            x[19]+=(single[r]>0&&p<14)*.5f;x[20]+=(pair[r]>0&&p<14)*.5f;
            x[21]+=(single[r]&&k==1)*.5f;x[22]+=(pair[r]&&k==1)*.5f;
            x[23]+=(played[r]&&p>=14)*.5f;
            x[24]+=(k==1&&singleFloor<=21&&p<singleFloor)*.33f;
            x[25]+=(k==2&&pairFloor<=21&&p<pairFloor)*.33f;
            x[26]+=(single[r]==1&&k==1&&p<=11)*.5f;
            x[27]+=(k>=4&&p>=12)*.5f;
            for(int j=0;j<14;j++)x[28+j]+=cost[r][k][j]*.25f;
            sub+=p<=9&&k==1;levels+=p>=15;
        }
        int straights=0,ladder=0,plates=0,sf=0;
        for(int i=0;i<10;i++){
            U z=i?31u<<(i-1):0x100f;
            straights+=pc(z&ones)+wc>=5;
            for(int k=0;k<4;k++)sf+=pc(z&suits[k])+wc>=5;
        }
        for(int i=1;i<=10;i++){
            U z=7u<<i;
            ladder+=pc(z&ones)+pc(z&twos)+wc>=6;
        }
        for(int i=1;i<=11;i++){
            U z=3u<<i;
            plates+=pc(z&ones)+pc(z&twos)+pc(z&threes)+wc>=6;
        }
        int full=(nat3&&nat2>=2)||(nat2>=2&&wc>0)||(nat3&&pc(ones)>=2&&wc>0);
        int finish=n==1||(n==2&&(pc(ones)==1||counts[13]==2||counts[14]==2))||
           (n==3&&pc(ones)==1&&nat2)||(n==4&&jokers==4)||
           (n>=4&&pc(ones)==1&&!jokers)||(n==5&&(full||straights))||(n==6&&(plates||ladder));
        x[42]=wc*.5f;x[43]=jokers*.5f;x[44]=counts[14]*.5f;x[45]=counts[13]*.5f;
        x[46]=counts[lv]*.5f;x[47]=distinct*.125f;x[48]=hi*.05f;x[49]=loP*.05f;
        x[50]=bombs*.5f;x[51]=sf*.33f;x[52]=straights*.25f;x[53]=ladder*.33f;x[54]=plates*.33f;
        x[55]=full;x[56]=finish;x[57]=bombs||sf||jokers==4;x[58]=hi>=20;x[59]=hi>=15;
        x[60]=hi>=14;x[61]=loP>=12;x[62]=levels*.33f;x[63]=sub==0;
        x[64]=wc!=0;x[65]=jokers==4;x[66]=distinct==1;x[67]=distinct==2;
        x[68]=(n-distinct)*.125f;x[69]=std::min(2.f,x[28]);x[70]=std::min(1.f,x[33]);
        x[71]=x[32]>0;x[72]=x[36]>0;x[73]=x[37]>0;x[74]=x[38]>0;x[75]=x[39]>0;
        x[76]=singleFloor<=21&&loP<singleFloor;
        x[77]=std::min(x[4],x[0]);x[78]=std::min(1.f,x[15]+x[16]);
        x[79]=std::max(0,distinct-std::min(nat3,nat2-nat3)-bombs)*.125f;
        x[80]=nat2>0;x[81]=nat3>0;x[82]=sf>0;
        x[83]=jokers&&highPass;x[84]=(bombs||sf)&&severe;
        x[85]=hi>=15&&severe;x[86]=straights>0;x[87]=finish&&hi>=14;
    }
};
} // namespace
