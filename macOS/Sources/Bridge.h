#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#ifdef __cplusplus
extern "C" {
#endif
size_t encodeWebP(const uint8_t *pixels, int w, int h, float quality,
                  const uint8_t *icc, size_t iccLength, const uint8_t *exif, size_t exifLength,
                  uint8_t **bytes);
void releaseWebP(uint8_t *bytes);
void *loadFace(const char *path, bool accelerated, bool gpuOnly, char *error, size_t count);
bool restoreFace(void *session, float *image, double fidelity, char *error, size_t count);
void releaseFace(void *session);
#ifdef __cplusplus
}
#endif
