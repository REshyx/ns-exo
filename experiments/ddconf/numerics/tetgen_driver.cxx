// Small explicit TetGen 1.6 adapter for the E1 prescribed-point/edge experiment.
// TetGen is an external dependency; retain its license with the pinned source.
#include <tetgen.h>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>

int main(int argc, char **argv)
{
  if (argc != 3) { std::cerr << "usage: tetgen-driver input.txt output.json\n"; return 2; }
  try {
    std::ifstream input(argv[1]);
    tetgenio in, out;
    in.firstnumber = 0;
    int facets = 0, edges = 0;
    input >> in.numberofpoints >> facets >> edges;
    if (!input || in.numberofpoints < 4 || facets < 4 || edges < 0) throw std::runtime_error("invalid input header");
    in.pointlist = new REAL[3 * in.numberofpoints];
    for (int i = 0; i < 3 * in.numberofpoints; ++i) input >> in.pointlist[i];
    in.numberoffacets = facets;
    in.facetlist = new tetgenio::facet[facets];
    in.facetmarkerlist = new int[facets];
    for (int i = 0; i < facets; ++i) {
      tetgenio::facet &f = in.facetlist[i];
      tetgenio::init(&f);
      f.numberofpolygons = 1;
      f.polygonlist = new tetgenio::polygon[1];
      tetgenio::init(f.polygonlist);
      f.polygonlist[0].numberofvertices = 3;
      f.polygonlist[0].vertexlist = new int[3];
      for (int j = 0; j < 3; ++j) input >> f.polygonlist[0].vertexlist[j];
      input >> in.facetmarkerlist[i];
    }
    if (edges) {
      in.numberofedges = edges;
      in.edgelist = new int[2 * edges];
      in.edgemarkerlist = new int[edges];
      for (int i = 0; i < edges; ++i) {
        input >> in.edgelist[2*i] >> in.edgelist[2*i+1];
        in.edgemarkerlist[i] = -1;
      }
    }
    if (!input) throw std::runtime_error("truncated input");
    // Retain the exact backend switches. The suite independently requires the
    // same output point coordinates and PLC facets/markers. In pinned TetGen
    // 1.6, S0/O0 alone do not prove that all recovery/repair is disabled.
    char switches[] = "pYQzS0O0";
    tetrahedralize(switches, &in, &out);
    if (out.numberofcorners != 4 || out.numberoftetrahedra <= 0) throw std::runtime_error("no TET4 mesh");
    std::ofstream output(argv[2]);
    output << std::setprecision(17) << "{\"backend\":\"TetGen-1.6\",\"switches\":\"pYQzS0O0\",\"points\":[";
    for (int i = 0; i < out.numberofpoints; ++i) {
      if (i) output << ',';
      output << '[' << out.pointlist[3*i] << ',' << out.pointlist[3*i+1] << ',' << out.pointlist[3*i+2] << ']';
    }
    output << "],\"tetrahedra\":[";
    for (int i = 0; i < out.numberoftetrahedra; ++i) {
      if (i) output << ',';
      output << '[';
      for (int j = 0; j < 4; ++j) { if (j) output << ','; output << out.tetrahedronlist[4*i+j]; }
      output << ']';
    }
    output << "],\"boundary_faces\":[";
    for (int i = 0; i < out.numberoftrifaces; ++i) {
      if (i) output << ',';
      output << '[' << out.trifacelist[3*i] << ',' << out.trifacelist[3*i+1] << ',' << out.trifacelist[3*i+2] << ',' << (out.trifacemarkerlist ? out.trifacemarkerlist[i] : 0) << ']';
    }
    output << "]}\n";
    return output ? 0 : 3;
  } catch (int error) {
    std::cerr << "TetGen failed with code " << error << '\n'; return 4;
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n'; return 5;
  }
}
