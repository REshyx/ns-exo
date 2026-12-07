#ifndef DDCONF_MESH_STREAM_FORMAT_HXX
#define DDCONF_MESH_STREAM_FORMAT_HXX

// ddconf-mesh-stream-v1: canonical *complete* binary keys, never digest keys.
// Every byte is specified; numeric lexicographic ordering sorts each key's
// vertices, while external sorting compares complete record bytes.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <initializer_list>
#include <stdexcept>
#include <string>
#include <vector>

namespace ddconf_stream {
inline constexpr const char *contract = "ddconf-mesh-stream-v1";
inline constexpr std::size_t key_bytes = 104;
inline constexpr std::size_t incidence_bytes = 128;
inline constexpr std::size_t label_bytes = 120;
using Point = std::array<double, 3>;
using Key = std::array<unsigned char, key_bytes>;
using Incidence = std::array<unsigned char, incidence_bytes>;
using Label = std::array<unsigned char, label_bytes>;
static_assert(sizeof(double) == 8 && std::numeric_limits<double>::is_iec559,
              "IEEE-754 binary64 is required");

inline void Require(bool condition, const std::string &message) {
  if (!condition) throw std::runtime_error(message);
}
// Literal diagnostics must not construct/allocate std::string on the valid
// path. The string overload remains available for dynamic failure context.
inline void Require(bool condition, const char *message) {
  if (!condition) throw std::runtime_error(message);
}
inline void PutU64(unsigned char *p, std::uint64_t value) {
  for (unsigned i = 0; i < 8; ++i) p[i] = static_cast<unsigned char>(value >> (8 * i));
}
inline std::uint64_t GetU64(const unsigned char *p) {
  std::uint64_t value = 0;
  for (unsigned i = 0; i < 8; ++i) value |= std::uint64_t(p[i]) << (8 * i);
  return value;
}
inline void PutU32(unsigned char *p, std::uint32_t value) {
  for (unsigned i = 0; i < 4; ++i) p[i] = static_cast<unsigned char>(value >> (8 * i));
}
inline std::uint32_t GetU32(const unsigned char *p) {
  std::uint32_t value = 0;
  for (unsigned i = 0; i < 4; ++i) value |= std::uint32_t(p[i]) << (8 * i);
  return value;
}
inline void PutDouble(unsigned char *p, double value) {
  Require(std::isfinite(value), "Nonfinite mesh-stream coordinate");
  if (value == 0.0) value = 0.0; // signed zero is the only normalization.
  std::uint64_t bits;
  std::memcpy(&bits, &value, sizeof(bits));
  PutU64(p, bits);
}
inline double GetDouble(const unsigned char *p) {
  auto bits = GetU64(p);
  double value;
  std::memcpy(&value, &bits, sizeof(value));
  Require(std::isfinite(value) && !(value == 0.0 && std::signbit(value)),
          "Nonfinite or noncanonical signed-zero coordinate");
  return value;
}
inline Key PackKey(unsigned depth, std::vector<Point> vertices) {
  Require(depth <= 3 && vertices.size() == depth + 1,
          "Only complete simplicial POINT/SEGMENT/TRIANGLE/TETRAHEDRON keys are supported");
  for (auto &p : vertices) for (double &x : p) {
    Require(std::isfinite(x), "Nonfinite mesh-stream vertex");
    if (x == 0.0) x = 0.0;
  }
  std::sort(vertices.begin(), vertices.end());
  Require(std::adjacent_find(vertices.begin(), vertices.end()) == vertices.end(),
          "Repeated coordinate within a simplex");
  Key key{};
  key[0] = static_cast<unsigned char>(depth);
  for (std::size_t i = 0; i < vertices.size(); ++i)
    for (unsigned d = 0; d < 3; ++d) PutDouble(key.data() + 8 + 24 * i + 8 * d, vertices[i][d]);
  return key;
}
// A bounded initializer-list construction avoids an allocation for the common
// one-to-four vertex writer calls. It performs exactly the same normalization,
// order and duplicate checks as the vector API above.
inline Key PackKey(unsigned depth, std::initializer_list<Point> input) {
  Require(depth <= 3 && input.size() == depth + 1,
          "Only complete simplicial POINT/SEGMENT/TRIANGLE/TETRAHEDRON keys are supported");
  std::array<Point,4> vertices{};
  std::copy(input.begin(), input.end(), vertices.begin());
  for(unsigned i=0;i<=depth;++i)for(double &x:vertices[i]){
    Require(std::isfinite(x), "Nonfinite mesh-stream vertex");
    if(x==0.0)x=0.0;
  }
  std::sort(vertices.begin(),vertices.begin()+depth+1);
  for(unsigned i=1;i<=depth;++i)Require(vertices[i-1]!=vertices[i], "Repeated coordinate within a simplex");
  Key key{};key[0]=static_cast<unsigned char>(depth);
  for(unsigned i=0;i<=depth;++i)for(unsigned d=0;d<3;++d)PutDouble(key.data()+8+24*i+8*d,vertices[i][d]);
  return key;
}
struct DecodedKey {
  unsigned depth;
  std::array<Point,4> vertices;
};
inline DecodedKey DecodeKeyFixed(const Key &key) {
  Require(key[0]<=3,"Invalid mesh-stream depth");
  for(unsigned i=1;i<8;++i)Require(key[i]==0,"Noncanonical mesh-stream key reserved bytes");
  DecodedKey decoded{};decoded.depth=key[0];
  for(unsigned i=0;i<=decoded.depth;++i){
    for(unsigned d=0;d<3;++d)decoded.vertices[i][d]=GetDouble(key.data()+8+24*i+8*d);
    // Strict numeric lexicographic order checks canonical order and duplicate
    // physical vertices directly; no normalization/re-sort is needed to verify.
    if(i)Require(decoded.vertices[i-1]<decoded.vertices[i],"Noncanonical mesh-stream key order or repeated vertex");
  }
  for(unsigned i=8+24*(decoded.depth+1);i<key_bytes;++i)
    Require(key[i]==0,"Noncanonical mesh-stream key padding");
  return decoded;
}
inline std::vector<Point> ReadKey(const Key &key) {
  const auto decoded=DecodeKeyFixed(key);
  return {decoded.vertices.begin(),decoded.vertices.begin()+decoded.depth+1};
}
template<std::size_t N> inline Key RecordKey(const std::array<unsigned char, N> &record) {
  static_assert(N >= key_bytes, "Record is shorter than a key");
  Key key{};
  std::copy_n(record.begin(), key_bytes, key.begin());
  return key;
}
inline Incidence PackIncidence(const Key &face, const Point &opposite) {
  Require(face[0] == 2, "Cell-face incidence requires a triangle key");
  const auto decoded = DecodeKeyFixed(face);
  Require(std::find(decoded.vertices.begin(), decoded.vertices.begin()+3, opposite) == decoded.vertices.begin()+3,
          "Cell-face opposite vertex belongs to the face");
  Incidence record{};
  std::copy(face.begin(), face.end(), record.begin());
  for (unsigned d = 0; d < 3; ++d) PutDouble(record.data() + key_bytes + 8 * d, opposite[d]);
  return record;
}
inline Point ReadOpposite(const Incidence &record) {
  const auto face=DecodeKeyFixed(RecordKey(record));
  Require(face.depth==2,"Cell-face incidence requires a triangle key");
  Point point{};
  for (unsigned d = 0; d < 3; ++d) point[d] = GetDouble(record.data() + key_bytes + 8 * d);
  Require(std::find(face.vertices.begin(),face.vertices.begin()+3,point)==face.vertices.begin()+3,
          "Cell-face opposite vertex belongs to the face");
  return point;
}
inline Label PackLabel(const Key &key, std::uint32_t index, std::int64_t value) {
  DecodeKeyFixed(key);
  Label record{};
  std::copy(key.begin(), key.end(), record.begin());
  PutU32(record.data() + key_bytes, index);
  std::uint64_t bits;
  std::memcpy(&bits, &value, sizeof(bits));
  PutU64(record.data() + key_bytes + 8, bits);
  return record;
}
inline std::uint32_t ReadLabelIndex(const Label &record) {
  for (unsigned i = 4; i < 8; ++i)
    Require(record[key_bytes + i] == 0, "Nonzero reserved label byte");
  return GetU32(record.data() + key_bytes);
}
inline std::int64_t ReadLabelValue(const Label &record) {
  auto bits = GetU64(record.data() + key_bytes + 8);
  std::int64_t value;
  std::memcpy(&value, &bits, sizeof(value));
  return value;
}
inline double Determinant(const Point &a, const Point &b, const Point &c, const Point &d) {
  const Point x{b[0]-a[0], b[1]-a[1], b[2]-a[2]};
  const Point y{c[0]-a[0], c[1]-a[1], c[2]-a[2]};
  const Point z{d[0]-a[0], d[1]-a[1], d[2]-a[2]};
  return x[0]*(y[1]*z[2]-y[2]*z[1]) - x[1]*(y[0]*z[2]-y[2]*z[0]) + x[2]*(y[0]*z[1]-y[1]*z[0]);
}
// Used only for deterministic partitioning. Evidence comparisons retain and
// compare all record bytes; no collision assumption is used for equality.
template<std::size_t N> inline std::uint64_t RoutingHash(const std::array<unsigned char, N> &record) {
  std::uint64_t value = 14695981039346656037ULL;
  for (unsigned char byte : record) { value ^= byte; value *= 1099511628211ULL; }
  return value;
}
} // namespace ddconf_stream
#endif
