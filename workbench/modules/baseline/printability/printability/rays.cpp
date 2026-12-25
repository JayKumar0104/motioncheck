// Double-precision median-split BVH. Input triangles stay in the caller's order.
#include <vector>
#include <numeric>
#include <algorithm>
#include <cmath>
struct V {
    double x,y,z;
    double operator[](int i)const{return i==0?x:(i==1?y:z);}
    V operator-(V b)const{return {x-b.x,y-b.y,z-b.z};}
    double dot(V b)const{return x*b.x+y*b.y+z*b.z;}
    V cross(V b)const{return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
};
struct Tri { V a,b,c; };
struct Node {
    double lo[3],hi[3];
    int left=-1,right=-1,begin,end,axis=0;
    bool touches(V o,V d,double t)const{
        double t0=0;
        for(int j=0;j<3;j++){
            if(std::abs(d[j])<1.e-15){
                if(o[j]<lo[j]-1.e-9||o[j]>hi[j]+1.e-9)return false;
            }else{
                double s=(lo[j]-o[j])/d[j],e=(hi[j]-o[j])/d[j];
                if(e<s)std::swap(s,e);
                t0=std::max(t0,s);t=std::min(t,e);
                if(t0>t+1.e-9)return false;
            }
        }
        return true;
    }
};
struct Tree {
    std::vector<int> ids;
    std::vector<Node> nodes;
    const Tri* tris;
    Tree(const Tri* t,int n):ids(n),tris(t){
        std::iota(ids.begin(),ids.end(),0);
        build(0,n);
    }
    int build(int a,int b){
        int k=nodes.size();
        nodes.emplace_back();
        Node u;u.begin=a;u.end=b;
        double span=-1;
        for(int j=0;j<3;j++){
            double l=1.e30,h=-l;
            for(int i=a;i<b;i++){
                auto &t=tris[ids[i]];
                l=std::min({l,t.a[j],t.b[j],t.c[j]});
                h=std::max({h,t.a[j],t.b[j],t.c[j]});
            }
            u.lo[j]=l;u.hi[j]=h;
            if(h-l>span){u.axis=j;span=h-l;}
        }
        if(b-a>6){
            int m=(a+b)/2,j=u.axis;
            auto key=[&](int i){auto &t=tris[i];return t.a[j]+t.b[j]+t.c[j];};
            std::nth_element(ids.begin()+a,ids.begin()+m,ids.begin()+b,
                [&](int i,int l){return key(i)<key(l);});
            u.left=build(a,m);u.right=build(m,b);
        }
        nodes[k]=u;return k;
    }
    void trace(int k,V o,V d,double &near,int& hit)const{
        auto &u=nodes[k];
        if(!u.touches(o,d,near))return;
        if(u.left>=0){
            bool rev=d[u.axis]<0;
            trace(rev?u.right:u.left,o,d,near,hit);
            trace(rev?u.left:u.right,o,d,near,hit);
            return;
        }
        for(int i=u.begin;i<u.end;i++){
            auto &t=tris[ids[i]];
            V e=t.b-t.a,f=t.c-t.a,p=d.cross(f),s=o-t.a;
            double det=e.dot(p);
            if(std::abs(det)<1e-16)continue;
            double x=s.dot(p)/det;
            if(x< -1e-9||x>1+1e-9)continue;
            V q=s.cross(e);
            double y=d.dot(q)/det;
            if(y< -1e-9||x+y>1+1e-9)continue;
            double dist=f.dot(q)/det;
            if(dist>1.e-6 && dist<near){near=dist;hit=ids[i];}
        }
    }
};
extern "C" {
    Tree* make(const Tri* t,int n){return new Tree(t,n);}
    void release(Tree* t){delete t;}
    void cast(Tree *t,const V* origins,const V* dirs,int n,double* ds,int* hits){
        for(int i=0;i<n;i++){
            ds[i]=1e30;hits[i]=-1;
            t->trace(0,origins[i],dirs[i],ds[i],hits[i]);
        }
    }
}
