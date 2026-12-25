#include <vector>
#include <cmath>
#include <algorithm>
struct V{float x,y,z;};
static float dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
// Each pixel center is a parallel ray. Only test rays in a triangle's projected bounds.
extern "C" __declspec(dllexport) void cast(int nv,V* points,int nf,int* idx,V* axes,int w,float scale,float* depth,int* face,float* bary){
 std::vector<V> v(nv);
 for(int i=0;i<nv;i++){
   V p=points[i];
   v[i]={dot(p,axes[0])*scale+(w-1)*.5f,dot(p,axes[1])*scale+(w-1)*.5f,dot(p,axes[2])};
 }
 for(int f=0;f<nf;f++){
  V a=v[idx[f*3]],b=v[idx[f*3+1]],c=v[idx[f*3+2]];
  int x0=std::max(0,(int)ceilf(std::min({a.x,b.x,c.x}))),x1=std::min(w-1,(int)floorf(std::max({a.x,b.x,c.x})));
  if(x1<x0)continue;
  int y0=std::max(0,(int)ceilf(std::min({a.y,b.y,c.y}))),y1=std::min(w-1,(int)floorf(std::max({a.y,b.y,c.y})));
  if(y1<y0)continue;
  float u=b.x-a.x,r=b.y-a.y,t=c.x-a.x,s=c.y-a.y,d=u*s-r*t;
  if(fabsf(d)<1e-13f)continue;
  for(int y=y0;y<=y1;y++)for(int x=x0;x<=x1;x++){
    float l=((x-a.x)*s-(y-a.y)*t)/d,m=((y-a.y)*u-(x-a.x)*r)/d;
    if(l<0||m<0||l+m>1)continue;
    int k=y*w+x;float z=a.z+l*(b.z-a.z)+m*(c.z-a.z);
    if(z>depth[k]){depth[k]=z;face[k]=f;bary[k*2]=l;bary[k*2+1]=m;}
  }
 }
}
