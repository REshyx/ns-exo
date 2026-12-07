#ifndef DDCONF_MESH_STREAM_SHA256_HXX
#define DDCONF_MESH_STREAM_SHA256_HXX
// Incremental SHA-256 for artifact identity only. Mesh equality uses full bytes.
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <iomanip>
#include <sstream>
#include <string>
#ifdef DDCONF_SHA256_OPENSSL
#include <openssl/evp.h>
#include <openssl/crypto.h>
#include <dlfcn.h>
#include <limits.h>
#include <cstdlib>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <utility>
#endif

namespace ddconf_stream {
class PortableSha256 {
  std::array<std::uint32_t, 8> h{{0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19}};
  std::array<unsigned char, 64> buffer{};
  std::uint64_t bytes = 0;
  std::size_t pending = 0;
  static std::uint32_t R(std::uint32_t x, unsigned n) { return (x >> n) | (x << (32-n)); }
  void Block(const unsigned char *p) {
    static constexpr std::uint32_t k[64] = {
      0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
      0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
      0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
      0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
      0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
      0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
      0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
      0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
    std::uint32_t w[64];
    for (unsigned i=0;i<16;++i) w[i] = (std::uint32_t(p[4*i])<<24)|(std::uint32_t(p[4*i+1])<<16)|(std::uint32_t(p[4*i+2])<<8)|p[4*i+3];
    for (unsigned i=16;i<64;++i) {
      const auto a=w[i-15], b=w[i-2];
      w[i]=w[i-16]+(R(a,7)^R(a,18)^(a>>3))+w[i-7]+(R(b,17)^R(b,19)^(b>>10));
    }
    auto a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],v=h[7];
    for (unsigned i=0;i<64;++i) {
      const auto t1=v+(R(e,6)^R(e,11)^R(e,25))+((e&f)^((~e)&g))+k[i]+w[i];
      const auto t2=(R(a,2)^R(a,13)^R(a,22))+((a&b)^(a&c)^(b&c));
      v=g;g=f;f=e;e=d+t1;d=c;c=b;b=a;a=t1+t2;
    }
    h[0]+=a;h[1]+=b;h[2]+=c;h[3]+=d;h[4]+=e;h[5]+=f;h[6]+=g;h[7]+=v;
  }
public:
  void Update(const void *data, std::size_t n) {
    const auto *p=static_cast<const unsigned char *>(data);
    bytes+=n;
    while (n) {
      const auto count=std::min(n,buffer.size()-pending);
      std::memcpy(buffer.data()+pending,p,count);pending+=count;p+=count;n-=count;
      if (pending==buffer.size()) { Block(buffer.data());pending=0; }
    }
  }
  std::string HexDigest() const {
    PortableSha256 copy=*this;
    const std::uint64_t bits=bytes*8;
    const unsigned char marker=128,zero=0;
    copy.Update(&marker,1);
    while (copy.pending!=56) copy.Update(&zero,1);
    unsigned char length[8];
    for (unsigned i=0;i<8;++i) length[i]=static_cast<unsigned char>(bits>>(56-8*i));
    copy.Update(length,8);
    std::ostringstream out;
    for (auto value:copy.h) out<<std::hex<<std::setw(8)<<std::setfill('0')<<value;
    return out.str();
  }
};

#ifdef DDCONF_SHA256_OPENSSL
class Sha256 {
  using Context=std::unique_ptr<EVP_MD_CTX,decltype(&EVP_MD_CTX_free)>;
  Context context{nullptr,EVP_MD_CTX_free};
  static void Check(bool okay,const char *message) {if(!okay)throw std::runtime_error(message);}
public:
  Sha256():context(EVP_MD_CTX_new(),EVP_MD_CTX_free) {
    Check(bool(context)&&EVP_DigestInit_ex(context.get(),EVP_sha256(),nullptr)==1,"SHA256 EVP initialization failed");
  }
  Sha256(const Sha256 &other):context(EVP_MD_CTX_new(),EVP_MD_CTX_free) {
    Check(bool(context)&&bool(other.context)&&EVP_MD_CTX_copy_ex(context.get(),other.context.get())==1,"SHA256 EVP context copy failed");
  }
  Sha256(Sha256 &&other)noexcept:context(std::move(other.context)) {}
  Sha256 &operator=(Sha256 other) {context.swap(other.context);return *this;}
  void Update(const void *data,std::size_t n) {
    Check(bool(context),"SHA256 EVP update on a moved context");
    if(n)Check(data&&EVP_DigestUpdate(context.get(),data,n)==1,"SHA256 EVP update failed");
  }
  std::string HexDigest()const {
    Sha256 copy(*this);
    unsigned char digest[EVP_MAX_MD_SIZE];unsigned size=0;
    Check(EVP_DigestFinal_ex(copy.context.get(),digest,&size)==1&&size==32,"SHA256 EVP finalization failed");
    std::ostringstream out;
    for(unsigned i=0;i<size;++i)out<<std::hex<<std::setw(2)<<std::setfill('0')<<unsigned(digest[i]);
    return out.str();
  }
};
inline const char *Sha256BackendName(){return "openssl-evp";}
inline const char *Sha256ProviderVersion(){return OpenSSL_version(OPENSSL_VERSION);}
inline std::string Sha256IdentityQuote(const std::string &text) {
  std::ostringstream out;out<<'"';
  for(unsigned char c:text) {
    if(c=='"'||c=='\\')out<<'\\'<<c;
    else if(c<32)out<<"\\u"<<std::hex<<std::setw(4)<<std::setfill('0')<<unsigned(c)<<std::dec;
    else out<<c;
  }
  out<<'"';return out.str();
}
// Fingerprint the provider actually loaded in this process, not a prefix guess.
// Cached once per process; the only extra data read is the small library file.
inline std::string Sha256RuntimeIdentityJson() {
  static const std::string identity=[]() {
    Dl_info info{};
    void *symbol=dlsym(RTLD_DEFAULT,"EVP_DigestUpdate");
    if(!symbol||!dladdr(symbol,&info)||!info.dli_fname)throw std::runtime_error("Cannot locate loaded SHA256 EVP provider");
    char resolved[PATH_MAX];
    if(!realpath(info.dli_fname,resolved))throw std::runtime_error("Cannot resolve loaded libcrypto path");
    std::ifstream file(resolved,std::ios::binary);
    if(!file)throw std::runtime_error("Cannot read loaded libcrypto identity");
    Sha256 sha;std::array<char,65536> buffer;std::uint64_t bytes=0;
    while(file) {
      file.read(buffer.data(),buffer.size());const auto n=file.gcount();
      if(n>0) {
        bytes+=std::uint64_t(n);
        if(bytes>256ULL*1024*1024)throw std::runtime_error("Loaded libcrypto exceeds the 256MiB identity read bound");
        sha.Update(buffer.data(),std::size_t(n));
      }
    }
    if(!file.eof())throw std::runtime_error("Loaded libcrypto identity read failed");
    std::ostringstream out;
    out<<"{\"exists\":true,\"path\":"<<Sha256IdentityQuote(info.dli_fname)<<",\"resolved_path\":"<<Sha256IdentityQuote(resolved)
       <<",\"bytes\":"<<bytes<<",\"sha256\":"<<Sha256IdentityQuote(sha.HexDigest())<<",\"source\":\"dladdr\",\"provider_version\":"<<Sha256IdentityQuote(Sha256ProviderVersion())<<'}';
    return out.str();
  }();
  return identity;
}
#else
using Sha256=PortableSha256;
inline const char *Sha256BackendName(){return "portable";}
inline const char *Sha256ProviderVersion(){return "portable-header";}
inline std::string Sha256RuntimeIdentityJson(){return "null";}
#endif
} // namespace ddconf_stream
#endif
