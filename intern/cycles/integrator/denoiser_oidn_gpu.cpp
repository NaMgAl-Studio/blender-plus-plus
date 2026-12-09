/* SPDX-FileCopyrightText: 2011-2026 Blender Foundation
 *
 * SPDX-License-Identifier: Apache-2.0 */

#if defined(WITH_OPENIMAGEDENOISE)

#  include "integrator/denoiser_oidn_gpu.h"

#  include "device/device.h"
#  include "device/oneapi/device_impl.h"
#  include "device/queue.h"

#  include "integrator/temporal_oidn.h"
#  include "kernel/film/temporal_oidn.h"
#  include "session/buffers.h"

#  include "util/log.h"

#  if defined(OIDN_DEVICE_HIP) && defined(WITH_HIP) && defined(__linux__)
#    include "device/hip/device_impl.h"
#  endif

#  if OIDN_VERSION_MAJOR < 2
#    define oidnSetFilterBool oidnSetFilter1b
#    define oidnSetFilterInt oidnSetFilter1i
#    define oidnExecuteFilterAsync oidnExecuteFilter
#  endif

CCL_NAMESPACE_BEGIN

#  if OIDN_VERSION < 20300
static const char *oidn_device_type_to_string(const OIDNDeviceType type)
{
  switch (type) {
    case OIDN_DEVICE_TYPE_DEFAULT:
      return "DEFAULT";
    case OIDN_DEVICE_TYPE_CPU:
      return "CPU";

      /* The initial GPU support was added in OIDN 2.0. */
#    if OIDN_VERSION_MAJOR >= 2
    case OIDN_DEVICE_TYPE_SYCL:
      return "SYCL";
    case OIDN_DEVICE_TYPE_CUDA:
      return "CUDA";
    case OIDN_DEVICE_TYPE_HIP:
      return "HIP";
#    endif

      /* The Metal support was added in OIDN 2.2. */
#    if (OIDN_VERSION_MAJOR > 2) || ((OIDN_VERSION_MAJOR == 2) && (OIDN_VERSION_MINOR >= 2))
    case OIDN_DEVICE_TYPE_METAL:
      return "METAL";
#    endif
  }
  return "UNKNOWN";
}
#  endif

bool OIDNDenoiserGPU::is_device_supported(const DeviceInfo &device)
{
#  if OIDN_VERSION >= 20300
  if (device.type == DEVICE_MULTI) {
    for (const DeviceInfo &multi_device : device.multi_devices) {
      if (multi_device.type != DEVICE_CPU && multi_device.denoisers & DENOISER_OPENIMAGEDENOISE) {
        return true;
      }
    }

    return false;
  }

  return device.denoisers & DENOISER_OPENIMAGEDENOISE;
#  else
  if (device.type == DEVICE_MULTI) {
    for (const DeviceInfo &multi_device : device.multi_devices) {
      if (multi_device.type != DEVICE_CPU && is_device_supported(multi_device)) {
        return true;
      }
    }

    return false;
  }

  LOG_TRACE << "Checking device " << device.description << " (" << device.id
            << ") for OIDN GPU support";

  int device_type = OIDN_DEVICE_TYPE_DEFAULT;
  switch (device.type) {
#    ifdef OIDN_DEVICE_SYCL
    case DEVICE_ONEAPI:
      device_type = OIDN_DEVICE_TYPE_SYCL;
      break;
#    endif
#    ifdef OIDN_DEVICE_HIP
    case DEVICE_HIP:
      device_type = OIDN_DEVICE_TYPE_HIP;
      break;
#    endif
#    ifdef OIDN_DEVICE_CUDA
    case DEVICE_CUDA:
    case DEVICE_OPTIX:
      device_type = OIDN_DEVICE_TYPE_CUDA;
      break;
#    endif
#    ifdef OIDN_DEVICE_METAL
    case DEVICE_METAL: {
      const int num_devices = oidnGetNumPhysicalDevices();
      LOG_TRACE << "Found " << num_devices << " OIDN device(s)";
      for (int i = 0; i < num_devices; i++) {
        const int type = oidnGetPhysicalDeviceInt(i, "type");
        const char *name = oidnGetPhysicalDeviceString(i, "name");
        LOG_TRACE << "OIDN device " << i << ": name=\"" << name
                  << "\", type=" << oidn_device_type_to_string(OIDNDeviceType(type));
        if (type == OIDN_DEVICE_TYPE_METAL) {
          if (device.id.find(name) != std::string::npos) {
            LOG_TRACE << "OIDN device name matches the Cycles device name";
            return true;
          }
        }
      }
      LOG_TRACE << "No matched OIDN device found";
      return false;
    }
#    endif
    case DEVICE_CPU:
      /* This is the GPU denoiser - CPU devices shouldn't end up here. */
      assert(0);
    default:
      return false;
  }

  /* Match GPUs by their PCI ID. */
  const int num_devices = oidnGetNumPhysicalDevices();
  LOG_TRACE << "Found " << num_devices << " OIDN device(s)";
  for (int i = 0; i < num_devices; i++) {
    const int type = oidnGetPhysicalDeviceInt(i, "type");
    const char *name = oidnGetPhysicalDeviceString(i, "name");
    LOG_TRACE << "OIDN device " << i << ": name=\"" << name
              << "\" type=" << oidn_device_type_to_string(OIDNDeviceType(type));
    if (type == device_type) {
      if (oidnGetPhysicalDeviceBool(i, "pciAddressSupported")) {
        unsigned int pci_domain = oidnGetPhysicalDeviceInt(i, "pciDomain");
        unsigned int pci_bus = oidnGetPhysicalDeviceInt(i, "pciBus");
        unsigned int pci_device = oidnGetPhysicalDeviceInt(i, "pciDevice");
        string pci_id = string_printf("%04x:%02x:%02x", pci_domain, pci_bus, pci_device);
        LOG_INFO << "OIDN device PCI-e identifier: " << pci_id;
        if (device.id.find(pci_id) != string::npos) {
          LOG_TRACE << "OIDN device PCI-e identifier matches the Cycles device ID";
          return true;
        }
      }
      else {
        LOG_TRACE << "Device does not support pciAddressSupported";
      }
    }
  }
  LOG_TRACE << "No matched OIDN device found";
  return false;
#  endif
}

class OIDNDenoiserGPU::TemporalBuffers {
 public:
#  if defined(OIDN_DEVICE_HIP) && defined(WITH_HIP) && defined(__linux__)
  explicit TemporalBuffers(HIPDevice &device) : device_(device) {}

  ~TemporalBuffers()
  {
    release();
  }

  bool ensure(const int width, const int height)
  {
    if (width_ == width && height_ == height) {
      return buffers_[0] && buffers_[1];
    }
    release();
    width_ = width;
    height_ = height;
    history = {};
    const size_t bytes = size_t(width) * height * TEMPORAL_OIDN_STRIDE * sizeof(float);
    if (!device_.alloc_device(buffers_[0], bytes) || !device_.alloc_device(buffers_[1], bytes)) {
      release();
      LOG_WARNING << "Cannot allocate Temporal-OIDN history; using native OIDN.";
      return false;
    }
    return true;
  }

  device_ptr pointer(const int index) const
  {
    return (index >= 0) ? reinterpret_cast<device_ptr>(buffers_[index]) : 0;
  }

  TemporalOIDNHistory history;

 private:
  void release()
  {
    for (void *&buffer : buffers_) {
      if (buffer) {
        device_.free_device(buffer);
        buffer = nullptr;
      }
    }
  }

  HIPDevice &device_;
  void *buffers_[2] = {};
  int width_ = 0, height_ = 0;
#  endif
};

OIDNDenoiserGPU::OIDNDenoiserGPU(Device *denoiser_device, const DenoiseParams &params)
    : DenoiserGPU(denoiser_device, params), base_(this)
{
  DCHECK_EQ(params.type, DENOISER_OPENIMAGEDENOISE);
}

OIDNDenoiserGPU::~OIDNDenoiserGPU() = default;

bool OIDNDenoiserGPU::commit_and_execute_filter(OIDNFilter filter, ExecMode mode)
{
  const char *error_message = nullptr;
  OIDNError err = OIDN_ERROR_NONE;

  for (;;) {
    oidnCommitFilter(filter);
    if (mode == ExecMode::ASYNC) {
      oidnExecuteFilterAsync(filter);
    }
    else {
      oidnExecuteFilter(filter);
    }

    /* If OIDN runs out of memory, reduce mem limit and retry */
    err = oidnGetDeviceError(base_.oidn_device_, &error_message);
    if (err != OIDN_ERROR_OUT_OF_MEMORY || max_mem_ < 200) {
      break;
    }
    max_mem_ = max_mem_ / 2;
    oidnSetFilterInt(filter, "maxMemoryMB", max_mem_);
  }

  if (err != OIDN_ERROR_NONE) {
    if (error_message == nullptr) {
      error_message = "Unspecified OIDN error";
    }
    LOG_ERROR << "OIDN error: " << error_message;
    set_error(error_message);
    return false;
  }
  return true;
}

bool OIDNDenoiserGPU::denoise_create_if_needed(DenoiseContext &context)
{
  const bool use_pass_albedo = (context.denoise_params.passes & DENOISER_PASS_ALBEDO) != 0;
  const bool use_pass_normal = (context.denoise_params.passes & DENOISER_PASS_NORMAL) != 0;

  const bool recreate_denoiser = (base_.oidn_device_ == nullptr) ||
                                 (base_.oidn_filter_ == nullptr) ||
                                 (base_.use_pass_albedo_ != use_pass_albedo) ||
                                 (base_.use_pass_normal_ != use_pass_normal) ||
                                 (base_.quality_ != params_.quality);
  if (!recreate_denoiser) {
    return true;
  }

  /* Destroy existing handles before creating new ones. */
  base_.release_all_resources();

  switch (denoiser_device_->info.type) {
#  if defined(OIDN_DEVICE_SYCL) && defined(WITH_ONEAPI)
    case DEVICE_ONEAPI:
      base_.oidn_device_ = oidnNewSYCLDevice(
          (const sycl::queue *)reinterpret_cast<OneapiDevice *>(denoiser_device_)->sycl_queue(),
          1);
      break;
#  endif
#  if defined(OIDN_DEVICE_METAL) && defined(WITH_METAL)
    case DEVICE_METAL: {
      denoiser_queue_->init_execution();
      const MTLCommandQueue_id queue = (const MTLCommandQueue_id)denoiser_queue_->native_queue();
      base_.oidn_device_ = oidnNewMetalDevice(&queue, 1);
    } break;
#  endif
#  if defined(OIDN_DEVICE_CUDA) && defined(WITH_CUDA)
    case DEVICE_CUDA:
    case DEVICE_OPTIX: {
      /* Directly using the stream from the DeviceQueue returns "invalid resource handle". */
      cudaStream_t stream = nullptr;
      base_.oidn_device_ = oidnNewCUDADevice(&denoiser_device_->info.num, &stream, 1);
      break;
    }
#  endif
#  if defined(OIDN_DEVICE_HIP) && defined(WITH_HIP)
    case DEVICE_HIP: {
      hipStream_t stream = nullptr;
      base_.oidn_device_ = oidnNewHIPDevice(&denoiser_device_->info.num, &stream, 1);
      break;
    }
#  endif
    default:
      break;
  }

  if (!base_.oidn_device_) {
    set_error("Failed to create OIDN device");
    return false;
  }

  if (denoiser_queue_) {
    denoiser_queue_->init_execution();
  }

  oidnCommitDevice(base_.oidn_device_);
  base_.load_custom_weights();
  return base_.create_filters(params_.quality, use_pass_albedo, use_pass_normal);
}

bool OIDNDenoiserGPU::denoise_configure_if_needed(DenoiseContext &context)
{
  /* Limit maximum tile size denoiser can be invoked with. */
  return base_.denoise_configure_if_needed(context.buffer_params.width,
                                           context.buffer_params.height);
}

bool OIDNDenoiserGPU::denoise_run(const DenoiseContext &context, const DenoisePass &pass)
{
  const BufferParams &buffer = context.buffer_params;
  const int64_t pass_stride_in_bytes = buffer.pass_stride * sizeof(float);
  const device_ptr render = context.render_buffers->buffer.device_pointer;
  device_ptr color = render;
  size_t color_offset = pass.denoised_offset * sizeof(float);
  size_t color_stride = pass_stride_in_bytes;
  size_t color_row_stride = color_stride * buffer.stride;

#  if defined(OIDN_DEVICE_HIP) && defined(WITH_HIP) && defined(__linux__)
  const bool hip_temporal = params_.temporal_prefilter &&
                            denoiser_device_->info.type == DEVICE_HIP;
  if (hip_temporal && pass.type == PASS_COMBINED) {
    HIPDeviceQueue &hip_queue = *static_cast<HIPDeviceQueue *>(denoiser_queue_.get());
    const int depth = buffer.get_pass_offset(PASS_DEPTH);
    const int motion = buffer.get_pass_offset(PASS_MOTION);
    const int weight = buffer.get_pass_offset(PASS_MOTION_WEIGHT);
    const int normal = context.pass_denoising_normal;
    const bool eligible = hip_queue.temporal_oidn_available() &&
                          context.render_buffers->buffer.device == denoiser_device_ &&
                          params_.upscale_factor == 1.0f && buffer.width == buffer.full_width &&
                          buffer.height == buffer.full_height && buffer.full_x == 0 &&
                          buffer.full_y == 0 && buffer.window_x == 0 && buffer.window_y == 0 &&
                          buffer.window_width == buffer.width &&
                          buffer.window_height == buffer.height && buffer.width > 0 &&
                          buffer.height > 0 &&
                          int64_t(buffer.width) * buffer.height <= 1920 * 1080 &&
                          depth != PASS_UNUSED && motion != PASS_UNUSED && weight != PASS_UNUSED &&
                          normal != PASS_UNUSED && !buffer.use_transparent_background &&
                          !buffer.use_approximate_shadow_catcher && context.num_samples > 0;
    if (eligible) {
      if (!temporal_buffers_) {
        temporal_buffers_ = make_unique<TemporalBuffers>(
            *static_cast<HIPDevice *>(denoiser_device_));
      }
      if (temporal_buffers_->ensure(buffer.width, buffer.height)) {
        TemporalOIDNHistory &history = temporal_buffers_->history;
        history.begin(params_.temporal_history_epoch,
                      params_.temporal_view_epoch,
                      params_.temporal_motion_epoch);
        const device_ptr previous = temporal_buffers_->pointer(history.previous());
        const device_ptr current = temporal_buffers_->pointer(history.current());
        const DeviceKernelArguments args(&render,
                                         &previous,
                                         &current,
                                         &buffer.width,
                                         &buffer.height,
                                         &buffer.stride,
                                         &buffer.pass_stride,
                                         &pass.denoised_offset,
                                         &pass.noisy_offset,
                                         &depth,
                                         &normal,
                                         &motion,
                                         &weight,
                                         &context.pass_sample_count,
                                         &context.num_samples);
        if (hip_queue.enqueue_temporal_oidn(buffer.width * buffer.height, args)) {
          color = current;
          color_offset = 0;
          color_stride = TEMPORAL_OIDN_STRIDE * sizeof(float);
          color_row_stride = color_stride * buffer.width;
        }
        else {
          history = {};
        }
      }
    }
    else if (temporal_buffers_) {
      temporal_buffers_->history = {};
    }
  }
  if (hip_temporal && !denoiser_queue_->synchronize()) {
    /* Native HIP OIDN uses a different stream from the nonblocking Cycles queue. */
    return false;
  }
  if (!hip_temporal && temporal_buffers_) {
    temporal_buffers_->history = {};
  }
#  endif

  set_filter_pass(base_.oidn_filter_,
                  "color",
                  color,
                  OIDN_FORMAT_FLOAT3,
                  buffer.width,
                  buffer.height,
                  color_offset,
                  color_stride,
                  color_row_stride);

  set_filter_pass(base_.oidn_filter_,
                  "output",
                  context.render_buffers->buffer.device_pointer,
                  OIDN_FORMAT_FLOAT3,
                  context.buffer_params.width,
                  context.buffer_params.height,
                  pass.denoised_offset * sizeof(float),
                  pass_stride_in_bytes,
                  pass_stride_in_bytes * context.buffer_params.stride);

  /* Optional albedo and color passes. */
  const device_ptr d_guiding_buffer = context.guiding_params.device_pointer;
  const int64_t pixel_stride_in_bytes = context.guiding_params.pass_stride * sizeof(float);
  const int64_t row_stride_in_bytes = context.guiding_params.stride * pixel_stride_in_bytes;

  if (base_.use_pass_albedo_) {
    set_filter_pass(base_.oidn_filter_,
                    "albedo",
                    d_guiding_buffer,
                    OIDN_FORMAT_FLOAT3,
                    context.buffer_params.width,
                    context.buffer_params.height,
                    context.guiding_params.pass_albedo * sizeof(float),
                    pixel_stride_in_bytes,
                    row_stride_in_bytes);

    if (params_.prefilter == DENOISER_PREFILTER_ACCURATE) {
      set_filter_pass(base_.albedo_filter_,
                      "albedo",
                      d_guiding_buffer,
                      OIDN_FORMAT_FLOAT3,
                      context.buffer_params.width,
                      context.buffer_params.height,
                      context.guiding_params.pass_albedo * sizeof(float),
                      pixel_stride_in_bytes,
                      row_stride_in_bytes);

      set_filter_pass(base_.albedo_filter_,
                      "output",
                      d_guiding_buffer,
                      OIDN_FORMAT_FLOAT3,
                      context.buffer_params.width,
                      context.buffer_params.height,
                      context.guiding_params.pass_albedo * sizeof(float),
                      pixel_stride_in_bytes,
                      row_stride_in_bytes);

      if (!commit_and_execute_filter(base_.albedo_filter_, ExecMode::ASYNC)) {
        return false;
      }
    }
  }

  if (base_.use_pass_normal_) {
    set_filter_pass(base_.oidn_filter_,
                    "normal",
                    d_guiding_buffer,
                    OIDN_FORMAT_FLOAT3,
                    context.buffer_params.width,
                    context.buffer_params.height,
                    context.guiding_params.pass_normal * sizeof(float),
                    pixel_stride_in_bytes,
                    row_stride_in_bytes);

    if (params_.prefilter == DENOISER_PREFILTER_ACCURATE) {
      set_filter_pass(base_.normal_filter_,
                      "normal",
                      d_guiding_buffer,
                      OIDN_FORMAT_FLOAT3,
                      context.buffer_params.width,
                      context.buffer_params.height,
                      context.guiding_params.pass_normal * sizeof(float),
                      pixel_stride_in_bytes,
                      row_stride_in_bytes);

      set_filter_pass(base_.normal_filter_,
                      "output",
                      d_guiding_buffer,
                      OIDN_FORMAT_FLOAT3,
                      context.buffer_params.width,
                      context.buffer_params.height,
                      context.guiding_params.pass_normal * sizeof(float),
                      pixel_stride_in_bytes,
                      row_stride_in_bytes);

      if (!commit_and_execute_filter(base_.normal_filter_, ExecMode::ASYNC)) {
        return false;
      }
    }
  }

  oidnSetFilterInt(base_.oidn_filter_, "cleanAux", params_.prefilter != DENOISER_PREFILTER_FAST);
  const bool ok = commit_and_execute_filter(base_.oidn_filter_);
#  if defined(OIDN_DEVICE_HIP) && defined(WITH_HIP) && defined(__linux__)
  if (ok && color != render && !is_cancelled()) {
    temporal_buffers_->history.publish();
  }
#  endif
  return ok;
}

void OIDNDenoiserGPU::set_filter_pass(OIDNFilter filter,
                                      const char *name,
                                      device_ptr ptr,
                                      const int format,
                                      const int width,
                                      const int height,
                                      const size_t offset_in_bytes,
                                      const size_t pixel_stride_in_bytes,
                                      const size_t row_stride_in_bytes)
{
#  if defined(OIDN_DEVICE_METAL) && defined(WITH_METAL)
  if (denoiser_device_->info.type == DEVICE_METAL) {
    void *mtl_buffer = denoiser_device_->get_native_buffer(ptr);
    OIDNBuffer oidn_buffer = oidnNewSharedBufferFromMetal(base_.oidn_device_, mtl_buffer);

    oidnSetFilterImage(filter,
                       name,
                       oidn_buffer,
                       (OIDNFormat)format,
                       width,
                       height,
                       offset_in_bytes,
                       pixel_stride_in_bytes,
                       row_stride_in_bytes);

    oidnReleaseBuffer(oidn_buffer);
  }
  else
#  endif
  {
    oidnSetSharedFilterImage(filter,
                             name,
                             (void *)ptr,
                             (OIDNFormat)format,
                             width,
                             height,
                             offset_in_bytes,
                             pixel_stride_in_bytes,
                             row_stride_in_bytes);
  }
}

CCL_NAMESPACE_END

#endif
