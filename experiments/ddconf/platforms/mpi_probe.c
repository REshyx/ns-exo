#define _GNU_SOURCE
#include <mpi.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv)
{
  int rank, size, length, sum, local;
  char host[MPI_MAX_PROCESSOR_NAME];
  cpu_set_t cpus;
  MPI_Init(&argc, &argv);
  MPI_Comm_rank(MPI_COMM_WORLD, &rank);
  MPI_Comm_size(MPI_COMM_WORLD, &size);
  MPI_Get_processor_name(host, &length);
  sched_getaffinity(0, sizeof(cpus), &cpus);
  local = rank;
  MPI_Allreduce(&local, &sum, 1, MPI_INT, MPI_SUM, MPI_COMM_WORLD);
  if (sum != size * (size - 1) / 2) MPI_Abort(MPI_COMM_WORLD, 10);
  for (int r = 0; r < size; ++r) {
    MPI_Barrier(MPI_COMM_WORLD);
    if (r == rank) {
      printf("DDCONF_MPI_PROBE {\"rank\":%d,\"size\":%d,\"host\":\"%s\",\"cpus\":[", rank, size, host);
      int comma = 0;
      for (int c = 0; c < CPU_SETSIZE; ++c) if (CPU_ISSET(c, &cpus)) {
        printf("%s%d", comma ? "," : "", c);
        comma = 1;
      }
      printf("],\"allreduce_sum\":%d}\n", sum);
      fflush(stdout);
    }
  }
  MPI_Barrier(MPI_COMM_WORLD);
  /* Leave time for the bounded per-host sampler to observe MPI-initialized ranks. */
  usleep(500000);
  MPI_Finalize();
  return 0;
}
