#pragma once
// Independent physical TET4 membership. No PETSc, mesh partition or projection.
#include <algorithm>
#include <array>
#include <cfenv>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <numeric>
#include <stdexcept>
#include <vector>

namespace ddconf_containment {
using Point=std::array<double,3>;
using Vertices=std::array<Point,4>;
constexpr std::array<double,3> tolerances={1.e-10,1.e-8,1.e-6};
inline void require(bool value,const char *text){if(!value)throw std::runtime_error(text);}
struct IntervalOverflow:std::runtime_error {IntervalOverflow():std::runtime_error("unrepresentable_interval_arithmetic"){};};
inline double down(double value){double result=std::nextafter(value,-std::numeric_limits<double>::infinity());if(!std::isfinite(result))throw IntervalOverflow();return result;}
inline double up(double value){double result=std::nextafter(value,std::numeric_limits<double>::infinity());if(!std::isfinite(result))throw IntervalOverflow();return result;}
struct Interval {double lo,hi;Interval(double x=0.):lo(x),hi(x){} Interval(double l,double h):lo(l),hi(h){};};
inline Interval add(Interval a,Interval b){return {down(a.lo+b.lo),up(a.hi+b.hi)};}
inline Interval sub(Interval a,Interval b){return {down(a.lo-b.hi),up(a.hi-b.lo)};}
inline Interval mul(Interval a,Interval b){const std::array<double,4> p={a.lo*b.lo,a.lo*b.hi,a.hi*b.lo,a.hi*b.hi};for(double x:p)if(!std::isfinite(x))throw IntervalOverflow();return {down(*std::min_element(p.begin(),p.end())),up(*std::max_element(p.begin(),p.end()))};}
inline Interval div(Interval a,Interval b){require(b.lo>0.||b.hi<0.,"interval_division_contains_zero");const std::array<double,4> p={a.lo/b.lo,a.lo/b.hi,a.hi/b.lo,a.hi/b.hi};for(double x:p)if(!std::isfinite(x))throw IntervalOverflow();return {down(*std::min_element(p.begin(),p.end())),up(*std::max_element(p.begin(),p.end()))};}

// Only exact integer addition, subtraction, shifts and multiplication are
// needed: membership tests compare signed triple products, never divide them.
// This small signed dyadic implementation has no external bigint dependency.
struct Magnitude {
  std::vector<std::uint32_t> w;
  Magnitude(std::uint64_t n=0){if(n){w.push_back((std::uint32_t)n);if(n>>32)w.push_back((std::uint32_t)(n>>32));}}
  void trim(){while(!w.empty()&&!w.back())w.pop_back();}
  bool zero()const{return w.empty();}
  static int compare(const Magnitude&a,const Magnitude&b){if(a.w.size()!=b.w.size())return a.w.size()<b.w.size()?-1:1;for(std::size_t i=a.w.size();i>0;--i)if(a.w[i-1]!=b.w[i-1])return a.w[i-1]<b.w[i-1]?-1:1;return 0;}
  Magnitude shifted(unsigned bits)const{
    if(zero())return {};
    const unsigned words=bits/32,tail=bits%32;require(words+w.size()+1<=1024,"exact_integer_bound_exceeded");Magnitude result;result.w.assign(words+w.size()+1,0);std::uint64_t carry=0;
    for(std::size_t i=0;i<w.size();++i){const std::uint64_t v=((std::uint64_t)w[i]<<tail)|carry;result.w[words+i]=(std::uint32_t)v;carry=v>>32;}result.w[words+w.size()]=(std::uint32_t)carry;result.trim();return result;
  }
  static Magnitude plus(const Magnitude&a,const Magnitude&b){Magnitude r;r.w.resize(std::max(a.w.size(),b.w.size())+1);std::uint64_t carry=0;for(std::size_t i=0;i+1<r.w.size();++i){const std::uint64_t v=carry+(i<a.w.size()?a.w[i]:0)+(i<b.w.size()?b.w[i]:0);r.w[i]=(std::uint32_t)v;carry=v>>32;}r.w.back()=(std::uint32_t)carry;r.trim();return r;}
  static Magnitude minus(const Magnitude&a,const Magnitude&b){require(compare(a,b)>=0,"negative_unsigned_subtraction");Magnitude r;r.w.resize(a.w.size());std::uint64_t borrow=0;for(std::size_t i=0;i<a.w.size();++i){const std::uint64_t av=a.w[i],bv=(i<b.w.size()?b.w[i]:0)+borrow;r.w[i]=(std::uint32_t)(av-bv);borrow=av<bv;}require(!borrow,"exact_subtraction_borrow");r.trim();return r;}
  static Magnitude times(const Magnitude&a,const Magnitude&b){if(a.zero()||b.zero())return {};require(a.w.size()+b.w.size()<=1024,"exact_integer_bound_exceeded");Magnitude r;r.w.assign(a.w.size()+b.w.size(),0);for(std::size_t i=0;i<a.w.size();++i){std::uint64_t carry=0;for(std::size_t j=0;j<b.w.size();++j){const std::uint64_t v=(std::uint64_t)a.w[i]*b.w[j]+r.w[i+j]+carry;r.w[i+j]=(std::uint32_t)v;carry=v>>32;}r.w[i+b.w.size()]=(std::uint32_t)carry;}r.trim();return r;}
};
struct Dyadic {
  Magnitude n;int exponent=0,sign=0;
  Dyadic()=default;
  explicit Dyadic(double x){require(std::isfinite(x),"nonfinite_exact_operand");std::uint64_t bits;std::memcpy(&bits,&x,8);const unsigned field=(unsigned)((bits>>52)&2047);const std::uint64_t mantissa=(bits&UINT64_C(0xfffffffffffff))|(field?UINT64_C(0x10000000000000):0);n=Magnitude(mantissa);if(!n.zero()){sign=(bits>>63)?-1:1;exponent=field?(int)field-1023-52:-1074;}}
};
inline Dyadic neg(Dyadic a){a.sign=-a.sign;return a;}
inline Dyadic add(const Dyadic&a,const Dyadic&b){if(!a.sign)return b;if(!b.sign)return a;Dyadic r;r.exponent=std::min(a.exponent,b.exponent);const Magnitude av=a.n.shifted((unsigned)(a.exponent-r.exponent)),bv=b.n.shifted((unsigned)(b.exponent-r.exponent));if(a.sign==b.sign){r.n=Magnitude::plus(av,bv);r.sign=a.sign;}else{const int c=Magnitude::compare(av,bv);if(!c)return {};r.n=c>0?Magnitude::minus(av,bv):Magnitude::minus(bv,av);r.sign=c>0?a.sign:b.sign;}return r;}
inline Dyadic sub(const Dyadic&a,const Dyadic&b){return add(a,neg(b));}
inline Dyadic mul(const Dyadic&a,const Dyadic&b){Dyadic r;r.sign=a.sign*b.sign;if(r.sign){r.n=Magnitude::times(a.n,b.n);r.exponent=a.exponent+b.exponent;}return r;}
template<class T>using Vec3=std::array<T,3>;
template<class T>inline Vec3<T> cross(const Vec3<T>&a,const Vec3<T>&b){return {sub(mul(a[1],b[2]),mul(a[2],b[1])),sub(mul(a[2],b[0]),mul(a[0],b[2])),sub(mul(a[0],b[1]),mul(a[1],b[0]))};}
template<class T>inline T dot(const Vec3<T>&a,const Vec3<T>&b){return add(add(mul(a[0],b[0]),mul(a[1],b[1])),mul(a[2],b[2]));}
template<class T>inline Vec3<T> difference(const Point&a,const Point&b){return {sub(T(a[0]),T(b[0])),sub(T(a[1]),T(b[1])),sub(T(a[2]),T(b[2]))};}
inline Dyadic determinant(const Vec3<Dyadic>&a,const Vec3<Dyadic>&b,const Vec3<Dyadic>&c){return dot(a,cross(b,c));}
inline int exact_orientation(const Vertices&v){return determinant(difference<Dyadic>(v[1],v[0]),difference<Dyadic>(v[2],v[0]),difference<Dyadic>(v[3],v[0])).sign;}
inline unsigned exact_membership(const Vertices&v,const Point&p){
  const auto a=difference<Dyadic>(v[1],v[0]),b=difference<Dyadic>(v[2],v[0]),c=difference<Dyadic>(v[3],v[0]),q=difference<Dyadic>(p,v[0]);const Dyadic D=determinant(a,b,c);require(D.sign,"degenerate_coarse_tetrahedron");std::array<Dyadic,4> n;n[1]=determinant(q,b,c);n[2]=determinant(a,q,c);n[3]=determinant(a,b,q);n[0]=sub(sub(sub(D,n[1]),n[2]),n[3]);unsigned mask=0;
  for(unsigned t=0;t<3;++t){bool inside=true;const Dyadic allowance=mul(D,Dyadic(tolerances[t]));for(const auto&numerator:n)if(add(numerator,allowance).sign*D.sign<0){inside=false;break;}if(inside)mask|=1u<<t;}return mask;
}
struct Box {
  Point lo,hi;
  bool contains(const Point&p)const{for(unsigned k=0;k<3;++k)if(p[k]<lo[k]||p[k]>hi[k])return false;return true;}
  void include(const Box&b){for(unsigned k=0;k<3;++k){lo[k]=std::min(lo[k],b.lo[k]);hi[k]=std::max(hi[k],b.hi[k]);}}
};
inline Box relaxed_box(const Vertices&v){
  Box box;for(unsigned k=0;k<3;++k){double low=v[0][k],high=v[0][k];for(const auto&p:v){require(std::isfinite(p[k]),"nonfinite_coarse_coordinate");low=std::min(low,p[k]);high=std::max(high,p[k]);}Interval below(0.),above(0.);for(const auto&p:v){below=add(below,sub(Interval(p[k]),Interval(low)));above=add(above,sub(Interval(high),Interval(p[k])));}box.lo[k]=sub(Interval(low),mul(Interval(tolerances.back()),below)).lo;box.hi[k]=add(Interval(high),mul(Interval(tolerances.back()),above)).hi;}return box;
}
struct Stats {
  std::uint64_t nodes_visited=0,leaf_cells_visited=0,bbox_pairs=0,predicate_pairs=0,interval_pairs=0,exact_pairs=0,exact_coarse_orientations=0;
};
struct Cell {
  Vertices v;Box box;std::array<Vec3<Interval>,3> inverse;bool use_exact=false;int orientation=0;
  explicit Cell(const Vertices&vertices,Stats&stats):v(vertices),box(relaxed_box(v)){
    try{
      const auto a=difference<Interval>(v[1],v[0]),b=difference<Interval>(v[2],v[0]),c=difference<Interval>(v[3],v[0]);const auto ab=cross(a,b),bc=cross(b,c),ca=cross(c,a);const Interval D=dot(a,bc);
      if(D.lo<=0.&&D.hi>=0.)use_exact=true;
      else{orientation=D.lo>0.?1:-1;const std::array<Vec3<Interval>,3> numerators={bc,ca,ab};for(unsigned row=0;row<3;++row)for(unsigned col=0;col<3;++col)inverse[row][col]=div(numerators[row][col],D);}
    }catch(const IntervalOverflow&){use_exact=true;}
    if(use_exact){++stats.exact_coarse_orientations;orientation=exact_orientation(v);require(orientation,"degenerate_coarse_tetrahedron");}
  }
  unsigned membership(const Point&p,Stats&stats)const{
    ++stats.predicate_pairs;
    for(double x:p)require(std::isfinite(x),"nonfinite_fine_coordinate");
    if(!use_exact){
      ++stats.interval_pairs;
      try{const auto q=difference<Interval>(p,v[0]);std::array<Interval,4> weight;for(unsigned i=0;i<3;++i)weight[i+1]=dot(inverse[i],q);weight[0]=sub(sub(sub(Interval(1.),weight[1]),weight[2]),weight[3]);unsigned mask=0;bool uncertain=false;
        for(unsigned t=0;t<3;++t){bool all=true,any=false;for(const auto&w:weight){all=all&&w.lo>=-tolerances[t];any=any||w.hi<-tolerances[t];}if(all)mask|=1u<<t;else if(!any)uncertain=true;}
        if(!uncertain)return mask;
      }catch(const IntervalOverflow&){}
    }
    ++stats.exact_pairs;return exact_membership(v,p);
  }
};
struct Node {Box box;std::uint32_t first,last;int left=-1,right=-1;};
class Index {
  std::vector<Node> nodes;std::vector<std::uint32_t> order;unsigned leaf;
  int build(std::uint32_t first,std::uint32_t last){
    const int id=(int)nodes.size();Node node{cells[order[first]].box,first,last};for(auto i=first+1;i<last;++i)node.box.include(cells[order[i]].box);nodes.push_back(node);if(last-first<=leaf)return id;
    unsigned axis=0;long double widest=-1.;for(unsigned k=0;k<3;++k){const long double extent=(long double)node.box.hi[k]-node.box.lo[k];if(extent>widest){axis=k;widest=extent;}}
    const auto middle=first+(last-first)/2;std::nth_element(order.begin()+first,order.begin()+middle,order.begin()+last,[&](std::uint32_t a,std::uint32_t b){const double x=.5*cells[a].box.lo[axis]+.5*cells[a].box.hi[axis],y=.5*cells[b].box.lo[axis]+.5*cells[b].box.hi[axis];return x<y||(x==y&&a<b);});
    const int left=build(first,middle),right=build(middle,last);nodes[id].left=left;nodes[id].right=right;return id;
  }
public:
  std::vector<Cell> cells;
  explicit Index(const std::vector<Vertices>&vertices,Stats&stats,unsigned leaf_size=16):leaf(leaf_size){require(!vertices.empty()&&vertices.size()<=200000,"coarse_cell_count_outside_bounded_policy");require(leaf>=1&&leaf<=128,"leaf_size_outside_policy");cells.reserve(vertices.size());for(const auto&v:vertices)cells.emplace_back(v,stats);order.resize(cells.size());std::iota(order.begin(),order.end(),0u);nodes.reserve(2*cells.size());build(0,(std::uint32_t)cells.size());}
  unsigned membership(const Point&p,Stats&stats,bool all_pairs=false)const{
    for(double x:p)require(std::isfinite(x),"nonfinite_fine_coordinate");
    unsigned mask=0;
    if(all_pairs){for(const auto&cell:cells){++stats.leaf_cells_visited;mask|=cell.membership(p,stats);if(mask==7)break;}return mask;}
    // Median splits and <=200000 cells bound the depth below 19, including
    // leaf_size=1. Avoid one heap allocation for every streamed fine vertex.
    std::array<int,64> stack;unsigned size=1;stack[0]=0;
    while(size){const Node&node=nodes[stack[--size]];++stats.nodes_visited;if(!node.box.contains(p))continue;if(node.left>=0){require(size+2<=stack.size(),"bounded_BVH_stack_exceeded");stack[size++]=node.right;stack[size++]=node.left;continue;}for(auto i=node.first;i<node.last;++i){++stats.leaf_cells_visited;const auto&cell=cells[order[i]];if(!cell.box.contains(p))continue;++stats.bbox_pairs;mask|=cell.membership(p,stats);if(mask==7)return mask;}}
    return mask;
  }
  std::size_t node_count()const{return nodes.size();}
  const Box&bounds()const{return nodes[0].box;}
};
inline void machine_contract(){static_assert(sizeof(double)==8&&std::numeric_limits<double>::is_iec559&&std::numeric_limits<double>::digits==53,"IEEE binary64 required");require(std::fegetround()==FE_TONEAREST,"round_to_nearest_required");volatile double x=std::numeric_limits<double>::min(),half=.5;const double y=x*half;require(y>0.&&y<x,"gradual_underflow_required");}
} // namespace ddconf_containment
