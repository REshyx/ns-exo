// PETSc-native topology cache. BC fields remain in the original Exodus file.
#include <petscdmplex.h>
#include <petscsf.h>
#include <petscviewerhdf5.h>
#include "mesh_stream_format.hxx"
#include "mesh_stream_sha256.hxx"
#include "mesh_cache_exodus_indexed.hxx"
#include <algorithm>
#include <array>
#include <cerrno>
#include <cmath>
#include <cstdlib>
#include <fcntl.h>
#include <fstream>
#include <iomanip>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <unistd.h>
#include <sys/resource.h>
#include <vector>

static const char meshName[] = "ns_exo_topology";
static bool streamingActive = false;
static std::string Quote(const std::string &s)
{
  std::ostringstream out;
  out << '"';
  for (unsigned char c : s) {
    if (c == '"' || c == '\\') out << '\\' << c;
    else if (c < 32) out << "\\u" << std::hex << std::setw(4) << std::setfill('0') << int(c) << std::dec;
    else out << c;
  }
  out << '"';
  return out.str();
}

static PetscErrorCode Load(const char input[], PetscBool hdf5, const char exodusReader[], std::uint64_t indexedWorkCap, PetscInt indexedChunk, DM *dm)
{
  PetscFunctionBeginUser;
  if (hdf5) {
    PetscViewer viewer;
    _n_DMPlexStorageVersion version{3, 0, 0};
    PetscCall(DMCreate(PETSC_COMM_WORLD, dm));
    PetscCall(DMSetType(*dm, DMPLEX));
    PetscCall(PetscObjectSetName((PetscObject)*dm, meshName));
    PetscCall(DMPlexDistributionSetName(*dm, NULL));
    PetscCall(DMPlexDistributeSetDefault(*dm, PETSC_FALSE));
    PetscCall(PetscViewerHDF5Open(PETSC_COMM_WORLD, input, FILE_MODE_READ, &viewer));
    PetscCall(PetscViewerPushFormat(viewer, PETSC_VIEWER_HDF5_PETSC));
    PetscCall(PetscViewerHDF5SetDMPlexStorageVersionReading(viewer, &version));
    PetscCall(DMLoad(*dm, viewer));
    PetscCall(PetscViewerDestroy(&viewer));
  } else {
    if(std::string(exodusReader)=="indexed")PetscCall(ddconf_indexed::Create(PETSC_COMM_WORLD,input,indexedWorkCap,indexedChunk,dm));
    else PetscCall(DMPlexCreateFromFile(PETSC_COMM_WORLD, input, NULL, PETSC_TRUE, dm));
    PetscCall(PetscObjectSetName((PetscObject)*dm, meshName));
    PetscCall(DMPlexDistributionSetName(*dm, NULL));
  }
  DMPlexInterpolatedFlag interpolated;
  const char *distribution;
  PetscCall(DMPlexIsInterpolatedCollective(*dm, &interpolated));
  PetscCheck(interpolated == DMPLEX_INTERPOLATED_FULL, PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONGSTATE, "A fully interpolated topology is required");
  PetscCall(DMPlexDistributionGetName(*dm, &distribution));
  PetscCheck(!distribution || !distribution[0], PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONGSTATE, "Named distribution is forbidden");
  PetscInt dimension, coordinateDimension;
  PetscCall(DMGetDimension(*dm, &dimension));
  PetscCall(DMGetCoordinateDim(*dm, &coordinateDimension));
  PetscCheck(dimension == 3 && coordinateDimension == 3, PETSC_COMM_WORLD, PETSC_ERR_SUP, "This cache tool currently admits 3D topology and coordinates only");
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode PointKey(DM dm, PetscSection section, const PetscScalar *xyz, PetscInt p, std::string *key)
{
  PetscInt depth, n, *closure = NULL;
  std::vector<std::array<double, 3>> vertices;
  std::set<PetscInt> seen;
  PetscFunctionBeginUser;
  PetscCall(DMPlexGetPointDepth(dm, p, &depth));
  PetscCall(DMPlexGetTransitiveClosure(dm, p, PETSC_TRUE, &n, &closure));
  for (PetscInt i = 0; i < n; ++i) {
    PetscInt q = closure[2 * i], d;
    PetscCall(DMPlexGetPointDepth(dm, q, &d));
    if (d != 0 || !seen.insert(q).second) continue;
    PetscInt dof, offset;
    PetscCall(PetscSectionGetDof(section, q, &dof));
    PetscCall(PetscSectionGetOffset(section, q, &offset));
    PetscCheck(dof == 3 && offset >= 0, PETSC_COMM_SELF, PETSC_ERR_SUP, "Missing 3D vertex coordinates");
    std::array<double, 3> v;
    for (int k = 0; k < 3; ++k) {
      v[k] = (double)PetscRealPart(xyz[offset + k]);
      PetscCheck(std::isfinite(v[k]), PETSC_COMM_SELF, PETSC_ERR_FP, "Nonfinite coordinate");
      if (v[k] == 0) v[k] = 0; // Canonicalize signed zero, without rounding.
    }
    vertices.push_back(v);
  }
  PetscCall(DMPlexRestoreTransitiveClosure(dm, p, PETSC_TRUE, &n, &closure));
  PetscCheck(depth >= 0 && depth <= 3 && vertices.size() == (size_t)(depth + 1), PETSC_COMM_SELF, PETSC_ERR_SUP, "Probe supports a fully interpolated TET4 complex only");
  std::sort(vertices.begin(), vertices.end());
  std::ostringstream out;
  out << std::setprecision(17) << '[' << depth << ",[";
  for (size_t i = 0; i < vertices.size(); ++i) {
    if (i) out << ',';
    out << '[' << vertices[i][0] << ',' << vertices[i][1] << ',' << vertices[i][2] << ']';
  }
  out << "]]";
  *key = out.str();
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Probe(DM dm, const std::string &directory, PetscMPIInt rank, PetscMPIInt ranks, PetscInt maxCells)
{
  PetscInt pStart, pEnd, cStart, cEnd, localCells = 0, globalCells;
  PetscSF sf;
  PetscInt nleaves;
  const PetscInt *ilocal;
  PetscFunctionBeginUser;
  PetscCall(DMPlexGetChart(dm, &pStart, &pEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  std::set<PetscInt> leaves;
  PetscCall(DMGetPointSF(dm, &sf));
  PetscCall(PetscSFGetGraph(sf, NULL, &nleaves, &ilocal, NULL));
  for (PetscInt i = 0; i < nleaves; ++i) leaves.insert(ilocal ? ilocal[i] : i);
  for (PetscInt c = cStart; c < cEnd; ++c) localCells += !leaves.count(c);
  PetscCallMPI(MPI_Allreduce(&localCells, &globalCells, 1, MPIU_INT, MPI_SUM, PETSC_COMM_WORLD));
  PetscCheck(globalCells > 0 && globalCells <= maxCells && maxCells <= 100000, PETSC_COMM_WORLD, PETSC_ERR_ARG_OUTOFRANGE, "Explicit small-probe limit exceeded (%" PetscInt_FMT " cells, limit %" PetscInt_FMT "); large conversion does not need full JSON", globalCells, maxCells);
  Vec coordinates;
  PetscSection section;
  const PetscScalar *xyz;
  PetscCall(DMGetCoordinateSection(dm, &section));
  PetscCall(DMGetCoordinatesLocal(dm, &coordinates));
  PetscCall(VecGetArrayRead(coordinates, &xyz));
  std::map<PetscInt, std::string> keys;
  for (PetscInt p = pStart; p < pEnd; ++p) if (!leaves.count(p)) PetscCall(PointKey(dm, section, xyz, p, &keys[p]));
  PetscCall(VecRestoreArrayRead(coordinates, &xyz));
  std::ostringstream filename;
  filename << directory << "/mesh-probe-rank-" << std::setw(6) << std::setfill('0') << rank << ".json";
  int fd = open(filename.str().c_str(), O_WRONLY | O_CREAT | O_EXCL, 0600);
  PetscCheck(fd >= 0, PETSC_COMM_SELF, PETSC_ERR_FILE_OPEN, "Cannot exclusively create probe file");
  close(fd);
  std::ofstream out(filename.str());
  out << "{\"schema_version\":1,\"rank\":" << rank << ",\"ranks\":" << ranks << ",\"points\":[";
  bool first = true;
  for (const auto &item : keys) { if (!first) out << ','; first = false; out << item.second; }
  out << "],\"labels\":[";
  PetscInt labels;
  PetscCall(DMGetNumLabels(dm, &labels));
  for (PetscInt l = 0; l < labels; ++l) {
    DMLabel label;
    const char *name;
    PetscInt defaultValue;
    IS values;
    PetscCall(DMGetLabelByNum(dm, l, &label));
    PetscCall(PetscObjectGetName((PetscObject)label, &name));
    PetscCall(DMLabelGetDefaultValue(label, &defaultValue));
    if (l) out << ',';
    out << "{\"name\":" << Quote(name) << ",\"default_value\":" << defaultValue << ",\"entries\":[";
    PetscCall(DMLabelGetValueIS(label, &values));
    first = true;
    if (values) {
      const PetscInt *v;
      PetscInt size;
      PetscCall(ISGetLocalSize(values, &size));
      PetscCall(ISGetIndices(values, &v));
      for (PetscInt i = 0; i < size; ++i) {
        IS points;
        PetscCall(DMLabelGetStratumIS(label, v[i], &points));
        if (points) {
          PetscInt count;
          const PetscInt *p;
          PetscCall(ISGetLocalSize(points, &count));
          PetscCall(ISGetIndices(points, &p));
          for (PetscInt j = 0; j < count; ++j) if (keys.count(p[j])) {
            if (!first) out << ',';
            first = false;
            out << '[' << v[i] << ',' << keys.at(p[j]) << ']';
          }
          PetscCall(ISRestoreIndices(points, &p));
          PetscCall(ISDestroy(&points));
        }
      }
      PetscCall(ISRestoreIndices(values, &v));
      PetscCall(ISDestroy(&values));
    }
    out << "]}";
  }
  out << "]}\n";
  out.close();
  PetscCheck(out.good(), PETSC_COMM_SELF, PETSC_ERR_FILE_WRITE, "Probe write failed");
  PetscFunctionReturn(PETSC_SUCCESS);
}

static std::uint64_t HighWaterBytes()
{
  struct rusage usage{};
  getrusage(RUSAGE_SELF, &usage);
  return std::uint64_t(usage.ru_maxrss) * 1024;
}

// Borrow an already sorted SF index array; only an unsorted SF needs a bounded copy.
struct StreamOwners {
  const PetscInt *indices = NULL;
  PetscInt count = 0;
  std::vector<PetscInt> sorted;
  bool Owns(PetscInt p) const { return indices ? !std::binary_search(indices, indices+count, p) : p >= count; }
};

static PetscErrorCode Owners(DM dm, std::size_t bufferBytes, StreamOwners *owners)
{
  PetscSF sf;
  PetscInt count;
  const PetscInt *indices;
  PetscFunctionBeginUser;
  PetscCall(DMGetPointSF(dm, &sf));
  PetscCall(PetscSFGetGraph(sf, NULL, &count, &indices, NULL));
  owners->count = PetscMax(0, count);
  owners->indices = indices;
  if (count > 0 && indices && !std::is_sorted(indices, indices+count)) {
    PetscCheck(std::uint64_t(count)*sizeof(PetscInt) <= bufferBytes, PETSC_COMM_SELF, PETSC_ERR_MEM, "Unsorted SF ownership array exceeds the configured extra-memory bound");
    owners->sorted.assign(indices, indices+count);
    std::sort(owners->sorted.begin(), owners->sorted.end());
    owners->indices = owners->sorted.data();
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode PhysicalKey(DM dm, PetscSection section, const PetscScalar *xyz, PetscInt p, ddconf_stream::Key *key)
{
  PetscInt depth, count, *closure = NULL;
  std::vector<ddconf_stream::Point> vertices;
  vertices.reserve(4);
  PetscInt seen[4], used = 0;
  PetscFunctionBeginUser;
  PetscCall(DMPlexGetPointDepth(dm, p, &depth));
  PetscCall(DMPlexGetTransitiveClosure(dm, p, PETSC_TRUE, &count, &closure));
  for (PetscInt i=0;i<count;++i) {
    PetscInt q=closure[2*i], d;
    PetscCall(DMPlexGetPointDepth(dm,q,&d));
    if (d != 0 || std::find(seen,seen+used,q) != seen+used) continue;
    PetscCheck(used < 4,PETSC_COMM_SELF,PETSC_ERR_SUP,"Only TET4 simplicial closures are supported");
    seen[used++]=q;
    PetscInt dof,offset;
    PetscCall(PetscSectionGetDof(section,q,&dof));
    PetscCall(PetscSectionGetOffset(section,q,&offset));
    PetscCheck(dof==3 && offset>=0,PETSC_COMM_SELF,PETSC_ERR_SUP,"Vertex coordinate layout is not 3D");
    vertices.push_back({double(PetscRealPart(xyz[offset])),double(PetscRealPart(xyz[offset+1])),double(PetscRealPart(xyz[offset+2]))});
  }
  PetscCall(DMPlexRestoreTransitiveClosure(dm,p,PETSC_TRUE,&count,&closure));
  *key=ddconf_stream::PackKey(unsigned(depth),std::move(vertices));
  PetscFunctionReturn(PETSC_SUCCESS);
}

// Enforce the full simplex DAG, without recording local IDs or building a global map.
static PetscErrorCode ConeKeys(DM dm, PetscSection section, const PetscScalar *xyz, PetscInt p, const ddconf_stream::Key &key, std::vector<ddconf_stream::Key> *children)
{
  PetscInt count;
  const PetscInt *cone;
  PetscFunctionBeginUser;
  PetscCall(DMPlexGetConeSize(dm,p,&count));
  PetscCheck(count == (key[0] ? key[0]+1 : 0),PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"Invalid simplex cone size");
  PetscCall(DMPlexGetCone(dm,p,&cone));
  children->clear();
  children->reserve(4);
  std::vector<ddconf_stream::Key> expected;
  expected.reserve(4);
  const auto vertices=ddconf_stream::ReadKey(key);
  if (key[0]) for (std::size_t omit=0;omit<vertices.size();++omit) {
    auto face=vertices; face.erase(face.begin()+omit);
    expected.push_back(ddconf_stream::PackKey(key[0]-1,std::move(face)));
  }
  for (PetscInt i=0;i<count;++i) {
    ddconf_stream::Key child;
    PetscCall(PhysicalKey(dm,section,xyz,cone[i],&child));
    children->push_back(child);
  }
  std::sort(children->begin(),children->end()); std::sort(expected.begin(),expected.end());
  PetscCheck(*children==expected,PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"Actual cone differs from the complete simplicial incidence relation");
  PetscFunctionReturn(PETSC_SUCCESS);
}

class StreamFile {
  FILE *file = NULL;
  std::vector<char> buffer;
  ddconf_stream::Sha256 sha;
public:
  std::string path;
  std::uint64_t records=0,bytes=0;
  StreamFile(const std::string &filename,std::size_t bufferBytes):buffer(bufferBytes),path(filename) {
    int fd=open(path.c_str(),O_WRONLY|O_CREAT|O_EXCL,0600);
    if (fd<0) throw std::runtime_error("Stream already exists or cannot be created: "+path);
    file=fdopen(fd,"wb");
    if (!file) { close(fd);throw std::runtime_error("Cannot open stream FILE: "+path); }
    if (setvbuf(file,buffer.data(),_IOFBF,buffer.size())) throw std::runtime_error("Cannot configure stream buffer");
  }
  ~StreamFile() { if(file) fclose(file); }
  template<std::size_t N> void Append(const std::array<unsigned char,N> &record,std::uint64_t &total,std::uint64_t cap) {
    if (total>cap || N>cap-total) throw std::runtime_error("Configured per-rank binary output cap reached");
    if (fwrite(record.data(),1,N,file)!=N) throw std::runtime_error("Stream write failed: "+path);
    sha.Update(record.data(),N); total+=N; bytes+=N; ++records;
  }
  void Close() {
    if (file) { const int result=fclose(file);file=NULL;if(result)throw std::runtime_error("Stream close failed: "+path); }
  }
  std::string Json(std::size_t width) const {
    std::ostringstream out;
    out<<"{\"path\":"<<Quote(path)<<",\"record_bytes\":"<<width<<",\"records\":"<<records<<",\"bytes\":"<<bytes<<",\"sha256\":"<<Quote(sha.HexDigest())<<'}';
    return out.str();
  }
};

static void SmallFile(const std::string &path,const std::string &value)
{
  const int fd=open(path.c_str(),O_WRONLY|O_CREAT|O_EXCL,0600);
  if (fd<0) throw std::runtime_error("Metadata already exists: "+path);
  FILE *file=fdopen(fd,"wb");
  if(!file) {close(fd);throw std::runtime_error("Metadata fdopen failed");}
  const bool okay=fwrite(value.data(),1,value.size(),file)==value.size();
  const int result=fclose(file);
  if(!okay||result)throw std::runtime_error("Metadata write failed");
}

// Coverage is checked against actual strata, not inferred from builtin names.
static PetscErrorCode VerifiedBuiltinValue(DM dm,DMLabel label,PetscInt point,PetscInt depth,PetscBool isDepth,PetscInt *value)
{
  static const DMPolytopeType simplex[]={DM_POLYTOPE_POINT,DM_POLYTOPE_SEGMENT,DM_POLYTOPE_TRIANGLE,DM_POLYTOPE_TETRAHEDRON};
  PetscBool member;
  PetscFunctionBeginUser;
  PetscCheck(depth>=0&&depth<=3,PETSC_COMM_SELF,PETSC_ERR_SUP,"Builtin reuse admits only TET4 simplices");
  PetscInt expected=depth;
  if(!isDepth) {
    DMPolytopeType actual;
    PetscCall(DMPlexGetCellType(dm,point,&actual));
    PetscCheck(actual==simplex[depth],PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"Actual celltype disagrees with physical simplex depth");
    expected=actual;
  }
  PetscCall(DMLabelGetValue(label,point,value));
  PetscCall(DMLabelStratumHasPoint(label,expected,point,&member));
  PetscCheck(*value==expected&&member,PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"Builtin reuse requires the actual expected value and explicit membership for every owned entity");
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Stream(DM dm,const char scratch[],const char format[],PetscMPIInt rank,PetscMPIInt ranks,std::uint64_t cap,std::uint64_t totalCap,std::size_t bufferBytes,std::uint64_t labelIndexCap,PetscReal progressSeconds,PetscBool builtinReuse)
{
  PetscFunctionBeginUser;
  try {
    std::ostringstream directory;
    directory<<scratch<<"/rank-"<<std::setw(6)<<std::setfill('0')<<rank;
    const std::string base=directory.str();
    StreamOwners owners;
    PetscCall(Owners(dm,bufferBytes,&owners));
    struct LabelInfo {std::string name;DMLabel label;PetscInt defaultValue;};
    PetscInt numLabels,pStart,pEnd;
    PetscCall(DMGetNumLabels(dm,&numLabels));
    std::vector<LabelInfo> labels;
    for(PetscInt l=0;l<numLabels;++l) {
      DMLabel label;const char *name;PetscInt defaultValue;
      PetscCall(DMGetLabelByNum(dm,l,&label));
      PetscCall(PetscObjectGetName((PetscObject)label,&name));
      PetscCall(DMLabelGetDefaultValue(label,&defaultValue));
      PetscCall(DMSetLabelOutput(dm,name,PETSC_TRUE));
      labels.push_back({name,label,defaultValue});
    }
    std::sort(labels.begin(),labels.end(),[](const LabelInfo&a,const LabelInfo&b){return std::lexicographical_compare(a.name.begin(),a.name.end(),b.name.begin(),b.name.end(),[](unsigned char x,unsigned char y){return x<y;});});
    PetscInt depthIndex=-1,celltypeIndex=-1;
    for(std::size_t i=0;i<labels.size();++i) {
      if(labels[i].name=="depth")depthIndex=PetscInt(i);
      if(labels[i].name=="celltype")celltypeIndex=PetscInt(i);
    }
    PetscCheck(!builtinReuse||(depthIndex>=0&&celltypeIndex>=0),PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Builtin reuse requires both actual depth and celltype labels");
    std::ostringstream registry;
    registry<<"{\"schema_version\":1,\"contract\":"<<Quote(ddconf_stream::contract)<<",\"labels\":[";
    for(std::size_t i=0;i<labels.size();++i) {
      if(i)registry<<',';
      registry<<"{\"name\":"<<Quote(labels[i].name)<<",\"default_value\":"<<labels[i].defaultValue<<",\"output\":true}";
    }
    registry<<"]}\n";
    const std::string registryText=registry.str();
    PetscCheck(registryText.size()<=4*1024*1024,PETSC_COMM_WORLD,PETSC_ERR_MEM,"Label registry exceeds 4MiB metadata bound");
    // Compare actual registry bytes on all ranks; no hash-equality assumption.
    std::string rootRegistry=registryText;
    PetscMPIInt length=PetscMPIInt(rootRegistry.size());
    PetscCallMPI(MPI_Bcast(&length,1,MPI_INT,0,PETSC_COMM_WORLD));
    rootRegistry.resize(length);
    PetscCallMPI(MPI_Bcast(rootRegistry.data(),length,MPI_CHAR,0,PETSC_COMM_WORLD));
    int same=registryText==rootRegistry,allSame;
    PetscCallMPI(MPI_Allreduce(&same,&allSame,1,MPI_INT,MPI_MIN,PETSC_COMM_WORLD));
    PetscCheck(allSame,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Label registries differ across ranks");
    const std::string registryPath=base+"/registry.json";
    SmallFile(registryPath,registryText);
    ddconf_stream::Sha256 registrySha;registrySha.Update(registryText.data(),registryText.size());
    // Exact owned-record counts are a resource preflight, never an equality test.
    PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_STAGE stage=stream_size_preflight_begin rank0_hwm_bytes=%llu\n",(unsigned long long)HighWaterBytes()));
    std::uint64_t plannedEntities=0,plannedTets=0,plannedLabels=0;
    std::vector<std::uint64_t> labelMemberships(labels.size(),0);
    PetscCall(DMPlexGetChart(dm,&pStart,&pEnd));
    for(PetscInt p=pStart;p<pEnd;++p) if(owners.Owns(p)) {
      PetscInt depth;PetscCall(DMPlexGetPointDepth(dm,p,&depth));
      ++plannedEntities;plannedTets+=depth==3;
    }
    for(std::size_t index=0;index<labels.size();++index) {
      const auto &label=labels[index];
      PetscInt numberOfValues;IS values;
      PetscCall(DMLabelGetNumValues(label.label,&numberOfValues));
      PetscCheck(std::uint64_t(numberOfValues)*sizeof(PetscInt)<=labelIndexCap,PETSC_COMM_SELF,PETSC_ERR_MEM,"Label value-index materialization exceeds configured cap");
      PetscCall(DMLabelGetValueIS(label.label,&values));
      if(!values)continue;
      PetscInt count;const PetscInt *v;
      PetscCall(ISGetLocalSize(values,&count));PetscCall(ISGetIndices(values,&v));
      for(PetscInt j=0;j<count;++j) {
        PetscInt size;IS stratum;
        PetscCall(DMLabelGetStratumSize(label.label,v[j],&size));
        PetscCheck(std::uint64_t(size)*sizeof(PetscInt)<=labelIndexCap,PETSC_COMM_SELF,PETSC_ERR_MEM,"Label stratum-index materialization exceeds configured cap");
        if(!rank && size>=1000000)PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_PREFLIGHT label=%s value=%" PetscInt_FMT " points=%" PetscInt_FMT "\n",label.name.c_str(),v[j],size));
        PetscCall(DMLabelGetStratumIS(label.label,v[j],&stratum));
        if(!stratum)continue;
        const PetscInt *points;PetscInt n;
        PetscCall(ISGetLocalSize(stratum,&n));PetscCall(ISGetIndices(stratum,&points));
        for(PetscInt k=0;k<n;++k)if(owners.Owns(points[k])){++plannedLabels;++labelMemberships[index];}
        PetscCall(ISRestoreIndices(stratum,&points));PetscCall(ISDestroy(&stratum));
      }
      PetscCall(ISRestoreIndices(values,&v));PetscCall(ISDestroy(&values));
    }
    // Check every label index cap before point queries can materialize an IS.
    // This full explicit coverage plus exactly E actual strata memberships
    // proves no extra values/duplicates can be discarded by key reuse.
    PetscCheck(!builtinReuse||(labelMemberships[depthIndex]==plannedEntities&&labelMemberships[celltypeIndex]==plannedEntities),PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"Builtin strata must each contain exactly one membership per owned entity");
    if(builtinReuse)for(PetscInt p=pStart;p<pEnd;++p)if(owners.Owns(p)) {
      PetscInt depth,value;
      PetscCall(DMPlexGetPointDepth(dm,p,&depth));
      PetscCall(VerifiedBuiltinValue(dm,labels[depthIndex].label,p,depth,PETSC_TRUE,&value));
      PetscCall(VerifiedBuiltinValue(dm,labels[celltypeIndex].label,p,depth,PETSC_FALSE,&value));
    }
    const std::uint64_t plannedBytes=plannedEntities*104+plannedTets*4*128+plannedLabels*120;
    std::uint64_t globalBytes;
    PetscCallMPI(MPI_Allreduce(&plannedBytes,&globalBytes,1,MPI_UINT64_T,MPI_SUM,PETSC_COMM_WORLD));
    PetscCheck(plannedBytes<=cap && globalBytes<=totalCap,PETSC_COMM_WORLD,PETSC_ERR_FILE_WRITE,"Planned binary stream exceeds per-rank/global byte budget");
    PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_STAGE stage=stream_size_preflight_end rank0_E=%llu rank0_tets=%llu rank0_L=%llu global_bytes=%llu global_cap=%llu\n",(unsigned long long)plannedEntities,(unsigned long long)plannedTets,(unsigned long long)plannedLabels,(unsigned long long)globalBytes,(unsigned long long)totalCap));
    StreamFile entities(base+"/E.bin",bufferBytes),incidences(base+"/I.bin",bufferBytes),memberships(base+"/L.bin",bufferBytes);
    std::uint64_t total=0,ownedTets=0,largestLabelStratum=0;
    PetscReal minimum=PETSC_MAX_REAL;
    PetscLogDouble start,entityEnd,labelEnd;
    PetscCall(PetscTime(&start));
    PetscLogDouble lastProgress=start;
    auto progress=[&](const char stage[],std::uint64_t count,PetscBool force)->PetscErrorCode {
      PetscFunctionBegin;
      if(!rank && (force || (count && !(count%65536)))) {
        PetscLogDouble now;PetscCall(PetscTime(&now));
        if(force || now-lastProgress>=progressSeconds) {
          PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_PROGRESS stage=%s rank=0 E=%llu I=%llu L=%llu bytes=%llu elapsed=%.6f rank0_hwm_bytes=%llu\n",stage,(unsigned long long)entities.records,(unsigned long long)incidences.records,(unsigned long long)memberships.records,(unsigned long long)total,(double)(now-start),(unsigned long long)HighWaterBytes()));
          lastProgress=now;
        }
      }
      PetscFunctionReturn(PETSC_SUCCESS);
    };
    PetscCall(progress("entities_begin",0,PETSC_TRUE));
    Vec coordinates;PetscSection section;const PetscScalar *xyz;
    PetscCall(DMGetCoordinatesLocal(dm,&coordinates));
    PetscCall(DMGetCoordinateSection(dm,&section));
    PetscCall(VecGetArrayRead(coordinates,&xyz));
    PetscCall(DMPlexGetChart(dm,&pStart,&pEnd));
    for(PetscInt p=pStart;p<pEnd;++p) if(owners.Owns(p)) {
      ddconf_stream::Key key;
      PetscCall(PhysicalKey(dm,section,xyz,p,&key));
      std::vector<ddconf_stream::Key> children;
      PetscCall(ConeKeys(dm,section,xyz,p,key,&children));
      entities.Append(key,total,cap);
      if(builtinReuse)for(PetscInt index:{depthIndex,celltypeIndex}) {
        PetscInt value;
        PetscCall(VerifiedBuiltinValue(dm,labels[index].label,p,PetscInt(key[0]),index==depthIndex?PETSC_TRUE:PETSC_FALSE,&value));
        memberships.Append(ddconf_stream::PackLabel(key,std::uint32_t(index),std::int64_t(value)),total,cap);
      }
      if(key[0]==3) {
        // The pinned implicit TET4 routine writes detJ=0 unless J is supplied.
        // Preserve the strict positive-orientation gate; do not take abs(detJ).
        PetscReal J[9],detJ=std::numeric_limits<PetscReal>::quiet_NaN();
        PetscCall(DMPlexComputeCellGeometryFEM(dm,p,NULL,NULL,J,NULL,&detJ));
        PetscCheck(!PetscIsInfOrNanReal(detJ)&&detJ>0,PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"Owned cell has nonpositive or nonfinite PETSc FEM detJ");
        minimum=PetscMin(minimum,detJ);++ownedTets;
        const auto vertices=ddconf_stream::ReadKey(key);
        for(const auto &face:children) {
          const auto fv=ddconf_stream::ReadKey(face);
          std::vector<ddconf_stream::Point> opposite;
          for(const auto &v:vertices) if(std::find(fv.begin(),fv.end(),v)==fv.end())opposite.push_back(v);
          PetscCheck(opposite.size()==1,PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"Invalid cell-face incidence");
          incidences.Append(ddconf_stream::PackIncidence(face,opposite[0]),total,cap);
        }
      }
      PetscCall(progress("entities",entities.records,PETSC_FALSE));
    }
    PetscCall(PetscTime(&entityEnd));
    PetscCall(progress("labels_begin",0,PETSC_TRUE));
    // Traverse label strata, not points x labels; large valid IS are borrowed by PETSc.
    for(std::size_t index=0;index<labels.size();++index) {
      if(builtinReuse&&(PetscInt(index)==depthIndex||PetscInt(index)==celltypeIndex))continue;
      IS values;
      PetscInt numberOfValues;
      PetscCall(DMLabelGetNumValues(labels[index].label,&numberOfValues));
      PetscCheck(std::uint64_t(numberOfValues)*sizeof(PetscInt)<=labelIndexCap,PETSC_COMM_SELF,PETSC_ERR_MEM,"Label value-index materialization exceeds configured cap");
      PetscCall(DMLabelGetValueIS(labels[index].label,&values));
      if(!values)continue;
      PetscInt count;const PetscInt *v;
      PetscCall(ISGetLocalSize(values,&count));PetscCall(ISGetIndices(values,&v));
      for(PetscInt j=0;j<count;++j) {
        PetscInt stratumSize;
        PetscCall(DMLabelGetStratumSize(labels[index].label,v[j],&stratumSize));
        PetscCheck(std::uint64_t(stratumSize)*sizeof(PetscInt)<=labelIndexCap,PETSC_COMM_SELF,PETSC_ERR_MEM,"Label stratum-index materialization exceeds configured cap");
        largestLabelStratum=std::max(largestLabelStratum,std::uint64_t(stratumSize));
        if(!rank && stratumSize>=1000000) PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_LABEL_STAGE name=%s value=%" PetscInt_FMT " points=%" PetscInt_FMT " rank0_hwm_bytes=%llu\n",labels[index].name.c_str(),v[j],stratumSize,(unsigned long long)HighWaterBytes()));
        IS stratum;PetscCall(DMLabelGetStratumIS(labels[index].label,v[j],&stratum));
        if(!stratum)continue;
        PetscInt n;const PetscInt *points;
        PetscCall(ISGetLocalSize(stratum,&n));PetscCall(ISGetIndices(stratum,&points));
        for(PetscInt k=0;k<n;++k) if(owners.Owns(points[k])) {
          ddconf_stream::Key key;
          PetscCall(PhysicalKey(dm,section,xyz,points[k],&key));
          memberships.Append(ddconf_stream::PackLabel(key,std::uint32_t(index),std::int64_t(v[j])),total,cap);
          PetscCall(progress("labels",memberships.records,PETSC_FALSE));
        }
        PetscCall(ISRestoreIndices(stratum,&points));PetscCall(ISDestroy(&stratum));
      }
      PetscCall(ISRestoreIndices(values,&v));PetscCall(ISDestroy(&values));
    }
    PetscCall(VecRestoreArrayRead(coordinates,&xyz));
    entities.Close();incidences.Close();memberships.Close();
    PetscCheck(entities.records==plannedEntities && ownedTets==plannedTets && memberships.records==plannedLabels && total==plannedBytes,PETSC_COMM_SELF,PETSC_ERR_PLIB,"Written records differ from the exact resource preflight");
    PetscCall(PetscTime(&labelEnd));
    PetscCall(progress("closed",0,PETSC_TRUE));
    std::ostringstream manifest;
    manifest<<std::setprecision(17)<<"{\"schema_version\":1,\"kind\":\"ns_exo_mesh_stream_rank\",\"contract\":"<<Quote(ddconf_stream::contract)<<",\"passed\":true,\"rank\":"<<rank<<",\"ranks\":"<<ranks<<",\"format\":"<<Quote(format)
      <<",\"stream_builtin_key_reuse\":"<<(builtinReuse?"true":"false")<<",\"builtin_key_reuse\":{\"enabled\":"<<(builtinReuse?"true":"false")<<",\"verified_owned_points\":"<<(builtinReuse?plannedEntities:0)<<",\"depth_actual_owned_memberships\":"<<(builtinReuse?labelMemberships[depthIndex]:0)<<",\"celltype_actual_owned_memberships\":"<<(builtinReuse?labelMemberships[celltypeIndex]:0)<<",\"reused_physical_keys\":"<<(builtinReuse?2*plannedEntities:0)<<",\"entities_phase_includes_builtin_L\":"<<(builtinReuse?"true":"false")<<"}"
      <<",\"dm_name\":"<<Quote(meshName)<<",\"storage_version\":\"3.0.0\",\"distribution_name\":null,\"checks\":{\"owned_filter_applied\":true,\"fully_interpolated\":true,\"simplicial_cones_verified\":true,\"finite_coordinates\":true,\"positive_cell_geometry\":true},\"geometry\":{\"owned_tets_checked\":"<<ownedTets<<",\"min_detJ\":";
    if(ownedTets)manifest<<minimum;else manifest<<"null";
    manifest<<"},\"registry\":{\"path\":"<<Quote(registryPath)<<",\"bytes\":"<<registryText.size()<<",\"sha256\":"<<Quote(registrySha.HexDigest())<<"},\"streams\":{\"E\":"<<entities.Json(104)<<",\"I\":"<<incidences.Json(128)<<",\"L\":"<<memberships.Json(120)<<"},\"limits\":{\"binary_max_bytes_per_rank\":"<<cap<<",\"binary_global_cap_bytes\":"<<totalCap<<",\"preflight_global_bytes\":"<<globalBytes<<",\"buffer_bytes_per_file\":"<<bufferBytes<<",\"owner_copy_bytes\":"<<owners.sorted.size()*sizeof(PetscInt)<<",\"label_index_cap_bytes\":"<<labelIndexCap<<",\"largest_label_stratum_points\":"<<largestLabelStratum<<"},\"timing\":{\"entities_incidence_seconds\":"<<entityEnd-start<<",\"labels_close_seconds\":"<<labelEnd-entityEnd<<"},\"rank_hwm_bytes\":"<<HighWaterBytes()<<"}\n";
    SmallFile(base+"/manifest.json",manifest.str());
  }catch(const std::exception &error) {
    SETERRQ(PETSC_COMM_WORLD,PETSC_ERR_LIB,"Mesh stream failed: %s",error.what());
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Run()
{
  char mode[32] = "", input[PETSC_MAX_PATH_LEN] = "", output[PETSC_MAX_PATH_LEN] = "", format[32] = "exodus";
  char streamDir[PETSC_MAX_PATH_LEN]="",capText[64]="",globalCapText[64]="",labelCapText[64]="536870912";
  char exodusReader[32]="native",indexedWorkText[64]="1073741824";
  char shaBackend[32]="portable";
  PetscInt indexedChunk=65536;
  PetscBool help = PETSC_FALSE;
  PetscBool stream = PETSC_FALSE;
  PetscBool builtinReuse=PETSC_FALSE;
  PetscInt maxCells = 20000;
  PetscInt bufferBytes=8*1024*1024;
  PetscReal progressSeconds=30;
  PetscMPIInt rank, ranks;
  PetscFunctionBeginUser;
  PetscCall(PetscOptionsHasName(NULL, NULL, "-help", &help));
  if (help) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD, &rank));
  PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD, &ranks));
  PetscCall(PetscOptionsGetString(NULL, NULL, "-cache_mode", mode, sizeof(mode), NULL));
  PetscCall(PetscOptionsGetString(NULL, NULL, "-cache_input", input, sizeof(input), NULL));
  PetscCall(PetscOptionsGetString(NULL, NULL, "-cache_output", output, sizeof(output), NULL));
  PetscCall(PetscOptionsGetString(NULL, NULL, "-cache_format", format, sizeof(format), NULL));
  PetscCall(PetscOptionsGetString(NULL,NULL,"-cache_sha256_backend",shaBackend,sizeof(shaBackend),NULL));
  PetscCheck(std::string(shaBackend)==ddconf_stream::Sha256BackendName(),PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Requested SHA backend differs from this explicitly compiled driver; fallback is forbidden");
  std::string cryptoIdentity;
  try {cryptoIdentity=ddconf_stream::Sha256RuntimeIdentityJson();}
  catch(const std::exception &error) {SETERRQ(PETSC_COMM_WORLD,PETSC_ERR_LIB,"SHA provider identity failed: %s",error.what());}
  PetscCall(PetscOptionsGetString(NULL,NULL,"-cache_exodus_reader",exodusReader,sizeof(exodusReader),NULL));
  PetscCall(PetscOptionsGetString(NULL,NULL,"-cache_indexed_max_work_bytes",indexedWorkText,sizeof(indexedWorkText),NULL));
  PetscCall(PetscOptionsGetInt(NULL,NULL,"-cache_indexed_chunk_entries",&indexedChunk,NULL));
  PetscCheck(std::string(exodusReader)=="native"||std::string(exodusReader)=="indexed",PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Explicit Exodus reader must be native or indexed; fallback is forbidden");
  PetscCheck(indexedWorkText[0]&&std::all_of(indexedWorkText,indexedWorkText+std::strlen(indexedWorkText),[](char c){return c>='0'&&c<='9';}),PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Invalid indexed working-array bound");
  errno=0;const std::uint64_t indexedWorkCap=strtoull(indexedWorkText,NULL,10);
  PetscCheck(!errno&&indexedWorkCap>0&&indexedWorkCap<=std::uint64_t(INT64_MAX),PETSC_COMM_WORLD,PETSC_ERR_ARG_OUTOFRANGE,"Invalid indexed working-array bound");
  PetscCall(PetscOptionsGetInt(NULL, NULL, "-cache_probe_max_cells", &maxCells, NULL));
  PetscCall(PetscOptionsGetBool(NULL,NULL,"-cache_stream",&stream,NULL));
  PetscCall(PetscOptionsGetBool(NULL,NULL,"-cache_stream_builtin_key_reuse",&builtinReuse,NULL));
  PetscCheck(!builtinReuse||stream,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Builtin key reuse requires explicit streaming mode");
  PetscCall(PetscOptionsGetString(NULL,NULL,"-cache_stream_dir",streamDir,sizeof(streamDir),NULL));
  PetscCall(PetscOptionsGetString(NULL,NULL,"-cache_stream_max_bytes",capText,sizeof(capText),NULL));
  PetscCall(PetscOptionsGetString(NULL,NULL,"-cache_stream_total_max_bytes",globalCapText,sizeof(globalCapText),NULL));
  PetscCall(PetscOptionsGetInt(NULL,NULL,"-cache_stream_buffer_bytes",&bufferBytes,NULL));
  PetscCall(PetscOptionsGetString(NULL,NULL,"-cache_stream_label_index_bytes",labelCapText,sizeof(labelCapText),NULL));
  PetscCall(PetscOptionsGetReal(NULL,NULL,"-cache_stream_progress_seconds",&progressSeconds,NULL));
  streamingActive=stream;
  std::uint64_t cap=0;
  std::uint64_t totalCap=0;
  std::uint64_t labelIndexCap=0;
  if(stream) {
    PetscCheck(streamDir[0] && capText[0] && std::all_of(capText,capText+strlen(capText),[](char c){return c>='0'&&c<='9';}),PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Streaming requires an explicit scratch directory and positive byte cap");
    errno=0;cap=strtoull(capText,NULL,10);
    PetscCheck(!errno && cap>0 && cap<=std::uint64_t(INT64_MAX),PETSC_COMM_WORLD,PETSC_ERR_ARG_OUTOFRANGE,"Invalid streaming output cap");
    PetscCheck(globalCapText[0] && std::all_of(globalCapText,globalCapText+std::strlen(globalCapText),[](char c){return c>='0'&&c<='9';}),PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Explicit global byte cap is required");
    errno=0;totalCap=strtoull(globalCapText,NULL,10);
    PetscCheck(!errno && totalCap>0 && totalCap<=std::uint64_t(INT64_MAX),PETSC_COMM_WORLD,PETSC_ERR_ARG_OUTOFRANGE,"Invalid global byte cap");
    PetscCheck(bufferBytes>=4096 && bufferBytes<=64*1024*1024,PETSC_COMM_WORLD,PETSC_ERR_ARG_OUTOFRANGE,"Stream buffer must be 4KiB..64MiB per file");
    PetscCheck(labelCapText[0] && std::all_of(labelCapText,labelCapText+std::strlen(labelCapText),[](char c){return c>='0'&&c<='9';}),PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Invalid label-index byte cap");
    errno=0;labelIndexCap=strtoull(labelCapText,NULL,10);
    PetscCheck(!errno && labelIndexCap>0 && labelIndexCap<=std::uint64_t(INT64_MAX),PETSC_COMM_WORLD,PETSC_ERR_ARG_OUTOFRANGE,"Invalid label-index byte cap");
    PetscCheck(!PetscIsInfOrNanReal(progressSeconds)&&progressSeconds>=1&&progressSeconds<=300,PETSC_COMM_WORLD,PETSC_ERR_ARG_OUTOFRANGE,"Progress interval must be 1..300 seconds");
  }
  const bool write = std::string(mode) == "write", probe = std::string(mode) == "probe";
  PetscCheck((write || probe) && input[0], PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "Specify -cache_mode write|probe -cache_input path");
  PetscCheck(std::string(format) == "exodus" || std::string(format) == "hdf5", PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "cache_format must be exodus or hdf5");
  PetscCheck(!write || (ranks == 1 && output[0] && std::string(format) == "exodus"), PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "Conversion requires one rank, Exodus input and a fresh output");
  PetscCheck(!stream || write || std::string(format)=="hdf5",PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Streaming source evidence is emitted during conversion; streaming probes load HDF5 only");
  const char *directory = std::getenv("DDCONF_RUN_DIR");
  PetscCheck(directory && directory[0], PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "Use the common launcher with a fresh DDCONF_RUN_DIR");
  DM dm;
  PetscLogDouble start, loaded, streamed, finished;
  PetscCall(PetscTime(&start));
  if(stream)PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_STAGE stage=load_begin rank0_hwm_bytes=%llu\n",(unsigned long long)HighWaterBytes()));
  PetscCall(Load(input, std::string(format) == "hdf5" ? PETSC_TRUE : PETSC_FALSE, exodusReader, indexedWorkCap, indexedChunk, &dm));
  PetscCall(PetscTime(&loaded));
  const auto loadHwm=HighWaterBytes();
  streamed=loaded;
  if(stream) {
    PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_STAGE stage=load_end seconds=%.9f rank0_hwm_bytes=%llu\n",(double)(loaded-start),(unsigned long long)loadHwm));
    PetscCall(Stream(dm,streamDir,format,rank,ranks,cap,totalCap,std::size_t(bufferBytes),labelIndexCap,progressSeconds,builtinReuse));
    PetscCall(PetscTime(&streamed));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_STAGE stage=stream_end seconds=%.9f rank0_hwm_bytes=%llu\n",(double)(streamed-loaded),(unsigned long long)HighWaterBytes()));
  }
  if (write) {
    int fd = open(output, O_WRONLY | O_CREAT | O_EXCL, 0600);
    PetscCheck(fd >= 0, PETSC_COMM_SELF, PETSC_ERR_FILE_OPEN, "Output already exists or cannot be exclusively reserved");
    close(fd);
    PetscInt labels;
    PetscCall(DMGetNumLabels(dm, &labels));
    for (PetscInt l = 0; l < labels; ++l) {
      const char *name;
      PetscCall(DMGetLabelName(dm, l, &name));
      PetscCall(DMSetLabelOutput(dm, name, PETSC_TRUE));
    }
    PetscViewer viewer;
    _n_DMPlexStorageVersion version{3, 0, 0};
    PetscCall(PetscViewerHDF5Open(PETSC_COMM_WORLD, output, FILE_MODE_WRITE, &viewer));
    PetscCall(PetscViewerPushFormat(viewer, PETSC_VIEWER_HDF5_PETSC));
    PetscCall(PetscViewerHDF5SetSPOutput(viewer, PETSC_FALSE));
    PetscCall(PetscViewerHDF5SetDMPlexStorageVersionWriting(viewer, &version));
    if(stream)PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_STAGE stage=hdf5_write_begin rank0_hwm_bytes=%llu\n",(unsigned long long)HighWaterBytes()));
    PetscCall(DMView(dm, viewer));
    PetscCall(PetscViewerDestroy(&viewer));
    if(stream)PetscCall(PetscPrintf(PETSC_COMM_WORLD,"MESH_CACHE_STAGE stage=hdf5_write_end rank0_hwm_bytes=%llu\n",(unsigned long long)HighWaterBytes()));
  } else if(!stream) PetscCall(Probe(dm, directory, rank, ranks, maxCells));
  PetscCall(PetscTime(&finished));
  std::ostringstream filename;
  filename << directory << "/mesh-cache-driver-rank-" << std::setw(6) << std::setfill('0') << rank << ".json";
  int fd = open(filename.str().c_str(), O_WRONLY | O_CREAT | O_EXCL, 0600);
  PetscCheck(fd >= 0, PETSC_COMM_SELF, PETSC_ERR_FILE_OPEN, "Metadata already exists");
  close(fd);
  std::ofstream report(filename.str());
  report << std::setprecision(17) << "{\"schema_version\":1,\"passed\":true,\"mode\":" << Quote(mode) << ",\"rank\":" << rank << ",\"ranks\":" << ranks
         <<",\"reader_backend\":"<<Quote(std::string(format)=="hdf5"?"petsc_hdf5":exodusReader)<<",\"indexed_work_max_bytes\":"<<indexedWorkCap<<",\"indexed_chunk_entries\":"<<indexedChunk
         <<",\"stream_builtin_key_reuse\":"<<(builtinReuse?"true":"false")
         <<",\"sha256_backend\":"<<Quote(ddconf_stream::Sha256BackendName())<<",\"sha256_provider_version\":"<<Quote(ddconf_stream::Sha256ProviderVersion())<<",\"actual_libcrypto\":"<<cryptoIdentity
         << ",\"dm_name\":" << Quote(meshName) << ",\"storage_version\":\"3.0.0\",\"distribution_name\":null,\"fully_interpolated\":true,\"load_seconds\":" << loaded-start << ",\"write_or_probe_seconds\":" << finished-loaded
         <<",\"streaming\":"<<(stream?"true":"false")<<",\"stream_seconds\":"<<streamed-loaded<<",\"hdf5_write_seconds\":"<<(write?finished-streamed:0)<<",\"load_hwm_bytes\":"<<loadHwm<<",\"complete_hwm_bytes\":"<<HighWaterBytes()<<"}\n";
  report.close();
  PetscCheck(report.good(), PETSC_COMM_SELF, PETSC_ERR_FILE_WRITE, "Metadata write failed");
  PetscCall(DMDestroy(&dm));
  PetscCall(PetscPrintf(PETSC_COMM_WORLD, "MESH_CACHE passed=1 mode=%s ranks=%d\n", mode, ranks));
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc, char **argv)
{
  PetscErrorCode ierr = PetscInitialize(&argc, &argv, NULL, "Explicit PETSc topology cache; use mesh_cache.py for immutable receipts.\n");
  if (ierr) return (int)ierr;
  ierr = Run();
  if (ierr) { if(streamingActive) MPI_Abort(PETSC_COMM_WORLD,(int)ierr); return (int)ierr; }
  return (int)PetscFinalize();
}
