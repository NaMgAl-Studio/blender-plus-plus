/* SPDX-FileCopyrightText: 2024 Blender Authors
 *
 * SPDX-License-Identifier: Apache-2.0 */

#include "testing/testing.h"

#include <algorithm>

#include "vk_render_graph_test_types.hh"

namespace blender::gpu::render_graph {

class VKRenderGraphTestCompute : public VKRenderGraphTest {};

TEST_F(VKRenderGraphTestCompute, dispatch_read_back)
{
  VkHandle<VkBuffer> buffer(1u);
  VkHandle<VkPipeline> pipeline(2u);
  VkHandle<VkPipelineLayout> pipeline_layout(3u);
  VkHandle<VkDescriptorSet> descriptor_set(4u);

  resources.add_buffer(buffer);
  VKResourceAccessInfo access_info = {};
  access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
  VKDispatchNode::CreateInfo dispatch_info(access_info);
  dispatch_info.dispatch_node.pipeline_data.vk_pipeline = pipeline;
  dispatch_info.dispatch_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
  dispatch_info.dispatch_node.pipeline_data.vk_descriptor_set = descriptor_set;
  dispatch_info.dispatch_node.group_count_x = 1;
  dispatch_info.dispatch_node.group_count_y = 1;
  dispatch_info.dispatch_node.group_count_z = 1;
  render_graph->add_node(dispatch_info);
  submit(render_graph, command_buffer);
  EXPECT_EQ(3, log.size());
  EXPECT_EQ("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, pipeline=0x2)",
            log[0]);
  EXPECT_EQ(
      "bind_descriptor_sets(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, layout=0x3, "
      "p_descriptor_sets=0x4)",
      log[1]);
  EXPECT_EQ("dispatch(group_count_x=1, group_count_y=1, group_count_z=1)", log[2]);
}

TEST_F(VKRenderGraphTestCompute, external_dispatch_transitions_images_and_invalidates_bindings)
{
  VkHandle<VkImage> input(1u);
  VkHandle<VkImage> output(2u);
  VkHandle<VkCommandBuffer> secondary(3u);
  resources.add_image(input, false);
  resources.add_image(output, false);

  const auto dispatch = [&](VkImage image, VkAccessFlags access) {
    VKResourceAccessInfo info;
    info.images.append({image, access, VK_IMAGE_ASPECT_COLOR_BIT, {}});
    VKDispatchNode::CreateInfo node(info);
    node.dispatch_node.pipeline_data.vk_pipeline = VkHandle<VkPipeline>(4u);
    node.dispatch_node.pipeline_data.vk_pipeline_layout = VkHandle<VkPipelineLayout>(5u);
    node.dispatch_node.pipeline_data.vk_descriptor_set = VkHandle<VkDescriptorSet>(6u);
    node.dispatch_node.group_count_x = node.dispatch_node.group_count_y =
        node.dispatch_node.group_count_z = 1;
    render_graph->add_node(node);
  };
  dispatch(input, VK_ACCESS_SHADER_WRITE_BIT);

  VKResourceAccessInfo access;
  access.images.append({input, VK_ACCESS_SHADER_READ_BIT, VK_IMAGE_ASPECT_COLOR_BIT, {}, true});
  access.images.append({output, VK_ACCESS_SHADER_WRITE_BIT, VK_IMAGE_ASPECT_COLOR_BIT, {}});
  auto owner = std::make_shared<int>(0);
  std::weak_ptr<int> lifetime = owner;
  auto timeline = std::make_shared<std::atomic<uint64_t>>(0);
  render_graph->add_node({secondary, access, std::move(owner), timeline});
  EXPECT_FALSE(lifetime.expired());
  EXPECT_EQ(timeline->load(), UINT64_MAX);

  dispatch(output, VK_ACCESS_SHADER_READ_BIT);
  submit(render_graph, command_buffer);

  const auto executed = std::find_if(log.begin(), log.end(), [](const std::string &command) {
    return command.starts_with("execute_secondary(");
  });
  ASSERT_NE(executed, log.end());
  EXPECT_TRUE(std::any_of(log.begin(), executed, [](const std::string &command) {
    return command.find("new_layout=VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL, image=0x1") !=
           std::string::npos;
  }));
  EXPECT_TRUE(std::any_of(log.begin(), executed, [](const std::string &command) {
    return command.find("new_layout=VK_IMAGE_LAYOUT_GENERAL, image=0x2") != std::string::npos;
  }));
  EXPECT_TRUE(std::any_of(executed + 1, log.end(), [](const std::string &command) {
    return command.starts_with("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE");
  }));
  EXPECT_TRUE(lifetime.expired());
  EXPECT_EQ(timeline->load(), 0);
}

/**
 * Test that the descriptor sets are updated once when chaining dispatching.
 */
TEST_F(VKRenderGraphTestCompute, dispatch_dispatch_read_back)
{
  VkHandle<VkBuffer> buffer(1u);
  VkHandle<VkPipeline> pipeline(2u);
  VkHandle<VkPipelineLayout> pipeline_layout(3u);
  VkHandle<VkDescriptorSet> descriptor_set(4u);

  resources.add_buffer(buffer);

  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchNode::CreateInfo dispatch_info(access_info);
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline = pipeline;
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
    dispatch_info.dispatch_node.pipeline_data.vk_descriptor_set = descriptor_set;
    dispatch_info.dispatch_node.group_count_x = 1;
    dispatch_info.dispatch_node.group_count_y = 1;
    dispatch_info.dispatch_node.group_count_z = 1;
    render_graph->add_node(dispatch_info);
  }
  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchNode::CreateInfo dispatch_info(access_info);
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline = pipeline;
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
    dispatch_info.dispatch_node.pipeline_data.vk_descriptor_set = descriptor_set;
    dispatch_info.dispatch_node.group_count_x = 2;
    dispatch_info.dispatch_node.group_count_y = 2;
    dispatch_info.dispatch_node.group_count_z = 2;
    render_graph->add_node(dispatch_info);
  }
  submit(render_graph, command_buffer);
  EXPECT_EQ(5, log.size());
  EXPECT_EQ("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, pipeline=0x2)",
            log[0]);
  EXPECT_EQ(
      "bind_descriptor_sets(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, layout=0x3, "
      "p_descriptor_sets=0x4)",
      log[1]);
  EXPECT_EQ("dispatch(group_count_x=1, group_count_y=1, group_count_z=1)", log[2]);
  EXPECT_EQ(
      "pipeline_barrier(src_stage_mask=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, "
      "dst_stage_mask=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT" +
          endl() +
          " - buffer_barrier(src_access_mask=VK_ACCESS_SHADER_WRITE_BIT, "
          "dst_access_mask=VK_ACCESS_SHADER_WRITE_BIT, buffer=0x1, offset=0, "
          "size=18446744073709551615)" +
          endl() + ")",
      log[3]);
  EXPECT_EQ("dispatch(group_count_x=2, group_count_y=2, group_count_z=2)", log[4]);
}

/**
 * Test that the descriptor sets are updated when chaining dispatching with different descriptor
 * sets.
 */
TEST_F(VKRenderGraphTestCompute, dispatch_dispatch_read_back_with_changing_descriptor_sets)
{
  VkHandle<VkBuffer> buffer(1u);
  VkHandle<VkPipeline> pipeline(2u);
  VkHandle<VkPipelineLayout> pipeline_layout(3u);
  VkHandle<VkDescriptorSet> descriptor_set_a(4u);
  VkHandle<VkDescriptorSet> descriptor_set_b(5u);

  resources.add_buffer(buffer);

  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchNode::CreateInfo dispatch_info(access_info);
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline = pipeline;
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
    dispatch_info.dispatch_node.pipeline_data.vk_descriptor_set = descriptor_set_a;
    dispatch_info.dispatch_node.group_count_x = 1;
    dispatch_info.dispatch_node.group_count_y = 1;
    dispatch_info.dispatch_node.group_count_z = 1;
    render_graph->add_node(dispatch_info);
  }
  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchNode::CreateInfo dispatch_info(access_info);
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline = pipeline;
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
    dispatch_info.dispatch_node.pipeline_data.vk_descriptor_set = descriptor_set_b;
    dispatch_info.dispatch_node.group_count_x = 2;
    dispatch_info.dispatch_node.group_count_y = 2;
    dispatch_info.dispatch_node.group_count_z = 2;
    render_graph->add_node(dispatch_info);
  }
  submit(render_graph, command_buffer);
  EXPECT_EQ(6, log.size());
  EXPECT_EQ("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, pipeline=0x2)",
            log[0]);
  EXPECT_EQ(
      "bind_descriptor_sets(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, layout=0x3, "
      "p_descriptor_sets=0x4)",
      log[1]);
  EXPECT_EQ("dispatch(group_count_x=1, group_count_y=1, group_count_z=1)", log[2]);
  EXPECT_EQ(
      "pipeline_barrier(src_stage_mask=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, "
      "dst_stage_mask=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT" +
          endl() +
          " - buffer_barrier(src_access_mask=VK_ACCESS_SHADER_WRITE_BIT, "
          "dst_access_mask=VK_ACCESS_SHADER_WRITE_BIT, buffer=0x1, offset=0, "
          "size=18446744073709551615)" +
          endl() + ")",
      log[3]);
  EXPECT_EQ(
      "bind_descriptor_sets(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, layout=0x3, "
      "p_descriptor_sets=0x5)",
      log[4]);
  EXPECT_EQ("dispatch(group_count_x=2, group_count_y=2, group_count_z=2)", log[5]);
}

/**
 * Test that the descriptor sets are updated when chaining dispatching with different pipelines.
 */
TEST_F(VKRenderGraphTestCompute, dispatch_dispatch_read_back_with_changing_pipelines)
{
  VkHandle<VkBuffer> buffer(1u);
  VkHandle<VkPipeline> pipeline_a(2u);
  VkHandle<VkPipeline> pipeline_b(3u);
  VkHandle<VkPipelineLayout> pipeline_layout(4u);
  VkHandle<VkDescriptorSet> descriptor_set(5u);

  resources.add_buffer(buffer);

  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchNode::CreateInfo dispatch_info(access_info);
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline = pipeline_a;
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
    dispatch_info.dispatch_node.pipeline_data.vk_descriptor_set = descriptor_set;
    dispatch_info.dispatch_node.group_count_x = 1;
    dispatch_info.dispatch_node.group_count_y = 1;
    dispatch_info.dispatch_node.group_count_z = 1;
    render_graph->add_node(dispatch_info);
  }
  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchNode::CreateInfo dispatch_info(access_info);
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline = pipeline_b;
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
    dispatch_info.dispatch_node.pipeline_data.vk_descriptor_set = descriptor_set;
    dispatch_info.dispatch_node.group_count_x = 2;
    dispatch_info.dispatch_node.group_count_y = 2;
    dispatch_info.dispatch_node.group_count_z = 2;
    render_graph->add_node(dispatch_info);
  }
  submit(render_graph, command_buffer);
  EXPECT_EQ(6, log.size());
  EXPECT_EQ("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, pipeline=0x2)",
            log[0]);
  EXPECT_EQ(
      "bind_descriptor_sets(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, layout=0x4, "
      "p_descriptor_sets=0x5)",
      log[1]);
  EXPECT_EQ("dispatch(group_count_x=1, group_count_y=1, group_count_z=1)", log[2]);
  EXPECT_EQ(
      "pipeline_barrier(src_stage_mask=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, "
      "dst_stage_mask=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT" +
          endl() +
          " - buffer_barrier(src_access_mask=VK_ACCESS_SHADER_WRITE_BIT, "
          "dst_access_mask=VK_ACCESS_SHADER_WRITE_BIT, buffer=0x1, offset=0, "
          "size=18446744073709551615)" +
          endl() + ")",
      log[3]);
  EXPECT_EQ("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, pipeline=0x3)",
            log[4]);
  EXPECT_EQ("dispatch(group_count_x=2, group_count_y=2, group_count_z=2)", log[5]);
}

/**
 * Test that the descriptor sets are updated when chaining dispatching with different pipelines and
 * descriptor sets.
 */
TEST_F(VKRenderGraphTestCompute,
       dispatch_dispatch_read_back_with_changing_pipelines_descriptor_sets)
{
  VkHandle<VkBuffer> buffer(1u);
  VkHandle<VkPipeline> pipeline_a(2u);
  VkHandle<VkPipeline> pipeline_b(3u);
  VkHandle<VkPipelineLayout> pipeline_layout(4u);
  VkHandle<VkDescriptorSet> descriptor_set_a(5u);
  VkHandle<VkDescriptorSet> descriptor_set_b(6u);

  resources.add_buffer(buffer);

  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchNode::CreateInfo dispatch_info(access_info);
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline = pipeline_a;
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
    dispatch_info.dispatch_node.pipeline_data.vk_descriptor_set = descriptor_set_a;
    dispatch_info.dispatch_node.group_count_x = 1;
    dispatch_info.dispatch_node.group_count_y = 1;
    dispatch_info.dispatch_node.group_count_z = 1;
    render_graph->add_node(dispatch_info);
  }
  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchNode::CreateInfo dispatch_info(access_info);
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline = pipeline_b;
    dispatch_info.dispatch_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
    dispatch_info.dispatch_node.pipeline_data.vk_descriptor_set = descriptor_set_b;
    dispatch_info.dispatch_node.group_count_x = 2;
    dispatch_info.dispatch_node.group_count_y = 2;
    dispatch_info.dispatch_node.group_count_z = 2;
    render_graph->add_node(dispatch_info);
  }
  submit(render_graph, command_buffer);
  EXPECT_EQ(7, log.size());
  EXPECT_EQ("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, pipeline=0x2)",
            log[0]);
  EXPECT_EQ(
      "bind_descriptor_sets(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, layout=0x4, "
      "p_descriptor_sets=0x5)",
      log[1]);
  EXPECT_EQ("dispatch(group_count_x=1, group_count_y=1, group_count_z=1)", log[2]);
  EXPECT_EQ(
      "pipeline_barrier(src_stage_mask=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, "
      "dst_stage_mask=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT" +
          endl() +
          " - buffer_barrier(src_access_mask=VK_ACCESS_SHADER_WRITE_BIT, "
          "dst_access_mask=VK_ACCESS_SHADER_WRITE_BIT, buffer=0x1, offset=0, "
          "size=18446744073709551615)" +
          endl() + ")",
      log[3]);
  EXPECT_EQ("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, pipeline=0x3)",
            log[4]);
  EXPECT_EQ(
      "bind_descriptor_sets(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, layout=0x4, "
      "p_descriptor_sets=0x6)",
      log[5]);
  EXPECT_EQ("dispatch(group_count_x=2, group_count_y=2, group_count_z=2)", log[6]);
}

/**
 * Test dispatch indirect
 */
TEST_F(VKRenderGraphTestCompute, dispatch_indirect_read_back)
{
  VkHandle<VkBuffer> buffer(1u);
  VkHandle<VkBuffer> command_buffer(2u);
  VkHandle<VkPipeline> pipeline(3u);
  VkHandle<VkPipelineLayout> pipeline_layout(4u);
  VkHandle<VkDescriptorSet> descriptor_set(5u);

  resources.add_buffer(buffer);
  resources.add_buffer(command_buffer);

  VKResourceAccessInfo access_info = {};
  access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
  VKDispatchIndirectNode::CreateInfo dispatch_indirect_info(access_info);
  dispatch_indirect_info.dispatch_indirect_node.pipeline_data.vk_pipeline = pipeline;
  dispatch_indirect_info.dispatch_indirect_node.pipeline_data.vk_pipeline_layout = pipeline_layout;
  dispatch_indirect_info.dispatch_indirect_node.pipeline_data.vk_descriptor_set = descriptor_set;
  dispatch_indirect_info.dispatch_indirect_node.buffer = command_buffer;
  dispatch_indirect_info.dispatch_indirect_node.offset = 0;
  render_graph->add_node(dispatch_indirect_info);
  submit(render_graph, this->command_buffer);
  EXPECT_EQ(3, log.size());
  EXPECT_EQ("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, pipeline=0x3)",
            log[0]);
  EXPECT_EQ(
      "bind_descriptor_sets(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, layout=0x4, "
      "p_descriptor_sets=0x5)",
      log[1]);
  EXPECT_EQ("dispatch_indirect(buffer=0x2, offset=0)", log[2]);
}

TEST_F(VKRenderGraphTestCompute, dispatch_indirect_dispatch_indirect_read_back)
{
  VkHandle<VkBuffer> buffer(1u);
  VkHandle<VkBuffer> command_buffer(2u);
  VkHandle<VkPipeline> pipeline(3u);
  VkHandle<VkPipelineLayout> pipeline_layout(4u);
  VkHandle<VkDescriptorSet> descriptor_set(5u);

  resources.add_buffer(buffer);
  resources.add_buffer(command_buffer);

  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchIndirectNode::CreateInfo dispatch_indirect_info(access_info);
    dispatch_indirect_info.dispatch_indirect_node.pipeline_data.vk_pipeline = pipeline;
    dispatch_indirect_info.dispatch_indirect_node.pipeline_data.vk_pipeline_layout =
        pipeline_layout;
    dispatch_indirect_info.dispatch_indirect_node.pipeline_data.vk_descriptor_set = descriptor_set;
    dispatch_indirect_info.dispatch_indirect_node.buffer = command_buffer;
    dispatch_indirect_info.dispatch_indirect_node.offset = 0;
    render_graph->add_node(dispatch_indirect_info);
  }
  {
    VKResourceAccessInfo access_info = {};
    access_info.buffers.append({buffer, VK_ACCESS_SHADER_WRITE_BIT});
    VKDispatchIndirectNode::CreateInfo dispatch_indirect_info(access_info);
    dispatch_indirect_info.dispatch_indirect_node.pipeline_data.vk_pipeline = pipeline;
    dispatch_indirect_info.dispatch_indirect_node.pipeline_data.vk_pipeline_layout =
        pipeline_layout;
    dispatch_indirect_info.dispatch_indirect_node.pipeline_data.vk_descriptor_set = descriptor_set;
    dispatch_indirect_info.dispatch_indirect_node.buffer = command_buffer;
    dispatch_indirect_info.dispatch_indirect_node.offset = 12;
    render_graph->add_node(dispatch_indirect_info);
  }
  submit(render_graph, this->command_buffer);
  EXPECT_EQ(5, log.size());

  EXPECT_EQ("bind_pipeline(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, pipeline=0x3)",
            log[0]);
  EXPECT_EQ(
      "bind_descriptor_sets(pipeline_bind_point=VK_PIPELINE_BIND_POINT_COMPUTE, layout=0x4, "
      "p_descriptor_sets=0x5)",
      log[1]);
  EXPECT_EQ("dispatch_indirect(buffer=0x2, offset=0)", log[2]);
  EXPECT_EQ(
      "pipeline_barrier(src_stage_mask=VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT, "
      "VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, "
      "dst_stage_mask=VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT" +
          endl() +
          " - buffer_barrier(src_access_mask=VK_ACCESS_SHADER_WRITE_BIT, "
          "dst_access_mask=VK_ACCESS_SHADER_WRITE_BIT, buffer=0x1, offset=0, "
          "size=18446744073709551615)" +
          endl() + ")",
      log[3]);
  EXPECT_EQ("dispatch_indirect(buffer=0x2, offset=12)", log[4]);
}

}  // namespace blender::gpu::render_graph
