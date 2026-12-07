#pragma once

#include "mesh_transfer_remote.hxx"
#include "transfer_point_format.hxx"
#include <petscdmplex.h>
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <sstream>
#include <string>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

/* Opt-in, bounded diagnostic. It observes the existing E; it creates no second
   matrix/vector and never gathers points on rank0. No formal profile enables it. */
namespace mesh_transfer_point_export {
struct Config {
  PetscBool enabled=PETSC_FALSE;
  std::string directory;
  PetscInt rankCap=16*1024*1024,totalCap=64*1024*1024;
  PetscMPIInt rank=0,ranks=0;
};
inline std::string Quote(const std::string& s)
{
  std::ostringstream o;o<<'"';for(unsigned char c:s){if(c=='"'||c=='\\')o<<'\\'<<c;else if(c<32){const char *h="0123456789abcdef";o<<"\\u00"<<h[c>>4]<<h[c&15];}else o<<c;}o<<'"';return o.str();
}
inline PetscErrorCode Read(DM fine,Config& c)
{
  char path[PETSC_MAX_PATH_LEN]="";MPI_Comm comm=PetscObjectComm((PetscObject)fine);
  PetscFunctionBegin;
  PetscCall(PetscOptionsGetString(NULL,NULL,"-mesh_transfer_point_export_dir",path,sizeof(path),NULL));
  c.enabled=(PetscBool)(path[0]!=0);if(!c.enabled)PetscFunctionReturn(PETSC_SUCCESS);
  c.directory=path;PetscCallMPI(MPI_Comm_rank(comm,&c.rank));PetscCallMPI(MPI_Comm_size(comm,&c.ranks));
  PetscCall(PetscOptionsGetInt(NULL,NULL,"-mesh_transfer_point_export_max_rank_bytes",&c.rankCap,NULL));
  PetscCall(PetscOptionsGetInt(NULL,NULL,"-mesh_transfer_point_export_max_total_bytes",&c.totalCap,NULL));
  PetscCheck(c.directory[0]=='/'&&c.directory.find("/../")==std::string::npos&&c.directory.find("/./")==std::string::npos&&c.directory.back()!='/'&&c.directory.find("//")==std::string::npos&&c.directory.find('\n')==std::string::npos,comm,PETSC_ERR_ARG_WRONG,"Transfer point output must be a canonical absolute fresh directory");
  PetscCheck(c.rankCap>0&&c.rankCap<=1024*1024*1024&&c.totalCap>0&&c.totalCap<=1024*1024*1024,comm,PETSC_ERR_ARG_OUTOFRANGE,"Transfer point byte caps must be in 1..1GiB");
  PetscCheck(sizeof(PetscReal)==8&&sizeof(PetscInt)==4,comm,PETSC_ERR_SUP,"Transfer point v1 requires real-double/int32 PETSc");
#if defined(PETSC_USE_COMPLEX)
  SETERRQ(comm,PETSC_ERR_SUP,"Transfer point v1 requires real PETSc");
#endif
  PetscFunctionReturn(PETSC_SUCCESS);
}
inline PetscErrorCode Preflight(DM fine,const Config& c,PetscInt vertices,const std::vector<PetscInt>& components)
{
  MPI_Comm comm=PetscObjectComm((PetscObject)fine);PetscInt64 local=vertices,total;PetscMPIInt localBad=0,anyBad=0;
  PetscFunctionBegin;if(!c.enabled)PetscFunctionReturn(PETSC_SUCCESS);
  PetscCheck(components.size()==2&&components[0]==3&&components[1]==1,comm,PETSC_ERR_SUP,"Transfer point v1 requires velocity3/pressure1 P1 fields");
  PetscCallMPI(MPI_Allreduce(&local,&total,1,MPIU_INT64,MPI_SUM,comm));
  if(local*transfer_point_format::bytes>c.rankCap||total*transfer_point_format::bytes>c.totalCap)localBad=1;
  PetscCallMPI(MPI_Allreduce(&localBad,&anyBad,1,MPI_INT,MPI_MAX,comm));
  PetscCheck(!anyBad,comm,PETSC_ERR_MEM,"Transfer point diagnostic byte cap exceeded before output creation");
  int length=(int)c.directory.size(),rootLength=length;PetscCallMPI(MPI_Bcast(&rootLength,1,MPI_INT,0,comm));
  std::vector<char> rootPath((size_t)rootLength+1);if(c.rank==0)std::copy(c.directory.begin(),c.directory.end(),rootPath.begin());
  PetscCallMPI(MPI_Bcast(rootPath.data(),rootLength,MPI_CHAR,0,comm));
  localBad=(PetscMPIInt)(length!=rootLength||c.directory!=std::string(rootPath.data(),rootLength));
  PetscCallMPI(MPI_Allreduce(&localBad,&anyBad,1,MPI_INT,MPI_MAX,comm));PetscCheck(!anyBad,comm,PETSC_ERR_ARG_INCOMP,"Transfer point directory differs across ranks");
  PetscFunctionReturn(PETSC_SUCCESS);
}
inline bool FreshDirectory(const std::string& path)
{
  if(path.size()<2||(path.size()>=3&&path.compare(path.size()-3,3,"/..")==0)||path.compare(path.size()-2,2,"/.")==0)return false;
  for(size_t slash=path.find('/',1);slash!=std::string::npos;slash=path.find('/',slash+1)){
    struct stat s;if(lstat(path.substr(0,slash).c_str(),&s)||!S_ISDIR(s.st_mode)||S_ISLNK(s.st_mode))return false;
  }
  return mkdir(path.c_str(),0700)==0;
}
struct Output {
  FILE *file=NULL;std::array<char,65536> buffer{};std::uint64_t bytes=0;
  bool Open(const std::string& path){int fd=open(path.c_str(),O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);if(fd<0)return false;file=fdopen(fd,"wb");if(!file){close(fd);return false;}return setvbuf(file,buffer.data(),_IOFBF,buffer.size())==0;}
  bool Write(const void *data,size_t n){if(!file||fwrite(data,1,n,file)!=n)return false;bytes+=n;return true;}
  bool Close(){if(!file)return false;FILE *f=file;file=NULL;return fclose(f)==0;}
  ~Output(){if(file)fclose(file);}
};
inline double Cpu(const rusage& r){return r.ru_utime.tv_sec+r.ru_utime.tv_usec*1e-6+r.ru_stime.tv_sec+r.ru_stime.tv_usec*1e-6;}
inline unsigned Bits(unsigned char mask){unsigned n=0;for(;mask;mask>>=1)n+=mask&1;return n;}

template<class ComponentIndex>
PetscErrorCode Write(DM fine,Mat interpolation,PetscSection section,const std::vector<PetscInt>& vertices,
                     const std::vector<PetscReal>& xyz,const std::vector<MeshP1Support>& supports,
                     const MeshP1SearchDiagnostics& search,const Config& c,ComponentIndex index)
{
  MPI_Comm comm=PetscObjectComm((PetscObject)fine);PetscMPIInt bad=0,anyBad=0;PetscInt lo,hi,localZero=0,globalZero=0;IS zero=NULL;
  PetscLogDouble started,ended;struct rusage usage0{},usage1{};std::vector<PetscInt> zeros;
  PetscInt64 counts[9]={0,0,0,0,0,0,0,0,0},global[9];double localCpu=0,localWall=0,maxWall=0,sumCpu=0;
  PetscFunctionBegin;if(!c.enabled)PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscTime(&started));getrusage(RUSAGE_SELF,&usage0);
  PetscCall(MatGetOwnershipRange(interpolation,&lo,&hi));PetscCall(MatFindZeroRows(interpolation,&zero));
  if(zero){const PetscInt *a;PetscCall(ISGetLocalSize(zero,&localZero));PetscCall(ISGetSize(zero,&globalZero));PetscCall(ISGetIndices(zero,&a));if(localZero)zeros.assign(a,a+localZero);PetscCall(ISRestoreIndices(zero,&a));}
  PetscCall(ISDestroy(&zero));std::sort(zeros.begin(),zeros.end());
  PetscCheck(std::adjacent_find(zeros.begin(),zeros.end())==zeros.end()&&(zeros.empty()||(zeros.front()>=lo&&zeros.back()<hi)),comm,PETSC_ERR_PLIB,"Invalid owned exact-zero IS");
  PetscCheck(vertices.size()==supports.size()&&xyz.size()==3*vertices.size()&&search.moved.size()==vertices.size()&&search.queries.size()==vertices.size()&&search.repaired.size()==vertices.size(),comm,PETSC_ERR_PLIB,"Transfer point diagnostic array coverage mismatch");
  if(c.rank==0&&!FreshDirectory(c.directory))bad=1;
  PetscCallMPI(MPI_Bcast(&bad,1,MPI_INT,0,comm));PetscCheck(!bad,comm,PETSC_ERR_FILE_OPEN,"Transfer point output directory is not fresh or has unsafe ancestors");
  char label[64];PetscCall(PetscSNPrintf(label,sizeof(label),"rank-%06d",(int)c.rank));
  const std::string stem=c.directory+"/"+label;Output output;if(!output.Open(stem+".bin"))bad=1;
  std::string failure;
  for(size_t i=0;i<vertices.size();++i){
    unsigned char freeMask=0,zeroMask=0,constrainedMask=0,zeroWeightMask=0,unexplainedMask=0;
    const auto& support=supports[i];
    PetscCheck(support.columns.size()==16&&support.sourceRank>=0,comm,PETSC_ERR_PLIB,"Invalid final P1 support for point diagnostic");
    for(PetscInt flat=0;flat<4;++flat){
      PetscInt row;PetscCall(index(vertices[i],flat<3?0:1,flat<3?flat:0,&row));if(row<0)continue;
      PetscCheck(row>=lo&&row<hi,comm,PETSC_ERR_PLIB,"Transfer point free row is not owned");freeMask|=(unsigned char)(1u<<flat);++counts[1];
      bool anyColumn=false,anyValue=false;
      for(PetscInt k=0;k<4;++k)if(support.columns[4*k+flat]>=0){anyColumn=true;anyValue=anyValue||(support.weights[k]!=0);}
      if(std::binary_search(zeros.begin(),zeros.end(),row)){
        zeroMask|=(unsigned char)(1u<<flat);++counts[2];
        if(!anyColumn)constrainedMask|=(unsigned char)(1u<<flat);
        else if(!anyValue)zeroWeightMask|=(unsigned char)(1u<<flat);
        else {unexplainedMask|=(unsigned char)(1u<<flat);++counts[8];}
      }else if(!anyColumn||!anyValue){++counts[8];failure="stencil predicts zero but assembled E is nonzero";}
    }
    const bool projected=support.displacement>1e-12;
    unsigned char flags=(search.moved[i]?1:0)|(search.queries[i]?2:0)|(search.repaired[i]?4:0)|(projected?8:0);
    ++counts[0];counts[3]+=search.moved[i];counts[4]+=(search.queries[i]>0);counts[5]+=search.queries[i];counts[6]+=search.repaired[i];counts[7]+=projected;
    try{
      double original[3];for(int d=0;d<3;++d)original[d]=xyz[3*i+d];
      if(support.displacement<0||search.queries[i]<0||support.sourceRank>=c.ranks||bool(search.repaired[i])!=(support.sourceRank!=c.rank)||(bool(search.repaired[i])&&projected))throw std::runtime_error("inconsistent point provenance");
      for(int k=0;k<4;++k)if(PetscIsInfOrNanReal(support.weights[k]))throw std::runtime_error("nonfinite P1 weight");
      auto record=transfer_point_format::Pack(original,support.displacement,(std::int32_t)support.sourceRank,(std::uint32_t)search.queries[i],freeMask,zeroMask,constrainedMask,zeroWeightMask,unexplainedMask,flags);
      if(!bad&&!output.Write(record.data(),record.size())){bad=1;failure="stream write failed";}
    }catch(const std::exception& e){bad=1;failure=e.what();}
  }
  if(!output.Close())bad=1;
  if(counts[1]!=hi-lo||counts[2]!=localZero||counts[8]){bad=1;if(failure.empty())failure="free/zero row coverage or stencil explanation differs";}
  PetscCallMPI(MPI_Allreduce(&bad,&anyBad,1,MPI_INT,MPI_MAX,comm));
  PetscCallMPI(MPI_Allreduce(counts,global,9,MPIU_INT64,MPI_SUM,comm));
  PetscCall(PetscTime(&ended));getrusage(RUSAGE_SELF,&usage1);localWall=ended-started;localCpu=Cpu(usage1)-Cpu(usage0);
  PetscCallMPI(MPI_Allreduce(&localWall,&maxWall,1,MPI_DOUBLE,MPI_MAX,comm));PetscCallMPI(MPI_Allreduce(&localCpu,&sumCpu,1,MPI_DOUBLE,MPI_SUM,comm));
  const char *names[]={"owned_vertices","free_rows","zero_rows","initial_moved","remote_queried_vertices","queries","repaired","projected_vertices","unexplained_rows"};
  std::ostringstream report;report.precision(17);
  report<<"{\"schema_version\":1,\"kind\":\"ns_exo_transfer_point_rank\",\"contract\":"<<Quote(transfer_point_format::contract)<<",\"passed\":"<<(anyBad?"false":"true")<<",\"rank\":"<<c.rank<<",\"ranks\":"<<c.ranks<<",\"field_components\":[3,1],\"record_bytes\":48,\"stream\":"<<Quote(std::string(label)+".bin")<<",\"stream_bytes\":"<<output.bytes<<",\"global_exact_zero_rows\":"<<globalZero<<",\"owned_rows\":["<<lo<<','<<hi<<"],\"counts\":{";
  for(int j=0;j<9;++j)report<<(j?",":"")<<Quote(names[j])<<':'<<counts[j];report<<"},\"global_counts\":{";
  for(int j=0;j<9;++j)report<<(j?",":"")<<Quote(names[j])<<':'<<global[j];
  report<<"},\"diagnostic_wall_seconds\":"<<localWall<<",\"diagnostic_cpu_seconds\":"<<localCpu<<",\"diagnostic_payload_per_wall_Bps\":"<<(localWall>0?output.bytes/localWall:0)<<",\"process_since_start_hwm_bytes\":"<<(std::uint64_t)usage1.ru_maxrss*1024<<",\"byte_caps\":{\"rank\":"<<c.rankCap<<",\"total\":"<<c.totalCap<<"},\"error\":"<<Quote(failure)<<"}\n";
  Output metadata;bool saved=metadata.Open(stem+".json");const std::string text=report.str();if(!saved||!metadata.Write(text.data(),text.size())||!metadata.Close())bad=1;
  PetscCallMPI(MPI_Allreduce(&bad,&anyBad,1,MPI_INT,MPI_MAX,comm));
  PetscCall(PetscPrintf(comm,"BENCH transfer_point_export record_bytes=48 owned_vertices=%" PetscInt64_FMT " free_rows=%" PetscInt64_FMT " zero_rows=%" PetscInt64_FMT " projected_vertices=%" PetscInt64_FMT " queries=%" PetscInt64_FMT " repaired=%" PetscInt64_FMT " payload_bytes=%" PetscInt64_FMT " max_rank_diagnostic_wall_s=%.9g sum_rank_diagnostic_cpu_s=%.9g passed=%d\n",global[0],global[1],global[2],global[7],global[5],global[6],global[0]*48,maxWall,sumCpu,(int)!anyBad));
  PetscCheck(!anyBad,comm,PETSC_ERR_FILE_WRITE,"Transfer point diagnostic failed; partial output retained");
  PetscCheck(global[2]==globalZero,comm,PETSC_ERR_PLIB,"Transfer point global exact-zero coverage differs");
  PetscFunctionReturn(PETSC_SUCCESS);
}
} // namespace mesh_transfer_point_export
