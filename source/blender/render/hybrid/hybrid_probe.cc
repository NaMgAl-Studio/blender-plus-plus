/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_contract.hh"

#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
using namespace blender::render::hybrid;

/* Inspect geometry exported from an evaluated Blender scene using the same linked P1 core.
 * This executable never outputs a beauty image or claims to evaluate EV/CY shaders. */
int main(int argc, char **argv)
{
  if (argc != 2) {
    std::cerr << "Usage: blenderpp_hybrid_probe snapshot.txt\n";
    return 2;
  }
  try {
    std::ifstream input(argv[1]);
    input.exceptions(std::ios::badbit | std::ios::failbit);
    std::string magic;
    int version;
    Snapshot snapshot;
    size_t materials, triangles, queries;
    input >> magic >> version >> snapshot.epoch >> snapshot.time >> materials >> triangles >>
        queries;
    if (magic != "BPP_P1" || version != 1 || materials > 100000 || triangles > 10000000 ||
        queries > 1000000)
    {
      throw std::runtime_error("Invalid snapshot header");
    }
    for (size_t i = 0; i < materials; i++) {
      MaterialRecord material;
      int backend, target;
      input >> material.id >> backend >> material.output.identifier >> target;
      if (backend < 0 || backend > 2 || target < 0 || target > 2) {
        throw std::runtime_error("Invalid material enum");
      }
      material.backend = Backend(backend);
      material.output.target = OutputTarget(target);
      material.output.status = Status::Ready;
      snapshot.materials.push_back(material);
    }
    for (size_t i = 0; i < triangles; i++) {
      Triangle triangle;
      input >> triangle.instance_id >> triangle.primitive_id >> triangle.material_index;
      for (auto &vertex : triangle.vertices) {
        input >> vertex[0] >> vertex[1] >> vertex[2];
      }
      snapshot.triangles.push_back(triangle);
    }
    const Status status = validate_snapshot(snapshot);
    if (status != Status::Ready) {
      std::cerr << "Snapshot rejected: " << status_name(status) << '\n';
      return 3;
    }
    std::cout << std::setprecision(17);
    for (size_t i = 0; i < queries; i++) {
      uint64_t query_id;
      RayQuery query;
      int backend, kind, domain;
      input >> query_id >> query.epoch >> query.time >> backend >> kind >> domain;
      if (backend < 0 || backend > 2 || kind < 0 || kind > 5 || domain < 0 || domain > 4) {
        throw std::runtime_error("Invalid query enum");
      }
      query.query_id = query_id;
      query.receiver = Backend(backend);
      query.kind = RayKind(kind);
      input >> query.origin[0] >> query.origin[1] >> query.origin[2];
      input >> query.direction[0] >> query.direction[1] >> query.direction[2];
      input >> query.t_min >> query.t_max;
      const Hit hit = intersect(snapshot, query);
      std::cout << "{\"query_id\":" << query_id << ",\"status\":\"" << status_name(hit.status)
                << "\",\"epoch\":" << hit.epoch << ",\"time\":" << hit.time;
      if (hit.status == Status::Ready) {
        const auto &material = snapshot.materials[hit.material_index];
        const auto request = request_evaluation(snapshot, query, hit, Domain(domain), {});
        std::cout << ",\"instance_id\":" << hit.instance_id
                  << ",\"primitive_id\":" << hit.primitive_id << ",\"material_id\":" << material.id
                  << ",\"backend\":" << int(material.backend) << ",\"distance\":" << hit.distance
                  << ",\"output_identifier\":" << material.output.identifier
                  << ",\"evaluation_status\":\"" << status_name(request.status) << "\"";
      }
      std::cout << "}\n";
    }
    /* Reject trailing records instead of accidentally accepting a partial/new protocol. */
    input.exceptions(std::ios::badbit);
    input >> std::ws;
    if (input.peek() != std::char_traits<char>::eof()) {
      throw std::runtime_error("Trailing snapshot data");
    }
    return 0;
  }
  catch (const std::exception &error) {
    std::cerr << "Probe failed: " << error.what() << '\n';
    return 2;
  }
}
