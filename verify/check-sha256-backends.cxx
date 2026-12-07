// Compile without extra flags for portable, or with DDCONF_SHA256_OPENSSL=1
// and -lcrypto -ldl for EVP. This program does not read a mesh or call MPI.
#include "../experiments/ddconf/mesh_stream_sha256.hxx"
#include <iostream>
#include <stdexcept>
#include <vector>
#include <utility>

static void Check(bool okay,const char *message){if(!okay)throw std::runtime_error(message);}
template<class H>static std::string Digest(const std::vector<unsigned char>&data,std::size_t chunk)
{
  H hash;hash.Update(nullptr,0);
  for(std::size_t first=0;first<data.size();first+=chunk) {
    hash.Update(data.data()+first,std::min(chunk,data.size()-first));
    auto saved=hash.HexDigest();Check(saved==hash.HexDigest(),"Final changed incremental state");
  }
  return hash.HexDigest();
}
int main()
{
  try {
    using ddconf_stream::Sha256;
    using ddconf_stream::PortableSha256;
    Sha256 empty;Check(empty.HexDigest()=="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","Empty FIPS vector");
    Sha256 a;a.Update("abc",3);Check(a.HexDigest()=="ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad","abc FIPS vector");
    Sha256 branch(a);a.Update("def",3);branch.Update("ghi",3);
    Check(a.HexDigest()=="bef57ec7f53a6d40beb640a780a639c83bc29ac8a9816f1fc6c5c6dcd93c4721","Final + continuation");
    PortableSha256 ref;ref.Update("abcghi",6);Check(branch.HexDigest()==ref.HexDigest(),"Copy is not independent");
    Sha256 assigned;assigned=a;assigned=assigned;Check(assigned.HexDigest()==a.HexDigest(),"Copy/self assignment");
    assigned.Update("x",1);Check(assigned.HexDigest()!=a.HexDigest(),"Assigned context aliases source");
    Sha256 moved(std::move(branch));Check(moved.HexDigest()==ref.HexDigest(),"Move construction");
    branch=std::move(moved);Check(branch.HexDigest()==ref.HexDigest(),"Move assignment");
    for(std::size_t size:{0,1,3,55,56,63,64,65,104,119,120,127,128,129,1025}) {
      std::vector<unsigned char> data(size);for(std::size_t i=0;i<size;++i)data[i]=unsigned((i*37+11)&255);
      const auto expected=Digest<PortableSha256>(data,std::max<std::size_t>(size,1));
      for(std::size_t chunk:{1,7,63,64,65,104,120,128,65536})Check(Digest<Sha256>(data,chunk)==expected,"Padding/fragmentation mismatch");
    }
    const std::vector<unsigned char> million(1000000,'a');
    // Whole and unaligned updates; no per-byte Final loop on this large vector.
    for(std::size_t chunk:{63,104,120,128,65536}) {
      Sha256 hash;for(std::size_t i=0;i<million.size();i+=chunk)hash.Update(million.data()+i,std::min(chunk,million.size()-i));
      Check(hash.HexDigest()=="cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0","Million-a FIPS vector");
    }
    std::cout<<"{\"passed\":true,\"golden_vectors_passed\":true,\"sha256_backend\":\""<<ddconf_stream::Sha256BackendName()
             <<"\",\"sha256_provider_version\":\""<<ddconf_stream::Sha256ProviderVersion()<<"\",\"actual_libcrypto\":"<<ddconf_stream::Sha256RuntimeIdentityJson()<<"}\n";
    return 0;
  }catch(const std::exception &error){std::cerr<<error.what()<<'\n';return 1;}
}
