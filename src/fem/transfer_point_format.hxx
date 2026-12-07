#pragma once

#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <stdexcept>

/* Diagnostic only: complete original coordinates, no probabilistic key.
   All integers and IEEE binary64 scalars are little-endian. */
namespace transfer_point_format {
constexpr unsigned bytes = 48;
constexpr const char *contract = "ns-exo-transfer-point-v1";
using Record = std::array<unsigned char,bytes>;
inline void U32(Record& r, unsigned p, std::uint32_t value)
{ for(unsigned i=0;i<4;++i) r[p+i]=(unsigned char)(value>>(8*i)); }
inline std::uint32_t ReadU32(const Record& r,unsigned p)
{ std::uint32_t value=0;for(unsigned i=0;i<4;++i)value|=std::uint32_t(r[p+i])<<(8*i);return value; }
inline void Real(Record& r,unsigned p,double value)
{
  static_assert(sizeof(double)==8,"binary64 required");
  if(!std::isfinite(value))throw std::runtime_error("nonfinite transfer point scalar");
  if(value==0)value=0; // only +/-0 normalization
  std::uint64_t bits;std::memcpy(&bits,&value,8);
  for(unsigned i=0;i<8;++i)r[p+i]=(unsigned char)(bits>>(8*i));
}
inline double ReadReal(const Record& r,unsigned p)
{
  std::uint64_t bits=0;for(unsigned i=0;i<8;++i)bits|=std::uint64_t(r[p+i])<<(8*i);
  double value;std::memcpy(&value,&bits,8);return value;
}
inline Record Pack(const double xyz[3],double displacement,std::int32_t sourceRank,std::uint32_t queries,
                   unsigned char freeMask,unsigned char zeroMask,unsigned char constrainedMask,
                   unsigned char zeroWeightMask,unsigned char unexplainedMask,unsigned char flags)
{
  Record r{};for(unsigned i=0;i<3;++i)Real(r,8*i,xyz[i]);Real(r,24,displacement);
  U32(r,32,static_cast<std::uint32_t>(sourceRank));U32(r,36,queries);
  r[40]=freeMask;r[41]=zeroMask;r[42]=constrainedMask;r[43]=zeroWeightMask;r[44]=unexplainedMask;r[45]=flags;
  return r;
}
} // namespace transfer_point_format
