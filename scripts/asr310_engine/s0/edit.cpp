// Identical tie order to scripts.ko_caption_score.edit_path: diagonal, deletion, insertion.
#include <algorithm>
#include <iostream>
#include <string>
#include <vector>
#include <cstdint>
#include <numeric>
int main(){
    uint32_t n=0,m=0;
    std::cin.read((char*)&n,4).read((char*)&m,4);
    if (!std::cin||n>100000||m>100000||uint64_t(n)*m>600000000) return 2;
    std::vector<uint32_t> ref(n),hyp(m),a(m+1),b(m+1);
    std::cin.read((char*)ref.data(),4*n).read((char*)hyp.data(),4*m);
    if(!std::cin)return 1;
    std::iota(a.begin(),a.end(),0);
    std::vector<uint8_t> dirs(size_t(n)*m);
    for (unsigned i=0;i<n;++i) {
        b[0]=i+1;
        for (unsigned j=0;j<m;++j){
            auto x=a[j]+(ref[i]!=hyp[j]), y=a[j+1]+1, z=b[j]+1;
            b[j+1]=std::min({x,y,z});
            dirs[size_t(i)*m+j]=x==b[j+1]?0:y==b[j+1]?1:2;
        }
        a.swap(b);
    }
    std::string path;
    auto j=m;
    while(n||j){
        auto d=!n?2:!j?1:dirs[size_t(n-1)*m+j-1];
        if(!d)path+=ref[--n]==hyp[--j]?'=':'S';
        else if(d==1){path+='D';--n;}
        else{path+='I';--j;}
    }
    std::reverse(path.begin(),path.end());
    std::cout<<path;
}
