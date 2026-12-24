#include "Bridge.h"
#include <webp/encode.h>
#include <webp/mux.h>
#include <onnxruntime_cxx_api.h>
#include <coreml_provider_factory.h>
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstring>
#include <memory>
#include <thread>

size_t encodeWebP(const uint8_t *pixels, int w, int h, float quality,
                  const uint8_t *icc, size_t iccLength, const uint8_t *exif, size_t exifLength,
                  uint8_t **bytes) {
    uint8_t *data = nullptr;
    size_t size = WebPEncodeRGBA(pixels, w, h, w*4, quality, &data);
    if (!size) return 0;
    WebPData image{data,size}, profile{icc,iccLength}, meta{exif,exifLength}, encoded{};
    WebPMux *mux = WebPMuxNew();
    bool ok = mux && WebPMuxSetImage(mux, &image, 0) == WEBP_MUX_OK
        && (!iccLength || WebPMuxSetChunk(mux, "ICCP", &profile, 0) == WEBP_MUX_OK)
        && (!exifLength || WebPMuxSetChunk(mux, "EXIF", &meta, 0) == WEBP_MUX_OK)
        && WebPMuxAssemble(mux, &encoded) == WEBP_MUX_OK;
    WebPMuxDelete(mux);
    WebPFree(data);
    if (!ok) { WebPDataClear(&encoded); return 0; }
    *bytes = const_cast<uint8_t*>(encoded.bytes);
    return encoded.size;
}
void releaseWebP(uint8_t *bytes) { WebPFree(bytes); }

// Only repository-pinned portrait models are accepted by the Swift importer.
void *loadFace(const char *path, bool accelerated, bool gpuOnly, char *error, size_t count) {
    try {
        static Ort::Env env(ORT_LOGGING_LEVEL_ERROR, "VERO");
        Ort::SessionOptions opt;
        unsigned hw = std::thread::hardware_concurrency();
        opt.SetIntraOpNumThreads(static_cast<int>(std::clamp(hw ? hw : 4u, 4u, 12u)));
        opt.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_EXTENDED);
        if (accelerated) Ort::ThrowOnError(OrtSessionOptionsAppendExecutionProvider_CoreML(
            opt, COREML_FLAG_CREATE_MLPROGRAM | COREML_FLAG_ONLY_ALLOW_STATIC_INPUT_SHAPES |
            (gpuOnly ? COREML_FLAG_USE_CPU_AND_GPU : 0)));
        return new Ort::Session(env, path, opt);
    } catch (const std::exception &e) { snprintf(error,count,"%s",e.what()); return nullptr; }
}
bool restoreFace(void *session, float *image, double fidelity, char *error, size_t count) {
    try {
        auto &s = *static_cast<Ort::Session*>(session);
        Ort::AllocatorWithDefaultOptions allocator;
        auto input = s.GetInputNameAllocated(0, allocator);
        auto output = s.GetOutputNameAllocated(0, allocator);
        const char *names[] = {input.get(), "w"}, *outputs[] = {output.get()};
        auto cpu = Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault);
        int64_t shape[] = {1,3,512,512};
        constexpr size_t size = 3*512*512;
        std::vector<Ort::Value> values;
        values.push_back(Ort::Value::CreateTensor<float>(cpu,image,size,shape,4));
        float f = static_cast<float>(fidelity);
        std::vector<int64_t> dims;
        std::string second;
        if (s.GetInputCount() == 2) {
            second = s.GetInputNameAllocated(1,allocator).get();
            names[1] = second.c_str();
            auto info = s.GetInputTypeInfo(1);
            auto tensor = info.GetTensorTypeAndShapeInfo();
            dims.assign(tensor.GetDimensionsCount(),1);
            if (tensor.GetElementType()==ONNX_TENSOR_ELEMENT_DATA_TYPE_DOUBLE)
                values.push_back(Ort::Value::CreateTensor<double>(cpu,&fidelity,1,dims.data(),dims.size()));
            else values.push_back(Ort::Value::CreateTensor<float>(cpu,&f,1,dims.data(),dims.size()));
        }
        auto results = s.Run(Ort::RunOptions{nullptr},names,values.data(),values.size(),outputs,1);
        auto desc = results.front().GetTensorTypeAndShapeInfo();
        if (desc.GetElementType()!=ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT ||
            desc.GetShape()!=std::vector<int64_t>(shape,shape+4))
            throw std::runtime_error("Unexpected portrait output shape");
        std::memcpy(image,results.front().GetTensorData<float>(),size*sizeof(float));
        return true;
    } catch (const std::exception &e) { snprintf(error,count,"%s",e.what()); return false; }
}
void releaseFace(void *session) { delete static_cast<Ort::Session*>(session); }
