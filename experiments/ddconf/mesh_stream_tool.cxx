// Independent netCDF oracle and bounded external sorting. No PETSc is linked.
#include "mesh_stream_format.hxx"
#include "mesh_stream_sha256.hxx"
#ifndef DDCONF_NO_NETCDF
#include <netcdf.h>
#endif
#include <cerrno>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <map>
#include <memory>
#include <queue>
#include <set>
#include <sstream>
#include <sys/resource.h>
#include <fcntl.h>
#include <unistd.h>

namespace fs = std::filesystem;
using namespace ddconf_stream;
using U = std::uint64_t;
namespace {
struct ProgressState {
  std::string stage;U records=0;double interval=30;
  std::chrono::steady_clock::time_point last=std::chrono::steady_clock::now();
} progress;
void EmitProgress(){
  struct rusage u{};getrusage(RUSAGE_SELF,&u);
  std::cout<<"MESH_STREAM_PROGRESS {\"stage\":\""<<progress.stage<<"\",\"records\":"<<progress.records
    <<",\"maxrss_native_KiB\":"<<u.ru_maxrss<<",\"user_seconds\":"<<u.ru_utime.tv_sec+u.ru_utime.tv_usec/1e6
    <<",\"system_seconds\":"<<u.ru_stime.tv_sec+u.ru_stime.tv_usec/1e6<<"}"<<std::endl;
  progress.last=std::chrono::steady_clock::now();
}
void Stage(const std::string &name){progress.stage=name;progress.records=0;EmitProgress();}
void Tick(U n){progress.records+=n;if(std::chrono::duration<double>(std::chrono::steady_clock::now()-progress.last).count()>=progress.interval)EmitProgress();}
std::string Quote(const std::string &s) {
  std::ostringstream o; o << '"';
  for (unsigned char c : s) {
    if (c == '"' || c == '\\') o << '\\' << c;
    else if (c < 32) o << "\\u" << std::hex << std::setw(4) << std::setfill('0') << unsigned(c) << std::dec;
    else o << c;
  }
  return o.str() + '"';
}
std::string CryptoFields(){
  return "\"sha256_backend\":"+Quote(Sha256BackendName())+",\"sha256_provider_version\":"+Quote(Sha256ProviderVersion())+
         ",\"actual_libcrypto\":"+Sha256RuntimeIdentityJson();
}
std::string ErrorCode(const std::string &message){
  const std::vector<std::pair<std::string,std::string>>codes={
    {"Duplicate physically coincident owned entity","duplicate_owned_entity"},
    {"Duplicate owned label or incidence record","duplicate_owned_record"},
    {"Input SHA256 mismatch","input_hash_mismatch"},
    {"Input byte count mismatch","input_size_mismatch"},
    {"Face Sets do not cover","boundary_coverage"},
    {"Entity lacks complete depth/celltype","missing_builtin_label"},
    {"Label points to an absent entity","label_entity_mismatch"},
    {"Incidence points to an absent face","incidence_entity_mismatch"},
    {"opposite vertex belongs to the face","bad_incidence"},
    {"Face incidence is outside","nonmanifold_incidence"},
    {"Two tetrahedra lie on the same face side","nonmanifold_geometry"},
    {"Explicit disk quota exceeded","disk_quota"},
    {"Raw original tetrahedron determinant","nonpositive_raw_cell"},
    {"Noncanonical","noncanonical_record"},
    {"Nonfinite","nonfinite_coordinate"},
    {"Degenerate","degenerate_geometry"},
  };
  for(const auto &item:codes)if(message.find(item.first)!=std::string::npos)return item.second;
  return "validation_or_runtime_error";
}
U Add(U a, U b) { Require(a <= UINT64_MAX-b, "Byte/count overflow"); return a+b; }
U Mul(U a, U b) { Require(!b || a <= UINT64_MAX/b, "Byte/count overflow"); return a*b; }
void Fresh(const fs::path &p) {
  int fd = open(p.c_str(), O_WRONLY|O_CREAT|O_EXCL, 0600);
  Require(fd >= 0, "Output exists or cannot be created: " + p.string());
  Require(close(fd) == 0, "Cannot close reserved output");
}
void Text(const fs::path &p, const std::string &text) {
  Fresh(p); std::ofstream f(p); f << text << '\n'; f.close(); Require(bool(f), "Metadata write failed");
}
struct Budget {
  U live = 0, peak = 0, limit; fs::path root;
  std::vector<std::pair<fs::path,std::string>> cleanup;
  Budget(U n, fs::path p) : limit(n), root(std::move(p)) { Require(n >= 1048576, "Disk budget must include at least a 1MiB diagnostic reserve"); }
  void Grow(U n) {
    Require(Add(live,n) <= limit-1048576, "Explicit disk quota exceeded; partial evidence retained");
    live += n; peak = std::max(peak, live);
  }
  void Remove(const fs::path &p) {
    auto canonical = fs::weakly_canonical(p), base = fs::weakly_canonical(root);
    auto rel = canonical.lexically_relative(base);
    Require(!rel.empty() && *rel.begin() != ".." && fs::is_regular_file(p), "Refuse removal outside owned scratch");
    U n = fs::file_size(p); Require(fs::remove(p), "Scratch removal failed"); Require(live>=n, "Disk accounting underflow"); live-=n;
  }
  void Queue(const fs::path&p,const std::string&descriptor){cleanup.emplace_back(p,descriptor);}
  void Cleanup(){
    Require(fs::is_regular_file(root/"driver-result.json"),"Canonical validation receipt must exist before cleanup");
    std::string plan="{\"schema_version\":1,\"canonical_validation_passed\":true,\"policy\":\"private successful sort scratch only; canonical streams retained\",\"files\":[";
    for(std::size_t i=0;i<cleanup.size();++i){if(i)plan+=',';plan+=cleanup[i].second;}plan+="]}";
    Require(plan.size()<800000,"Cleanup manifest exceeds diagnostic reserve; no cleanup performed");Text(root/"cleanup-plan.json",plan);
    Fresh(root/"cleanup-applied.jsonl");std::ofstream log(root/"cleanup-applied.jsonl");
    for(const auto&item:cleanup){Remove(item.first);log<<"{\"removed\":"<<Quote(fs::absolute(item.first).string())<<"}\n";log.flush();Require(bool(log),"Cleanup journal failed");}
    log.close();Text(root/"cleanup-complete.json","{\"passed\":true,\"removed_files\":"+std::to_string(cleanup.size())+"}");
  }
};
struct BinaryWriter {
  // Partitioning keeps up to 3*64 output streams open. Bound each stream's
  // requested buffer instead of relying on implementation-default small writes.
  // This storage must precede file: its lifetime must include file's destructor.
  // Record validation, per-record SHA/counting, disk charging and checked close
  // stay unchanged. This is not a measured throughput claim.
  static constexpr std::size_t write_buffer_bytes = 64 * 1024;
  fs::path path; std::array<char,write_buffer_bytes> write_buffer{};
  std::ofstream file; Sha256 sha; Budget &budget; U bytes=0, records=0;
  BinaryWriter(fs::path p, Budget &b) : path(std::move(p)), budget(b) {
    Fresh(path);
    file.rdbuf()->pubsetbuf(write_buffer.data(),write_buffer.size());
    file.open(path, std::ios::binary); Require(bool(file), "Cannot open output");
  }
  void Write(const unsigned char *p, std::size_t n) {
    budget.Grow(n); file.write(reinterpret_cast<const char*>(p), n); Require(bool(file), "Binary output write failed");
    sha.Update(p,n); bytes+=n; ++records;
  }
  template<std::size_t N> void Write(const std::array<unsigned char,N> &r) { Write(r.data(),N); }
  void Close() { file.close(); Require(bool(file), "Binary output flush/close failed"); }
  std::string Descriptor(unsigned width) const {
    return "{\"path\":"+Quote(fs::absolute(path).string())+",\"record_bytes\":"+std::to_string(width)+",\"bytes\":"+std::to_string(bytes)+",\"records\":"+std::to_string(records)+",\"sha256\":"+Quote(sha.HexDigest())+"}";
  }
};
struct Options {
  std::string mode, input, plan, registry, output, sha_backend="portable";
  U buffer_mib=128, disk=0, chunk=65536; unsigned bits=6;
  bool oracle=false; unsigned depth_index=0, celltype_index=0;double progress_seconds=30;
};
Options Parse(int argc, char **argv) {
  Options o;
  for(int i=1;i<argc;++i) {
    std::string k=argv[i]; Require(i+1<argc,"Missing option argument"); std::string v=argv[++i];
    auto number=[&](){std::size_t n; U x=std::stoull(v,&n);Require(n==v.size()&&!v.empty()&&v[0]!='-',"Invalid count");return x;};
    if(k=="--mode")o.mode=v;else if(k=="--input")o.input=v;else if(k=="--plan")o.plan=v;
    else if(k=="--sha256-backend")o.sha_backend=v;
    else if(k=="--registry")o.registry=v;else if(k=="--output")o.output=v;
    else if(k=="--buffer-mib")o.buffer_mib=number();else if(k=="--disk-limit-bytes")o.disk=number();
    else if(k=="--bucket-bits")o.bits=unsigned(number());else if(k=="--chunk-cells")o.chunk=number();
    else if(k=="--oracle-candidates")o.oracle=(number()==1);
    else if(k=="--depth-index")o.depth_index=unsigned(number());else if(k=="--celltype-index")o.celltype_index=unsigned(number());
    else if(k=="--progress-seconds")o.progress_seconds=std::stod(v);
    else throw std::runtime_error("Unknown option "+k);
  }
  Require(!o.output.empty()&&o.bits<=6&&o.buffer_mib>=1&&o.buffer_mib<=4096&&o.disk>0&&o.chunk>0&&o.chunk<=1048576&&std::isfinite(o.progress_seconds)&&o.progress_seconds>=1&&o.progress_seconds<=300,"Output, explicit disk quota and bounded buffer/bucket/chunk/progress values required");
  Require(o.mode=="sort"||o.mode=="oracle","Mode must be sort or oracle");
  Require(o.sha_backend==Sha256BackendName(),"Requested SHA256 backend differs from this explicitly compiled driver; fallback is forbidden");
  return o;
}
struct Input { char kind; fs::path path; U bytes; std::string sha; };
struct Registry { std::vector<std::string> names; std::vector<std::int64_t> defaults; std::vector<bool> output; };
Registry ReadRegistry(const fs::path &path) {
  Registry r; std::ifstream f(path); std::string line;
  while(std::getline(f,line)) { auto a=line.find('\t'),b=line.find('\t',a+1); Require(a!=std::string::npos&&b!=std::string::npos,"Registry TSV invalid");
    auto name=line.substr(b+1);Require(!name.empty()&&(r.names.empty()||r.names.back()<name),"Registry names not unique UTF8-byte sorted");
    r.defaults.push_back(std::stoll(line.substr(0,a)));r.output.push_back(line.substr(a+1,b-a-1)=="1");r.names.push_back(name);
  }
  Require(f.eof()&&r.names.size()>=2&&r.names.size()<=4096,"Registry missing or oversize");return r;
}
std::vector<Input> ReadPlan(const fs::path &path) {
  std::ifstream f(path);std::string line;std::vector<Input> r;
  while(std::getline(f,line)) { std::istringstream s(line);std::string a,b,c,d;Require(bool(std::getline(s,a,'\t'))&&std::getline(s,b,'\t')&&std::getline(s,c,'\t')&&std::getline(s,d),"Invalid input plan");
    Require(a.size()==1&&std::string("EIL").find(a[0])!=std::string::npos&&c.size()==64,"Invalid input stream descriptor");r.push_back({a[0],d,std::stoull(b),c});
  }
  Require(f.eof()&&!r.empty(),"Empty input plan");return r;
}
unsigned Width(char c){return c=='E'?key_bytes:c=='I'?incidence_bytes:label_bytes;}
std::string BucketName(char c,unsigned b){std::ostringstream s;s<<c<<"-b"<<std::setw(3)<<std::setfill('0')<<b;return s.str();}
struct Partition {
  fs::path root;unsigned count;Budget &budget;
  std::map<char,std::vector<std::unique_ptr<BinaryWriter>>> writers;
  Partition(fs::path p,unsigned bits,Budget &b):root(std::move(p)),count(1u<<bits),budget(b){Require(fs::create_directory(root),"Partition directory exists");}
  void Put(char kind,const unsigned char *record){
    auto &v=writers[kind];if(v.empty())v.resize(count);
    Key key{};std::copy_n(record,key_bytes,key.begin());unsigned bucket=unsigned(RoutingHash(key)&(count-1));
    if(!v[bucket])v[bucket]=std::make_unique<BinaryWriter>(root/(BucketName(kind,bucket)+".part"),budget);
    v[bucket]->Write(record,Width(kind));
  }
  template<std::size_t N>void Put(char c,const std::array<unsigned char,N>&r){Require(N==Width(c),"Record width mismatch");Put(c,r.data());}
  void Close(char c){auto it=writers.find(c);if(it!=writers.end())for(auto &w:it->second)if(w&&w->file.is_open())w->Close();}
  void Close(){for(char c:std::string("EIL"))Close(c);}
  fs::path Path(char c,unsigned b)const{return root/(BucketName(c,b)+".part");}
};
template<std::size_t N> bool Next(std::ifstream &f,std::array<unsigned char,N>&r){f.read(reinterpret_cast<char*>(r.data()),N);Require(f.gcount()==0||f.gcount()==N,"Truncated binary record");if(!f.gcount()){Require(f.eof(),"Binary input read failed");return false;}return true;}
template<std::size_t N> void Validate(const std::array<unsigned char,N>&r,const Registry &registry){
  // I's checked reader validates both its key and opposite vertex. E/L need a
  // single bounded key decode; all remaining L bytes are its reserved/index
  // and arbitrary signed-int64 value fields, so re-packing adds no validation.
  if constexpr(N==incidence_bytes)ReadOpposite(r);
  else{
    DecodeKeyFixed(RecordKey(r));
    if constexpr(N==label_bytes){auto i=ReadLabelIndex(r);Require(i<registry.names.size(),"Invalid label registry index");(void)ReadLabelValue(r);}
  }
}
template<std::size_t N> void PartitionInput(const Input &in,Partition &p,const Registry &r){
  Require(fs::file_size(in.path)==in.bytes&&in.bytes%N==0,"Input byte count mismatch");std::ifstream f(in.path,std::ios::binary);Require(bool(f),"Input missing");
  Stage(std::string("partition-")+in.kind);Sha256 sha;std::array<unsigned char,N>x{};U done=0;while(Next(f,x)){sha.Update(x.data(),N);Validate(x,r);p.Put(in.kind,x);if(++done%65536==0)Tick(65536);}Tick(done%65536);Require(sha.HexDigest()==in.sha,"Input SHA256 mismatch");
}
template<std::size_t N> void Merge(const std::vector<fs::path>&paths,BinaryWriter &out,const std::function<void(const std::array<unsigned char,N>&)> &consume={}){
  using R=std::array<unsigned char,N>;struct Item{R r;unsigned i;};struct Greater{bool operator()(const Item&a,const Item&b)const{return a.r>b.r;}};
  std::vector<std::ifstream>files;std::priority_queue<Item,std::vector<Item>,Greater>heap;
  for(const auto &p:paths){files.emplace_back(p,std::ios::binary);Require(bool(files.back()),"Sort run missing");R r{};if(Next(files.back(),r))heap.push({r,unsigned(files.size()-1)});}
  U done=0;while(!heap.empty()){auto x=heap.top();heap.pop();if(consume)consume(x.r);else out.Write(x.r);R r{};if(Next(files[x.i],r))heap.push({r,x.i});if(++done%65536==0)Tick(65536);}Tick(done%65536);
}
template<std::size_t N>std::string SortBucket(char kind,unsigned bucket,Partition &p,const fs::path &final,const Options&o,Budget &budget){
  Stage("sort-"+BucketName(kind,bucket));
  using R=std::array<unsigned char,N>;auto source=p.Path(kind,bucket);std::vector<fs::path>runs;
  const U capacity=std::max<U>(1,Mul(o.buffer_mib,1048576)/N);std::vector<R>buffer;buffer.reserve(capacity);
  if(fs::exists(source)){
    std::ifstream f(source,std::ios::binary);R x{};
    U done=0;while(Next(f,x)){buffer.push_back(x);if(buffer.size()==capacity){std::sort(buffer.begin(),buffer.end());auto path=final.parent_path()/(BucketName(kind,bucket)+"-r"+std::to_string(runs.size())+".tmp");BinaryWriter w(path,budget);for(const auto&a:buffer)w.Write(a);w.Close();budget.Queue(path,w.Descriptor(N));runs.push_back(path);buffer.clear();}if(++done%65536==0)Tick(65536);}Tick(done%65536);
    if(!buffer.empty()){std::sort(buffer.begin(),buffer.end());auto path=final.parent_path()/(BucketName(kind,bucket)+"-r"+std::to_string(runs.size())+".tmp");BinaryWriter w(path,budget);for(const auto&a:buffer)w.Write(a);w.Close();budget.Queue(path,w.Descriptor(N));runs.push_back(path);buffer.clear();}
    f.close();budget.Queue(source,p.writers.at(kind).at(bucket)->Descriptor(N));
  }
  unsigned pass=0;
  while(runs.size()>32){std::vector<fs::path>next;for(std::size_t first=0;first<runs.size();first+=32){std::vector<fs::path>part(runs.begin()+first,runs.begin()+std::min(runs.size(),first+32));auto path=final.parent_path()/(BucketName(kind,bucket)+"-p"+std::to_string(pass)+"-"+std::to_string(next.size())+".tmp");BinaryWriter w(path,budget);Merge<N>(part,w);w.Close();budget.Queue(path,w.Descriptor(N));next.push_back(path);}runs=std::move(next);++pass;}
  BinaryWriter result(final,budget);R previous{};bool seen=false;
  auto consume=[&](const R&x){
    if(seen&&x==previous){if constexpr(N==key_bytes){Require(o.oracle&&(x[0]==1||x[0]==2),"Duplicate physically coincident owned entity");return;}else throw std::runtime_error("Duplicate owned label or incidence record");}
    previous=x;seen=true;result.Write(x);
    if constexpr(N==key_bytes){if(o.oracle){static const std::int64_t celltypes[]={0,1,3,6};p.Put('L',PackLabel(x,o.depth_index,x[0]));p.Put('L',PackLabel(x,o.celltype_index,celltypes[x[0]]));}}
  };
  Merge<N>(runs,result,consume);result.Close();return result.Descriptor(N);
}
struct Geometry {
  U counts[4]={0,0,0,0},incidences=0,labels=0,boundary=0;long double volume=0;double min_volume=std::numeric_limits<double>::infinity();
  struct Surface{U faces=0;long double area=0;std::array<long double,3> normal{{0,0,0}};};std::map<std::int64_t,Surface>sets;
};
void CheckBucket(const fs::path &dir,unsigned b,const Registry&r,Geometry&g){
  Stage("geometry-b"+std::to_string(b));U done=0;
  std::ifstream ef(dir/(BucketName('E',b)+".bin"),std::ios::binary);
  std::ifstream inf(dir/(BucketName('I',b)+".bin"),std::ios::binary);
  std::ifstream lf(dir/(BucketName('L',b)+".bin"),std::ios::binary);
  Require(ef&&inf&&lf,"Sorted stream missing");Key e{};Incidence i{};Label l{};bool hi=Next(inf,i),hl=Next(lf,l);
  auto labelIndex=[&](const std::string&name){auto it=std::find(r.names.begin(),r.names.end(),name);Require(it!=r.names.end(),"Required label missing: "+name);return unsigned(it-r.names.begin());};
  const unsigned depth=labelIndex("depth"),celltype=labelIndex("celltype"),faceset=labelIndex("Face Sets");
  while(Next(ef,e)){
    if(++done%65536==0)Tick(65536);
    auto v=ReadKey(e);++g.counts[e[0]];bool hasDepth=false,hasType=false,hasFace=false;std::int64_t facevalue=0;std::set<unsigned>entityLabels;
    Require(!hl||!(RecordKey(l)<e),"Label points to an absent entity");
    while(hl&&RecordKey(l)==e){auto idx=ReadLabelIndex(l);auto value=ReadLabelValue(l);Require(entityLabels.insert(idx).second,"Multiple values for one physical entity/label are ambiguous");++g.labels;
      if(idx==depth){Require(value==e[0],"Incorrect depth label");hasDepth=true;}
      if(idx==celltype){static const int types[]={0,1,3,6};Require(value==types[e[0]],"Incorrect celltype label");hasType=true;}
      if(idx==faceset){Require(e[0]==2,"Face Sets labels a non-face");hasFace=true;facevalue=value;}
      hl=Next(lf,l);
    }
    Require(hasDepth&&hasType,"Entity lacks complete depth/celltype label membership");
    if(e[0]==3){double volume=std::abs(Determinant(v[0],v[1],v[2],v[3]))/6.;Require(std::isfinite(volume)&&volume>0,"Degenerate/nonfinite tetrahedron");g.volume+=volume;g.min_volume=std::min(g.min_volume,volume);}
    Require(!hi||!(RecordKey(i)<e),"Incidence points to an absent face");
    unsigned degree=0;double firstSide=0;Point outward{};double area=0;
    while(hi&&RecordKey(i)==e){Require(e[0]==2&&++degree<=2,"Face incidence is outside 1/2");auto opposite=ReadOpposite(i);
      Point a{v[1][0]-v[0][0],v[1][1]-v[0][1],v[1][2]-v[0][2]},c{v[2][0]-v[0][0],v[2][1]-v[0][1],v[2][2]-v[0][2]};Point n{a[1]*c[2]-a[2]*c[1],a[2]*c[0]-a[0]*c[2],a[0]*c[1]-a[1]*c[0]};
      double side=0,length=0;for(unsigned d=0;d<3;++d){side+=n[d]*(opposite[d]-v[0][d]);length+=n[d]*n[d];}length=std::sqrt(length);Require(std::isfinite(side)&&side!=0&&std::isfinite(length)&&length>0,"Degenerate face/tet incidence");
      if(degree==1){firstSide=side;area=length/2;for(unsigned d=0;d<3;++d)outward[d]=(side>0?-n[d]:n[d])/2;}else Require((side>0)!=(firstSide>0),"Two tetrahedra lie on the same face side");
      ++g.incidences;hi=Next(inf,i);
    }
    if(e[0]==2){Require(degree>=1,"Face lacks an owning tetrahedron");Require(hasFace==(degree==1),"Face Sets do not cover the boundary exactly once or label an interior face");if(degree==1){++g.boundary;auto &s=g.sets[facevalue];++s.faces;s.area+=area;for(unsigned d=0;d<3;++d)s.normal[d]+=outward[d];}}
  }
  Require(!hi&&!hl,"Unmatched incidence/label remains");
}
std::string GeometryJSON(const Geometry &g){
  Require(g.counts[3]>0&&g.incidences==Mul(g.counts[3],4)&&g.incidences==2*g.counts[2]-g.boundary,"Incomplete TET4 incidence counts");
  std::ostringstream s;s<<std::setprecision(17)<<"{\"passed\":true,\"face_incidence_1_or_2\":true,\"boundary_covered_once\":true,\"positive_volumes\":true,\"finite_positive_boundary_area\":true,\"absolute_volume\":"<<double(g.volume)<<",\"min_absolute_cell_volume\":"<<g.min_volume<<",\"face_sets\":{";bool first=true;
  for(const auto &x:g.sets){if(!first)s<<',';first=false;s<<Quote(std::to_string(x.first))<<":{\"faces\":"<<x.second.faces<<",\"area\":"<<double(x.second.area)<<",\"area_normal\":["<<double(x.second.normal[0])<<','<<double(x.second.normal[1])<<','<<double(x.second.normal[2])<<"]}";}
  return s.str()+"}}";
}
std::string Sort(const Options&o,const std::vector<Input>&inputs,const Registry&r,Budget&budget){
  Partition p(fs::path(o.output)/"partitions",o.bits,budget);
  for(const auto &in:inputs){if(in.kind=='E')PartitionInput<key_bytes>(in,p,r);else if(in.kind=='I')PartitionInput<incidence_bytes>(in,p,r);else PartitionInput<label_bytes>(in,p,r);}
  p.Close('E');p.Close('I');if(!o.oracle)p.Close('L');
  std::map<char,std::vector<std::string>>files;
  for(unsigned b=0;b<p.count;++b)files['E'].push_back(SortBucket<key_bytes>('E',b,p,fs::path(o.output)/(BucketName('E',b)+".bin"),o,budget));
  p.Close('L');
  for(unsigned b=0;b<p.count;++b){files['I'].push_back(SortBucket<incidence_bytes>('I',b,p,fs::path(o.output)/(BucketName('I',b)+".bin"),o,budget));files['L'].push_back(SortBucket<label_bytes>('L',b,p,fs::path(o.output)/(BucketName('L',b)+".bin"),o,budget));}
  Geometry g;for(unsigned b=0;b<p.count;++b)CheckBucket(o.output,b,r,g);
  std::ostringstream s;s<<"{\"schema_version\":1,\"contract\":"<<Quote(contract)<<",\"passed\":true,\"bucket_bits\":"<<o.bits<<",\"streams\":{";
  bool first=true;for(char c:std::string("EIL")){if(!first)s<<',';first=false;s<<Quote(std::string(1,c))<<":[";for(unsigned b=0;b<p.count;++b){if(b)s<<',';s<<files[c][b];}s<<']';}
  s<<"},\"counts\":{\"vertices\":"<<g.counts[0]<<",\"edges\":"<<g.counts[1]<<",\"faces\":"<<g.counts[2]<<",\"tetrahedra\":"<<g.counts[3]<<",\"boundary_faces\":"<<g.boundary<<"},\"records\":{\"E\":"<<g.counts[0]+g.counts[1]+g.counts[2]+g.counts[3]<<",\"I\":"<<g.incidences<<",\"L\":"<<g.labels<<"},\"geometry\":"<<GeometryJSON(g)<<",\"disk_peak_generated_bytes\":"<<budget.peak<<",\"disk_limit_bytes\":"<<budget.limit<<",\"buffer_mib\":"<<o.buffer_mib<<','<<CryptoFields()<<"}";return s.str();
}
// Raw NetCDF oracle is below. It derives edges/faces from all original TET4
// connectivity, not from PETSc, and resolves every SideSet side to coordinates.
#ifndef DDCONF_NO_NETCDF
void NC(int rc,const std::string &what){Require(rc==NC_NOERR,what+": "+nc_strerror(rc));}
struct NetCDF {
  int id=-1;explicit NetCDF(const std::string&p){NC(nc_open(p.c_str(),NC_NOWRITE,&id),"Open source read-only");}~NetCDF(){if(id>=0)nc_close(id);}
  int Var(const std::string&n,bool optional=false)const{int x;int rc=nc_inq_varid(id,n.c_str(),&x);if(optional&&rc==NC_ENOTVAR)return -1;NC(rc,n);return x;}
  U Dim(const std::string&n,bool optional=false)const{int x;int rc=nc_inq_dimid(id,n.c_str(),&x);if(optional&&rc==NC_EBADDIM)return 0;NC(rc,n);std::size_t size;NC(nc_inq_dimlen(id,x,&size),n);return size;}
  std::vector<U> Shape(int v)const{int n;NC(nc_inq_varndims(id,v,&n),"Variable rank");Require(n>=0&&n<=4,"Unsupported variable rank");int d[4];NC(nc_inq_vardimid(id,v,d),"Variable dims");std::vector<U>s;for(int i=0;i<n;++i){std::size_t x;NC(nc_inq_dimlen(id,d[i],&x),"Dimension");s.push_back(x);}return s;}
  std::string Att(int v,const std::string&n)const{std::size_t count;int rc=nc_inq_attlen(id,v,n.c_str(),&count);if(rc==NC_ENOTATT)return "";NC(rc,n);Require(count<=4096,"Attribute too large");std::string text(count,'\0');if(count)NC(nc_get_att_text(id,v,n.c_str(),text.data()),n);while(!text.empty()&&(text.back()=='\0'||text.back()==' '))text.pop_back();return text;}
  std::vector<std::int64_t> IDs(const std::string&name,U count)const{Require(count<=4096,"Too many sets/blocks");int v=Var(name);Require(Shape(v)==std::vector<U>{count},"Invalid property IDs");std::vector<long long>x(count);NC(nc_get_var_longlong(id,v,x.data()),name);std::set<long long>unique(x.begin(),x.end());Require(unique.size()==count,"Duplicate property IDs");return {x.begin(),x.end()};}
  std::vector<std::string> Names(const std::string&name,U count)const{int v=Var(name,true);if(v<0)return std::vector<std::string>(count,"");auto shape=Shape(v);Require(shape.size()==2&&shape[0]==count&&shape[1]<=4096,"Bad set names");std::vector<char>bytes(Mul(count,shape[1]));NC(nc_get_var_text(id,v,bytes.data()),name);std::vector<std::string>names;for(U k=0;k<count;++k){std::string x(bytes.data()+k*shape[1],shape[1]);x=x.substr(0,x.find('\0'));while(!x.empty()&&x.back()==' ')x.pop_back();Require(x.find('\t')==std::string::npos&&x.find('\n')==std::string::npos,"Unsupported tab/newline in label name");names.push_back(x);}return names;}
};
struct Block {U start,count;int var;std::int64_t id;};
// Cell ID is big-endian so a complete byte sort is an ascending cell scan.
// Remaining fields are side(u32 LE), named-label-index(u32 LE), set ID(i64 LE),
// then eight reserved zero bytes. The 32B reference is private oracle scratch.
using SideReference = std::array<unsigned char,32>;
U ReferenceCell(const SideReference&r){U cell=0;for(unsigned j=0;j<8;++j)cell=(cell<<8)|r[j];return cell;}
SideReference MakeReference(U cell,unsigned side,unsigned label,std::int64_t value){
  SideReference r{};for(unsigned j=0;j<8;++j)r[7-j]=static_cast<unsigned char>(cell>>(8*j));PutU32(r.data()+8,side);PutU32(r.data()+12,label);U bits;std::memcpy(&bits,&value,8);PutU64(r.data()+16,bits);return r;
}
fs::path SortReferences(BinaryWriter&raw,const Options&o,Budget&budget){
  Stage("oracle-side-reference-sort");
  const U capacity=std::max<U>(1,Mul(o.buffer_mib,1048576)/32);
  std::vector<SideReference>buffer;buffer.reserve(capacity);std::vector<fs::path>runs;
  std::ifstream input(raw.path,std::ios::binary);SideReference r{};
  auto spill=[&](){if(buffer.empty())return;std::sort(buffer.begin(),buffer.end());auto path=fs::path(o.output)/("side-ref-r"+std::to_string(runs.size())+".tmp");BinaryWriter w(path,budget);for(const auto &x:buffer)w.Write(x);w.Close();budget.Queue(path,w.Descriptor(32));runs.push_back(path);buffer.clear();};
  U done=0;while(Next(input,r)){buffer.push_back(r);if(buffer.size()==capacity)spill();if(++done%65536==0)Tick(65536);}Tick(done%65536);spill();input.close();
  unsigned pass=0;while(runs.size()>32){std::vector<fs::path>next;for(std::size_t first=0;first<runs.size();first+=32){std::vector<fs::path>part(runs.begin()+first,runs.begin()+std::min(runs.size(),first+32));auto path=fs::path(o.output)/("side-ref-p"+std::to_string(pass)+"-"+std::to_string(next.size())+".tmp");BinaryWriter w(path,budget);Merge<32>(part,w);w.Close();budget.Queue(path,w.Descriptor(32));next.push_back(path);}runs=std::move(next);++pass;}
  fs::path path=fs::path(o.output)/"side-references-sorted.bin";BinaryWriter sorted(path,budget);SideReference previous{};bool seen=false;
  Merge<32>(runs,sorted,[&](const SideReference&x){Require(!seen||x!=previous,"Duplicate raw SideSet reference");previous=x;seen=true;sorted.Write(x);});sorted.Close();budget.Queue(raw.path,raw.Descriptor(32));budget.Queue(path,sorted.Descriptor(32));return path;
}
std::string Oracle(Options o,Budget&budget){
  Stage("oracle-header");
  NetCDF f(o.input);const U nodes=f.Dim("num_nodes"),tets=f.Dim("num_elem"),nb=f.Dim("num_el_blk"),ns=f.Dim("num_side_sets",true),nn=f.Dim("num_node_sets",true);
  Require(f.Dim("num_dim")==3&&nodes>0&&tets>0&&nb>0&&nodes<=INT32_MAX&&tets<=INT32_MAX,"Only nonempty int32 3D TET4 sources supported");
  Require(Mul(nodes,24)<=Mul(o.buffer_mib,1048576),"Packed coordinate array exceeds explicit buffer budget; increase --buffer-mib with measured resource reservation");
  auto bids=f.IDs("eb_prop1",nb);auto sids=ns?f.IDs("ss_prop1",ns):std::vector<std::int64_t>{};auto nids=nn?f.IDs("ns_prop1",nn):std::vector<std::int64_t>{};auto snames=f.Names("ss_names",ns);
  // Normalize once and reuse exactly the same names for registry and members.
  for(auto &name:snames)if(name.empty())name="Face Sets";
  std::set<std::string>names{"celltype","depth","Cell Sets"};if(ns)names.insert("Face Sets");if(nn)names.insert("Vertex Sets");for(const auto &name:snames)names.insert(name);
  Registry registry;for(auto &name:names){registry.names.push_back(name);registry.defaults.push_back(-1);registry.output.push_back(true);}
  auto index=[&](const std::string&name){auto it=std::find(registry.names.begin(),registry.names.end(),name);Require(it!=registry.names.end(),"Unknown label");return unsigned(it-registry.names.begin());};
  o.depth_index=index("depth");o.celltype_index=index("celltype");o.oracle=true;
  std::ostringstream registryJSON;registryJSON<<"{\"schema_version\":1,\"contract\":"<<Quote(contract)<<",\"labels\":[";for(unsigned k=0;k<registry.names.size();++k){if(k)registryJSON<<',';registryJSON<<"{\"name\":"<<Quote(registry.names[k])<<",\"default_value\":-1,\"output\":true}";}registryJSON<<"]}";Text(fs::path(o.output)/"registry.json",registryJSON.str());
  std::vector<Point>xyz(nodes);std::vector<double>slice(std::min<U>(nodes,o.chunk));int compact=f.Var("coord",true);if(compact>=0)Require(f.Shape(compact)==std::vector<U>{3,nodes},"Compact coordinate shape");
  Stage("oracle-coordinates");for(unsigned d=0;d<3;++d){int var=compact>=0?compact:f.Var(std::string("coord")+"xyz"[d]);if(compact<0)Require(f.Shape(var)==std::vector<U>{nodes},"Coordinate shape");for(U first=0;first<nodes;first+=o.chunk){U n=std::min(o.chunk,nodes-first);std::size_t start[2]={std::size_t(compact>=0?d:first),std::size_t(first)},count[2]={std::size_t(compact>=0?1:n),std::size_t(n)};NC(nc_get_vara_double(f.id,var,start,count,slice.data()),"Coordinate chunk");for(U k=0;k<n;++k){Require(std::isfinite(slice[k]),"Nonfinite raw coordinate");xyz[first+k][d]=slice[k]==0?0:slice[k];}Tick(n);}}
  std::vector<Block>blocks;U end=0;
  for(U k=0;k<nb;++k){auto suffix=std::to_string(k+1);U count=f.Dim("num_el_in_blk"+suffix);int var=f.Var("connect"+suffix);auto type=f.Att(var,"elem_type");Require(count>0&&f.Dim("num_nod_per_el"+suffix)==4&&(type=="TET4"||type=="TETRA4"||type=="TETRA")&&f.Shape(var)==std::vector<U>{count,4},"Unsupported non-TET4 or empty block");blocks.push_back({end,count,var,bids[k]});end=Add(end,count);}
  Require(end==tets,"Block totals mismatch");
  // Current PETSc Exodus reader rejects inactive elements in this scoped
  // contract; do not silently drop any inactive set/block.
  for(auto pair:std::vector<std::pair<std::string,U>>{{"eb_status",nb},{"ss_status",ns},{"ns_status",nn}}){int v=f.Var(pair.first,true);if(v>=0){Require(f.Shape(v)==std::vector<U>{pair.second},"Status shape");std::vector<int>x(pair.second);NC(nc_get_var_int(f.id,v,x.data()),"Set status");for(auto flag:x)Require(flag==1,"Inactive block/set unsupported");}}
  BinaryWriter ew(fs::path(o.output)/"oracle-candidates-E.bin",budget),iw(fs::path(o.output)/"oracle-candidates-I.bin",budget),lw(fs::path(o.output)/"oracle-candidates-L.bin",budget);
  for(const auto&p:xyz)ew.Write(PackKey(0,{p}));
  const int pairs[6][2]={{0,1},{0,2},{0,3},{1,2},{1,3},{2,3}};const int faces[4][3]={{0,1,3},{1,2,3},{0,3,2},{0,2,1}};
  BinaryWriter refs(fs::path(o.output)/"side-references-unsorted.bin",budget);
  std::vector<long long>elements(o.chunk),sides(o.chunk);U sideMembers=0,sideVectorReads=0,connectReads=0;
  Stage("oracle-side-references");
  for(U k=0;k<ns;++k){
    const auto suffix=std::to_string(k+1);const U size=f.Dim("num_side_ss"+suffix);const int ev=f.Var("elem_ss"+suffix),sv=f.Var("side_ss"+suffix);
    Require(f.Shape(ev)==std::vector<U>{size}&&f.Shape(sv)==std::vector<U>{size},"SideSet shape");
    for(U first=0;first<size;first+=o.chunk){const U n=std::min(o.chunk,size-first);std::size_t start=first,count=n;
      NC(nc_get_vara_longlong(f.id,ev,&start,&count,elements.data()),"Side element chunk");NC(nc_get_vara_longlong(f.id,sv,&start,&count,sides.data()),"Side number chunk");sideVectorReads+=2;
      for(U j=0;j<n;++j){Require(elements[j]>=1&&U(elements[j])<=tets&&sides[j]>=1&&sides[j]<=4,"Invalid SideSet cell/side");refs.Write(MakeReference(U(elements[j]-1),unsigned(sides[j]),index(snames[k]),sids[k]));++sideMembers;}
      Tick(n);
    }
  }
  refs.Close();const auto sortedRefs=SortReferences(refs,o,budget);std::ifstream references(sortedRefs,std::ios::binary);SideReference reference{};bool hasReference=Next(references,reference);
  std::vector<long long>connect(Mul(o.chunk,4));double minDet=std::numeric_limits<double>::infinity();
  auto points=[&](const long long*ids){std::vector<Point>v;for(unsigned d=0;d<4;++d){Require(ids[d]>=1&&U(ids[d])<=nodes,"Node ID outside source");v.push_back(xyz[ids[d]-1]);}return v;};
  Stage("oracle-connectivity-and-side-join");for(const auto &block:blocks)for(U first=0;first<block.count;first+=o.chunk){
    const U n=std::min(o.chunk,block.count-first);std::size_t start[2]={std::size_t(first),0},count[2]={std::size_t(n),4};NC(nc_get_vara_longlong(f.id,block.var,start,count,connect.data()),"Connectivity chunk");++connectReads;
    for(U c=0;c<n;++c){
      const U cell=block.start+first+c;auto v=points(connect.data()+4*c);const double det=Determinant(v[0],v[1],v[2],v[3]);Require(std::isfinite(det)&&det>0,"Raw original tetrahedron determinant is not finite positive");minDet=std::min(minDet,det);
      const auto key=PackKey(3,v);ew.Write(key);lw.Write(PackLabel(key,index("Cell Sets"),block.id));for(const auto &pair:pairs)ew.Write(PackKey(1,{v[pair[0]],v[pair[1]]}));
      std::array<Key,4> facekeys{};for(unsigned face=0;face<4;++face){const auto &ids=faces[face];facekeys[face]=PackKey(2,{v[ids[0]],v[ids[1]],v[ids[2]]});ew.Write(facekeys[face]);unsigned opposite=0;while(opposite==unsigned(ids[0])||opposite==unsigned(ids[1])||opposite==unsigned(ids[2]))++opposite;iw.Write(PackIncidence(facekeys[face],v[opposite]));}
      Require(!hasReference||ReferenceCell(reference)>=cell,"Side reference ordering failure");
      while(hasReference&&ReferenceCell(reference)==cell){const unsigned side=GetU32(reference.data()+8),named=GetU32(reference.data()+12);Require(side>=1&&side<=4&&named<registry.names.size(),"Corrupt private side reference");U bits=GetU64(reference.data()+16);std::int64_t value;std::memcpy(&value,&bits,8);const auto &facekey=facekeys[side-1];lw.Write(PackLabel(facekey,index("Face Sets"),value));if(named!=index("Face Sets"))lw.Write(PackLabel(facekey,named,value));hasReference=Next(references,reference);}
    }
    Tick(n);
  }
  Require(!hasReference,"Unconsumed SideSet reference");references.close();
  for(U k=0;k<nn;++k){auto suffix=std::to_string(k+1);U size=f.Dim("num_nod_ns"+suffix);int v=f.Var("node_ns"+suffix);Require(f.Shape(v)==std::vector<U>{size},"NodeSet shape");for(U first=0;first<size;first+=o.chunk){U n=std::min(o.chunk,size-first);std::size_t start=first,count=n;NC(nc_get_vara_longlong(f.id,v,&start,&count,elements.data()),"NodeSet chunk");for(U j=0;j<n;++j){Require(elements[j]>=1&&U(elements[j])<=nodes,"Invalid NodeSet node");lw.Write(PackLabel(PackKey(0,{xyz[elements[j]-1]}),index("Vertex Sets"),nids[k]));}}}
  ew.Close();iw.Close();lw.Close();
  Text(fs::path(o.output)/"raw-source-summary.json","{\"passed\":true,\"independent_raw_netcdf\":true,\"positive_cell_geometry\":true,\"owned_tets_checked\":"+std::to_string(tets)+",\"min_detJ\":"+[&](){std::ostringstream s;s<<std::setprecision(17)<<minDet;return s.str();}()+",\"packed_coordinate_bytes\":"+std::to_string(Mul(nodes,24))+",\"sideset_members\":"+std::to_string(sideMembers)+",\"side_reference_record_bytes\":32,\"connectivity_chunk_reads\":"+std::to_string(connectReads)+",\"sideset_vector_chunk_reads\":"+std::to_string(sideVectorReads)+",\"per_face_random_connectivity_reads\":0}");
  std::vector<Input>inputs{{'E',ew.path,ew.bytes,ew.sha.HexDigest()},{'I',iw.path,iw.bytes,iw.sha.HexDigest()},{'L',lw.path,lw.bytes,lw.sha.HexDigest()}};
  xyz.clear();xyz.shrink_to_fit();auto result=Sort(o,inputs,registry,budget);
  // Candidate files are private derivation scratch. On success their hashes
  // remain in metadata; on any failure they are kept without recursive cleanup.
  Text(fs::path(o.output)/"raw-candidate-files.json","{\"E\":"+ew.Descriptor(key_bytes)+",\"I\":"+iw.Descriptor(incidence_bytes)+",\"L\":"+lw.Descriptor(label_bytes)+"}");
  budget.Queue(ew.path,ew.Descriptor(key_bytes));budget.Queue(iw.path,iw.Descriptor(incidence_bytes));budget.Queue(lw.path,lw.Descriptor(label_bytes));return result;
}
#endif
} // namespace
int main(int argc,char**argv){
  std::string output;auto start=std::chrono::steady_clock::now();
  try{
    if(argc==2&&std::string(argv[1])=="--identity"){
      std::cout<<"{\"schema_version\":1,\"kind\":\"ns_exo_mesh_stream_driver_identity\","<<CryptoFields()<<"}"<<std::endl;return 0;
    }
    auto o=Parse(argc,argv);progress.interval=o.progress_seconds;output=o.output;Require(fs::is_directory(output),"Caller must reserve a fresh output directory");Budget budget(o.disk,output);std::string result;
    if(o.mode=="sort")result=Sort(o,ReadPlan(o.plan),ReadRegistry(o.registry),budget);
    else{
#ifndef DDCONF_NO_NETCDF
      result=Oracle(o,budget);
#else
      throw std::runtime_error("This sorter-only build has no NetCDF oracle");
#endif
    }
    Text(fs::path(output)/"driver-result.json",result);Stage("validated-private-scratch-cleanup");budget.Cleanup();struct rusage usage{};getrusage(RUSAGE_SELF,&usage);
    std::ostringstream s;s<<"{\"passed\":true,\"wall_seconds\":"<<std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count()<<",\"maxrss_native_KiB\":"<<usage.ru_maxrss<<",\"user_seconds\":"<<usage.ru_utime.tv_sec+usage.ru_utime.tv_usec/1e6<<",\"system_seconds\":"<<usage.ru_stime.tv_sec+usage.ru_stime.tv_usec/1e6<<",\"progress_seconds\":"<<o.progress_seconds<<','<<CryptoFields()<<"}";Text(fs::path(output)/"resource.json",s.str());return 0;
  }catch(const std::exception&e){std::cerr<<e.what()<<'\n';if(!output.empty()&&fs::is_directory(output)&&!fs::exists(fs::path(output)/"failure.json")){try{Text(fs::path(output)/"failure.json","{\"schema_version\":1,\"kind\":\"ns_exo_mesh_stream_driver_failure\",\"passed\":false,\"error_code\":"+Quote(ErrorCode(e.what()))+",\"error\":"+Quote(e.what())+",\"partial_retained\":true}");}catch(...){}}return 1;}
}
