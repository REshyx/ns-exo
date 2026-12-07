// Pure standard C++ fixture: no PETSc or MPI initialization.
#include "../experiments/ddconf/mesh_stream_format.hxx"
#include "../experiments/ddconf/mesh_stream_sha256.hxx"
#include <iostream>
#include <stdexcept>

int main()
{
  using namespace ddconf_stream;
  auto require=[](bool okay){if(!okay)throw std::runtime_error("producer fixture failed");};
  Sha256 empty;
  require(empty.HexDigest()=="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
  Sha256 abc;abc.Update("a",1);abc.Update("bc",2);
  require(abc.HexDigest()=="ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  require(abc.HexDigest()==abc.HexDigest());
  Sha256 million;
  const std::string chunk(1000,'a');
  for(int i=0;i<1000;++i)million.Update(chunk.data(),chunk.size());
  require(million.HexDigest()=="cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0");
  const auto key=PackKey(3,{{0,0,-0.0},{1,0,0},{0,1,0},{0,0,1}});
  const auto permutation=PackKey(3,{{0,0,1},{0,1,0},{1,0,0},{0,0,0}});
  require(key==permutation && ReadKey(key).size()==4);
  const auto face=PackKey(2,{{0,0,0},{1,0,0},{0,1,0}});
  const auto incidence=PackIncidence(face,{0,0,1});
  require(ReadOpposite(incidence)==Point{0,0,1});
  const auto label=PackLabel(face,1,-7);
  require(ReadLabelIndex(label)==1 && ReadLabelValue(label)==-7);
  Sha256 full,split;
  full.Update(incidence.data(),incidence.size());full.Update(label.data(),label.size());
  for(auto byte:incidence)split.Update(&byte,1);
  for(auto byte:label)split.Update(&byte,1);
  require(full.HexDigest()==split.HexDigest());
  auto invalid=face;invalid[1]=1;
  try{ReadKey(invalid);return 3;}catch(const std::runtime_error&){}
  std::cout<<"PASS streaming producer: FIPS SHA vectors, split chunks, complete LE records, signed zero and padding\n";
}
