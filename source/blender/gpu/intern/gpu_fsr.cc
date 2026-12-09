/* SPDX-FileCopyrightText: 2026 NaMgAl-Studio contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "GPU_fsr.hh"

#include "CLG_log.h"
#include "GPU_context.hh"

#include <cstdlib>

#ifdef WITH_ALLOY_FSR4
#  include <algorithm>
#  include <array>
#  include <cmath>
#  include <mutex>
#  include <string_view>

#  include "intern/GHOST_ContextVK.hh"

#  include "vulkan/vk_backend.hh"
#  include "vulkan/vk_context.hh"
#  include "vulkan/vk_texture.hh"

#  include "bpp_rust.h"
#  ifndef _WIN32
/* The pinned SDK header declares DLL exports even when used only for ABI types. */
#    define __declspec(x)
#  endif
#  include "ffx_api.h"
#  include "ffx_upscale.h"
#  ifndef _WIN32
#    undef __declspec
#  endif
#endif

namespace blender::gpu {
namespace {
CLG_LogRef LOG = {"gpu.alloy_fsr"};
}

#ifdef WITH_ALLOY_FSR4
namespace {

/* The pinned fsr4-vk provider uses separate IDs for INT8 and FP8. */
constexpr uint64_t int8_version = (uint64_t(0xf5a5ca1f) << 32) | (4u << 22) | (1u << 12) | 1u;
constexpr std::string_view int8_model = "4.1.1 Vulkan INT8";

bool is_int8_model(const uint64_t id, const char *name)
{
  return id == int8_version && name && name == int8_model;
}

/* Vulkan backend descriptor from the pinned fsr4-vk provider ABI. */
struct BackendDesc {
  ffxApiHeader header{3u, nullptr};
  VkDevice device;
  VkPhysicalDevice physical_device;
  PFN_vkGetDeviceProcAddr get_device_proc_addr;
};

FfxApiResource resource(Texture *texture, uint32_t format, bool write)
{
  const VKTexture &vk_texture = static_cast<const VKTexture &>(*texture);
  FfxApiResource result{};
  result.resource = reinterpret_cast<void *>(vk_texture.vk_image_handle());
  result.description.type = FFX_API_RESOURCE_TYPE_TEXTURE2D;
  result.description.format = format;
  result.description.width = uint32_t(GPU_texture_width(texture));
  result.description.height = uint32_t(GPU_texture_height(texture));
  result.description.depth = 1;
  result.description.mipCount = 1;
  result.description.usage = write ? FFX_API_RESOURCE_USAGE_UAV : FFX_API_RESOURCE_USAGE_READ_ONLY;
  result.state = write ? FFX_API_RESOURCE_STATE_UNORDERED_ACCESS :
                         FFX_API_RESOURCE_STATE_COMPUTE_READ;
  return result;
}

bool compatible(Texture *texture, TextureFormat format, int2 extent, eGPUTextureUsage usage)
{
  return texture && GPU_texture_format(texture) == format &&
         GPU_texture_width(texture) == extent.x && GPU_texture_height(texture) == extent.y &&
         (GPU_texture_usage(texture) & usage) != 0;
}

}  // namespace

struct FsrViewport::Impl {
  static constexpr int slot_count = 4;
  struct Slot {
    VkCommandBuffer command = VK_NULL_HANDLE;
    std::shared_ptr<std::atomic<TimelineValue>> timeline =
        std::make_shared<std::atomic<TimelineValue>>(0);
  };

  VKDevice &device = VKBackend::get().device;
  BppFsrProvider *library = nullptr;
  PfnFfxCreateContext create = nullptr;
  PfnFfxDestroyContext destroy = nullptr;
  PfnFfxQuery query = nullptr;
  PfnFfxDispatch record = nullptr;
  ffxContext context = nullptr;
  VkCommandPool pool = VK_NULL_HANDLE;
  std::array<Slot, slot_count> slots{};
  int phase_count = 0;
  bool healthy = false;

  ~Impl()
  {
    if (pool) {
      vkDestroyCommandPool(device.vk_handle(), pool, nullptr);
    }
    if (context) {
      /* The provider can call vkDeviceWaitIdle during destruction. */
      std::scoped_lock lock(device.queue_mutex_get());
      if (destroy(&context, nullptr) != FFX_API_RETURN_OK) {
        CLOG_ERROR(&LOG, "Could not destroy the FSR 4.1.1 context");
      }
    }
    bpp_ffi_fsr_close(library);
  }

  bool reject(const char *reason)
  {
    CLOG_WARN(&LOG, "%s; keeping native EEVEE", reason);
    healthy = false;
    return false;
  }

  bool open(const std::string_view path, int2 input, int2 output)
  {
    if (!GHOST_ContextVK::is_device_extension_enabled(VK_EXT_DESCRIPTOR_BUFFER_EXTENSION_NAME)) {
      return reject("FSR INT8 device features were not enabled");
    }
    const auto has_proc = [&](const char *name, const char *alternate = nullptr) {
      return vkGetDeviceProcAddr(device.vk_handle(), name) ||
             (alternate && vkGetDeviceProcAddr(device.vk_handle(), alternate));
    };
    if (!has_proc("vkGetDescriptorEXT") || !has_proc("vkCmdBindDescriptorBuffersEXT") ||
        !has_proc("vkCmdSetDescriptorBufferOffsetsEXT") ||
        !has_proc("vkGetDescriptorSetLayoutSizeEXT") ||
        !has_proc("vkGetDescriptorSetLayoutBindingOffsetEXT") ||
        !has_proc("vkGetBufferDeviceAddress", "vkGetBufferDeviceAddressKHR") ||
        !has_proc("vkCmdPipelineBarrier2", "vkCmdPipelineBarrier2KHR") ||
        !has_proc("vkCmdWriteTimestamp2", "vkCmdWriteTimestamp2KHR"))
    {
      return reject("Vulkan device is missing FSR descriptor or synchronization entry points");
    }

    for (const auto [format, flags] : std::array<std::pair<VkFormat, VkFormatFeatureFlags>, 4>{
             {{VK_FORMAT_R16G16B16A16_SFLOAT,
               VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT | VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT},
              {VK_FORMAT_R16G16_SFLOAT,
               VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT | VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT},
              {VK_FORMAT_R32_SFLOAT,
               VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT | VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT},
              {VK_FORMAT_R8_UNORM,
               VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT | VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT}}})
    {
      VkFormatProperties support{};
      vkGetPhysicalDeviceFormatProperties(device.physical_device_get(), format, &support);
      if ((support.optimalTilingFeatures & flags) != flags) {
        return reject("Vulkan cannot sample or store an FSR viewport format");
      }
    }
    char error[BPP_FSR_ERROR_BYTES] = {};
    library = bpp_ffi_fsr_open({reinterpret_cast<const uint8_t *>(path.data()), path.size()},
                               error);
    if (!library) {
      return reject(error);
    }
    create = reinterpret_cast<PfnFfxCreateContext>(bpp_ffi_fsr_entry(library, BPP_FSR_CREATE));
    destroy = reinterpret_cast<PfnFfxDestroyContext>(bpp_ffi_fsr_entry(library, BPP_FSR_DESTROY));
    query = reinterpret_cast<PfnFfxQuery>(bpp_ffi_fsr_entry(library, BPP_FSR_QUERY));
    record = reinterpret_cast<PfnFfxDispatch>(bpp_ffi_fsr_entry(library, BPP_FSR_DISPATCH));

    uint64_t version_count = 0;
    ffxQueryDescGetVersions versions{{FFX_API_QUERY_DESC_TYPE_GET_VERSIONS, nullptr},
                                     FFX_API_CREATE_CONTEXT_DESC_TYPE_UPSCALE,
                                     reinterpret_cast<void *>(device.vk_handle()),
                                     &version_count,
                                     nullptr,
                                     nullptr};
    std::array<uint64_t, 16> version_ids{};
    if (query(nullptr, &versions.header) != FFX_API_RETURN_OK || version_count == 0 ||
        version_count > version_ids.size())
    {
      return reject("FSR provider version enumeration failed");
    }
    std::array<const char *, 16> version_names{};
    versions.versionIds = version_ids.data();
    versions.versionNames = version_names.data();
    if (query(nullptr, &versions.header) != FFX_API_RETURN_OK ||
        version_count > version_ids.size()) {
      return reject("FSR provider version enumeration failed");
    }
    bool has_int8 = false;
    for (uint64_t i = 0; i < version_count; i++) {
      if (is_int8_model(version_ids[i], version_names[i])) {
        has_int8 = true;
        break;
      }
    }
    if (!has_int8) {
      return reject("FSR provider does not offer the pinned 4.1.1 INT8 model");
    }

    uint32_t width = 0, height = 0;
    ffxQueryDescUpscaleGetRenderResolutionFromQualityMode size{
        {FFX_API_QUERY_DESC_TYPE_UPSCALE_GETRENDERRESOLUTIONFROMQUALITYMODE, nullptr},
        uint32_t(output.x),
        uint32_t(output.y),
        FFX_UPSCALE_QUALITY_MODE_PERFORMANCE,
        &width,
        &height};
    if (query(nullptr, &size.header) != FFX_API_RETURN_OK || width != uint32_t(input.x) ||
        height != uint32_t(input.y))
    {
      return reject("FSR Performance resolution does not match EEVEE's two-pixel viewport");
    }
    ffxQueryDescUpscaleGetJitterPhaseCount phase{
        {FFX_API_QUERY_DESC_TYPE_UPSCALE_GETJITTERPHASECOUNT, nullptr},
        width,
        uint32_t(output.x),
        &phase_count};
    if (query(nullptr, &phase.header) != FFX_API_RETURN_OK || phase_count <= 0 ||
        phase_count > 256)
    {
      return reject("FSR returned an invalid jitter period");
    }

    BackendDesc backend{
        {3u, nullptr}, device.vk_handle(), device.physical_device_get(), vkGetDeviceProcAddr};
    ffxOverrideVersion version{{FFX_API_DESC_TYPE_OVERRIDE_VERSION, &backend.header},
                               int8_version};
    ffxCreateContextDescUpscale desc{{FFX_API_CREATE_CONTEXT_DESC_TYPE_UPSCALE, &version.header},
                                     FFX_UPSCALE_ENABLE_HIGH_DYNAMIC_RANGE |
                                         FFX_UPSCALE_ENABLE_DEPTH_INVERTED |
                                         FFX_UPSCALE_ENABLE_AUTO_EXPOSURE,
                                     {width, height},
                                     {uint32_t(output.x), uint32_t(output.y)},
                                     nullptr};
    {
      std::scoped_lock lock(device.queue_mutex_get());
      if (create(&context, &desc.header, nullptr) != FFX_API_RETURN_OK || !context) {
        return reject("FSR 4.1.1 INT8 context creation failed");
      }
    }
    ffxQueryGetProviderVersion selected{
        {FFX_API_QUERY_DESC_TYPE_GET_PROVIDER_VERSION, nullptr}, 0, nullptr};
    ffxQueryDescUpscaleGetResourceRequirements requirements{
        {FFX_API_QUERY_DESC_TYPE_UPSCALE_GET_RESOURCE_REQUIREMENTS, nullptr}, 0, 0};
    constexpr uint64_t available = FFX_API_QUERY_RESOURCE_INPUT_COLOR |
                                   FFX_API_QUERY_RESOURCE_INPUT_DEPTH |
                                   FFX_API_QUERY_RESOURCE_INPUT_MV |
                                   FFX_API_QUERY_RESOURCE_INPUT_REACTIVEMASK |
                                   FFX_API_QUERY_RESOURCE_INPUT_TRANSPARENCYCOMPOSITION;
    if (query(&context, &selected.header) != FFX_API_RETURN_OK ||
        !is_int8_model(selected.versionId, selected.versionName) ||
        query(&context, &requirements.header) != FFX_API_RETURN_OK ||
        (requirements.required_resources & ~available) != 0)
    {
      return reject("FSR context selected an unexpected version or resource contract");
    }

    VkCommandPoolCreateInfo pool_info{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                      nullptr,
                                      VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
                                      device.queue_family_get()};
    if (vkCreateCommandPool(device.vk_handle(), &pool_info, nullptr, &pool) != VK_SUCCESS) {
      return reject("Could not create the FSR secondary command pool");
    }
    VkCommandBufferAllocateInfo alloc{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                      nullptr,
                                      pool,
                                      VK_COMMAND_BUFFER_LEVEL_SECONDARY,
                                      slot_count};
    std::array<VkCommandBuffer, slot_count> buffers{};
    if (vkAllocateCommandBuffers(device.vk_handle(), &alloc, buffers.data()) != VK_SUCCESS) {
      return reject("Could not allocate FSR secondary command buffers");
    }
    for (int i = 0; i < slot_count; i++) {
      slots[i].command = buffers[i];
    }
    healthy = true;
    return true;
  }
};

FsrViewport::FsrViewport() = default;
FsrViewport::~FsrViewport() = default;

bool FsrViewport::requested()
{
  const char *path = std::getenv("ALLOY_FSR_PROVIDER");
  return path && *path;
}

bool FsrViewport::prepare(int2 input, int2 output)
{
  if (!requested() || GPU_backend_get_type() != GPU_BACKEND_VULKAN || input.x < 64 ||
      input.y < 64 || output.x > 7680 || output.y > 4320 || output != input * 2)
  {
    release();
    return false;
  }
  if (!attempted_ || input != input_extent_ || output != output_extent_) {
    release();
    input_extent_ = input;
    output_extent_ = output;
    attempted_ = true;
    auto candidate = std::make_shared<Impl>();
    if (candidate->open(std::getenv("ALLOY_FSR_PROVIDER"), input, output)) {
      impl_ = std::move(candidate);
    }
  }
  return impl_ && impl_->healthy;
}

std::optional<float2> FsrViewport::jitter(int index) const
{
  if (!impl_ || !impl_->healthy) {
    return std::nullopt;
  }
  float2 result(0.0f);
  ffxQueryDescUpscaleGetJitterOffset desc{
      {FFX_API_QUERY_DESC_TYPE_UPSCALE_GETJITTEROFFSET, nullptr},
      index % impl_->phase_count,
      impl_->phase_count,
      &result.x,
      &result.y};
  if (impl_->query(nullptr, &desc.header) != FFX_API_RETURN_OK || !std::isfinite(result.x) ||
      !std::isfinite(result.y) || std::abs(result.x) > 0.5f || std::abs(result.y) > 0.5f)
  {
    impl_->reject("FSR returned an invalid jitter offset");
    return std::nullopt;
  }
  return result;
}

bool FsrViewport::dispatch(const FsrFrame &frame)
{
  if (!impl_ || !impl_->healthy) {
    return false;
  }
  Impl &impl = *impl_;
  VKContext &vk_context = *VKContext::get();
  if (!compatible(frame.color,
                  TextureFormat::SFLOAT_16_16_16_16,
                  input_extent_,
                  GPU_TEXTURE_USAGE_SHADER_READ) ||
      !compatible(
          frame.depth, TextureFormat::SFLOAT_32, input_extent_, GPU_TEXTURE_USAGE_SHADER_READ) ||
      !compatible(frame.motion,
                  TextureFormat::SFLOAT_16_16,
                  input_extent_,
                  GPU_TEXTURE_USAGE_SHADER_READ) ||
      !compatible(
          frame.reactive, TextureFormat::UNORM_8, input_extent_, GPU_TEXTURE_USAGE_SHADER_READ) ||
      !compatible(frame.output,
                  TextureFormat::SFLOAT_16_16_16_16,
                  output_extent_,
                  GPU_TEXTURE_USAGE_SHADER_WRITE) ||
      !(std::isfinite(frame.near_clip) && std::isfinite(frame.far_clip) &&
        std::isfinite(frame.vertical_fov) && frame.near_clip > 0.0f &&
        frame.far_clip > frame.near_clip && frame.vertical_fov > 0.0f &&
        frame.vertical_fov < 3.14159265f))
  {
    return impl.reject("Incompatible FSR frame resources or perspective");
  }

  const TimelineValue finished = impl.device.submission_finished_timeline_get();
  auto slot = std::find_if(impl.slots.begin(), impl.slots.end(), [&](const Impl::Slot &item) {
    return item.timeline->load() <= finished;
  });
  if (slot == impl.slots.end()) {
    CLOG_INFO(&LOG, "All FSR command slots are in flight; keeping native EEVEE for this sample");
    return false;
  }
  const std::array<Texture *, 5> images{
      frame.color, frame.depth, frame.motion, frame.reactive, frame.output};

  VkCommandBufferInheritanceInfo inheritance{VK_STRUCTURE_TYPE_COMMAND_BUFFER_INHERITANCE_INFO};
  VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
                                 nullptr,
                                 VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
                                 &inheritance};
  if (vkResetCommandBuffer(slot->command, 0) != VK_SUCCESS ||
      vkBeginCommandBuffer(slot->command, &begin) != VK_SUCCESS)
  {
    return impl.reject("Could not begin the FSR command buffer");
  }
  ffxDispatchDescUpscale desc{};
  desc.header.type = FFX_API_DISPATCH_DESC_TYPE_UPSCALE;
  desc.commandList = slot->command;
  desc.color = resource(frame.color, FFX_API_SURFACE_FORMAT_R16G16B16A16_FLOAT, false);
  desc.depth = resource(frame.depth, FFX_API_SURFACE_FORMAT_R32_FLOAT, false);
  desc.motionVectors = resource(frame.motion, FFX_API_SURFACE_FORMAT_R16G16_FLOAT, false);
  desc.reactive = resource(frame.reactive, FFX_API_SURFACE_FORMAT_R8_UNORM, false);
  desc.transparencyAndComposition = desc.reactive;
  desc.output = resource(frame.output, FFX_API_SURFACE_FORMAT_R16G16B16A16_FLOAT, true);
  desc.jitterOffset = {frame.jitter.x, frame.jitter.y};
  desc.motionVectorScale = {float(input_extent_.x), float(input_extent_.y)};
  desc.renderSize = {uint32_t(input_extent_.x), uint32_t(input_extent_.y)};
  desc.upscaleSize = {uint32_t(output_extent_.x), uint32_t(output_extent_.y)};
  desc.frameTimeDelta = frame.elapsed_ms;
  desc.preExposure = 1.0f;
  desc.reset = frame.reset;
  desc.cameraNear = frame.near_clip;
  desc.cameraFar = frame.far_clip;
  desc.cameraFovAngleVertical = frame.vertical_fov;
  desc.viewSpaceToMetersFactor = frame.meters_per_unit;

  const ffxReturnCode_t result = impl.record(&impl.context, &desc.header);
  const VkResult end = vkEndCommandBuffer(slot->command);
  if (result != FFX_API_RETURN_OK || end != VK_SUCCESS) {
    CLOG_WARN(&LOG, "FSR command recording failed (FFX: %u, Vulkan: %d)", result, int(end));
    return impl.reject("Discarding unsubmitted FSR commands");
  }

  /* The normal Vulkan discard pool keeps the images alive through execution. The provider
   * creates fresh external views whenever it reuses a frame slot. */
  vk_context.rendering_end();
  render_graph::VKResourceAccessInfo accesses;
  for (Texture *texture : images) {
    const bool output = texture == frame.output;
    accesses.images.append({static_cast<VKTexture *>(texture)->vk_image_handle(),
                            output ? VK_ACCESS_SHADER_WRITE_BIT : VK_ACCESS_SHADER_READ_BIT,
                            VK_IMAGE_ASPECT_COLOR_BIT,
                            {},
                            !output});
  }
  vk_context.render_graph().add_node({slot->command, accesses, impl_, slot->timeline});
  return true;
}

void FsrViewport::release()
{
  impl_.reset();
  attempted_ = false;
}

#else
struct FsrViewport::Impl {};

FsrViewport::FsrViewport() = default;
FsrViewport::~FsrViewport() = default;

bool FsrViewport::requested()
{
  static const bool configured = [] {
    const char *path = std::getenv("ALLOY_FSR_PROVIDER");
    if (path && *path) {
      CLOG_WARN(&LOG, "FSR requested, but Blender was built without the pinned FFX headers");
    }
    return false;
  }();
  return configured;
}

bool FsrViewport::prepare(int2 /*input*/, int2 /*output*/)
{
  return false;
}

std::optional<float2> FsrViewport::jitter(int /*index*/) const
{
  return std::nullopt;
}

bool FsrViewport::dispatch(const FsrFrame & /*frame*/)
{
  return false;
}

void FsrViewport::release() {}
#endif

}  // namespace blender::gpu
