// Standalone, one-level TET4 red refinement. No PETSc DM or solver is created.
#include <netcdf.h>
#include <algorithm>
#include <array>
#include <cerrno>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <numeric>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
#include <fcntl.h>
#include <unistd.h>

namespace {
using U = std::uint64_t;
using Tet = std::array<int, 4>;
using Point = std::array<double, 3>;
const int faces[4][3] = {{0, 1, 3}, {1, 2, 3}, {0, 3, 2}, {0, 2, 1}};
const int pairs[6][2] = {{0, 1}, {0, 2}, {0, 3}, {1, 2}, {1, 3}, {2, 3}};

void require(bool ok, const std::string &s) { if (!ok) throw std::runtime_error(s); }
void check(int rc, const std::string &s) { require(rc == NC_NOERR, s + ": " + nc_strerror(rc)); }
U mul(U a, U b) { require(!b || a <= std::numeric_limits<U>::max() / b, "Integer overflow"); return a * b; }
U add(U a, U b) { require(a <= std::numeric_limits<U>::max() - b, "Integer overflow"); return a + b; }
std::string quote(const std::string &s) {
  std::ostringstream o; o << '"';
  for (unsigned char c : s) {
    if (c == '"' || c == '\\') o << '\\' << c;
    else if (c < 32) o << "\\u" << std::hex << std::setw(4) << std::setfill('0') << int(c) << std::dec;
    else o << c;
  }
  return o.str() + '"';
}
std::string strings(const std::vector<std::string> &v) {
  std::string s = "["; for (std::size_t i = 0; i < v.size(); ++i) s += (i ? "," : "") + quote(v[i]); return s + "]";
}
void exclusive_text(const std::string &path, const std::string &s) {
  int fd = open(path.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0644);
  require(fd >= 0, "Cannot create fresh report " + path + ": " + std::strerror(errno));
  std::size_t done = 0;
  while (done < s.size()) {
    ssize_t n = write(fd, s.data() + done, s.size() - done);
    if (n <= 0) { close(fd); throw std::runtime_error("Report write failed"); }
    done += std::size_t(n);
  }
  require(close(fd) == 0, "Report close failed");
}
struct File {
  int id = -1;
  explicit File(const std::string &path) { check(nc_open(path.c_str(), NC_NOWRITE, &id), "Read-only open " + path); }
  File() = default;
  ~File() { if (id >= 0) nc_close(id); }
  void close() { int old = id; id = -1; check(nc_close(old), "Close NetCDF"); }
  File(const File &) = delete; File &operator=(const File &) = delete;
  int var(const std::string &s, bool optional = false) const {
    int v; int rc = nc_inq_varid(id, s.c_str(), &v); if (rc == NC_ENOTVAR && optional) return -1;
    check(rc, "Variable " + s); return v;
  }
  U dim(const std::string &s, bool optional = false) const {
    int d; int rc = nc_inq_dimid(id, s.c_str(), &d); if (rc == NC_EBADDIM && optional) return 0;
    check(rc, "Dimension " + s); std::size_t n; check(nc_inq_dimlen(id, d, &n), s); return n;
  }
  std::vector<U> shape(int v) const {
    int n; check(nc_inq_varndims(id, v, &n), "Variable rank"); require(n <= 8, "Unsupported variable rank");
    int dims[8]; check(nc_inq_vardimid(id, v, dims), "Variable dimensions");
    std::vector<U> r; for (int i = 0; i < n; ++i) { std::size_t x; check(nc_inq_dimlen(id, dims[i], &x), "Dimension length"); r.push_back(x); } return r;
  }
  std::string att(int v, const std::string &s) const {
    std::size_t n; int rc = nc_inq_attlen(id, v, s.c_str(), &n); if (rc == NC_ENOTATT) return "";
    check(rc, s); require(n <= 1048576, "Oversize text attribute"); if (!n) return ""; std::string r(n, '\0');
    check(nc_get_att_text(id, v, s.c_str(), &r[0]), s); while (!r.empty() && (r.back() == '\0' || r.back() == ' ')) r.pop_back(); return r;
  }
  std::vector<std::string> names(const std::string &s, U expected, const std::string &fallback) const {
    int v = var(s, true); std::vector<std::string> r;
    if (v < 0) { for (U i = 0; i < expected; ++i) r.push_back(fallback + std::to_string(i + 1)); return r; }
    auto dims = shape(v); require(dims.size() == 2 && dims[0] == expected && dims[1] <= 257, "Invalid names " + s);
    std::vector<char> data(mul(dims[0], dims[1])); check(nc_get_var_text(id, v, data.data()), s);
    for (U i = 0; i < expected; ++i) {
      std::string x(data.data() + i * dims[1], std::size_t(dims[1])); x = x.substr(0, x.find('\0'));
      while (!x.empty() && x.back() == ' ') x.pop_back();
      require(!x.empty(), "Empty name in " + s); r.push_back(x);
    }
    require(std::set<std::string>(r.begin(), r.end()).size() == r.size(), "Duplicate names in " + s); return r;
  }
  std::vector<int> ids(const std::string &s, U expected) const {
    int v = var(s, true); std::vector<int> r(expected);
    if (v < 0) std::iota(r.begin(), r.end(), 1);
    else { require(shape(v) == std::vector<U>{expected}, "Invalid ID shape " + s); check(nc_get_var_int(id, v, r.data()), s); }
    require(std::set<int>(r.begin(), r.end()).size() == r.size(), "Duplicate IDs " + s);
    for (int x : r) require(x > 0, "Nonpositive ID " + s);
    return r;
  }
  void ints(int v, U offset, U n, int *data, U columns = 0) const {
    std::size_t start[2] = {std::size_t(offset), 0}, count[2] = {std::size_t(n), std::size_t(columns)};
    check(nc_get_vara_int(id, v, start, count, data), "Read integer slice");
  }
};
struct Block { int id, input, output = -1; U n, begin; std::string name; };
struct Side { int id, output_elem = -1, output_side = -1; U n; std::string name; std::vector<int> elem, face; };
struct Ref { int parent, set, row, face; };
static_assert(sizeof(int) == 4 && sizeof(Point) == 24 && sizeof(Ref) == 16, "Memory model requires int32 and packed three doubles/four ints");
struct Options {
  std::string input, output, report, unit, protected_file;
  std::vector<std::string> fields;
  U chunk = 65536, memory_mb = 0;
  bool plan = false, canonicalize = false;
};
Options options(int argc, char **argv) {
  Options r;
  for (int i = 1; i < argc; ++i) {
    std::string key = argv[i];
    if (key == "--plan") { r.plan = true; continue; }
    if (key == "--canonicalize-runtime-nonfinite") { r.canonicalize = true; continue; }
    require(i + 1 < argc, "Missing option value for " + key); std::string v = argv[++i];
    if (key == "--input") r.input = v; else if (key == "--output") r.output = v;
    else if (key == "--report") r.report = v; else if (key == "--field") r.fields.push_back(v);
    else if (key == "--unit") r.unit = v;
    else if (key == "--protected-inlet-nodes") r.protected_file = v;
    else if (key == "--chunk-cells" || key == "--max-working-mb") {
      std::size_t end = 0; U n = std::stoull(v, &end); require(end == v.size() && !v.empty() && v[0] != '-', "Invalid positive count");
      if (key == "--chunk-cells") r.chunk = n; else r.memory_mb = n;
    } else throw std::runtime_error("Unknown option " + key);
  }
  require(!r.input.empty() && !r.unit.empty(), "--input and --unit required");
  require(r.fields.size() == 3 && std::set<std::string>(r.fields.begin(), r.fields.end()).size() == 3, "Exactly three distinct --field values required");
  require(r.chunk > 0 && r.chunk <= 1048576, "--chunk-cells must be 1..1048576");
  require(r.plan || (!r.output.empty() && r.memory_mb), "Refinement requires fresh --output and --max-working-mb");
  require(r.plan || !r.canonicalize || !r.protected_file.empty(), "Runtime-zero mode requires explicitly protected source inlet nodes");
  require(r.canonicalize || r.protected_file.empty(), "Protected nodes are only an argument for explicit runtime-zero mode");
  return r;
}
struct Mesh {
  File in;
  U nodes, tets, nside = 0, node_sets, side_fields;
  int coord[3], compact_coord = -1;
  std::vector<Block> blocks;
  std::vector<Side> sides;
  std::vector<int> field_vars;
  std::vector<int> field_indices;
  int compact_field = -1;
  std::vector<std::string> field_names, omitted;
  std::vector<std::string> omitted_attributes;
  std::set<std::string> kept;
  explicit Mesh(const Options &o) : in(o.input) {
    require(in.dim("num_dim") == 3, "Only 3D supported"); nodes = in.dim("num_nodes"); tets = in.dim("num_elem");
    require(nodes > 0 && tets > 0 && nodes < U(INT32_MAX) && mul(tets, 8) <= U(INT32_MAX), "Counts exceed current solver int32 range");
    U nb = in.dim("num_el_blk"), ns = in.dim("num_side_sets");
    require(nb > 0 && nb <= 10000 && ns > 0 && ns <= 10000, "Unsupported block/side-set count");
    auto bids = in.ids("eb_prop1", nb), sids = in.ids("ss_prop1", ns);
    auto bnames = in.names("eb_names", nb, "block"), snames = in.names("ss_names", ns, "side");
    for (const auto &entry : std::vector<std::pair<std::string, U>>{{"eb_status", nb}, {"ss_status", ns}}) {
      int v = in.var(entry.first, true);
      if (v >= 0) { require(in.shape(v) == std::vector<U>{entry.second}, "Status shape"); std::vector<int> flags(entry.second); check(nc_get_var_int(in.id, v, flags.data()), entry.first); for (int x : flags) require(x == 1, "Inactive block/SideSet unsupported"); }
    }
    U begin = 0;
    for (U i = 0; i < nb; ++i) {
      std::string k = std::to_string(i + 1); U n = in.dim("num_el_in_blk" + k);
      require(n && in.dim("num_nod_per_el" + k) == 4, "Only nonempty TET4 blocks supported"); int v = in.var("connect" + k);
      auto type = in.att(v, "elem_type"); require(type == "TET4" || type == "TETRA4" || type == "TETRA", "Block is not TET4");
      require(in.shape(v) == std::vector<U>{n, 4}, "Connectivity shape");
      blocks.push_back(Block{bids[i], v, -1, n, begin, bnames[i]}); begin = add(begin, n); kept.insert("connect" + k);
    }
    require(begin == tets, "Block totals differ from num_elem");
    for (U i = 0; i < ns; ++i) {
      std::string k = std::to_string(i + 1); U n = in.dim("num_side_ss" + k);
      require(n > 0 && mul(n, 4) <= U(INT32_MAX), "Empty/oversize SideSet unsupported");
      require(in.shape(in.var("elem_ss" + k)) == std::vector<U>{n} && in.shape(in.var("side_ss" + k)) == std::vector<U>{n}, "SideSet shape");
      sides.push_back(Side{sids[i], -1, -1, n, snames[i], {}, {}}); nside = add(nside, n);
      kept.insert("elem_ss" + k); kept.insert("side_ss" + k);
    }
    require(nside <= U(INT32_MAX), "Oversize total side count");
    compact_coord = in.var("coord", true);
    if (compact_coord >= 0) { require(in.shape(compact_coord) == std::vector<U>{3, nodes}, "Compact coordinate shape"); kept.insert("coord"); }
    else for (int d = 0; d < 3; ++d) { std::string s = std::string("coord") + "xyz"[d]; coord[d] = in.var(s); require(in.shape(coord[d]) == std::vector<U>{nodes}, "Coordinate shape"); kept.insert(s); }
    U nf = in.dim("num_nod_var"); require(nf <= 10000 && in.dim("time_step") == 1, "Exactly one field time step supported");
    field_names = in.names("name_nod_var", nf, ""); compact_field = in.var("vals_nod_var", true);
    if (compact_field >= 0) require(in.shape(compact_field) == std::vector<U>{1, nf, nodes}, "Compact nodal field shape");
    for (const auto &s : o.fields) {
      auto it = std::find(field_names.begin(), field_names.end(), s); require(it != field_names.end(), "Missing BC field " + s);
      int index = int(it - field_names.begin()); field_indices.push_back(index);
      if (compact_field < 0) {
        std::string name = "vals_nod_var" + std::to_string(index + 1); int v = in.var(name);
        require(in.shape(v) == std::vector<U>{1, nodes}, "Nodal field shape"); field_vars.push_back(v); kept.insert(name);
      } else kept.insert("vals_nod_var");
    }
    for (const auto &s : {"eb_status", "eb_prop1", "eb_names", "ss_status", "ss_prop1", "ss_names", "coor_names", "name_nod_var", "time_whole"}) kept.insert(s);
    std::string declared = in.att(NC_GLOBAL, "ddconf_mesh_length_unit"); require(declared.empty() || declared == o.unit, "Source unit attribute contradicts manifest");
    node_sets = in.dim("num_node_sets", true); side_fields = in.dim("num_sset_var", true);
    int nv; check(nc_inq_nvars(in.id, &nv), "Variable count");
    for (int v = 0; v < nv; ++v) { char name[NC_MAX_NAME + 1]; check(nc_inq_varname(in.id, v, name), "Variable name"); if (!kept.count(name)) omitted.push_back(name); }
    int na; check(nc_inq_natts(in.id, &na), "Global attribute count");
    for (int i = 0; i < na; ++i) { char name[NC_MAX_NAME + 1]; check(nc_inq_attname(in.id, NC_GLOBAL, i, name), "Global attribute name"); if (std::string(name) != "ddconf_mesh_length_unit") omitted_attributes.push_back(name); }
  }
  void read_coord(int d, U first, U n, double *out) const {
    std::size_t start[2] = {std::size_t(compact_coord >= 0 ? d : first), std::size_t(first)}, count[2] = {std::size_t(compact_coord >= 0 ? 1 : n), std::size_t(n)};
    check(nc_get_vara_double(in.id, compact_coord >= 0 ? compact_coord : coord[d], start, count, out), "Coordinate slice");
  }
  void read_field(int f, U first, U n, double *out) const {
    std::size_t start[3] = {0, std::size_t(compact_field >= 0 ? field_indices[f] : first), std::size_t(first)}, count[3] = {1, std::size_t(compact_field >= 0 ? 1 : n), std::size_t(n)};
    check(nc_get_vara_double(in.id, compact_field >= 0 ? compact_field : field_vars[f], start, count, out), "Nodal field slice");
  }
};
U edge_key(int a, int b) { if (a > b) std::swap(a, b); return (U(std::uint32_t(a)) << 32) | std::uint32_t(b); }
std::pair<int, int> endpoints(U key) { return {int(key >> 32), int(key & 0xffffffffu)}; }
double det(const Point &a, const Point &b, const Point &c, const Point &d) {
  Point x, y, z; for (int i = 0; i < 3; ++i) { x[i] = b[i] - a[i]; y[i] = c[i] - a[i]; z[i] = d[i] - a[i]; }
  return x[0] * (y[1] * z[2] - y[2] * z[1]) - x[1] * (y[0] * z[2] - y[2] * z[0]) + x[2] * (y[0] * z[1] - y[1] * z[0]);
}
Point midpoint(const Point &a, const Point &b) { return Point{{a[0] * .5 + b[0] * .5, a[1] * .5 + b[1] * .5, a[2] * .5 + b[2] * .5}}; }
double dist2(const Point &a, const Point &b) { double s = 0; for (int d = 0; d < 3; ++d) s += (a[d] - b[d]) * (a[d] - b[d]); return s; }
struct Stats {
  struct Replaced { U nan = 0, positive_inf = 0, negative_inf = 0; std::vector<int> samples; } replaced[3];
  U edges = 0, new_nodes = 0, neg_parent = 0, swaps = 0, mapped = 0;
  U protected_count = 0;
  long double source_volume = 0, child_volume = 0;
  double max_volume_error = 0, min_child_det = std::numeric_limits<double>::infinity();
};

std::string report(const Mesh &m, const Options &o, const Stats &s, U payload, U budget, bool generated) {
  std::vector<std::string> omitted_fields; for (const auto &name : m.field_names) if (std::find(o.fields.begin(), o.fields.end(), name) == o.fields.end()) omitted_fields.push_back(name);
  std::ostringstream out; out << std::setprecision(17);
  out << "{\"schema_version\":1,\"scope\":\"tet4-uniform-red-refinement-solver-input-projection\",\"status\":" << quote(generated ? "passed" : "planned")
      << ",\"passed\":" << (generated ? "true" : "false") << ",\"generated\":" << (generated ? "true" : "false")
      << ",\"input\":" << quote(o.input) << ",\"source_nodes\":" << m.nodes << ",\"source_tetrahedra\":" << m.tets
      << ",\"target_tetrahedra\":" << mul(m.tets, 8) << ",\"target_nodes\":" << (generated ? std::to_string(s.new_nodes) : "null")
      << ",\"target_nodes_upper_bound\":" << add(m.nodes, mul(m.tets, 6)) << ",\"unique_edges\":" << (generated ? std::to_string(s.edges) : "null")
      << ",\"nominal_P1P1_unknowns_before_constraints\":" << (generated ? std::to_string(mul(s.new_nodes, 4)) : "null")
      << ",\"actual_free_dofs\":null"
      << ",\"output_array_payload_bytes_lower_bound\":" << add(mul(m.nodes, 48), add(mul(m.tets, 128), mul(m.nside, 32)))
      << ",\"output_array_payload_bytes_upper_bound\":" << add(mul(add(m.nodes, mul(m.tets, 6)), 48), add(mul(m.tets, 128), mul(m.nside, 32)))
      << ",\"output_array_payload_bytes_actual\":" << (generated ? std::to_string(add(mul(s.new_nodes, 48), add(mul(m.tets, 128), mul(m.nside, 32)))) : "null")
      << ",\"source_side_faces\":" << m.nside << ",\"target_side_faces\":" << mul(m.nside, 4)
      << ",\"mapped_parent_faces\":" << s.mapped << ",\"retained_blocks\":[";
  for (std::size_t i = 0; i < m.blocks.size(); ++i) { const auto &b = m.blocks[i]; if (i) out << ','; out << "{\"id\":" << b.id << ",\"name\":" << quote(b.name) << ",\"source_tetrahedra\":" << b.n << ",\"target_tetrahedra\":" << mul(b.n, 8) << '}'; }
  out << "],\"retained_side_sets\":[";
  for (std::size_t i = 0; i < m.sides.size(); ++i) { const auto &b = m.sides[i]; if (i) out << ','; out << "{\"id\":" << b.id << ",\"name\":" << quote(b.name) << ",\"source_faces\":" << b.n << ",\"target_faces\":" << mul(b.n, 4) << '}'; }
  out << "],\"transferred_nodal_fields\":" << strings(o.fields)
      << ",\"transfer\":" << quote(o.canonicalize ? "parent-P1 endpoint average of runtime-effective field; finite values and coordinates unchanged" : "parent-P1 endpoint average; original nodes unchanged")
      << ",\"nonfinite_source_policy\":" << quote(o.canonicalize ? "explicit_BcDataReadExodusLocal_isfinite_value_else_zero" : "strict_reject")
      << ",\"protected_inlet_node_count\":" << (generated ? std::to_string(s.protected_count) : "null")
      << ",\"nonfinite_replacements\":";
  if (!generated) out << "null";
  else {
    out << '[';
    for (int d = 0; d < 3; ++d) {
      const auto &r = s.replaced[d]; if (d) out << ',';
      out << "{\"field\":" << quote(o.fields[d]) << ",\"nan\":" << r.nan << ",\"positive_inf\":" << r.positive_inf << ",\"negative_inf\":" << r.negative_inf << ",\"node_samples\":[";
      for (std::size_t i = 0; i < r.samples.size(); ++i) { if (i) out << ','; out << r.samples[i]; } out << "]}";
    }
    out << ']';
  }
  out
      << ",\"omitted_variables\":" << strings(m.omitted) << ",\"omitted_nodal_fields\":" << strings(omitted_fields)
      << ",\"omitted_source_global_attributes\":" << strings(m.omitted_attributes)
      << ",\"regenerated_metadata\":[\"Exodus format/title attributes\",\"active block and SideSet status\",\"x/y/z coordinate labels\",\"selected nodal-field name table\"]"
      << ",\"omitted_node_sets\":" << m.node_sets << ",\"omitted_side_set_field_count\":" << m.side_fields
      << ",\"mesh_length_unit\":" << quote(o.unit) << ",\"coordinates_rescaled\":false,\"units_scope\":\"inherited manifest declaration; contradictory existing ddconf unit attribute rejected\""
      << ",\"memory\":{\"edge_keys_reserved_bytes\":" << mul(m.tets, 48) << ",\"source_coords_and_one_field_bytes\":" << mul(m.nodes, 32)
      << ",\"side_map_payload_bytes\":" << mul(m.nside, 48) << ",\"chunk_payload_allowance_bytes\":" << mul(o.chunk, 256)
      << ",\"protected_inlet_id_allowance_bytes\":" << (o.canonicalize ? 8000000 : 0)
      << ",\"payload_estimate_bytes\":" << payload << ",\"required_budget_with_headroom_bytes\":" << budget << ",\"declared_budget_bytes\":" << mul(o.memory_mb, 1048576)
      << ",\"scope\":\"explicit vector payload plus 25 percent and 64MiB headroom; not measured RSS or solver admission\"}"
      << ",\"volume\":{\"source\":" << double(s.source_volume) << ",\"children\":" << double(s.child_volume) << ",\"maximum_parent_relative_error\":" << s.max_volume_error
      << ",\"minimum_child_determinant\":";
  if (generated) out << s.min_child_det; else out << "null";
  out << ",\"negative_source_orientation_count\":" << s.neg_parent << ",\"positive_child_reorientations\":" << s.swaps << '}'
      << ",\"parent_hierarchy_embedded\":false,\"node_and_dof_comparison_with_Liu\":\"not_established; actual generated node/free-DOF counts required\""
      << ",\"limitations\":[\"One level, all nonempty 3D TET4 blocks, int32 solver indexing, one field time step\",\"Solver-input projection; not lossless Exodus conversion\",\"No adaptive refinement, curved-boundary recovery, mesh repair, PDE solve or physical profile validation\",\"Source manifold/exterior completeness requires separate validation\"]}";
  return out.str();
}

struct Output {
  File file;
  std::map<std::string, int> dims;
  int coord[3], fields[3];
  std::vector<int> conn;
  int dim(const std::string &name, U n) { int d; check(nc_def_dim(file.id, name.c_str(), std::size_t(n), &d), "Define " + name); dims[name] = d; return d; }
  int var(const std::string &name, nc_type type, const std::vector<std::string> &dn) {
    std::vector<int> ds; for (const auto &s : dn) ds.push_back(dims.at(s)); int v;
    check(nc_def_var(file.id, name.c_str(), type, int(ds.size()), ds.data(), &v), "Define variable " + name); return v;
  }
  void text(int varid, const std::string &name, const std::string &s) { check(nc_put_att_text(file.id, varid, name.c_str(), s.size(), s.data()), "Write attribute " + name); }
  void names(int v, const std::vector<std::string> &names, U width) {
    std::vector<char> data(mul(names.size(), width), 0); for (U i = 0; i < names.size(); ++i) std::copy(names[i].begin(), names[i].end(), data.begin() + i * width);
    check(nc_put_var_text(file.id, v, data.data()), "Write names");
  }
  Output(Mesh &m, const Options &o, U nn) {
    check(nc_create(o.output.c_str(), NC_NOCLOBBER | NC_64BIT_OFFSET, &file.id), "Create fresh output");
    int old_fill; check(nc_set_fill(file.id, NC_NOFILL, &old_fill), "No fill");
    U width = 33; for (const auto &s : o.fields) width = std::max(width, U(s.size() + 1));
    for (const auto &b : m.blocks) width = std::max(width, U(b.name.size() + 1));
    for (const auto &s : m.sides) width = std::max(width, U(s.name.size() + 1));
    dim("len_name", width); dim("num_dim", 3); dim("num_nodes", nn); dim("num_elem", mul(m.tets, 8)); dim("num_el_blk", m.blocks.size()); dim("num_side_sets", m.sides.size()); dim("num_nod_var", 3); dim("time_step", NC_UNLIMITED);
    float version = 7.22f; int word = 8, large = 1, bits = 0, maxname = int(width - 1);
    check(nc_put_att_float(file.id, NC_GLOBAL, "api_version", NC_FLOAT, 1, &version), "api_version");
    check(nc_put_att_float(file.id, NC_GLOBAL, "version", NC_FLOAT, 1, &version), "version");
    for (const auto &a : std::vector<std::pair<std::string, int>>{{"floating_point_word_size", word}, {"file_size", large}, {"int64_status", bits}, {"maximum_name_length", maxname}}) check(nc_put_att_int(file.id, NC_GLOBAL, a.first.c_str(), NC_INT, 1, &a.second), a.first);
    text(NC_GLOBAL, "title", "ns-exo standalone TET4 red-refined solver-input projection"); text(NC_GLOBAL, "ddconf_mesh_length_unit", o.unit); text(NC_GLOBAL, "ddconf_projection", "TET4 blocks, complete SideSets, selected P1 nodal fields; see generation receipt");
    int ebids = var("eb_prop1", NC_INT, {"num_el_blk"}), ebnames = var("eb_names", NC_CHAR, {"num_el_blk", "len_name"}), ebstatus = var("eb_status", NC_INT, {"num_el_blk"}); text(ebids, "name", "ID");
    int ssids = var("ss_prop1", NC_INT, {"num_side_sets"}), ssnames = var("ss_names", NC_CHAR, {"num_side_sets", "len_name"}), ssstatus = var("ss_status", NC_INT, {"num_side_sets"}); text(ssids, "name", "ID");
    int coornames = var("coor_names", NC_CHAR, {"num_dim", "len_name"}), fieldnames = var("name_nod_var", NC_CHAR, {"num_nod_var", "len_name"}), time = var("time_whole", NC_DOUBLE, {"time_step"});
    for (int d = 0; d < 3; ++d) { coord[d] = var(std::string("coord") + "xyz"[d], NC_DOUBLE, {"num_nodes"}); fields[d] = var("vals_nod_var" + std::to_string(d + 1), NC_DOUBLE, {"time_step", "num_nodes"}); }
    for (std::size_t i = 0; i < m.blocks.size(); ++i) {
      std::string k = std::to_string(i + 1); dim("num_el_in_blk" + k, mul(m.blocks[i].n, 8)); dim("num_nod_per_el" + k, 4);
      m.blocks[i].output = var("connect" + k, NC_INT, {"num_el_in_blk" + k, "num_nod_per_el" + k}); text(m.blocks[i].output, "elem_type", "TET4");
    }
    for (std::size_t i = 0; i < m.sides.size(); ++i) {
      std::string k = std::to_string(i + 1); dim("num_side_ss" + k, mul(m.sides[i].n, 4));
      m.sides[i].output_elem = var("elem_ss" + k, NC_INT, {"num_side_ss" + k}); m.sides[i].output_side = var("side_ss" + k, NC_INT, {"num_side_ss" + k});
    }
    check(nc_enddef(file.id), "End definitions");
    std::vector<int> ids, status; std::vector<std::string> bn, sn;
    for (const auto &b : m.blocks) { ids.push_back(b.id); bn.push_back(b.name); } status.assign(ids.size(), 1);
    check(nc_put_var_int(file.id, ebids, ids.data()), "Block IDs"); check(nc_put_var_int(file.id, ebstatus, status.data()), "Block status"); names(ebnames, bn, width);
    ids.clear(); for (const auto &s : m.sides) { ids.push_back(s.id); sn.push_back(s.name); } status.assign(ids.size(), 1);
    check(nc_put_var_int(file.id, ssids, ids.data()), "SideSet IDs"); check(nc_put_var_int(file.id, ssstatus, status.data()), "SideSet status"); names(ssnames, sn, width);
    names(coornames, {"x", "y", "z"}, width); names(fieldnames, o.fields, width);
    double t = 0; int input_time = m.in.var("time_whole", true);
    if (input_time >= 0) { require(m.in.shape(input_time) == std::vector<U>{1}, "Input time shape"); check(nc_get_var_double(m.in.id, input_time, &t), "Input time"); }
    require(std::isfinite(t), "Nonfinite input time");
    std::size_t start = 0, count = 1; check(nc_put_vara_double(file.id, time, &start, &count, &t), "Time");
  }
  void real(int v, U first, U n, const double *p, bool field = false) {
    std::size_t start[2] = {std::size_t(field ? 0 : first), std::size_t(first)}, count[2] = {std::size_t(field ? 1 : n), std::size_t(n)};
    check(nc_put_vara_double(file.id, v, start, count, p), "Write real slice");
  }
  void ints(int v, U first, U n, const int *p, bool connect = false) {
    std::size_t start[2] = {std::size_t(first), 0}, count[2] = {std::size_t(n), 4}; check(nc_put_vara_int(file.id, v, start, count, p), connect ? "Write child connectivity" : "Write SideSet slice");
  }
};

Stats refine(Mesh &m, const Options &o) {
  Stats stats; std::vector<Point> xyz(m.nodes); std::vector<double> scalar(m.nodes), buffer(o.chunk);
  std::vector<int> protected_nodes;
  if (o.canonicalize) {
    std::ifstream stream(o.protected_file); require(bool(stream), "Cannot read protected inlet node list"); long long node;
    while (stream >> node) { require(node >= 1 && U(node) <= m.nodes && (protected_nodes.empty() || protected_nodes.back() < node), "Protected inlet node IDs must be unique/sorted/in range"); require(protected_nodes.size() < 2000000, "Too many protected inlet nodes"); protected_nodes.push_back(int(node)); }
    require(stream.eof() && !protected_nodes.empty(), "Missing/invalid protected source inlet nodes"); stats.protected_count = protected_nodes.size();
  }
  for (int d = 0; d < 3; ++d) for (U first = 0; first < m.nodes; first += o.chunk) {
    U n = std::min(o.chunk, m.nodes - first); m.read_coord(d, first, n, buffer.data());
    for (U k = 0; k < n; ++k) { require(std::isfinite(buffer[k]), "Nonfinite source coordinate"); xyz[first + k][d] = buffer[k]; }
  }
  std::vector<U> edges; edges.reserve(mul(m.tets, 6)); std::vector<int> input(mul(o.chunk, 4)), output(mul(o.chunk, 32));
  for (const auto &b : m.blocks) for (U first = 0; first < b.n; first += o.chunk) {
    U n = std::min(o.chunk, b.n - first); m.in.ints(b.input, first, n, input.data(), 4);
    for (U k = 0; k < n; ++k) {
      int *v = input.data() + 4 * k; for (int d = 0; d < 4; ++d) require(v[d] >= 1 && U(v[d]) <= m.nodes, "Connectivity node outside source range");
      for (const auto &p : pairs) { require(v[p[0]] != v[p[1]], "Repeated node in tetrahedron"); edges.push_back(edge_key(v[p[0]], v[p[1]])); }
    }
  }
  std::sort(edges.begin(), edges.end()); edges.erase(std::unique(edges.begin(), edges.end()), edges.end()); stats.edges = edges.size(); stats.new_nodes = add(m.nodes, stats.edges);
  require(stats.new_nodes < U(INT32_MAX), "Generated nodes exceed current solver int32 range");
  std::vector<Ref> refs; refs.reserve(m.nside); std::vector<int> tmp(o.chunk), tmpface(o.chunk);
  for (std::size_t i = 0; i < m.sides.size(); ++i) {
    auto &s = m.sides[i]; s.elem.assign(mul(s.n, 4), 0); s.face.assign(mul(s.n, 4), 0); std::string k = std::to_string(i + 1);
    int ve = m.in.var("elem_ss" + k), vf = m.in.var("side_ss" + k);
    for (U first = 0; first < s.n; first += o.chunk) {
      U n = std::min(o.chunk, s.n - first); m.in.ints(ve, first, n, tmp.data()); m.in.ints(vf, first, n, tmpface.data());
      for (U j = 0; j < n; ++j) { require(tmp[j] >= 1 && U(tmp[j]) <= m.tets && tmpface[j] >= 1 && tmpface[j] <= 4, "Invalid SideSet element/face"); refs.push_back(Ref{tmp[j], int(i), int(first + j), tmpface[j] - 1}); }
    }
  }
  std::sort(refs.begin(), refs.end(), [](const Ref &a, const Ref &b) { return a.parent != b.parent ? a.parent < b.parent : a.face < b.face; });
  for (U i = 1; i < refs.size(); ++i) require(refs[i].parent != refs[i - 1].parent || refs[i].face != refs[i - 1].face, "Duplicate face across SideSets");
  Output out(m, o, stats.new_nodes);
  for (int d = 0; d < 3; ++d) {
    for (U first = 0; first < m.nodes; first += o.chunk) { U n = std::min(o.chunk, m.nodes - first); for (U k = 0; k < n; ++k) buffer[k] = xyz[first + k][d]; out.real(out.coord[d], first, n, buffer.data()); }
    for (U first = 0; first < edges.size(); first += o.chunk) { U n = std::min(o.chunk, U(edges.size()) - first); for (U k = 0; k < n; ++k) { auto e = endpoints(edges[first + k]); buffer[k] = xyz[e.first - 1][d] * .5 + xyz[e.second - 1][d] * .5; } out.real(out.coord[d], m.nodes + first, n, buffer.data()); }
  }
  for (int d = 0; d < 3; ++d) {
    for (U first = 0; first < m.nodes; first += o.chunk) {
      U n = std::min(o.chunk, m.nodes - first); m.read_field(d, first, n, scalar.data() + first);
      for (U k = 0; k < n; ++k) {
        double &value = scalar[first + k]; int node = int(first + k + 1);
        if (!std::isfinite(value)) {
          require(o.canonicalize, "Nonfinite source BC value field=" + o.fields[d] + " node=" + std::to_string(node));
          require(!std::binary_search(protected_nodes.begin(), protected_nodes.end(), node), "Nonfinite raw source inlet value cannot be canonicalized");
          auto &r = stats.replaced[d]; if (std::isnan(value)) ++r.nan; else if (value > 0) ++r.positive_inf; else ++r.negative_inf;
          if (r.samples.size() < 20) r.samples.push_back(node);
          value = 0.;
        }
      }
      out.real(out.fields[d], first, n, scalar.data() + first, true);
    }
    for (U first = 0; first < edges.size(); first += o.chunk) { U n = std::min(o.chunk, U(edges.size()) - first); for (U k = 0; k < n; ++k) { auto e = endpoints(edges[first + k]); buffer[k] = scalar[e.first - 1] * .5 + scalar[e.second - 1] * .5; } out.real(out.fields[d], m.nodes + first, n, buffer.data(), true); }
  }
  U ref_index = 0;
  for (const auto &b : m.blocks) for (U first = 0; first < b.n; first += o.chunk) {
    U n = std::min(o.chunk, b.n - first); m.in.ints(b.input, first, n, input.data(), 4);
    for (U k = 0; k < n; ++k) {
      int ids[10]; Point p[10]; for (int j = 0; j < 4; ++j) { ids[j] = input[4 * k + j]; p[j] = xyz[ids[j] - 1]; }
      double parent_det = det(p[0], p[1], p[2], p[3]); require(std::isfinite(parent_det) && parent_det != 0, "Degenerate source tetrahedron"); if (parent_det < 0) ++stats.neg_parent;
      for (int j = 0; j < 6; ++j) {
        U key = edge_key(ids[pairs[j][0]], ids[pairs[j][1]]); auto it = std::lower_bound(edges.begin(), edges.end(), key); require(it != edges.end() && *it == key, "Missing global edge midpoint");
        ids[4 + j] = int(m.nodes + (it - edges.begin()) + 1); p[4 + j] = midpoint(p[pairs[j][0]], p[pairs[j][1]]);
      }
      int local[8][4] = {{0,4,5,6},{1,4,7,8},{2,5,7,9},{3,6,8,9},{},{},{},{}};
      const int diagonal[3][2] = {{4,9},{5,8},{6,7}}, cycle[3][4] = {{5,6,8,7},{4,6,9,7},{4,5,9,8}};
      int choice = 0; double length = dist2(p[4], p[9]);
      for (int j = 1; j < 3; ++j) { double x = dist2(p[diagonal[j][0]], p[diagonal[j][1]]); if (x < length) { length = x; choice = j; } }
      for (int j = 0; j < 4; ++j) { local[4+j][0] = diagonal[choice][0]; local[4+j][1] = diagonal[choice][1]; local[4+j][2] = cycle[choice][j]; local[4+j][3] = cycle[choice][(j+1)%4]; }
      std::array<Tet, 8> children; long double sum = 0;
      for (int j = 0; j < 8; ++j) {
        auto &v = local[j]; double value = det(p[v[0]], p[v[1]], p[v[2]], p[v[3]]);
        require(std::isfinite(value) && value != 0, "Degenerate generated tetrahedron"); if (value < 0) { std::swap(v[1], v[2]); value = -value; ++stats.swaps; }
        require(value > 0 && std::abs(value / std::abs(parent_det) - .125) <= 1e-10, "Child volume is not positive parent/8"); stats.min_child_det = std::min(stats.min_child_det, value); sum += value;
        for (int d = 0; d < 4; ++d) children[j][d] = output[32 * k + 4 * j + d] = ids[v[d]];
      }
      double error = double(std::abs(sum - std::abs(parent_det)) / std::abs(parent_det)); require(error <= 1e-10, "Parent/children volume mismatch"); stats.max_volume_error = std::max(stats.max_volume_error, error);
      stats.source_volume += std::abs(parent_det) / 6.; stats.child_volume += sum / 6.;
      U parent = b.begin + first + k + 1;
      while (ref_index < refs.size() && U(refs[ref_index].parent) == parent) {
        const auto &r = refs[ref_index++]; std::array<int, 6> on_face; int nface = 3;
        for (int d = 0; d < 3; ++d) on_face[d] = ids[faces[r.face][d]];
        auto contains = [&on_face](int x) { return std::find(on_face.begin(), on_face.begin() + 3, x) != on_face.begin() + 3; };
        for (int j = 0; j < 6; ++j) if (contains(ids[pairs[j][0]]) && contains(ids[pairs[j][1]])) { require(nface < 6, "Too many face midpoints"); on_face[nface++] = ids[j + 4]; }
        require(nface == 6, "Parent face midpoint set"); int count = 0;
        for (int child = 0; child < 8; ++child) for (int face = 0; face < 4; ++face) {
          bool on = true; for (int d = 0; d < 3; ++d) on = on && std::find(on_face.begin(), on_face.end(), children[child][faces[face][d]]) != on_face.end();
          if (on) { require(count < 4, "Too many child boundary faces"); auto &s = m.sides[r.set]; s.elem[4 * r.row + count] = int(8 * (parent - 1) + child + 1); s.face[4 * r.row + count] = face + 1; ++count; }
        }
        require(count == 4, "Parent boundary face did not map to four child faces"); ++stats.mapped;
      }
    }
    out.ints(b.output, first * 8, n * 8, output.data(), true);
  }
  require(ref_index == refs.size() && stats.mapped == m.nside, "Unmapped SideSet entries");
  for (const auto &s : m.sides) for (U first = 0; first < s.n * 4; first += o.chunk) { U n = std::min(o.chunk, s.n * 4 - first); out.ints(s.output_elem, first, n, s.elem.data() + first); out.ints(s.output_side, first, n, s.face.data() + first); }
  out.file.close(); return stats;
}
} // namespace

int main(int argc, char **argv) {
  Options o;
  try {
    o = options(argc, argv); require(o.report.empty() || access(o.report.c_str(), F_OK) != 0, "Report path already exists"); Mesh m(o);
    U payload = add(add(mul(m.tets, 48), mul(m.nodes, 32)), add(add(mul(m.nside, 48), mul(o.chunk, 256)), o.canonicalize ? 8000000 : 0));
    U budget = add(add(payload, (payload + 3) / 4), 64 * 1048576ULL);
    Stats stats;
    if (!o.plan) { require(mul(o.memory_mb, 1048576) >= budget, "Declared memory budget below planned vector payload + headroom"); stats = refine(m, o); }
    std::string text = report(m, o, stats, payload, budget, !o.plan); if (!o.report.empty()) exclusive_text(o.report, text + "\n"); std::cout << text << '\n'; return 0;
  } catch (const std::exception &e) {
    std::string text = "{\"schema_version\":1,\"status\":\"failed\",\"passed\":false,\"generated\":false,\"error\":" + quote(e.what()) + "}";
    if (!o.report.empty() && access(o.report.c_str(), F_OK) != 0) { try { exclusive_text(o.report, text + "\n"); } catch (...) {} }
    std::cerr << text << '\n'; return 1;
  }
}
