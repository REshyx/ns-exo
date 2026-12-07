#include "containment_geometry.hxx"
#include <netcdf.h>
#include <dlfcn.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <cerrno>
#include <chrono>
#include <cctype>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <map>
#include <sstream>
#include <string>

namespace gc {
using namespace ddconf_containment;
namespace fs=std::filesystem;
using Clock=std::chrono::steady_clock;
inline double elapsed(Clock::time_point start){return std::chrono::duration<double>(Clock::now()-start).count();}
inline void nc(int code){if(code!=NC_NOERR)throw std::runtime_error(std::string("netcdf_error: ")+nc_strerror(code));}
std::string quote(const std::string&text){std::ostringstream out;out<<'"';for(unsigned char c:text){if(c=='"'||c=='\\')out<<'\\'<<c;else if(c=='\n')out<<"\\n";else if(c<32)out<<"\\u"<<std::hex<<std::setw(4)<<std::setfill('0')<<(unsigned)c<<std::dec;else out<<c;}return out.str()+'"';}
template<class Range>std::string array(const Range&v){std::ostringstream out;out<<std::setprecision(17)<<'[';bool first=true;for(auto x:v){if(!first)out<<',';out<<x;first=false;}return out.str()+']';}
void write_all(int fd,const char*data,std::size_t bytes){while(bytes){ssize_t n=::write(fd,data,bytes);if(n<0&&errno==EINTR)continue;require(n>0,"output_write_failed");data+=n;bytes-=(std::size_t)n;}}
void fresh_json(const fs::path&path,const std::string&text){int fd=::open(path.c_str(),O_CREAT|O_EXCL|O_WRONLY,0600);require(fd>=0,"fresh_output_file_required");try{write_all(fd,text.data(),text.size());}catch(...){::close(fd);throw;}require(::close(fd)==0,"output_close_failed");}
struct Exodus {
  int id=-1;std::size_t nodes=0,elements=0;std::array<int,3> coordinate;bool interleaved=false;
  explicit Exodus(const fs::path&path){
    nc(nc_open(path.c_str(),NC_NOWRITE,&id));try{nodes=dim("num_nodes");elements=dim("num_elem");require(nodes&&nodes<=20000000&&dim("num_dim")==3,"bounded_3D_Exodus_nodes_required");
    if(nc_inq_varid(id,"coordx",&coordinate[0])==NC_NOERR){nc(nc_inq_varid(id,"coordy",&coordinate[1]));nc(nc_inq_varid(id,"coordz",&coordinate[2]));for(int var:coordinate)check_coordinates(var,false);}
    else{interleaved=true;nc(nc_inq_varid(id,"coord",&coordinate[0]));check_coordinates(coordinate[0],true);}
    }catch(...){(void)nc_close(id);id=-1;throw;}
  }
  ~Exodus(){if(id>=0)(void)nc_close(id);}
  Exodus(const Exodus&)=delete;Exodus&operator=(const Exodus&)=delete;
  std::size_t dim(const std::string&name)const{int d;std::size_t size;nc(nc_inq_dimid(id,name.c_str(),&d));nc(nc_inq_dimlen(id,d,&size));return size;}
  void check_coordinates(int var,bool packed)const{nc_type type;int ndims,dimids[NC_MAX_VAR_DIMS];nc(nc_inq_var(id,var,nullptr,&type,&ndims,dimids,nullptr));require(type==NC_FLOAT||type==NC_DOUBLE,"floating_Exodus_coordinates_required");require(ndims==(packed?2:1),"coordinate_dimension_mismatch");for(int k=0;k<ndims;++k){std::size_t length;nc(nc_inq_dimlen(id,dimids[k],&length));require(length==((packed&&k==0)?3:nodes),"coordinate_shape_mismatch");}}
  std::vector<Point> xyz(std::size_t start,std::size_t count)const{
    require(start<=nodes&&count<=nodes-start,"coordinate_chunk_out_of_range");std::vector<Point> out(count);std::vector<double> component(count);
    for(std::size_t k=0;k<3;++k){if(interleaved){const std::size_t first[2]={k,start},size[2]={1,count};nc(nc_get_vara_double(id,coordinate[0],first,size,component.data()));}else nc(nc_get_vara_double(id,coordinate[k],&start,&count,component.data()));for(std::size_t i=0;i<count;++i){require(std::isfinite(component[i]),"nonfinite_Exodus_coordinate");out[i][k]=component[i];}}
    return out;
  }
  std::vector<Vertices> tetrahedra(std::size_t expected)const{
    require(elements==expected&&elements&&elements<=200000,"coarse_element_count_outside_policy");const auto vertices=xyz(0,nodes);const auto blocks=dim("num_el_blk");require(blocks&&blocks<=10000,"coarse_block_count_outside_policy");std::vector<Vertices> out;out.reserve(elements);
    for(std::size_t b=1;b<=blocks;++b){const std::string suffix=std::to_string(b);const auto n=dim("num_el_in_blk"+suffix),width=dim("num_nod_per_el"+suffix);require(width==4&&n<=elements-out.size(),"only_complete_TET4_blocks_supported");int var;nc(nc_inq_varid(id,("connect"+suffix).c_str(),&var));std::size_t bytes;nc(nc_inq_attlen(id,var,"elem_type",&bytes));require(bytes&&bytes<=64,"bounded_element_type_attribute_required");std::string type(bytes,'\0');nc(nc_get_att_text(id,var,"elem_type",type.data()));while(!type.empty()&&(type.back()=='\0'||std::isspace((unsigned char)type.back())))type.pop_back();for(auto&c:type)c=(char)std::toupper((unsigned char)c);require(type=="TETRA"||type=="TETRA4"||type=="TET4"||type=="TETRAHEDRON","non_TET4_block_rejected");
      int ndims,dims[NC_MAX_VAR_DIMS];nc(nc_inq_varndims(id,var,&ndims));nc(nc_inq_vardimid(id,var,dims));require(ndims==2,"connectivity_dimension_mismatch");std::size_t m,w;nc(nc_inq_dimlen(id,dims[0],&m));nc(nc_inq_dimlen(id,dims[1],&w));require(m==n&&w==4,"connectivity_shape_mismatch");std::vector<long long> cells(n*4);nc(nc_get_var_longlong(id,var,cells.data()));for(std::size_t i=0;i<n;++i){Vertices v;for(unsigned k=0;k<4;++k){const auto node=cells[4*i+k];require(node>=1&&(unsigned long long)node<=nodes,"coarse_connectivity_index_out_of_range");v[k]=vertices[(std::size_t)node-1];}out.push_back(v);}
    }
    require(out.size()==elements,"not_all_global_coarse_elements_loaded");return out;
  }
  void close(){if(id>=0){int old=id;id=-1;nc(nc_close(old));}}
};
struct Arguments {fs::path fine,coarse,output;std::string units;std::size_t expected_nodes=0,expected_cells=0,chunk=16384;unsigned leaf=16;std::uint64_t max_pairs=0;bool all_pairs=false;};
Arguments arguments(int argc,char**argv){
  Arguments a;std::map<std::string,std::string> values;
  for(int i=1;i<argc;++i){std::string key=argv[i];if(key=="--all-pairs"){require(!a.all_pairs,"duplicate_option");a.all_pairs=true;}else{require(i+1<argc&&values.emplace(key,argv[i+1]).second,"missing_or_duplicate_option");++i;}}
  auto take=[&](const char*key){auto it=values.find(key);require(it!=values.end(),"required_option_missing");std::string v=it->second;values.erase(it);return v;};
  auto number=[&](const char*key,std::uint64_t limit){const auto text=take(key);require(!text.empty()&&std::all_of(text.begin(),text.end(),[](unsigned char c){return c>='0'&&c<='9';}),"positive_integer_option_required");const auto v=std::stoull(text);require(v&&v<=limit,"option_outside_bounded_policy");return v;};
  a.fine=take("--fine");a.coarse=take("--coarse");a.output=take("--output");a.units=take("--coordinate-units");
  a.expected_nodes=(std::size_t)number("--expected-fine-nodes",20000000);a.expected_cells=(std::size_t)number("--expected-coarse-cells",200000);a.max_pairs=number("--max-predicate-pairs",UINT64_C(2000000000));
  if(values.count("--chunk-nodes"))a.chunk=(std::size_t)number("--chunk-nodes",65536);
  if(values.count("--leaf-size"))a.leaf=(unsigned)number("--leaf-size",128);
  require(values.empty(),"unknown_option");require(a.units=="cm"&&a.fine.is_absolute()&&a.coarse.is_absolute()&&a.output.is_absolute(),"cm_units_and_absolute_paths_required");
  if(a.all_pairs)require(a.expected_nodes<=100000&&a.expected_cells<=20000&&a.expected_nodes*a.expected_cells<=50000000,"all_pairs_small_validation_only");
  return a;
}
std::string run(const Arguments&a){
  machine_contract();const auto begin=Clock::now();Exodus coarse(a.coarse);const std::size_t coarse_nodes=coarse.nodes;auto vertices=coarse.tetrahedra(a.expected_cells);coarse.close();const double read_seconds=elapsed(begin);Stats stats;const auto index_begin=Clock::now();Index index(vertices,stats,a.leaf);const double index_seconds=elapsed(index_begin);vertices.clear();vertices.shrink_to_fit();Exodus fine(a.fine);require(fine.nodes==a.expected_nodes,"fine_node_count_mismatch");
  std::array<std::uint64_t,3> inside={};std::array<std::vector<std::string>,3> samples;Point fine_min={},fine_max={};bool have_bounds=false;int fd=::open((a.output/"membership.bin").c_str(),O_CREAT|O_EXCL|O_WRONLY,0600);require(fd>=0,"fresh_membership_file_required");std::uint64_t processed=0;const auto scan_begin=Clock::now();auto last_progress=scan_begin;
  try{for(std::size_t start=0;start<fine.nodes;start+=a.chunk){const auto points=fine.xyz(start,std::min(a.chunk,fine.nodes-start));std::vector<char> masks(points.size());for(std::size_t i=0;i<points.size();++i){const auto&p=points[i];if(!have_bounds){fine_min=fine_max=p;have_bounds=true;}for(unsigned k=0;k<3;++k){fine_min[k]=std::min(fine_min[k],p[k]);fine_max[k]=std::max(fine_max[k],p[k]);}const unsigned mask=index.membership(p,stats,a.all_pairs);require(mask==0||mask==4||mask==6||mask==7,"nonmonotone_tolerance_membership");masks[i]=(char)mask;for(unsigned t=0;t<3;++t){if(mask&(1u<<t))++inside[t];else if(samples[t].size()<16)samples[t].push_back("{\"node_id_one_based\":"+std::to_string(start+i+1)+",\"xyz\":"+array(p)+",\"membership_mask\":"+std::to_string(mask)+"}");}++processed;require(stats.predicate_pairs<=a.max_pairs,"predicate_pair_budget_exceeded");if(std::chrono::duration<double>(Clock::now()-last_progress).count()>=30.){std::cout<<"CONTAINMENT_PROGRESS nodes="<<processed<<" total="<<fine.nodes<<" pairs="<<stats.predicate_pairs<<" exact="<<stats.exact_pairs<<" scan_s="<<elapsed(scan_begin)<<'\n'<<std::flush;last_progress=Clock::now();}}
      write_all(fd,masks.data(),masks.size());}
  }catch(...){::close(fd);throw;}
  require(::close(fd)==0,"membership_close_failed");require(processed==fine.nodes&&fs::file_size(a.output/"membership.bin")==fine.nodes,"incomplete_ordered_membership_stream");fine.close();require(inside[0]<=inside[1]&&inside[1]<=inside[2],"nonmonotone_global_counts");
  Dl_info library={};void *symbol=dlsym(RTLD_DEFAULT,"nc_open");require(symbol&&dladdr(symbol,&library)!=0&&library.dli_fname,"actual_netcdf_library_identity_unavailable");struct rusage usage;require(getrusage(RUSAGE_SELF,&usage)==0,"rusage_failed");
  std::ostringstream out;out<<std::setprecision(17)<<"{\"schema_version\":1,\"kind\":\"ns_exo_global_tet_containment_raw\",\"passed\":true,\"scope\":\"global_raw_vertex_to_TET4_containment_only\",\"fine\":"<<quote(a.fine.string())<<",\"coarse\":"<<quote(a.coarse.string())<<",\"coordinate_units_declared\":\"cm\",\"coordinate_policy\":\"raw_nc_get_vara_double_no_CF_scaling_or_geometric_transform\",\"fine_node_records\":"<<fine.nodes<<",\"fine_elements_header_only\":"<<fine.elements<<",\"coarse_node_records\":"<<coarse_nodes<<",\"coarse_tetrahedra\":"<<index.cells.size()<<",\"all_coarse_cells_indexed\":true,\"index_nodes\":"<<index.node_count()<<",\"leaf_size\":"<<a.leaf<<",\"predicate\":\"outward_interval_inverse_then_exact_binary_dyadic_triple_products\",\"bbox_policy\":\"coordinatewise_outward_rounding_of_min_minus_t_sum_v_minus_min_and_max_plus_t_sum_max_minus_v\",\"all_pairs\":"<<(a.all_pairs?"true":"false")<<",\"tolerances\":"<<array(tolerances)<<",\"containment\":[";
  for(unsigned t=0;t<3;++t){if(t)out<<',';out<<"{\"barycentric_tolerance\":"<<tolerances[t]<<",\"inside\":"<<inside[t]<<",\"outside\":"<<fine.nodes-inside[t]<<",\"outside_samples\":[";for(std::size_t i=0;i<samples[t].size();++i){if(i)out<<',';out<<samples[t][i];}out<<"]}";}
  out<<"],\"fine_coordinate_min\":"<<array(fine_min)<<",\"fine_coordinate_max\":"<<array(fine_max)<<",\"coarse_relaxed_bbox_min\":"<<array(index.bounds().lo)<<",\"coarse_relaxed_bbox_max\":"<<array(index.bounds().hi)<<",\"membership_stream\":{\"file\":\"membership.bin\",\"bytes\":"<<processed<<",\"one_byte_per_original_node\":true,\"node_id_start\":1,\"bit_tolerance_order\":[0,1,2]},\"work\":{\"nodes_visited\":"<<stats.nodes_visited<<",\"leaf_cells_visited\":"<<stats.leaf_cells_visited<<",\"bbox_pairs\":"<<stats.bbox_pairs<<",\"predicate_pairs\":"<<stats.predicate_pairs<<",\"interval_pairs\":"<<stats.interval_pairs<<",\"exact_pairs\":"<<stats.exact_pairs<<",\"exact_pair_fraction\":"<<(stats.predicate_pairs?(double)stats.exact_pairs/stats.predicate_pairs:0.)<<",\"exact_coarse_orientations\":"<<stats.exact_coarse_orientations<<"},\"timing\":{\"coarse_read_seconds\":"<<read_seconds<<",\"index_prepare_seconds\":"<<index_seconds<<",\"fine_read_classify_and_write_seconds\":"<<elapsed(scan_begin)<<",\"total_seconds\":"<<elapsed(begin)<<"},\"max_rss_bytes\":"<<(std::uint64_t)usage.ru_maxrss*1024<<",\"actual_netcdf\":{\"dladdr_path\":"<<quote(library.dli_fname)<<",\"version\":"<<quote(nc_inq_libvers())<<"},\"reader_handles_closed\":true,\"native_projection_point_identity_compared\":false,\"pde_qualified\":false,\"performance_qualified\":false}\n";return out.str();
}
} // namespace gc
int main(int argc,char**argv){std::filesystem::path output;bool owned=false;try{auto args=gc::arguments(argc,argv);output=args.output;gc::require(!std::filesystem::exists(output)&&std::filesystem::create_directories(output),"fresh_output_directory_required");owned=true;const auto value=gc::run(args);gc::fresh_json(output/"result.json",value);std::cout<<"CONTAINMENT_COMPLETE result="<<(output/"result.json")<<'\n';return 0;}catch(const std::exception&e){std::cerr<<"containment_error="<<e.what()<<'\n';if(owned&&!output.empty()&&std::filesystem::is_directory(output)&&!std::filesystem::exists(output/"failure.json"))try{gc::fresh_json(output/"failure.json","{\"schema_version\":1,\"kind\":\"ns_exo_global_containment_failure\",\"passed\":false,\"error\":"+gc::quote(e.what())+",\"partial_retained\":true}\n");}catch(...){}return 1;}}
