// Optional public-API TET4 Exodus reader. Never silently falls back to native.
#ifndef DDCONF_MESH_CACHE_EXODUS_INDEXED_HXX
#define DDCONF_MESH_CACHE_EXODUS_INDEXED_HXX

#include <petscdmplex.h>
#include <exodusII.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <limits>
#include <string>
#include <sys/resource.h>
#include <vector>

namespace ddconf_indexed {

struct ExodusFile {
  int id=-1;
  ~ExodusFile() { if(id>=0)ex_close(id); }
};

static PetscErrorCode Ex(int code,const char operation[])
{
  PetscFunctionBeginUser;
  PetscCheck(code>=0,PETSC_COMM_SELF,PETSC_ERR_FILE_READ,"Indexed Exodus %s failed: %d",operation,code);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static std::uint64_t Hwm()
{
  struct rusage usage;
  return getrusage(RUSAGE_SELF,&usage)==0?std::uint64_t(usage.ru_maxrss)*1024:0;
}

static PetscErrorCode Stage(const char stage[],PetscInt processed,PetscLogDouble start)
{
  PetscLogDouble now;
  PetscFunctionBeginUser;
  PetscCall(PetscTime(&now));
  PetscCall(PetscPrintf(PETSC_COMM_SELF,"MESH_CACHE_INDEXED stage=%s processed=%" PetscInt_FMT " elapsed=%.9f hwm_bytes=%llu\n",stage,processed,(double)(now-start),(unsigned long long)Hwm()));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Budget(std::uint64_t bytes,std::uint64_t cap,const char stage[])
{
  PetscFunctionBeginUser;
  PetscCheck(bytes<=cap,PETSC_COMM_SELF,PETSC_ERR_MEM,"Indexed reader %s working arrays require %llu bytes; configured bound %llu excludes PETSc DM storage",stage,(unsigned long long)bytes,(unsigned long long)cap);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode RangeLabel(DM dm,const char name[],PetscInt first,PetscInt size,PetscInt value)
{
  DMLabel label;
  IS points;
  PetscFunctionBeginUser;
  if(!size)PetscFunctionReturn(PETSC_SUCCESS); // Native only creates nonempty set labels.
  PetscCall(DMCreateLabel(dm,name));
  PetscCall(DMGetLabel(dm,name,&label));
  PetscCall(ISCreateStride(PETSC_COMM_SELF,size,first,1,&points));
  PetscCall(DMLabelSetStratumIS(label,value,points));
  PetscCall(ISDestroy(&points));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode FaceVertices(DM dm,PetscInt face,std::array<PetscInt,3> *vertices)
{
  PetscInt n,*closure=NULL,used=0;
  PetscFunctionBeginUser;
  PetscCall(DMPlexGetTransitiveClosure(dm,face,PETSC_TRUE,&n,&closure));
  for(PetscInt i=0;i<n;++i) {
    PetscInt depth;
    PetscCall(DMPlexGetPointDepth(dm,closure[2*i],&depth));
    if(depth==0) {
      PetscCheck(used<3,PETSC_COMM_SELF,PETSC_ERR_SUP,"Indexed reader requires triangular faces");
      (*vertices)[used++]=closure[2*i];
    }
  }
  PetscCall(DMPlexRestoreTransitiveClosure(dm,face,PETSC_TRUE,&n,&closure));
  PetscCheck(used==3,PETSC_COMM_SELF,PETSC_ERR_SUP,"Indexed reader requires three distinct face vertices");
  std::sort(vertices->begin(),vertices->end());
  PetscCheck((*vertices)[0]<(*vertices)[1]&&(*vertices)[1]<(*vertices)[2],PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"Repeated vertex in a side face");
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Create(MPI_Comm comm,const char input[],std::uint64_t workCap,PetscInt chunk,DM *dm)
{
  PetscMPIInt ranks;
  PetscLogDouble start;
  PetscFunctionBeginUser;
  PetscCallMPI(MPI_Comm_size(comm,&ranks));
  PetscCheck(ranks==1,comm,PETSC_ERR_SUP,"Indexed Exodus construction is one-rank only; distributed readers use the HDF5 cache");
  PetscCheck(chunk>=4096&&chunk<=1048576,comm,PETSC_ERR_ARG_OUTOFRANGE,"Indexed chunk must be 4096..1048576 entries");
  PetscCheck(sizeof(PetscReal)==8,comm,PETSC_ERR_SUP,"Indexed reader requires binary64 PetscReal");
  PetscCall(PetscTime(&start));
  ExodusFile file;
  int cpu=8,io=0;
  float version;
  file.id=ex_open(input,EX_READ,&cpu,&io,&version);
  PetscCheck(file.id>=0,comm,PETSC_ERR_FILE_OPEN,"Cannot open indexed Exodus input");
  PetscCall(Ex(ex_set_int64_status(file.id,0),"set 32-bit API"));
  char title[MAX_LINE_LENGTH+1]={};
  int dimension,nodes,cells,blocks,nodeSets,sideSets;
  PetscCall(Ex(ex_get_init(file.id,title,&dimension,&nodes,&cells,&blocks,&nodeSets,&sideSets),"get init"));
  PetscCheck(dimension==3&&nodes>0&&cells>0&&blocks>0&&nodeSets>=0&&sideSets>=0,comm,PETSC_ERR_SUP,"Indexed reader admits nonempty 3D TET4 meshes only");
  PetscCheck(std::int64_t(nodes)+cells<=PETSC_MAX_INT&&std::int64_t(cells)*4<=PETSC_MAX_INT,comm,PETSC_ERR_SUP,"Indexed cell-list exceeds PetscInt indexing");
  PetscCall(Stage("open",cells,start));
  PetscCall(Budget(std::uint64_t(cells)*4*sizeof(PetscInt)+std::uint64_t(chunk)*4*sizeof(int)+std::uint64_t(blocks)*3*sizeof(int),workCap,"connectivity"));
  std::vector<int> ids(blocks),sizes(blocks),blockFirst(blocks),buffer(std::size_t(chunk)*4);
  std::vector<PetscInt> connectivity(std::size_t(cells)*4);
  PetscCall(Ex(ex_get_ids(file.id,EX_ELEM_BLOCK,ids.data()),"block ids"));
  PetscInt offset=0;
  PetscLogDouble last=start;
  for(int b=0;b<blocks;++b) {
    char type[MAX_STR_LENGTH+1]={};
    int count,corners,edges,faces,attributes;
    PetscCall(Ex(ex_get_block(file.id,EX_ELEM_BLOCK,ids[b],type,&count,&corners,&edges,&faces,&attributes),"get TET4 block"));
    PetscCheck((std::string(type)=="TETRA"||std::string(type)=="TET4")&&corners==4&&count>=0,comm,PETSC_ERR_SUP,"Indexed backend supports native TETRA/TET4 blocks with exactly four corners; got %s/%d",type,corners);
    PetscCheck(offset+std::int64_t(count)<=cells,comm,PETSC_ERR_ARG_WRONG,"Block cells exceed Exodus total");
    sizes[b]=count;blockFirst[b]=offset;
    for(int first=0;first<count;first+=chunk) {
      int n=std::min<int>(chunk,count-first);
      PetscCall(Ex(ex_get_partial_conn(file.id,EX_ELEM_BLOCK,ids[b],first+1,n,buffer.data(),NULL,NULL),"partial connectivity"));
      for(int i=0;i<n;++i) {
        PetscInt *cone=connectivity.data()+std::size_t(offset+first+i)*4;
        for(int k=0;k<4;++k) {
          const int node=buffer[std::size_t(i)*4+k];
          PetscCheck(node>=1&&node<=nodes,comm,PETSC_ERR_ARG_WRONG,"Connectivity vertex outside Exodus range");
          cone[k]=node-1;
        }
        auto sorted=std::array<PetscInt,4>{cone[0],cone[1],cone[2],cone[3]};
        std::sort(sorted.begin(),sorted.end());
        PetscCheck(std::adjacent_find(sorted.begin(),sorted.end())==sorted.end(),comm,PETSC_ERR_ARG_WRONG,"Repeated vertex in source tetrahedron");
        PetscCall(DMPlexInvertCell(DM_POLYTOPE_TETRAHEDRON,cone));
      }
      PetscLogDouble now;PetscCall(PetscTime(&now));
      if(now-last>=30){PetscCall(Stage("read_connectivity",offset+first+n,start));last=now;}
    }
    offset+=count;
  }
  PetscCheck(offset==cells,comm,PETSC_ERR_ARG_WRONG,"TET4 block counts differ from total cells");
  PetscCall(Stage("build_cell_list_begin",cells,start));
  PetscCall(DMCreate(comm,dm));
  PetscCall(DMSetType(*dm,DMPLEX));
  PetscCall(DMSetDimension(*dm,3));
  PetscCall(DMCreateLabel(*dm,"celltype"));
  PetscCall(DMPlexBuildFromCellList(*dm,cells,nodes,4,connectivity.data()));
  std::vector<PetscInt>().swap(connectivity);
  std::vector<int>().swap(buffer);
  PetscCall(RangeLabel(*dm,"celltype",0,cells,DM_POLYTOPE_TETRAHEDRON));
  PetscCall(RangeLabel(*dm,"celltype",cells,nodes,DM_POLYTOPE_POINT));
  for(int b=0;b<blocks;++b)PetscCall(RangeLabel(*dm,"Cell Sets",blockFirst[b],sizes[b],ids[b]));
  PetscCall(Stage("interpolate_begin",cells,start));
  DM interpolated;
  PetscCall(DMPlexInterpolate(*dm,&interpolated));
  PetscCall(DMDestroy(dm));
  *dm=interpolated;
  PetscInt cStart,cEnd,vStart,vEnd;
  PetscCall(DMPlexGetHeightStratum(*dm,0,&cStart,&cEnd));
  PetscCall(DMPlexGetDepthStratum(*dm,0,&vStart,&vEnd));
  PetscCheck(cStart==0&&cEnd==cells&&vStart==cells&&vEnd==cells+nodes,comm,PETSC_ERR_SUP,"Public interpolation changed the required original cell/vertex numbering");
  PetscCall(Stage("interpolate_end",cells,start));
  std::vector<int>().swap(ids);std::vector<int>().swap(sizes);std::vector<int>().swap(blockFirst);
  PetscCall(Budget(std::uint64_t(nodes)*3*sizeof(PetscReal)+std::uint64_t(chunk)*3*sizeof(double),workCap,"coordinates"));
  std::vector<PetscReal> xyz(std::size_t(nodes)*3);
  std::vector<double> x(chunk),y(chunk),z(chunk);
  for(int first=0;first<nodes;first+=chunk) {
    int n=std::min<int>(chunk,nodes-first);
    PetscCall(Ex(ex_get_partial_coord(file.id,first+1,n,x.data(),y.data(),z.data()),"partial coordinates"));
    for(int i=0;i<n;++i)for(int k=0;k<3;++k) {
      const double value=(k==0?x[i]:k==1?y[i]:z[i]);
      PetscCheck(std::isfinite(value),comm,PETSC_ERR_FP,"Nonfinite source coordinate");
      xyz[std::size_t(first+i)*3+k]=value;
    }
  }
  PetscCall(DMPlexBuildCoordinatesFromCellList(*dm,3,xyz.data()));
  std::vector<PetscReal>().swap(xyz);
  std::vector<double>().swap(x);std::vector<double>().swap(y);std::vector<double>().swap(z);
  PetscCall(Stage("coordinates_end",nodes,start));
  PetscCall(Budget(std::uint64_t(nodeSets+sideSets)*sizeof(int)+std::uint64_t(chunk)*sizeof(int),workCap,"set identifiers"));
  std::vector<int> setIds(nodeSets),entries(chunk);
  if(nodeSets)PetscCall(Ex(ex_get_ids(file.id,EX_NODE_SET,setIds.data()),"node-set ids"));
  for(int id:setIds) {
    int count,dist;
    PetscCall(Ex(ex_get_set_param(file.id,EX_NODE_SET,id,&count,&dist),"node-set size"));
    PetscCheck(count>=0,comm,PETSC_ERR_ARG_WRONG,"Invalid node-set count");
    for(int first=0;first<count;first+=chunk) {
      int n=std::min<int>(chunk,count-first);
      PetscCall(Ex(ex_get_partial_set(file.id,EX_NODE_SET,id,first+1,n,entries.data(),NULL),"partial node set"));
      for(int i=0;i<n;++i) {
        PetscCheck(entries[i]>=1&&entries[i]<=nodes,comm,PETSC_ERR_ARG_WRONG,"Node-set vertex outside source range");
        PetscCall(DMSetLabelValue(*dm,"Vertex Sets",cells+entries[i]-1,id));
      }
    }
  }
  std::vector<int>().swap(entries);
  setIds.resize(sideSets);
  if(sideSets)PetscCall(Ex(ex_get_ids(file.id,EX_SIDE_SET,setIds.data()),"side-set ids"));
  PetscInt processed=0;
  for(int id:setIds) {
    int count,dist;
    PetscCall(Ex(ex_get_set_param(file.id,EX_SIDE_SET,id,&count,&dist),"side-set size"));
    PetscCheck(count>=0&&std::int64_t(count)*4<=std::numeric_limits<int>::max(),comm,PETSC_ERR_ARG_WRONG,"Invalid side-set count");
    PetscCall(Budget(std::uint64_t(sideSets)*sizeof(int)+std::uint64_t(count)*6*sizeof(int),workCap,"side-set arrays"));
    std::vector<int> counts(count),sideVertices(std::size_t(count)*4),element(count);
    PetscCall(Ex(ex_get_side_set_node_list(file.id,id,counts.data(),sideVertices.data()),"side-set node list"));
    PetscCall(Ex(ex_get_set(file.id,EX_SIDE_SET,id,element.data(),NULL),"side-set owning elements"));
    char name[MAX_STR_LENGTH+1]={};
    const int nameError=ex_get_name(file.id,EX_SIDE_SET,id,name);
    if(nameError==0&&!name[0])std::copy_n("Face Sets",10,name);
    std::size_t vertexOffset=0;
    for(int f=0;f<count;++f,++processed) {
      PetscCheck(counts[f]==3&&element[f]>=1&&element[f]<=cells,comm,PETSC_ERR_ARG_WRONG,"TET4 side must contain exactly three vertices and a valid owning element");
      std::array<PetscInt,3> expected;
      for(int k=0;k<3;++k) {
        const int node=sideVertices[vertexOffset++];
        PetscCheck(node>=1&&node<=nodes,comm,PETSC_ERR_ARG_WRONG,"Side vertex outside source range");
        expected[k]=cells+node-1;
      }
      std::sort(expected.begin(),expected.end());
      PetscInt n,match=-1,matches=0;const PetscInt *faces;
      PetscCall(DMPlexGetConeSize(*dm,element[f]-1,&n));
      PetscCall(DMPlexGetCone(*dm,element[f]-1,&faces));
      PetscCheck(n==4,comm,PETSC_ERR_SUP,"Indexed side lookup requires four actual TET4 cone faces");
      for(PetscInt j=0;j<n;++j) {
        std::array<PetscInt,3> actual;
        PetscCall(FaceVertices(*dm,faces[j],&actual));
        if(actual==expected){match=faces[j];++matches;}
      }
      PetscCheck(matches==1,comm,PETSC_ERR_ARG_WRONG,"Exodus side %d in set %d matches %" PetscInt_FMT " faces in its owning tetrahedron",f,id,matches);
      PetscCall(DMSetLabelValue(*dm,"Face Sets",match,id));
      if(nameError==0)PetscCall(DMSetLabelValue(*dm,name,match,id));
      if((processed&65535)==0) {
        PetscLogDouble now;PetscCall(PetscTime(&now));
        if(now-last>=30){PetscCall(Stage("local_side_lookup",processed,start));last=now;}
      }
    }
  }
  PetscCall(Stage("local_side_lookup_end",processed,start));
  PetscCall(Ex(ex_close(file.id),"close"));
  file.id=-1;
  PetscFunctionReturn(PETSC_SUCCESS);
}
} // namespace ddconf_indexed
#endif
