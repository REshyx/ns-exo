// E6-only small marked-PLC adapter. TetGen remains an external pinned library.
#include <tetgen.h>
#include <chrono>
#include <cmath>
#include <fcntl.h>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <sys/resource.h>
#include <unistd.h>

static_assert(sizeof(REAL) == 8, "E6 requires float64 TetGen coordinates");

int main(int argc, char **argv)
{
  if (argc != 3) { std::cerr << "usage: e6-tetgen-driver input.txt output.json\n"; return 2; }
  try {
    std::ifstream input(argv[1]); tetgenio in, out; in.firstnumber = 0;
    int facets = 0, edges = 0;
    input >> in.numberofpoints >> facets >> edges;
    if (!input || in.numberofpoints < 4 || in.numberofpoints > 20000 || facets < 4 || facets > 40000 || edges < 0 || edges > 20000)
      throw std::runtime_error("small E6 input count bound");
    in.pointlist = new REAL[3*in.numberofpoints];
    for (int i = 0; i < 3*in.numberofpoints; ++i) {
      input >> in.pointlist[i]; if (!input || !std::isfinite(in.pointlist[i])) throw std::runtime_error("nonfinite/truncated point");
    }
    in.numberoffacets = facets; in.facetlist = new tetgenio::facet[facets]; in.facetmarkerlist = new int[facets];
    for (int i = 0; i < facets; ++i) {
      auto &f = in.facetlist[i]; tetgenio::init(&f); f.numberofpolygons = 1; f.polygonlist = new tetgenio::polygon[1];
      tetgenio::init(f.polygonlist); f.polygonlist[0].numberofvertices = 3; f.polygonlist[0].vertexlist = new int[3];
      for (int j = 0; j < 3; ++j) {
        input >> f.polygonlist[0].vertexlist[j];
        if (!input || f.polygonlist[0].vertexlist[j] < 0 || f.polygonlist[0].vertexlist[j] >= in.numberofpoints) throw std::runtime_error("invalid facet index");
      }
      input >> in.facetmarkerlist[i]; if (!input || in.facetmarkerlist[i] <= 0) throw std::runtime_error("invalid facet marker");
    }
    if (edges) {
      in.numberofedges = edges; in.edgelist = new int[2*edges]; in.edgemarkerlist = new int[edges];
      for (int i = 0; i < edges; ++i) {
        input >> in.edgelist[2*i] >> in.edgelist[2*i+1];
        if (!input || in.edgelist[2*i] < 0 || in.edgelist[2*i+1] < 0 || in.edgelist[2*i] >= in.numberofpoints || in.edgelist[2*i+1] >= in.numberofpoints || in.edgelist[2*i] == in.edgelist[2*i+1]) throw std::runtime_error("invalid internal segment");
        in.edgemarkerlist[i] = -1;
      }
    }
    std::string trailing; if (input >> trailing) throw std::runtime_error("unexpected trailing input");
    char switches[] = "pYQzS0O0";
    const auto start = std::chrono::steady_clock::now();
    tetrahedralize(switches, &in, &out);
    const double kernel = std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();
    if (out.numberofcorners != 4 || out.numberoftetrahedra <= 0 || out.numberoftetrahedra > 200000 || out.numberofpoints > 40000 || out.numberoftrifaces > 100000)
      throw std::runtime_error("small E6 TET4 output bound");
    rusage usage{}; getrusage(RUSAGE_SELF, &usage);
    std::ostringstream json; json << std::setprecision(17)
      << "{\"backend\":\"TetGen-1.6\",\"adapter_version\":1,\"policy\":\"fixed-input-observed\",\"switches\":\"pYQzS0O0\",\"tetgen_kernel_wall_s\":" << kernel
      << ",\"process_hwm_kib_before_serialization\":" << usage.ru_maxrss
      << ",\"optimizer_disabled_claim\":false,\"points\":[";
    for (int i = 0; i < out.numberofpoints; ++i) {
      if (i) json << ','; json << '[';
      for (int j = 0; j < 3; ++j) { if (j) json << ','; if (!std::isfinite(out.pointlist[3*i+j])) throw std::runtime_error("nonfinite output point"); json << out.pointlist[3*i+j]; }
      json << ']';
    }
    json << "],\"tetrahedra\":[";
    for (int i = 0; i < out.numberoftetrahedra; ++i) {
      if (i) json << ','; json << '[';
      for (int j = 0; j < 4; ++j) { if (j) json << ','; json << out.tetrahedronlist[4*i+j]; } json << ']';
    }
    json << "],\"boundary_faces\":[";
    for (int i = 0; i < out.numberoftrifaces; ++i) {
      if (i) json << ',';
      json << '[' << out.trifacelist[3*i] << ',' << out.trifacelist[3*i+1] << ',' << out.trifacelist[3*i+2] << ',' << (out.trifacemarkerlist ? out.trifacemarkerlist[i] : 0) << ']';
    }
    json << "]}\n";
    const auto data = json.str(); const int fd = open(argv[2], O_CREAT|O_EXCL|O_WRONLY, 0600);
    if (fd < 0) throw std::runtime_error("fresh output open failed");
    size_t done = 0;
    while (done < data.size()) { const auto n = write(fd, data.data()+done, data.size()-done); if (n <= 0) { close(fd); throw std::runtime_error("output write failed"); } done += n; }
    const int sync_result = fsync(fd), close_result = close(fd);
    if (sync_result || close_result) throw std::runtime_error("output flush failed");
    return 0;
  } catch (int code) { std::cerr << "TetGen failed with code " << code << '\n'; return 4;
  } catch (const std::exception &error) { std::cerr << error.what() << '\n'; return 5; }
}
