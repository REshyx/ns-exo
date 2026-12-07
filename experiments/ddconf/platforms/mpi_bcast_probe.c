#define _GNU_SOURCE
#include <mpi.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>

/* Exact old Fine1 coordinate size: 1,010,795 nodes * 3 * sizeof(double).
   New red-refined coordinate size: 7,183,990 nodes * 3 * sizeof(double). */
static const size_t sizes[] = {1048576, 24259080, 172415760};

int main(int argc,char **argv)
{
  int rank,ranks,hostlen,versionlen,failed=0;
  char host[MPI_MAX_PROCESSOR_NAME],version[MPI_MAX_LIBRARY_VERSION_STRING];
  MPI_Init(&argc,&argv);
  MPI_Comm_rank(MPI_COMM_WORLD,&rank); MPI_Comm_size(MPI_COMM_WORLD,&ranks);
  MPI_Get_processor_name(host,&hostlen); MPI_Get_library_version(version,&versionlen);
  cpu_set_t affinity;CPU_ZERO(&affinity);sched_getaffinity(0,sizeof(affinity),&affinity);
  if(!rank){printf("BCAST_LIBRARY %.*s\n",versionlen,version);fflush(stdout);}
  double *buffer=(double*)malloc(sizes[2]);
  if(!buffer){fprintf(stderr,"BCAST allocation failed on rank %d\n",rank);MPI_Abort(MPI_COMM_WORLD,5);}
  const char *output=getenv("DDCONF_RUN_DIR");
  for(int stage=0;stage<3;++stage){
    const size_t count=sizes[stage]/sizeof(double);
    for(size_t i=0;i<count;++i)buffer[i]=rank==0?(double)(i%1048573)+.25*stage:-1.;
    if(!rank){printf("BCAST_BEGIN stage=%d bytes=%zu count_double=%zu ranks=%d\n",stage,sizes[stage],count,ranks);fflush(stdout);}
    const double started=MPI_Wtime();
    MPI_Bcast(buffer,(int)count,MPI_DOUBLE,0,MPI_COMM_WORLD);
    const double elapsed=MPI_Wtime()-started;
    unsigned long long bad=0,totalBad;
    for(size_t i=0;i<count;++i)if(buffer[i]!=(double)(i%1048573)+.25*stage)++bad;
    MPI_Allreduce(&bad,&totalBad,1,MPI_UNSIGNED_LONG_LONG,MPI_SUM,MPI_COMM_WORLD);
    double maximum;MPI_Allreduce(&elapsed,&maximum,1,MPI_DOUBLE,MPI_MAX,MPI_COMM_WORLD);
    struct rusage usage;getrusage(RUSAGE_SELF,&usage);
    if(output){
      char path[4096];snprintf(path,sizeof(path),"%s/bcast-rank-%06d-stage-%d.json",output,rank,stage);
      FILE *file=fopen(path,"wx");
      if(!file){perror("bcast receipt");MPI_Abort(MPI_COMM_WORLD,6);}
      fprintf(file,"{\"schema_version\":1,\"rank\":%d,\"host\":\"%s\",\"stage\":%d,\"bytes\":%zu,\"mismatched_values\":%llu,\"affinity_count\":%d,\"rss_hwm_bytes\":%llu,\"bcast_seconds\":%.9g}\n",rank,host,stage,sizes[stage],bad,CPU_COUNT(&affinity),(unsigned long long)usage.ru_maxrss*1024,elapsed);
      fclose(file);
    }
    if(!rank){printf("BCAST_RESULT stage=%d bytes=%zu mismatched_values=%llu max_seconds=%.9g\n",stage,sizes[stage],totalBad,maximum);fflush(stdout);}
    if(totalBad||CPU_COUNT(&affinity)!=1)failed=1;
  }
  int anyFailed;MPI_Allreduce(&failed,&anyFailed,1,MPI_INT,MPI_MAX,MPI_COMM_WORLD);
  unsigned long long localRank=(unsigned long long)rank,rankSum;
  MPI_Allreduce(&localRank,&rankSum,1,MPI_UNSIGNED_LONG_LONG,MPI_SUM,MPI_COMM_WORLD);
  if(rankSum!=(unsigned long long)ranks*(ranks-1)/2)anyFailed=1;
  if(!rank)printf("DDCONF_BCAST_PROBE passed=%d ranks=%d stages=3 verified_values=all rank_sum=%llu\n",!anyFailed,ranks,rankSum);
  free(buffer);MPI_Finalize();return anyFailed?7:0;
}
