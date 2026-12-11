use crate::sync::BppBytes;
use bpp_matgraph::{
    CookCache, GraphError, ImageInput, MAX_GRAPH_BYTES, MAX_PIXELS, PackageFormat, Pixel, Request,
    Role, read_package, write_package,
};
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicUsize, Ordering};
use std::thread::{Builder, JoinHandle};
use std::{collections::BTreeMap, ptr, slice, str, sync::Arc};

pub const BPP_MATERIAL_ERROR_BYTES: usize = 512;

#[derive(Debug)]
pub struct BppMaterialCooker {
    cache: CookCache,
    outputs: Vec<u8>,
    graph: Vec<u8>,
    scratch: Vec<u8>,
    pixels: Option<Arc<[Pixel]>>,
}

#[derive(Clone, Copy, Debug)]
#[repr(C)]
pub struct BppMaterialImage {
    pub name: BppBytes,
    pub native_f32_rgba: BppBytes,
    pub width: u32,
    pub height: u32,
    pub non_color: bool,
}

#[derive(Clone, Copy, Debug)]
#[repr(C)]
pub struct BppMaterialRequest {
    pub output: BppBytes,
    pub parameters_json: BppBytes,
    pub width: u32,
    pub height: u32,
    pub tile: u32,
    pub frame: i32,
    pub non_color: bool,
}

const EMPTY: BppBytes = BppBytes {
    data: ptr::null(),
    len: 0,
};

impl BppMaterialCooker {
    fn new(format: u32, bytes: &[u8]) -> Result<Self, GraphError> {
        let format = match format {
            0 => PackageFormat::AlloyJson,
            1 => PackageFormat::Sbs,
            2 => PackageFormat::Mcmat,
            _ => return Err(GraphError::InvalidRequest),
        };
        let program = read_package(format, bytes)?;
        let outputs = serde_json::to_vec(&program.outputs().collect::<Vec<_>>())
            .map_err(|e| GraphError::Format(e.to_string()))?;
        let graph =
            serde_json::to_vec(program.graph()).map_err(|e| GraphError::Format(e.to_string()))?;
        Ok(Self {
            cache: CookCache::new(program),
            outputs,
            graph,
            scratch: Vec::new(),
            pixels: None,
        })
    }
}

fn role(non_color: bool) -> Role {
    if non_color {
        Role::Data
    } else {
        Role::SceneLinear
    }
}

fn view(bytes: &[u8]) -> BppBytes {
    BppBytes {
        data: bytes.as_ptr(),
        len: bytes.len(),
    }
}

unsafe fn read<'a>(view: BppBytes, limit: usize) -> Result<&'a [u8], GraphError> {
    if view.len == 0 {
        return Ok(&[]);
    }
    if view.data.is_null() || view.len > limit {
        return Err(GraphError::Limit);
    }
    // SAFETY: The caller guarantees the input buffer's lifetime.
    Ok(unsafe { slice::from_raw_parts(view.data, view.len) })
}

unsafe fn name(view: BppBytes) -> Result<String, GraphError> {
    // SAFETY: The caller guarantees the input buffer's lifetime.
    str::from_utf8(unsafe { read(view, 80) }?)
        .map(str::to_owned)
        .map_err(|_| GraphError::InvalidRequest)
}

unsafe fn report(error: *mut u8, detail: &GraphError) {
    if !error.is_null() {
        let detail = detail.to_string();
        let length = detail.floor_char_boundary((BPP_MATERIAL_ERROR_BYTES - 1).min(detail.len()));
        // SAFETY: The caller provides distinct writable error storage.
        unsafe {
            ptr::copy_nonoverlapping(detail.as_ptr(), error, length);
            *error.add(length) = 0;
        }
    }
}

/// Open an Alloy JSON (0), SBS (1), or MCMAT (2) package without accessing the filesystem.
///
/// # Safety
/// Readable input stays live for the call; optional error points to BPP_MATERIAL_ERROR_BYTES
/// writable bytes. The caller owns the returned value and closes it exactly once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_open(
    format: u32,
    input: BppBytes,
    error: *mut u8,
) -> *mut BppMaterialCooker {
    // SAFETY: The caller supplies readable input and optional writable error storage.
    match unsafe { read(input, MAX_GRAPH_BYTES) }
        .and_then(|input| BppMaterialCooker::new(format, input))
    {
        Ok(cook) => Box::into_raw(Box::new(cook)),
        Err(detail) => {
            // SAFETY: Same caller guarantee.
            unsafe { report(error, &detail) };
            ptr::null_mut()
        }
    }
}

/// # Safety
/// A non-null pointer is owned by the caller, was returned by material_open, and is not in use.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_close(cooker: *mut BppMaterialCooker) {
    if !cooker.is_null() {
        // SAFETY: The owner consumes the original Box exactly once.
        drop(unsafe { Box::from_raw(cooker) });
    }
}

/// JSON array of output identifiers; view remains readable until the cooker closes.
///
/// # Safety
/// A non-null cooker is live and no mutating call may run concurrently.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_outputs(cooker: *const BppMaterialCooker) -> BppBytes {
    // SAFETY: The caller ensures the handle is live.
    unsafe { cooker.as_ref() }.map_or(EMPTY, |cooker| view(&cooker.outputs))
}

/// Borrow the normalized graph JSON owned by the cooker.
///
/// # Safety
/// A non-null cooker is live and no mutating call may run concurrently.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_graph(cooker: *const BppMaterialCooker) -> BppBytes {
    // SAFETY: The caller ensures the handle is live.
    unsafe { cooker.as_ref() }.map_or(EMPTY, |cooker| view(&cooker.graph))
}

/// Export an Alloy MCMAT archive. The byte view lasts until the next export, preview or close.
///
/// # Safety
/// A non-null cooker is live and exclusive; optional error storage is writable.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_package(
    cooker: *mut BppMaterialCooker,
    error: *mut u8,
) -> BppBytes {
    let result = (|| {
        // SAFETY: The caller keeps the cooker live and exclusive.
        let cooker = unsafe { cooker.as_mut() }.ok_or(GraphError::InvalidRequest)?;
        cooker.scratch = write_package(cooker.cache.program())?;
        Ok(view(&cooker.scratch))
    })();
    result.unwrap_or_else(|detail| {
        // SAFETY: Optional error storage follows the ABI contract.
        unsafe { report(error, &detail) };
        EMPTY
    })
}

unsafe fn request_from_abi(
    request: BppMaterialRequest,
    images: *const BppMaterialImage,
    image_count: usize,
) -> Result<Request, GraphError> {
    let images = match image_count {
        0 => &[],
        // SAFETY: The ABI requires initialized aligned records for the entire call.
        1..=16 if !images.is_null() => unsafe { slice::from_raw_parts(images, image_count) },
        _ => return Err(GraphError::Limit),
    };
    // SAFETY: Both input views remain live for the call.
    let (output, params) = unsafe { (name(request.output)?, read(request.parameters_json, 8192)?) };
    let parameters =
        serde_json::from_slice(params).map_err(|e| GraphError::Format(e.to_string()))?;
    let mut total = 0;
    let mut inputs = BTreeMap::new();
    for image in images {
        // SAFETY: The image name and bytes meet the same lifetime contract.
        let (name, bytes) = unsafe {
            (
                name(image.name)?,
                read(image.native_f32_rgba, MAX_PIXELS * size_of::<Pixel>())?,
            )
        };
        let length = u64::from(image.width) * u64::from(image.height);
        if length == 0
            || length > MAX_PIXELS as u64
            || bytes.len() != length as usize * size_of::<Pixel>()
        {
            return Err(GraphError::InvalidImage(name));
        }
        total += length;
        if total > 3 * MAX_PIXELS as u64 {
            return Err(GraphError::Limit);
        }
        let pixels: Arc<[Pixel]> = bytes
            .as_chunks::<16>()
            .0
            .iter()
            .map(|pixel| {
                let (channels, _) = pixel.as_chunks::<4>();
                std::array::from_fn(|i| f32::from_ne_bytes(channels[i]))
            })
            .collect::<Vec<_>>()
            .into();
        if inputs
            .insert(
                name,
                ImageInput {
                    pixels,
                    tile: request.tile,
                    size: [image.width, image.height],
                    role: role(image.non_color),
                },
            )
            .is_some()
        {
            return Err(GraphError::InvalidRequest);
        }
    }
    Ok(Request {
        output,
        tile: request.tile,
        size: [request.width, request.height],
        frame: request.frame,
        role: role(request.non_color),
        images: inputs,
        parameters,
    })
}

/// Cook one full tile; the byte view contains native-endian float RGBA until the next cook/close.
///
/// # Safety
/// The caller exclusively borrows a live cooker and keeps all inputs readable for the call.
/// `images` has `image_count` aligned records. Optional `error` points to
/// BPP_MATERIAL_ERROR_BYTES writable bytes and does not alias the inputs.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_cook(
    cooker: *mut BppMaterialCooker,
    request: BppMaterialRequest,
    images: *const BppMaterialImage,
    image_count: usize,
    error: *mut u8,
) -> BppBytes {
    let result = (|| {
        // SAFETY: The ABI requires exclusive access and readable inputs.
        let cooker = unsafe { cooker.as_mut() }.ok_or(GraphError::InvalidRequest)?;
        // SAFETY: The input views remain readable during decoding.
        let request = unsafe { request_from_abi(request, images, image_count) }?;
        let pixels = cooker.cache.cook(request, || false)?;
        let pixels = cooker.pixels.insert(pixels);
        Ok(BppBytes {
            data: pixels.as_ptr().cast(),
            len: size_of_val(pixels.as_ref()),
        })
    })();
    result.unwrap_or_else(|detail| {
        // SAFETY: The ABI provides writable error storage on failure when non-null.
        unsafe { report(error, &detail) };
        EMPTY
    })
}

/// Cook compact RGB thumbnails for every node. View expires at the next preview/export/close.
///
/// # Safety
/// Same input, output and exclusivity guarantees as material_cook.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_previews(
    cooker: *mut BppMaterialCooker,
    request: BppMaterialRequest,
    images: *const BppMaterialImage,
    image_count: usize,
    error: *mut u8,
) -> BppBytes {
    let result = (|| {
        // SAFETY: The ABI requires exclusive access and readable inputs.
        let cooker = unsafe { cooker.as_mut() }.ok_or(GraphError::InvalidRequest)?;
        // SAFETY: The input views remain readable during decoding.
        let request = unsafe { request_from_abi(request, images, image_count) }?;
        let thumbnails = cooker.cache.program().previews(&request)?;
        let encoded = thumbnails
            .into_iter()
            .map(|(id, pixels)| {
                const HEX: &[u8; 16] = b"0123456789abcdef";
                let mut text = String::with_capacity(6 * pixels.len());
                for pixel in pixels.rchunks_exact(request.size[0] as usize).flatten() {
                    for value in &pixel[..3] {
                        let byte = (value.clamp(0.0, 1.0) * 255.0).round() as usize;
                        text.push(char::from(HEX[byte >> 4]));
                        text.push(char::from(HEX[byte & 15]));
                    }
                }
                (id, text)
            })
            .collect::<BTreeMap<_, _>>();
        cooker.scratch =
            serde_json::to_vec(&encoded).map_err(|e| GraphError::Format(e.to_string()))?;
        Ok(view(&cooker.scratch))
    })();
    result.unwrap_or_else(|detail| {
        // SAFETY: Optional error storage follows the ABI contract.
        unsafe { report(error, &detail) };
        EMPTY
    })
}

static ACTIVE_JOBS: AtomicUsize = AtomicUsize::new(0);

struct JobSlot;

impl Drop for JobSlot {
    fn drop(&mut self) {
        ACTIVE_JOBS.fetch_sub(1, Ordering::Release);
    }
}

type JobResult = Result<Arc<[Pixel]>, GraphError>;

#[derive(Debug)]
pub struct BppMaterialJob {
    cancelled: Arc<AtomicBool>,
    progress: Arc<AtomicU32>,
    thread: Option<JoinHandle<JobResult>>,
    result: Option<JobResult>,
}

impl Drop for BppMaterialJob {
    fn drop(&mut self) {
        self.cancelled.store(true, Ordering::Relaxed);
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BppMaterialJobState {
    Running,
    Ready,
    Cancelled,
    Failed,
}

#[repr(C)]
#[derive(Debug)]
pub struct BppMaterialJobPoll {
    pub state: BppMaterialJobState,
    pub completed: u32,
    pub total: u32,
    pub pixels: BppBytes,
}

/// Queue a bounded CPU tile cook. No worker holds a pointer into Blender.
///
/// # Safety
/// Same input and error requirements as material_cook. Caller owns the job and closes it once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_job_start(
    cooker: *const BppMaterialCooker,
    request: BppMaterialRequest,
    images: *const BppMaterialImage,
    image_count: usize,
    error: *mut u8,
) -> *mut BppMaterialJob {
    let result = (|| {
        // SAFETY: The cooker is readable and inputs remain live during the copy.
        let cooker = unsafe { cooker.as_ref() }.ok_or(GraphError::InvalidRequest)?;
        // SAFETY: The input views remain readable during decoding.
        let request = unsafe { request_from_abi(request, images, image_count) }?;
        ACTIVE_JOBS
            .try_update(Ordering::Acquire, Ordering::Relaxed, |n| {
                (n < 4).then_some(n + 1)
            })
            .map_err(|_| GraphError::Limit)?;
        let slot = JobSlot;
        let mut cache = CookCache::new(cooker.cache.program().clone());
        let cancelled = Arc::new(AtomicBool::new(false));
        let progress = Arc::new(AtomicU32::new(0));
        let cancel = Arc::clone(&cancelled);
        let steps = Arc::clone(&progress);
        let thread = Builder::new()
            .name("alloy-material-cook".into())
            .spawn(move || {
                let _slot = slot;
                cache.cook_progress(
                    request,
                    || cancel.load(Ordering::Relaxed),
                    |done, total| {
                        steps.store((done as u32) << 16 | total as u32, Ordering::Relaxed);
                    },
                )
            })
            .map_err(|e| GraphError::Format(format!("could not start material cook: {e}")))?;
        Ok(Box::into_raw(Box::new(BppMaterialJob {
            cancelled,
            progress,
            thread: Some(thread),
            result: None,
        })))
    })();
    result.unwrap_or_else(|detail| {
        // SAFETY: Optional error storage follows the ABI contract.
        unsafe { report(error, &detail) };
        ptr::null_mut()
    })
}

/// Poll progress without waiting. Completed pixels are borrowed until job closure.
///
/// # Safety
/// The job is live and exclusive; optional error storage is writable.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_job_poll(
    job: *mut BppMaterialJob,
    error: *mut u8,
) -> BppMaterialJobPoll {
    // SAFETY: The caller owns the live handle and provides writable error storage.
    let Some(job) = (unsafe { job.as_mut() }) else {
        // SAFETY: The optional error storage is distinct from the job.
        unsafe { report(error, &GraphError::InvalidRequest) };
        return BppMaterialJobPoll {
            state: BppMaterialJobState::Failed,
            completed: 0,
            total: 0,
            pixels: EMPTY,
        };
    };
    if job.thread.as_ref().is_some_and(JoinHandle::is_finished)
        && let Some(thread) = job.thread.take()
    {
        job.result = Some(thread.join().unwrap_or_else(|_| {
            Err(GraphError::Format(
                "material worker terminated unexpectedly".into(),
            ))
        }));
    }
    let (state, pixels) = if job.cancelled.load(Ordering::Relaxed) {
        (BppMaterialJobState::Cancelled, EMPTY)
    } else {
        match &job.result {
            None => (BppMaterialJobState::Running, EMPTY),
            Some(Ok(pixels)) => (
                BppMaterialJobState::Ready,
                BppBytes {
                    data: pixels.as_ptr().cast(),
                    len: size_of_val(pixels.as_ref()),
                },
            ),
            Some(Err(GraphError::Cancelled)) => (BppMaterialJobState::Cancelled, EMPTY),
            Some(Err(detail)) => {
                // SAFETY: The caller provided optional error storage.
                unsafe { report(error, detail) };
                (BppMaterialJobState::Failed, EMPTY)
            }
        }
    };
    let steps = job.progress.load(Ordering::Relaxed);
    BppMaterialJobPoll {
        state,
        completed: steps >> 16,
        total: steps & 0xffff,
        pixels,
    }
}

/// # Safety
/// A non-null pointer must be a live job.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_job_cancel(job: *const BppMaterialJob) {
    // SAFETY: Caller keeps the handle live.
    if let Some(job) = unsafe { job.as_ref() } {
        job.cancelled.store(true, Ordering::Relaxed);
    }
}

/// # Safety
/// Caller consumes a non-null job handle exactly once and no calls are pending.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bpp_ffi_material_job_close(job: *mut BppMaterialJob) {
    if !job.is_null() {
        // SAFETY: Caller consumes the original allocation exactly once.
        drop(unsafe { Box::from_raw(job) });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn material_boundary_decodes_pixels_and_reports_a_truncated_image() {
        let source = br#"{"tileable":true,"nodes":[{"id":1,"op":{"kind":"image","name":"coat"}}],"outputs":{"baseColor":1}}"#;
        let mut error = [0; BPP_MATERIAL_ERROR_BYTES];
        let rgba = [0.25_f32, 0.5, 0.75, 1.0].map(f32::to_ne_bytes).concat();
        let mut image = BppMaterialImage {
            name: view(b"coat"),
            native_f32_rgba: view(&rgba),
            width: 1,
            height: 1,
            non_color: false,
        };
        let request = BppMaterialRequest {
            output: view(b"baseColor"),
            parameters_json: view(b"{}"),
            width: 2,
            height: 1,
            tile: 1001,
            frame: 1,
            non_color: false,
        };
        // SAFETY: All input and error arrays are live for each call; the cooker is used serially.
        unsafe {
            let cooker = bpp_ffi_material_open(0, view(source), error.as_mut_ptr());
            assert!(!cooker.is_null());
            let result = bpp_ffi_material_cook(cooker, request, &image, 1, error.as_mut_ptr());
            assert_eq!(read(result, 32).unwrap(), rgba.repeat(2));
            image.native_f32_rgba.len -= 1;
            let result = bpp_ffi_material_cook(cooker, request, &image, 1, error.as_mut_ptr());
            bpp_ffi_material_close(cooker);
            assert!(result.data.is_null());
            assert!(error.starts_with(b"invalid pixel buffer for material image 'coat'\0"));
        }
    }
}
