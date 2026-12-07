// Memory-only differential gate. Headers and exact Validate templates are
// extracted from pinned Git objects by check-fast-validator-differential.py.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <limits>
#include <random>
#include <sstream>
#include <string>
#include <vector>

#define ddconf_stream frozen_old_format
#include "old_format.hxx"
#undef ddconf_stream
#undef DDCONF_MESH_STREAM_FORMAT_HXX
#define ddconf_stream checked_new_format
#include "new_format.hxx"
#undef ddconf_stream
#include "old_validate.hxx"
#include "new_validate.hxx"

namespace old = frozen_old_format;
namespace fast = checked_new_format;
using Point = old::Point;
using Key = old::Key;
using Incidence = old::Incidence;
using Label = old::Label;
using U = std::uint64_t;

struct Stats { U records=0,accepted=0,rejected=0,mismatches=0,writer_cases=0,unaligned_cases=0; } stats;
std::vector<std::string> failures;

U Bits(double value) { U bits;std::memcpy(&bits,&value,8);return bits; }
double Real(U bits) { double value;std::memcpy(&value,&bits,8);return value; }
template<class F> bool Accept(F f) { try {f();return true;}catch(const std::exception&){return false;} }
void Fail(const std::string &message) { ++stats.mismatches;if(failures.size()<8)failures.push_back(message); }
bool SamePoint(const Point&a,const Point&b) { for(unsigned d=0;d<3;++d)if(Bits(a[d])!=Bits(b[d]))return false;return true; }

template<std::size_t N> void Check(const std::array<unsigned char,N> &record,const std::string &category,unsigned labels=5) {
  const bool a=Accept([&]{old_validation::Registry registry;registry.names.resize(labels);old_validation::Validate(record,registry);});
  const bool b=Accept([&]{new_validation::Registry registry;registry.names.resize(labels);new_validation::Validate(record,registry);});
  ++stats.records;if(a)++stats.accepted;else ++stats.rejected;
  if(a!=b){Fail(category+": acceptance differs old="+std::to_string(a)+" new="+std::to_string(b));return;}
  if(!a)return;
  const auto old_vertices=old::ReadKey(old::RecordKey(record));
  const auto decoded=fast::DecodeKeyFixed(fast::RecordKey(record));
  const auto compatible=fast::ReadKey(fast::RecordKey(record));
  if(decoded.depth+1!=old_vertices.size()||compatible.size()!=old_vertices.size()) {Fail(category+": vertex count differs");return;}
  for(unsigned i=0;i<old_vertices.size();++i)
    if(!SamePoint(old_vertices[i],decoded.vertices[i])||!SamePoint(old_vertices[i],compatible[i]))Fail(category+": decoded vertex bits differ");
  for(unsigned i=decoded.depth+1;i<4;++i)for(double value:decoded.vertices[i])if(Bits(value)!=0)Fail(category+": stack unused fields not zero");
  if constexpr(N==128)if(!SamePoint(old::ReadOpposite(record),fast::ReadOpposite(record)))Fail(category+": opposite differs");
  if constexpr(N==120)if(old::ReadLabelIndex(record)!=fast::ReadLabelIndex(record)||old::ReadLabelValue(record)!=fast::ReadLabelValue(record))Fail(category+": label fields differ");
}

Key FastInitializer(unsigned depth,const std::vector<Point>&p) {
  switch(depth){case 0:return fast::PackKey(0,{p[0]});case 1:return fast::PackKey(1,{p[0],p[1]});case 2:return fast::PackKey(2,{p[0],p[1],p[2]});default:return fast::PackKey(3,{p[0],p[1],p[2],p[3]});}
}
void Writer(unsigned depth,const std::vector<Point>&points,const std::string &category) {
  Key a{},b{},c{};
  const bool ok_old=Accept([&]{a=old::PackKey(depth,points);});
  const bool ok_vector=Accept([&]{b=fast::PackKey(depth,points);});
  const bool ok_list=Accept([&]{c=FastInitializer(depth,points);});
  ++stats.writer_cases;
  if(ok_old!=ok_vector||ok_old!=ok_list||(ok_old&&(a!=b||a!=c)))Fail(category+": vector/initializer writer differs");
  if(ok_old)Check(a,category+"-written-key");
}

Point RandomPoint(std::mt19937_64 &rng) {
  Point p{};
  for(double &value:p){U bits;do{bits=rng();}while(((bits>>52)&2047)==2047);value=Real(bits);if(value==0)value=0.;}
  return p;
}
Key RandomKey(std::mt19937_64 &rng,unsigned depth) {
  std::vector<Point> points;
  while(points.size()<depth+1){auto p=RandomPoint(rng);if(std::find(points.begin(),points.end(),p)==points.end())points.push_back(p);}
  return old::PackKey(depth,points);
}
template<std::size_t N> void Unaligned(const std::array<unsigned char,N> &record,const std::string &tag) {
  // The input can be at any byte offset. Copy into a real record object;
  // never reinterpret byte storage as double/Point/record object references.
  std::vector<unsigned char> raw(N+8);
  for(unsigned offset=0;offset<8;++offset){
    std::copy(record.begin(),record.end(),raw.begin()+offset);
    std::array<unsigned char,N> copied{};std::copy_n(raw.data()+offset,N,copied.begin());
    Check(copied,tag+"-offset-"+std::to_string(offset));
    for(unsigned d=0;d<3;++d){
      const auto *address=raw.data()+offset+8+8*d;
      double a=0,b=0;const bool oa=Accept([&]{a=old::GetDouble(address);}),ob=Accept([&]{b=fast::GetDouble(address);});
      if(oa!=ob||(oa&&Bits(a)!=Bits(b)))Fail(tag+": unaligned byte decoder differs");
    }
    ++stats.unaligned_cases;
  }
}

int main(int argc,char **argv) {
  const unsigned count=argc>1?static_cast<unsigned>(std::stoul(argv[1])):24000;
  if(count>100000){std::cerr<<"bounded fixture: count<=100000\n";return 2;}
  std::mt19937_64 rng(0x48c29b7a321ULL);
  const std::array<U,18> scalars{0,0x8000000000000000ULL,1,0x8000000000000001ULL,0x000fffffffffffffULL,0x800fffffffffffffULL,
    0x0010000000000000ULL,0x8010000000000000ULL,0x7fefffffffffffffULL,0xffefffffffffffffULL,
    0x3ff0000000000000ULL,0xbff0000000000000ULL,0x7ff0000000000000ULL,0xfff0000000000000ULL,
    0x7ff8000000000000ULL,0x7ff0000000000001ULL,0xfff8000000000000ULL,0xfff0000000000001ULL};
  // Explicit finite/subnormal/extreme and malformed coordinate bytes at every
  // used coordinate slot, with ordinary canonical base keys of all dimensions.
  for(unsigned depth=0;depth<4;++depth){
    std::vector<Point> points{{-2,0,0},{-1,1,0},{1,0,1},{2,2,2}};points.resize(depth+1);
    const auto key=old::PackKey(depth,points);Check(key,"base-depth-"+std::to_string(depth));Unaligned(key,"key");
    for(unsigned slot=0;slot<3*(depth+1);++slot)for(U bits:scalars){auto x=key;old::PutU64(x.data()+8+8*slot,bits);Check(x,"coordinate-bits");}
    for(unsigned pad=1;pad<8;++pad){auto x=key;x[pad]=1;Check(x,"reserved-key");}
    for(unsigned pad=8+24*(depth+1);pad<104;++pad){auto x=key;x[pad]=0x80;Check(x,"unused-key-slot");}
    for(unsigned invalid:{4U,127U,255U}){auto x=key;x[0]=static_cast<unsigned char>(invalid);Check(x,"invalid-depth");}
    if(depth){auto duplicate=key;std::copy_n(duplicate.data()+8,24,duplicate.data()+32);Check(duplicate,"duplicate-vertex");auto reversed=key;for(unsigned d=0;d<24;++d)std::swap(reversed[8+d],reversed[32+d]);Check(reversed,"reversed-numeric-order");}
    std::reverse(points.begin(),points.end());Writer(depth,points,"unsorted-input-writer");
    auto negative_zero=points;negative_zero[0][1]=-0.;Writer(depth,negative_zero,"writer-zero-normalization");
  }
  const auto face=old::PackKey(2,{{0,0,0},{0,1,0},{1,0,0}});
  Writer(1,{{0,0,0},{-0.,0,0}},"writer-duplicate-after-zero-normalization");
  Writer(2,{{0,0,0},{1,0,0},{1,0,0}},"writer-duplicate-coordinate");
  for(U bits:scalars)Writer(0,{{Real(bits),0,0}},"writer-scalar-boundaries");
  if(Accept([&]{old::PackKey(4,{{0,0,0},{1,0,0},{0,1,0},{0,0,1}});})||
     Accept([&]{fast::PackKey(4,{{0,0,0},{1,0,0},{0,1,0},{0,0,1}});})||
     Accept([&]{old::PackKey(3,{{0,0,0}});})||Accept([&]{fast::PackKey(3,{{0,0,0}});}))Fail("invalid writer dimensions/counts accepted");
  const auto incidence=old::PackIncidence(face,{0,0,1});Check(incidence,"incidence-valid");Unaligned(incidence,"incidence");
  for(U bits:scalars){Incidence a{},b{};Point p{Real(bits),.25,1};const bool oa=Accept([&]{a=old::PackIncidence(face,p);}),ob=Accept([&]{b=fast::PackIncidence(face,p);});++stats.writer_cases;if(oa!=ob||(oa&&a!=b))Fail("incidence writer differs");if(oa)Check(a,"incidence-writer");}
  for(unsigned d=0;d<3;++d)for(U bits:scalars){auto x=incidence;old::PutU64(x.data()+104+8*d,bits);Check(x,"opposite-bits");}
  for(const auto &p:old::ReadKey(face)){auto x=incidence;for(unsigned d=0;d<3;++d)old::PutDouble(x.data()+104+8*d,p[d]);Check(x,"opposite-equals-face-vertex");}
  const auto coplanar=old::PackIncidence(face,{.25,.25,0});
  Check(coplanar,"coplanar-nonvertex-format-only");
  if(!Accept([&]{old::ReadOpposite(coplanar);})||!Accept([&]{fast::ReadOpposite(coplanar);}))Fail("format must not silently tighten coplanar geometry policy");
  for(unsigned depth:{0U,1U,3U}){auto x=incidence;const auto k=RandomKey(rng,depth);std::copy(k.begin(),k.end(),x.begin());Check(x,"incidence-wrong-depth");}
  const std::array<std::int64_t,5> values{std::numeric_limits<std::int64_t>::min(),-1,0,1,std::numeric_limits<std::int64_t>::max()};
  {auto malformed=face;malformed[1]=1;if(Accept([&]{old::PackLabel(malformed,0,1);})||Accept([&]{fast::PackLabel(malformed,0,1);}))Fail("label writer accepted a noncanonical key");}
  for(auto value:values)for(std::uint32_t index:{0U,4U,5U,0xffffffffU}){
    auto label=old::PackLabel(face,index,value);++stats.writer_cases;if(label!=fast::PackLabel(face,index,value))Fail("label writer differs");Check(label,"label-value-index");
    for(unsigned i=108;i<112;++i){auto bad=label;bad[i]=1;Check(bad,"label-reserved");}
    if(index<5)Unaligned(label,"label");
  }
  for(unsigned i=0;i<count;++i){
    const unsigned kind=i%3;const auto key=RandomKey(rng,kind==1?2:i%4);
    if(kind==0){auto x=key;if(i&1){const auto position=rng()%x.size();x[position]^=static_cast<unsigned char>(1U<<(rng()%8));}Check(x,"random-E");}
    else if(kind==1){auto opposite=RandomPoint(rng);auto x=old::PackIncidence(key,opposite);if(i&1)x[rng()%x.size()]^=static_cast<unsigned char>(1U<<(rng()%8));Check(x,"random-I");}
    else{const U raw=rng();std::int64_t value;std::memcpy(&value,&raw,8);auto x=old::PackLabel(key,rng()%5,value);if(i&1)x[rng()%x.size()]^=static_cast<unsigned char>(1U<<(rng()%8));Check(x,"random-L");}
    if(i%24==0){auto points=old::ReadKey(key);std::reverse(points.begin(),points.end());Writer(key[0],points,"random-writer");}
  }
  // External ordering is byte ordering of complete unsigned-char records.
  // It must differ from the numeric order of vertices *inside* a canonical key.
  const auto negative=old::PackKey(0,{{-1,0,0}}),positive=old::PackKey(0,{{1,0,0}});
  const bool numeric_order=old::ReadKey(negative)[0]<old::ReadKey(positive)[0];
  const bool byte_order=negative<positive;
  if(!numeric_order||byte_order||((std::memcmp(negative.data(),positive.data(),104)<0)!=byte_order))Fail("numeric vertex order confused with complete-record byte order");
  for(unsigned i=0;i<1000;++i){const auto a=RandomKey(rng,i%4),b=RandomKey(rng,(i+1)%4);if((a<b)!=(std::memcmp(a.data(),b.data(),104)<0))Fail("external record comparator differs from byte comparison");}
  std::cout<<"{\"schema_version\":1,\"kind\":\"ns_exo_fast_validator_differential\",\"passed\":"<<(stats.mismatches?"false":"true")
    <<",\"records\":"<<stats.records<<",\"accepted\":"<<stats.accepted<<",\"rejected\":"<<stats.rejected<<",\"writer_cases\":"<<stats.writer_cases
    <<",\"unaligned_cases\":"<<stats.unaligned_cases<<",\"mismatches\":"<<stats.mismatches<<",\"numeric_vs_byte_order_verified\":true,\"coplanar_nonvertex_format_accepts_both\":true,\"failure_examples\":[";
  for(std::size_t i=0;i<failures.size();++i){if(i)std::cout<<',';std::cout<<'\"'<<failures[i]<<'\"';}
  std::cout<<"]}\n";return stats.mismatches?1:0;
}
