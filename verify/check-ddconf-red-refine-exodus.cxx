// Independent format compatibility check through the solver's real Exodus API.
#include <exodusII.h>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

static void need(bool ok, const char *text) { if (!ok) throw std::runtime_error(text); }
static void call(int rc, const char *text) { need(rc == 0, text); }
int main(int argc, char **argv) {
  int file = -1;
  try {
    need(argc == 2, "Expected tiny refined Exodus path");
    int cpu = 8, io = 0; float version;
    file = ex_open(argv[1], EX_READ, &cpu, &io, &version); need(file >= 0, "ex_open");
    int dim, nodes, elem, blocks, nodesets, sidesets;
    char title[MAX_LINE_LENGTH + 1];
    call(ex_get_init(file, title, &dim, &nodes, &elem, &blocks, &nodesets, &sidesets), "ex_get_init");
    need(dim == 3 && nodes == 27 && elem == 48 && blocks == 2 && nodesets == 0 && sidesets == 3, "Exodus counts");
    int ids[3]; call(ex_get_ids(file, EX_ELEM_BLOCK, ids), "ex_get_ids blocks"); need(ids[0] == 41 && ids[1] == 97, "Block IDs");
    for (int i = 0; i < 2; ++i) {
      char topology[MAX_STR_LENGTH + 1]; int n, per, edges, faces, attrs;
      call(ex_get_block(file, EX_ELEM_BLOCK, ids[i], topology, &n, &per, &edges, &faces, &attrs), "ex_get_block");
      need(std::string(topology) == "TET4" && n == 24 && per == 4 && attrs == 0, "Block shape");
      std::vector<int> connectivity(n * per); call(ex_get_conn(file, EX_ELEM_BLOCK, ids[i], connectivity.data(), nullptr, nullptr), "ex_get_conn");
      for (int node : connectivity) need(node >= 1 && node <= nodes, "Connectivity node");
    }
    call(ex_get_ids(file, EX_SIDE_SET, ids), "ex_get_ids SideSets"); need(ids[0] == 11 && ids[1] == 21 && ids[2] == 101, "SideSet IDs");
    int count = 0;
    for (int id : ids) {
      int n, dist; call(ex_get_set_param(file, EX_SIDE_SET, id, &n, &dist), "ex_get_set_param");
      std::vector<int> element(n), face(n); call(ex_get_set(file, EX_SIDE_SET, id, element.data(), face.data()), "ex_get_set");
      for (int j = 0; j < n; ++j) need(element[j] >= 1 && element[j] <= elem && face[j] >= 1 && face[j] <= 4, "SideSet connectivity"); count += n;
    }
    need(count == 48, "Complete SideSet count");
    std::vector<double> x(nodes), y(nodes), z(nodes), value(nodes);
    call(ex_get_coord(file, x.data(), y.data(), z.data()), "ex_get_coord");
    int fields; call(ex_get_variable_param(file, EX_NODAL, &fields), "ex_get_variable_param"); need(fields == 3, "Selected three fields");
    char names[3][MAX_STR_LENGTH + 1]; char *p[3] = {names[0], names[1], names[2]};
    call(ex_get_variable_names(file, EX_NODAL, 3, p), "ex_get_variable_names");
    need(std::string(names[0]) == "Ux" && std::string(names[1]) == "Uy" && std::string(names[2]) == "Uz", "Nodal names");
    for (int d = 0; d < 3; ++d) {
      call(ex_get_var(file, 1, EX_NODAL, d + 1, 1, nodes, value.data()), "ex_get_var");
      for (int i = 0; i < nodes; ++i) {
        double exact = d == 0 ? 1 + 2 * y[i] + 3 * z[i] : d == 1 ? x[i] - 4 * z[i] : 5 + x[i] + z[i];
        need(std::isfinite(value[i]) && std::abs(value[i] - exact) < 1e-14, "Exodus affine field");
      }
    }
    call(ex_close(file), "ex_close"); file = -1;
    std::cout << "PASS actual Exodus API reads all refined mesh blocks, SideSets, coordinates and fields\n"; return 0;
  } catch (const std::exception &error) {
    if (file >= 0) ex_close(file); std::cerr << error.what() << '\n'; return 1;
  }
}
