#include <netcdf.h>
#include <dlfcn.h>
#include <sys/resource.h>
#include <unistd.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace pp {
namespace fs=std::filesystem;
using Clock=std::chrono::steady_clock;
using Point=std::array<double,3>;
void require(bool value,const std::string&message){if(!value)throw std::runtime_error(message);}
void nc(int value){if(value!=NC_NOERR)throw std::runtime_error(std::string("netcdf_error: ")+nc_strerror(value));}
double elapsed(Clock::time_point start){return std::chrono::duration<double>(Clock::now()-start).count();}
std::string quote(const std::string&s){std::ostringstream out;out<<'"';for(unsigned char c:s){if(c=='"'||c=='\\')out<<'\\'<<c;else if(c<32)out<<"\\u"<<std::hex<<std::setw(4)<<std::setfill('0')<<(unsigned)c<<std::dec;else out<<c;}return out.str()+'"';}
struct Sum {double sum=0,correction=0;void add(double x){const double t=sum+x;if(std::abs(sum)>=std::abs(x))correction+=(sum-t)+x;else correction+=(x-t)+sum;sum=t;}double value()const{return sum+correction;}};
struct Reader {
  int id=-1;
  explicit Reader(const fs::path&path){nc(nc_open(path.c_str(),NC_NOWRITE,&id));}
  ~Reader(){if(id>=0)nc_close(id);}
  void close(){nc(nc_close(id));id=-1;}
  std::size_t dim(const std::string&name){int d;std::size_t n;nc(nc_inq_dimid(id,name.c_str(),&d));nc(nc_inq_dimlen(id,d,&n));return n;}
  int var(const std::string&name,bool optional=false){int v;const int code=nc_inq_varid(id,name.c_str(),&v);if(optional&&code==NC_ENOTVAR)return -1;nc(code);return v;}
  std::vector<std::size_t> shape(int v){int n;nc(nc_inq_varndims(id,v,&n));std::vector<int>d(n);nc(nc_inq_vardimid(id,v,d.data()));std::vector<std::size_t>x(n);for(int k=0;k<n;++k)nc(nc_inq_dimlen(id,d[k],&x[k]));return x;}
  std::string att(int v,const char*name){std::size_t n;nc(nc_inq_attlen(id,v,name,&n));require(n<=128,"bounded_element_attribute_required");std::string s(n,'\0');nc(nc_get_att_text(id,v,name,s.data()));while(!s.empty()&&(s.back()=='\0'||s.back()==' '))s.pop_back();return s;}
};
struct Role {long long id=0;unsigned bit=0;std::string name;};
struct Ref {std::uint64_t cell;std::uint32_t set;unsigned char side;};
struct Set {Role role;std::uint64_t faces=0;};
struct Block {std::size_t first,count;int var;};
struct Stats {std::uint64_t nodes=0;Sum weight;std::array<std::uint64_t,3> outside={};std::array<Sum,3> outsideWeight;};
std::vector<Role> roles(const fs::path&path){
  std::ifstream f(path);require(bool(f),"role_file_unreadable");std::string header;std::getline(f,header);require(header=="NS_EXO_BOUNDARY_ROLES_V1","unknown_explicit_role_contract");
  std::vector<Role> result;std::set<long long>ids;std::set<std::string>names;std::string line;
  while(std::getline(f,line)){long long id;std::string role,name;std::istringstream row(line);require(bool(row>>id>>role>>std::quoted(name)),"malformed_explicit_role_file");row>>std::ws;require(row.eof(),"trailing_role_tokens");unsigned bit=role=="inlet"?1:role=="wall"?2:role=="outlet"?4:0;
    require(id>0&&bit&&!name.empty()&&ids.insert(id).second&&names.insert(name).second,"invalid_or_duplicate_explicit_role");result.push_back({id,bit,name});require(result.size()<=256,"bounded_side_set_count_required");}
  require(f.eof()&&!result.empty(),"malformed_explicit_role_file");unsigned mask=0;for(const auto&r:result)mask|=r.bit;require(mask==7,"all_three_boundary_roles_required");return result;
}
std::vector<unsigned char> membership(const fs::path&path,std::size_t nodes){
  require(fs::file_size(path)==nodes,"membership_length_mismatch");std::ifstream f(path,std::ios::binary);std::vector<unsigned char>data(nodes);f.read(reinterpret_cast<char*>(data.data()),nodes);require(bool(f),"membership_read_incomplete");
  for(auto m:data)require(m==0||m==4||m==6||m==7,"invalid_or_nonmonotone_membership_mask");return data;
}
void write_bytes(const fs::path&path,const void*data,std::size_t bytes){require(!fs::exists(path),"fresh_output_file_required");std::ofstream f(path,std::ios::binary);require(bool(f),"output_open_failed");f.write(static_cast<const char*>(data),bytes);f.close();require(bool(f),"output_write_or_close_failed");}
void write_weights(const fs::path&path,const std::vector<double>&weights){
  std::uint16_t one=1;const bool little=*reinterpret_cast<unsigned char*>(&one)==1;
  if(little){write_bytes(path,weights.data(),weights.size()*8);return;}
  std::vector<unsigned char>bytes(weights.size()*8);for(std::size_t k=0;k<weights.size();++k){std::uint64_t bits;std::memcpy(&bits,&weights[k],8);for(unsigned b=0;b<8;++b)bytes[8*k+b]=bits>>(8*b);}write_bytes(path,bytes.data(),bytes.size());
}
double volume(const std::array<Point,4>&p){
  const Point a={p[1][0]-p[0][0],p[1][1]-p[0][1],p[1][2]-p[0][2]},b={p[2][0]-p[0][0],p[2][1]-p[0][1],p[2][2]-p[0][2]},c={p[3][0]-p[0][0],p[3][1]-p[0][1],p[3][2]-p[0][2]};
  return (a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0]))/6.;
}
std::string stats_json(const Stats&s,double total){
  std::ostringstream out;out<<std::setprecision(17)<<"{\"nodes\":"<<s.nodes<<",\"lumped_volume_cm3\":"<<s.weight.value()<<",\"lumped_volume_fraction\":"<<s.weight.value()/total<<",\"outside\":[";
  for(unsigned t=0;t<3;++t){if(t)out<<',';out<<"{\"nodes\":"<<s.outside[t]<<",\"lumped_volume_cm3\":"<<s.outsideWeight[t].value()<<",\"lumped_volume_fraction_of_domain\":"<<s.outsideWeight[t].value()/total<<'}';}return out.str()+"]}";
}
struct Args {fs::path fine,member,role,output;std::size_t nodes=0,cells=0,chunk=65536,maxWork=0;};
Args arguments(int argc,char**argv){
  std::map<std::string,std::string>m;for(int k=1;k<argc;k+=2){require(k+1<argc&&m.emplace(argv[k],argv[k+1]).second,"duplicate_or_missing_option");}
  auto take=[&](const char*key){auto it=m.find(key);require(it!=m.end(),"required_option_missing");auto value=it->second;m.erase(it);return value;};
  auto num=[&](const char*key,std::uint64_t cap){auto text=take(key);require(!text.empty()&&std::all_of(text.begin(),text.end(),[](char c){return c>='0'&&c<='9';}),"positive_integer_required");auto n=std::stoull(text);require(n&&n<=cap,"option_outside_bounded_policy");return std::size_t(n);};
  Args a;a.fine=take("--fine");a.member=take("--membership");a.role=take("--roles");a.output=take("--output");require(take("--coordinate-units")=="cm","raw_cm_units_required");
  a.nodes=num("--expected-nodes",8000000);a.cells=num("--expected-cells",40000000);a.maxWork=num("--max-work-bytes",1073741824);a.chunk=num("--chunk-cells",65536);
  require(m.empty()&&a.fine.is_absolute()&&a.member.is_absolute()&&a.role.is_absolute()&&a.output.is_absolute(),"unknown_option_or_relative_input");return a;
}
std::string run(const Args&a){
  require(sizeof(double)==8&&std::numeric_limits<double>::is_iec559,"binary64_required");const auto start=Clock::now();auto explicitRoles=roles(a.role);Reader f(a.fine);
  require(f.dim("num_dim")==3&&f.dim("num_nodes")==a.nodes&&f.dim("num_elem")==a.cells,"physical_header_count_mismatch");
  const auto ns=f.dim("num_side_sets"),nb=f.dim("num_el_blk");require(ns==explicitRoles.size()&&ns<=256&&nb>0&&nb<=1024,"side_set_or_block_registry_mismatch");
  std::vector<long long>setIds(ns);auto idVar=f.var("ss_prop1");require(f.shape(idVar)==std::vector<std::size_t>{ns},"side_set_id_shape_mismatch");nc(nc_get_var_longlong(f.id,idVar,setIds.data()));
  auto nameVar=f.var("ss_names");auto nameShape=f.shape(nameVar);require(nameShape.size()==2&&nameShape[0]==ns&&nameShape[1]>0&&nameShape[1]<=1024,"bounded_side_set_names_required");
  std::vector<char>nameBytes(ns*nameShape[1]);nc(nc_get_var_text(f.id,nameVar,nameBytes.data()));std::vector<Set>sets;std::set<long long>seenSetIds;std::uint64_t totalRefs=0;
  for(std::size_t k=0;k<ns;++k){std::string name(nameBytes.data()+k*nameShape[1],nameShape[1]);auto end=name.find('\0');if(end!=std::string::npos)name.resize(end);while(!name.empty()&&name.back()==' ')name.pop_back();
    auto it=std::find_if(explicitRoles.begin(),explicitRoles.end(),[&](const Role&r){return r.id==setIds[k]&&r.name==name;});require(it!=explicitRoles.end()&&seenSetIds.insert(setIds[k]).second,"side_set_id_name_not_in_explicit_boundary_roles");
    const auto n=f.dim("num_side_ss"+std::to_string(k+1));require(n>0&&n<=8000000&&totalRefs<=8000000-n,"bounded_nonempty_side_sets_required");totalRefs+=n;sets.push_back({*it,n});}
  for(const auto&pair:std::vector<std::pair<std::string,std::size_t>>{{"ss_status",ns},{"eb_status",nb}}){int v=f.var(pair.first,true);if(v>=0){require(f.shape(v)==std::vector<std::size_t>{pair.second},"status_shape_mismatch");std::vector<int>x(pair.second);nc(nc_get_var_int(f.id,v,x.data()));for(int flag:x)require(flag==1,"inactive_set_or_block_unsupported");}}
  // Includes the endian-conversion worst case, scalar/chunk buffers and a
  // bounded allowance for registries/stream state; NetCDF internal caches and
  // kernel page cache remain outside this explicit-array estimate.
  const std::uint64_t workspace=std::uint64_t(a.nodes)*(sizeof(Point)+2*sizeof(double)+2)+totalRefs*sizeof(Ref)+a.chunk*7*sizeof(long long)+1048576;
  require(workspace<=a.maxWork,"declared_workspace_budget_exceeded");auto masks=membership(a.member,a.nodes);std::vector<Point>xyz(a.nodes);std::vector<double>slice(std::min(a.nodes,a.chunk));
  int compact=f.var("coord",true);if(compact>=0)require(f.shape(compact)==std::vector<std::size_t>{3,a.nodes},"coordinate_shape_mismatch");
  for(unsigned d=0;d<3;++d){int v=compact>=0?compact:f.var(std::string("coord")+"xyz"[d]);if(compact<0)require(f.shape(v)==std::vector<std::size_t>{a.nodes},"coordinate_shape_mismatch");
    for(std::size_t first=0;first<a.nodes;first+=a.chunk){std::size_t n=std::min(a.chunk,a.nodes-first),offset[2]={compact>=0?d:first,first},count[2]={compact>=0?1:n,n};nc(nc_get_vara_double(f.id,v,offset,count,slice.data()));for(std::size_t k=0;k<n;++k){require(std::isfinite(slice[k]),"nonfinite_coordinate");xyz[first+k][d]=slice[k];}}}
  std::vector<Ref>refs;refs.reserve(totalRefs);std::vector<long long>elements(a.chunk),sides(a.chunk);
  for(std::size_t set=0;set<ns;++set){const auto suffix=std::to_string(set+1);int ev=f.var("elem_ss"+suffix),sv=f.var("side_ss"+suffix);require(f.shape(ev)==std::vector<std::size_t>{sets[set].faces}&&f.shape(sv)==std::vector<std::size_t>{sets[set].faces},"side_set_array_shape_mismatch");
    for(std::size_t first=0;first<sets[set].faces;first+=a.chunk){std::size_t n=std::min<std::size_t>(a.chunk,sets[set].faces-first),offset=first;nc(nc_get_vara_longlong(f.id,ev,&offset,&n,elements.data()));nc(nc_get_vara_longlong(f.id,sv,&offset,&n,sides.data()));
      for(std::size_t k=0;k<n;++k){require(elements[k]>=1&&std::uint64_t(elements[k])<=a.cells,"side_set_cell_id_out_of_range");require(sides[k]>=1&&sides[k]<=4,"side_number_out_of_range");refs.push_back({std::uint64_t(elements[k]-1),std::uint32_t(set),static_cast<unsigned char>(sides[k]-1)});}}}
  std::sort(refs.begin(),refs.end(),[](const Ref&a,const Ref&b){return a.cell<b.cell||(a.cell==b.cell&&(a.side<b.side||(a.side==b.side&&a.set<b.set)));});
  std::uint64_t multiLabelFaces=0;for(std::size_t k=1;k<refs.size();++k)if(refs[k].cell==refs[k-1].cell&&refs[k].side==refs[k-1].side){require(refs[k].set!=refs[k-1].set,"duplicate_same_sideset_face_reference");++multiLabelFaces;}
  const double readPrepare=elapsed(start);const auto cellStart=Clock::now();auto last=cellStart;std::vector<double>weight(a.nodes,0);std::vector<unsigned char>labels(a.nodes,0);std::vector<long long>connect(a.chunk*4);
  std::size_t firstBlock=0,refIndex=0;Sum volumes;double minVolume=std::numeric_limits<double>::infinity(),maxVolume=0;const int faces[4][3]={{0,1,3},{1,2,3},{0,3,2},{0,2,1}};
  for(std::size_t block=0;block<nb;++block){auto suffix=std::to_string(block+1);const auto ncell=f.dim("num_el_in_blk"+suffix);int var=f.var("connect"+suffix);const auto type=f.att(var,"elem_type");require(ncell>0&&ncell<=a.cells-firstBlock&&f.dim("num_nod_per_el"+suffix)==4&&(type=="TET4"||type=="TETRA4"||type=="TETRA")&&f.shape(var)==std::vector<std::size_t>{ncell,4},"complete_TET4_blocks_required");
    for(std::size_t first=0;first<ncell;first+=a.chunk){std::size_t n=std::min(a.chunk,ncell-first),offset[2]={first,0},count[2]={n,4};nc(nc_get_vara_longlong(f.id,var,offset,count,connect.data()));
      for(std::size_t c=0;c<n;++c){const auto cell=firstBlock+first+c;std::array<std::size_t,4>ids;std::array<Point,4>points;
        for(unsigned j=0;j<4;++j){auto id=connect[4*c+j];require(id>=1&&std::size_t(id)<=a.nodes,"connectivity_node_id_out_of_range");ids[j]=id-1;points[j]=xyz[ids[j]];for(unsigned q=0;q<j;++q)require(ids[q]!=ids[j],"repeated_tetrahedron_node");}
        const double v=volume(points);require(std::isfinite(v)&&v>0&&v/4>0,"nonpositive_or_nonfinite_tetrahedron_volume");volumes.add(v);minVolume=std::min(v,minVolume);maxVolume=std::max(v,maxVolume);for(auto id:ids)weight[id]+=v/4;
        require(refIndex==refs.size()||refs[refIndex].cell>=cell,"unconsumed_side_reference_order");while(refIndex<refs.size()&&refs[refIndex].cell==cell){const auto&r=refs[refIndex++];for(int local:faces[r.side])labels[ids[local]]|=sets[r.set].role.bit;}
      }
      if(elapsed(last)>=30){std::cout<<"POSTPROCESS_PROGRESS cells="<<firstBlock+first+n<<" total="<<a.cells<<" cell_s="<<elapsed(cellStart)<<'\n'<<std::flush;last=Clock::now();}
    }firstBlock+=ncell;
  }
  require(firstBlock==a.cells&&refIndex==refs.size(),"incomplete_cell_or_side_coverage");f.close();const double cellSeconds=elapsed(cellStart);const auto reduceStart=Clock::now();std::array<Stats,8>exclusive;Sum weights;std::uint64_t zeroWeight=0;
  for(std::size_t k=0;k<a.nodes;++k){require(labels[k]<=7&&std::isfinite(weight[k])&&weight[k]>=0,"invalid_node_weight_or_label");if(weight[k]==0)++zeroWeight;weights.add(weight[k]);auto&s=exclusive[labels[k]];++s.nodes;s.weight.add(weight[k]);for(unsigned t=0;t<3;++t)if(!(masks[k]&(1u<<t))){++s.outside[t];s.outsideWeight[t].add(weight[k]);}}
  const double total=volumes.value(),weightTotal=weights.value();require(total>0&&std::abs(total-weightTotal)<=1e-10*std::max(total,1.),"lumped_volume_conservation_failed");
  write_bytes(a.output/"boundary-role-mask.bin",labels.data(),labels.size());write_weights(a.output/"p1-lumped-volume-f64le.bin",weight);const double reduceSeconds=elapsed(reduceStart);
  Dl_info library={};void*symbol=dlsym(RTLD_DEFAULT,"nc_open");require(symbol&&dladdr(symbol,&library)&&library.dli_fname,"actual_netcdf_library_unavailable");struct rusage usage;require(getrusage(RUSAGE_SELF,&usage)==0,"rusage_failed");
  std::ostringstream out;out<<std::setprecision(17)<<"{\"schema_version\":1,\"kind\":\"ns_exo_containment_postprocess_raw\",\"passed\":true,\"scope\":\"original_sideset_node_labels_and_P1_lumped_volume_only\",\"fine_nodes\":"<<a.nodes<<",\"fine_tetrahedra\":"<<a.cells<<",\"coordinate_units_declared\":\"cm\",\"coordinate_policy\":\"raw_nc_get_vara_double_no_CF_scaling_or_transform\",\"boundary_definition\":\"union_of_original_Exodus_SideSet_face_vertices_not_a_new_global_boundary_incidence_proof\",\"role_bits\":{\"inlet\":1,\"wall\":2,\"outlet\":4},\"exodus_tet4_face_local_nodes_one_based\":[[1,2,4],[2,3,4],[1,4,3],[1,3,2]],\"tolerances\":[1e-10,1e-8,1e-6],\"sets\":[";
  for(std::size_t k=0;k<sets.size();++k){if(k)out<<',';out<<"{\"id\":"<<sets[k].role.id<<",\"name\":"<<quote(sets[k].role.name)<<",\"role_bit\":"<<sets[k].role.bit<<",\"face_records\":"<<sets[k].faces<<'}';}
  out<<"],\"side_face_records_consumed\":"<<totalRefs<<",\"cross_label_face_reference_excess\":"<<multiLabelFaces<<",\"all_cell_records_consumed\":true,\"reader_handles_closed\":true,\"workspace_preflight_bytes\":"<<workspace<<",\"workspace_limit_bytes\":"<<a.maxWork<<",\"volume\":{\"total_tetrahedral_cm3\":"<<total<<",\"sum_lumped_weights_cm3\":"<<weightTotal<<",\"absolute_conservation_difference\":"<<std::abs(total-weightTotal)<<",\"conservation_rtol\":1e-10,\"min_positive_tet_cm3\":"<<minVolume<<",\"max_tet_cm3\":"<<maxVolume<<",\"zero_weight_nodes\":"<<zeroWeight<<",\"definition\":\"w_i=sum_of_positive_raw_TET4_volumes_incident_to_original_node_i_divided_by_4;binary64_with_compensated_global_reductions\"},\"exclusive_categories\":[";
  for(unsigned mask=0;mask<8;++mask){if(mask)out<<',';out<<"{\"role_mask\":"<<mask<<",\"statistics\":"<<stats_json(exclusive[mask],total)<<'}';}
  const std::vector<std::pair<std::string,unsigned>>groups={{"all",0},{"labelled_boundary",8},{"internal_unlabelled",16},{"inlet",1},{"wall",2},{"outlet",4},{"inlet_and_wall",3},{"inlet_and_outlet",5},{"wall_and_outlet",6},{"inlet_and_wall_and_outlet",7}};
  out<<"],\"inclusive_groups\":{";bool first=true;for(const auto&g:groups){Stats combined;for(unsigned mask=0;mask<8;++mask){bool include=g.second==0||(g.second==8&&mask!=0)||(g.second==16&&mask==0)||(g.second<8&&(mask&g.second)==g.second);if(include){combined.nodes+=exclusive[mask].nodes;combined.weight.add(exclusive[mask].weight.value());for(unsigned t=0;t<3;++t){combined.outside[t]+=exclusive[mask].outside[t];combined.outsideWeight[t].add(exclusive[mask].outsideWeight[t].value());}}}if(!first)out<<',';first=false;out<<quote(g.first)<<':'<<stats_json(combined,total);}
  out<<"},\"timing\":{\"metadata_coordinates_sides_prepare_seconds\":"<<readPrepare<<",\"stream_cells_volume_and_labels_seconds\":"<<cellSeconds<<",\"reduce_and_write_seconds\":"<<reduceSeconds<<",\"total_seconds\":"<<elapsed(start)<<"},\"max_rss_bytes\":"<<std::uint64_t(usage.ru_maxrss)*1024<<",\"outputs\":{\"boundary_role_mask_bytes\":"<<labels.size()<<",\"lumped_weights_f64le_bytes\":"<<weight.size()*8<<"},\"actual_netcdf\":{\"dladdr_path\":"<<quote(library.dli_fname)<<",\"version\":"<<quote(nc_inq_libvers())<<"},\"exact_domain_difference_volume_measured\":false,\"native_projected_point_identity_compared\":false,\"pde_qualified\":false,\"performance_qualified\":false}\n";return out.str();
}
}
int main(int argc,char**argv){std::filesystem::path output;bool owned=false;try{auto a=pp::arguments(argc,argv);output=a.output;pp::require(!std::filesystem::exists(output)&&std::filesystem::create_directories(output),"fresh_output_directory_required");owned=true;auto text=pp::run(a);pp::write_bytes(output/"result.json",text.data(),text.size());std::cout<<"POSTPROCESS_COMPLETE result="<<output/"result.json"<<'\n';return 0;}catch(const std::exception&e){std::cerr<<"postprocess_error="<<e.what()<<'\n';if(owned){std::string text="{\"schema_version\":1,\"kind\":\"ns_exo_containment_postprocess_failure\",\"passed\":false,\"partial_retained\":true,\"error\":"+pp::quote(e.what())+"}\n";try{pp::write_bytes(output/"failure.json",text.data(),text.size());}catch(...){}}return 1;}}
