#include "containment_geometry.hxx"
#include <chrono>
#include <iomanip>
#include <iostream>
#include <string>
using namespace ddconf_containment;
int main(){
  try{
    machine_contract();std::size_t cases;require((bool)(std::cin>>cases)&&cases<=1000,"fixture_case_count");std::cout<<std::setprecision(17)<<"{\"kind\":\"ns_exo_containment_geometry_fixture\",\"cases\":[";
    for(std::size_t run=0;run<cases;++run){
      std::size_t nc,np;require((bool)(std::cin>>nc>>np)&&nc&&np&&nc<=2000&&np<=100000&&nc*np<=1000000,"fixture_size_bound");std::vector<Vertices> cells(nc);std::vector<Point> points(np);for(auto&v:cells)for(auto&p:v)for(double&x:p)require((bool)(std::cin>>x),"fixture_coordinate_parse");for(auto&p:points)for(double&x:p)require((bool)(std::cin>>x),"fixture_coordinate_parse");
      Stats construction,indexed,all;const auto begin=std::chrono::steady_clock::now();Index index(cells,construction,2);std::vector<unsigned> imask,amask;for(const auto&p:points){imask.push_back(index.membership(p,indexed));amask.push_back(index.membership(p,all,true));}
      if(run)std::cout<<',';
      std::cout<<"{\"cells\":"<<nc<<",\"points\":"<<np<<",\"indexed\":[";for(std::size_t i=0;i<np;++i){if(i)std::cout<<',';std::cout<<imask[i];}std::cout<<"],\"all_pairs\":[";for(std::size_t i=0;i<np;++i){if(i)std::cout<<',';std::cout<<amask[i];}std::cout<<"],\"indexed_predicate_pairs\":"<<indexed.predicate_pairs<<",\"indexed_exact_pairs\":"<<indexed.exact_pairs<<",\"all_predicate_pairs\":"<<all.predicate_pairs<<",\"all_exact_pairs\":"<<all.exact_pairs<<",\"exact_coarse_orientations\":"<<construction.exact_coarse_orientations<<",\"native_seconds\":"<<std::chrono::duration<double>(std::chrono::steady_clock::now()-begin).count()<<'}';
    }
    std::cout<<"]}\n";return 0;
  }catch(const std::exception&e){std::cerr<<"containment_fixture_error="<<e.what()<<'\n';return 1;}
}
